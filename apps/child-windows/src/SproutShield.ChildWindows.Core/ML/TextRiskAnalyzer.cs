using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.Extensions.Logging;
using Microsoft.ML.OnnxRuntime;
using Microsoft.ML.OnnxRuntime.Tensors;
using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.ML;

/// <summary>
/// On-device text risk analyser powered by Lighthouse Keeper.
///
/// Loads keeper.onnx and keeper.spm from the application directory (downloaded by
/// scripts/fetch-keeper.sh) and runs inference entirely on the device.
/// </summary>
public sealed class TextRiskAnalyzer : ITextRiskAnalyzer, IDisposable
{
    private readonly InferenceSession _session;
    private readonly KeeperTokenizer _tokenizer;
    private readonly string _name;
    private float _minRisk;
    private IReadOnlyDictionary<string, CategoryRiskSetting>? _categorySettings;
    private readonly ILogger<TextRiskAnalyzer>? _logger;

    private TextRiskAnalyzer(InferenceSession session, KeeperTokenizer tokenizer, float minRisk, string name, ILogger<TextRiskAnalyzer>? logger)
    {
        _session = session;
        _tokenizer = tokenizer;
        _minRisk = minRisk;
        _name = name;
        _logger = logger;
    }

    public string Name => _name;

    public float MinRisk
    {
        get => _minRisk;
        set => _minRisk = Math.Clamp(value, 0f, 1f);
    }

    public IReadOnlyDictionary<string, CategoryRiskSetting>? CategorySettings
    {
        get => _categorySettings;
        set => _categorySettings = value;
    }

    public float? DefaultThreshold { get; set; }

    public RiskResult? Analyze(string text)
    {
        if (string.IsNullOrWhiteSpace(text))
            return null;

        var sw = System.Diagnostics.Stopwatch.StartNew();
        var probs = Run(text);
        sw.Stop();

        return EvaluateProbs(probs, _minRisk, sw.ElapsedMilliseconds, _categorySettings, DefaultThreshold);
    }

    internal static RiskResult? EvaluateProbs(float[][]? probs, float minRisk, long elapsedMs = 0) =>
        EvaluateProbs(probs, minRisk, elapsedMs, null, null);

    internal static RiskResult? EvaluateProbs(
        float[][]? probs,
        float minRisk,
        long elapsedMs,
        IReadOnlyDictionary<string, CategoryRiskSetting>? categorySettings,
        float? defaultThreshold)
    {
        if (probs is null)
            return null;

        int bestCategory = -1;
        int bestLevel = 0;
        float bestConfidence = 0f;
        float bestScore = 0f;

        for (int c = 0; c < probs.Length; c++)
        {
            var catName = LighthouseConfig.Categories[c];
            if (!IsCategoryEnabled(catName, categorySettings))
                continue;

            var p = probs[c];
            int level = 0;
            for (int k = 1; k <= 3; k++)
                if (p[k] > p[level]) level = k;

            if (level == 0) continue;
            // Align with Android & official Keeper logic: gate on total non-'none' risk (1 - p[0])
            // so severity probability splits between 'review' and 'high' aren't silently dropped.
            var risk = 1f - p[0];
            var catThreshold = GetCategoryThreshold(catName, categorySettings, defaultThreshold ?? minRisk);
            var gate = Math.Min(minRisk, catThreshold);
            if (risk < gate) continue;

            var bonus = 0.06f * (1f - LighthouseConfig.TieBreakOrder.ToList().IndexOf(catName) / (float)LighthouseConfig.Categories.Count);
            var score = p[level] + bonus;
            if (level > bestLevel || (level == bestLevel && score > bestScore))
            {
                bestCategory = c;
                bestLevel = level;
                bestConfidence = p[level];
                bestScore = score;
            }
        }

        if (bestCategory < 0 || bestLevel == 0)
            return null;

        return new RiskResult(
            LighthouseConfig.Categories[bestCategory],
            LighthouseConfig.Levels[bestLevel],
            bestConfidence,
            1f - probs[bestCategory][0],
            elapsedMs);
    }

    private static bool IsCategoryEnabled(string category, IReadOnlyDictionary<string, CategoryRiskSetting>? settings)
    {
        if (settings is null || settings.Count == 0)
            return true;

        var key = MlSettings.NormalizeCategoryKey(category);
        foreach (var (k, setting) in settings)
        {
            if (string.Equals(MlSettings.NormalizeCategoryKey(k), key, StringComparison.OrdinalIgnoreCase))
                return setting?.Enabled ?? true;
        }
        return true;
    }

