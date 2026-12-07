using System.Diagnostics;
using Microsoft.Extensions.Logging;
using Microsoft.ML.OnnxRuntime;
using Microsoft.ML.OnnxRuntime.Tensors;
using Microsoft.ML.Tokenizers;

namespace SproutShield.ChildWindows.Core.ML;

/// <summary>
/// Secondary on-device English toxicity/harassment classifier backed by
/// minuva/MiniLMv2-toxic-jigsaw-onnx (Apache 2.0, ~21.8 MB quantized ONNX).
///
/// Complements Lighthouse Keeper by catching overt and obfuscated English bullying,
/// insults, threats, and identity hate with ~1-2ms CPU inference on Windows.
/// </summary>
public sealed class ToxicityRiskAnalyzer : ITextRiskAnalyzer, IDisposable
{
    public const string ModelFileName = "toxic.onnx";
    public const string VocabFileName = "toxic-vocab.txt";
    private const int MaxTokens = 256;

    // Jigsaw multi-label output order from minuva/MiniLMv2-toxic-jigsaw-onnx config.json
    private static readonly string[] Labels =
    {
        "toxic",
        "severe_toxic",
        "obscene",
        "threat",
        "insult",
        "identity_hate",
    };

    private readonly InferenceSession _session;
    private readonly BertTokenizer _tokenizer;
    private readonly bool _hasTokenTypeIds;
    private readonly ILogger<ToxicityRiskAnalyzer>? _logger;
    private float _minRisk = 0.85f;

    private ToxicityRiskAnalyzer(
        InferenceSession session,
        BertTokenizer tokenizer,
        float minRisk,
        ILogger<ToxicityRiskAnalyzer>? logger)
    {
        _session = session;
        _tokenizer = tokenizer;
        _hasTokenTypeIds = session.InputNames.Contains("token_type_ids");
        _minRisk = Math.Clamp(minRisk, 0f, 1f);
        _logger = logger;
    }

    public string Name => "minilm-toxic-jigsaw";

    public float MinRisk
    {
        get => _minRisk;
        set => _minRisk = Math.Clamp(value, 0f, 1f);
    }

    public RiskResult? Analyze(string text)
    {
        if (string.IsNullOrWhiteSpace(text))
            return null;

        var sw = Stopwatch.StartNew();
        var probs = Run(text);
        sw.Stop();

        if (probs is null || probs.Length == 0)
            return null;

        // Extract per-label probabilities safely.
        float toxic = probs.Length > 0 ? probs[0] : 0f;
        float severeToxic = probs.Length > 1 ? probs[1] : 0f;
        float obscene = probs.Length > 2 ? probs[2] : 0f;
        float threat = probs.Length > 3 ? probs[3] : 0f;
        float insult = probs.Length > 4 ? probs[4] : 0f;
        float identityHate = probs.Length > 5 ? probs[5] : 0f;

        // Require slightly higher bar when ONLY generic "toxic" fires (reduces benign gaming false positives
        // like "shoot the zombie") compared to specific insult/threat/identity_hate/severe_toxic signals.
        float highThreshold = Math.Max(_minRisk, 0.85f);
        float reviewThreshold = Math.Clamp(_minRisk, 0.78f, 0.90f);

        if (identityHate >= reviewThreshold)
        {
            var sev = identityHate >= highThreshold ? "high" : "review";
            return new RiskResult("hate-speech", sev, identityHate, identityHate, sw.ElapsedMilliseconds);
        }

        if (threat >= reviewThreshold)
        {
            var sev = threat >= highThreshold ? "high" : "review";
            return new RiskResult("violence", sev, threat, threat, sw.ElapsedMilliseconds);
        }

        float bullyingConf = MathF.Max(MathF.Max(insult, severeToxic), MathF.Max(obscene, toxic));
        bool hasSpecificHarassment = insult >= 0.35f || severeToxic >= 0.30f || obscene >= 0.65f;

        if (bullyingConf >= highThreshold && (hasSpecificHarassment || toxic >= 0.90f))
        {
            return new RiskResult("bullying", "high", bullyingConf, bullyingConf, sw.ElapsedMilliseconds);
        }

        if (bullyingConf >= reviewThreshold && hasSpecificHarassment)
        {
            return new RiskResult("bullying", "review", bullyingConf, bullyingConf, sw.ElapsedMilliseconds);
        }

        return null;
    }

    private float[]? Run(string text)
    {
        var ids = _tokenizer.EncodeToIds(text, MaxTokens, out _, out _);
        if (ids.Count < 2)
            return null;

        int len = ids.Count;
        var inputIds = new DenseTensor<long>(new[] { 1, len });
        var attentionMask = new DenseTensor<long>(new[] { 1, len });
        for (int i = 0; i < len; i++)
        {
            inputIds[0, i] = ids[i];
            attentionMask[0, i] = 1L;
        }

        var inputs = new List<NamedOnnxValue>(3)
        {
            NamedOnnxValue.CreateFromTensor("input_ids", inputIds),
            NamedOnnxValue.CreateFromTensor("attention_mask", attentionMask),
        };

        if (_hasTokenTypeIds)
        {
            var tokenTypeIds = new DenseTensor<long>(new[] { 1, len });
            inputs.Add(NamedOnnxValue.CreateFromTensor("token_type_ids", tokenTypeIds));
        }

        using var outputs = _session.Run(inputs);
        var logits = outputs[0].AsTensor<float>();
        if (logits is null)
            return null;

        int count = Math.Min(Labels.Length, (int)logits.Length);
        var probs = new float[count];
        for (int i = 0; i < count; i++)
        {
            float logit = logits.GetValue(i);
            probs[i] = 1f / (1f + MathF.Exp(-logit));
        }

        return probs;
    }

    public static ToxicityRiskAnalyzer? Create(string modelDirectory, ILogger<ToxicityRiskAnalyzer>? logger = null)
    {
        try
        {
            var onnxPath = Path.Combine(modelDirectory, ModelFileName);
            var vocabPath = Path.Combine(modelDirectory, VocabFileName);

            if (!File.Exists(onnxPath) || !File.Exists(vocabPath))
            {
                logger?.LogDebug("Optional toxicity model not found in {ModelDirectory}", modelDirectory);
                return null;
            }

            using var options = new SessionOptions
            {
                InterOpNumThreads = 1,
                IntraOpNumThreads = 1,
                GraphOptimizationLevel = GraphOptimizationLevel.ORT_ENABLE_ALL,
                EnableCpuMemArena = false,
                EnableMemoryPattern = false,
            };

            var session = new InferenceSession(onnxPath, options);
            var tokenizer = BertTokenizer.Create(vocabPath);
            return new ToxicityRiskAnalyzer(session, tokenizer, 0.85f, logger);
        }
        catch (Exception ex)
        {
            logger?.LogWarning(ex, "Failed to load optional toxicity model from {ModelDirectory}", modelDirectory);
            return null;
        }
    }

    public void Dispose()
    {
        _session.Dispose();
    }
}