    private static float GetCategoryThreshold(
        string category,
        IReadOnlyDictionary<string, CategoryRiskSetting>? settings,
        float fallback)
    {
        if (settings is not null && settings.Count > 0)
        {
            var key = MlSettings.NormalizeCategoryKey(category);
            foreach (var (k, setting) in settings)
            {
                if (string.Equals(MlSettings.NormalizeCategoryKey(k), key, StringComparison.OrdinalIgnoreCase) &&
                    setting?.Threshold is { } custom)
                {
                    return Math.Clamp(custom, 0f, 1f);
                }
            }
        }
        return Math.Clamp(fallback, 0f, 1f);
    }

    private float[][]? Run(string text)
    {
        var ids = _tokenizer.Encode(text);
        if (ids.Length < 2)
            return null;

        var inputTensor = new DenseTensor<long>(new[] { 1, ids.Length });
        for (int i = 0; i < ids.Length; i++)
            inputTensor[0, i] = ids[i];

        var input = NamedOnnxValue.CreateFromTensor(_session.InputNames[0], inputTensor);
        using var outputs = _session.Run(new[] { input });
        var output = outputs[0].AsTensor<float>();
        if (output is null)
            return null;

        // Output shape: [1, categories, levels]
        var dims = output.Dimensions.ToArray();
        int categories = dims[1];
        int levels = dims[2];
        var probs = new float[categories][];
        for (int c = 0; c < categories; c++)
        {
            probs[c] = new float[levels];
            for (int l = 0; l < levels; l++)
                probs[c][l] = output[0, c, l];
        }
        return probs;
    }

    public static TextRiskAnalyzer? Create(
        string modelDirectory,
        ILogger<TextRiskAnalyzer>? logger = null,
        string onnxFileName = "keeper.onnx",
        string metaFileName = "keeper.json",
        string? analyzerName = null)
    {
        try
        {
            var onnxPath = Path.Combine(modelDirectory, onnxFileName);
            var spmPath = Path.Combine(modelDirectory, "keeper.spm");
            var metaPath = Path.Combine(modelDirectory, metaFileName);

            if (!File.Exists(onnxPath) || !File.Exists(spmPath))
            {
                logger?.LogWarning("Model files ({OnnxFile} / keeper.spm) not found in {ModelDirectory}", onnxFileName, modelDirectory);
                return null;
            }

            var spm = File.ReadAllBytes(spmPath);
            var minRisk = ReadMinRisk(metaPath);

            using var options = new SessionOptions
            {
                InterOpNumThreads = 1,
                IntraOpNumThreads = 1,
                GraphOptimizationLevel = GraphOptimizationLevel.ORT_ENABLE_ALL,
                EnableCpuMemArena = false,
                EnableMemoryPattern = false,
            };
            var session = new InferenceSession(onnxPath, options);
            var tokenizer = new KeeperTokenizer(spm);

            // Smoke test.
            if (tokenizer.Encode("hello").Length == 0)
                return null;

            return new TextRiskAnalyzer(session, tokenizer, minRisk, analyzerName ?? LighthouseConfig.Name, logger);
        }
        catch (Exception ex)
        {
            logger?.LogWarning(ex, "Failed to load ONNX model {OnnxFile}", onnxFileName);
            return null;
        }
    }

    private static float ReadMinRisk(string metaPath)
    {
        try
        {
            if (!File.Exists(metaPath))
                return LighthouseConfig.DefaultMinRisk;

            var json = System.Text.Json.JsonSerializer.Deserialize<Dictionary<string, object>>(File.ReadAllText(metaPath));
            if (json?.TryGetValue("minRisk", out var value) == true)
            {
                if (value is JsonElement element)
                {
                    if (element.ValueKind == System.Text.Json.JsonValueKind.Number)
                        return element.GetSingle();
                    if (float.TryParse(element.GetString(), out var parsed))
                        return parsed;
                }
            }
        }
        catch
        {
            // Ignore malformed metadata.
        }
        return LighthouseConfig.DefaultMinRisk;
    }

    public void Dispose()
    {
        _session.Dispose();
    }
}
