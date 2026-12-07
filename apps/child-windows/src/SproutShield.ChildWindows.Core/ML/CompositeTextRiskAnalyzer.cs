using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.ML;

/// <summary>
/// Ensemble analyzer that cleans captured screen text once, runs all enabled local
/// analyzers (Lighthouse Keeper, optional MiniLMv2 toxicity specialist, and deterministic
/// safety patterns), and returns the highest-severity / highest-priority risk result.
/// </summary>
public sealed class CompositeTextRiskAnalyzer : ITextRiskAnalyzer, IDisposable
{
    private const float RiskDominanceMargin = 0.12f;

    private const int ChunkCacheCapacity = 256;

    private readonly IReadOnlyList<ITextRiskAnalyzer> _analyzers;
    private readonly object _cacheLock = new();
    private readonly Dictionary<string, LinkedListNode<(string Key, RiskResult? Result)>> _chunkCache = new(StringComparer.Ordinal);
    private readonly LinkedList<(string Key, RiskResult? Result)> _chunkLru = new();
    private float _minRisk = LighthouseConfig.DefaultMinRisk;
    private float? _alertThreshold;
    private IReadOnlyDictionary<string, CategoryRiskSetting>? _categorySettings;

    public CompositeTextRiskAnalyzer(IEnumerable<ITextRiskAnalyzer> analyzers)
    {
        _analyzers = analyzers.Where(a => a is not null).ToList();
    }

    public string Name => $"composite({string.Join("+", _analyzers.Select(a => a.Name))})";

    public int AnalyzerCount => _analyzers.Count;

    public float MinRisk
    {
        get => _minRisk;
        set
        {
            var clamped = Math.Clamp(value, 0f, 1f);
            if (Math.Abs(_minRisk - clamped) < 1e-6f)
                return;
            _minRisk = clamped;
            foreach (var analyzer in _analyzers)
                analyzer.MinRisk = _minRisk;
            ClearChunkCache();
        }
    }

    /// <summary>
    /// Optional local alert threshold (e.g. 0.80) used when <see cref="MinRisk"/> is lowered
    /// for LLM pre-screening so sub-threshold hints cannot shadow actionable threats.
    /// </summary>
    public float? AlertThreshold
    {
        get => _alertThreshold;
        set
        {
            float? clamped = value is { } v ? Math.Clamp(v, 0f, 1f) : null;
            if (_alertThreshold == clamped)
                return;
            _alertThreshold = clamped;
            foreach (var analyzer in _analyzers)
            {
                if (analyzer is TextRiskAnalyzer tra)
                    tra.DefaultThreshold = _alertThreshold;
            }
            ClearChunkCache();
        }
    }

    public IReadOnlyDictionary<string, CategoryRiskSetting>? CategorySettings
    {
        get => _categorySettings;
        set
        {
            _categorySettings = value;
            foreach (var analyzer in _analyzers)
            {
                if (analyzer is TextRiskAnalyzer tra)
                    tra.CategorySettings = value;
            }
            ClearChunkCache();
        }
    }

    private void ClearChunkCache()
    {
        lock (_cacheLock)
        {
            _chunkCache.Clear();
            _chunkLru.Clear();
        }
    }

    private const int MaxIndividualLinesToScore = 10;
    private const int MaxSlidingPairsToScore = 6;
    private const int TailContextChars = 900;
    private const int MinLineChars = 20;
    private const int MinLineWords = 4;

    public RiskResult? Analyze(string text)
    {
        if (_analyzers.Count == 0 || string.IsNullOrWhiteSpace(text))
            return null;

        var cleaned = ScreenTextSanitizer.Clean(text);
        if (string.IsNullOrWhiteSpace(cleaned))
            return null;

        var chunks = BuildCandidateChunks(cleaned);

        RiskResult? best = null;
        long totalMs = 0;

        foreach (var chunk in chunks)
        {
            RiskResult? chunkBest;
            bool cacheHit;
            lock (_cacheLock)
            {
                if (_chunkCache.TryGetValue(chunk, out var node))
                {
                    _chunkLru.Remove(node);
                    _chunkLru.AddFirst(node);
                    chunkBest = node.Value.Result;
                    cacheHit = true;
                }
                else
                {
                    chunkBest = null;
                    cacheHit = false;
                }
            }

            if (!cacheHit)
            {
                long chunkMs = 0;
                foreach (var analyzer in _analyzers)
                {
                    var result = analyzer.Analyze(chunk);
                    if (result is null)
                        continue;

                    if (!IsCategoryEnabled(result.Category))
                        continue;

                    chunkMs += result.Ms;
                    if (chunkBest is null || IsHigherPriority(result, chunkBest))
                        chunkBest = result;
                }

                if (chunkBest is not null)
                    chunkBest = chunkBest with { Ms = chunkMs };

                lock (_cacheLock)
                {
                    if (!_chunkCache.ContainsKey(chunk))
                    {
                        var node = new LinkedListNode<(string Key, RiskResult? Result)>((chunk, chunkBest));
                        _chunkLru.AddFirst(node);
                        _chunkCache[chunk] = node;
                        if (_chunkLru.Count > ChunkCacheCapacity && _chunkLru.Last is { } oldest)
                        {
                            _chunkLru.RemoveLast();
                            _chunkCache.Remove(oldest.Value.Key);
                        }
                    }
                }
            }

            if (chunkBest is null)
                continue;

            totalMs += chunkBest.Ms;
            if (best is null || IsHigherPriority(chunkBest, best))
                best = chunkBest;
        }

        return best is null ? null : best with { Ms = totalMs };
    }

    /// <summary>
    /// Scores the cleaned window, a bounded recent tail window (so newest turns are never
    /// dropped past 256-token head truncation), individual non-trivial lines, and recent
    /// consecutive line pairs (catching short dangerous replies with conversational context).
    /// </summary>
    internal static IReadOnlyList<string> BuildCandidateChunks(string cleaned)
    {
        var chunks = new List<string> { cleaned };
        var seen = new HashSet<string>(StringComparer.Ordinal) { cleaned };

        var lines = cleaned.Split('\n', StringSplitOptions.RemoveEmptyEntries)
            .Select(l => l.Trim())
            .Where(l => l.Length > 0)
            .ToArray();
        if (lines.Length <= 1)
            return chunks;

        // Preserve recent conversation turns if the full buffer exceeds the 256-token window.
        if (cleaned.Length > TailContextChars)
        {
            var tailChunk = BuildTailChunk(lines, TailContextChars);
            if (!string.IsNullOrEmpty(tailChunk) && seen.Add(tailChunk))
                chunks.Add(tailChunk);
        }

        int addedLines = 0;
        for (int i = lines.Length - 1; i >= 0 && addedLines < MaxIndividualLinesToScore; i--)
        {
            var line = lines[i];
            if (line.Length < MinLineChars)
                continue;
            if (CountWords(line) < MinLineWords)
                continue;

            if (seen.Add(line))
                chunks.Add(line);
            addedLines++;
        }

        // Score consecutive 2-line turn pairs from newest to oldest so short threats
        // (e.g. "send nudes", "kys", "wttp s2r") are covered without scoring bare UI labels.
        int addedPairs = 0;
        for (int i = lines.Length - 1; i >= 1 && addedPairs < MaxSlidingPairsToScore; i--)
        {
            var pair = lines[i - 1] + "\n" + lines[i];
            if (pair.Length < MinLineChars || CountWords(pair) < MinLineWords)
                continue;

            if (seen.Add(pair))
            {
                chunks.Add(pair);
                addedPairs++;
            }
        }

        return chunks;
    }

    private static string BuildTailChunk(string[] lines, int maxChars)
    {
        var selected = new List<string>();
        int total = 0;
        for (int i = lines.Length - 1; i >= 0; i--)
        {
            var line = lines[i];
            var addedLen = selected.Count == 0 ? line.Length : line.Length + 1;
            if (selected.Count > 0 && total + addedLen > maxChars)
                break;

            selected.Add(line);
            total += addedLen;
            if (total >= maxChars)
                break;
        }

        selected.Reverse();
        var combined = string.Join('\n', selected);
        return combined.Length > maxChars ? combined[^maxChars..] : combined;
    }

    private static int CountWords(string text) =>
        text.Split(new[] { ' ', '\t', '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries).Length;

    private bool IsCategoryEnabled(string? category)
    {
        if (string.IsNullOrWhiteSpace(category) || _categorySettings is null || _categorySettings.Count == 0)
            return true;

        var key = MlSettings.NormalizeCategoryKey(category);
        foreach (var (k, setting) in _categorySettings)
        {
            if (string.Equals(MlSettings.NormalizeCategoryKey(k), key, StringComparison.OrdinalIgnoreCase))
                return setting?.Enabled ?? true;
        }
        return true;
    }

    private float GetActionableThreshold(string? category)
    {
        float baseThreshold = Math.Max(_minRisk, _alertThreshold ?? _minRisk);
        if (!string.IsNullOrWhiteSpace(category) && _categorySettings is not null && _categorySettings.Count > 0)
        {
            var key = MlSettings.NormalizeCategoryKey(category);
            foreach (var (k, setting) in _categorySettings)
            {
                if (string.Equals(MlSettings.NormalizeCategoryKey(k), key, StringComparison.OrdinalIgnoreCase) &&
                    setting?.Threshold is { } custom)
                {
                    return Math.Clamp(custom, 0f, 1f);
                }
            }
        }
        return baseThreshold;
    }

    private bool IsHigherPriority(RiskResult candidate, RiskResult current)
    {
        bool candActionable = candidate.Risk >= GetActionableThreshold(candidate.Category);
        bool currActionable = current.Risk >= GetActionableThreshold(current.Category);
        if (candActionable != currActionable)
            return candActionable;

        int candLevel = SeverityRank(candidate.Severity);
        int currLevel = SeverityRank(current.Severity);
        if (candLevel != currLevel)
            return candLevel > currLevel;

        if (Math.Abs(candidate.Risk - current.Risk) > RiskDominanceMargin)
            return candidate.Risk > current.Risk;

        int candPriority = CategoryPriority(candidate.Category);
        int currPriority = CategoryPriority(current.Category);
        if (candPriority != currPriority)
            return candPriority < currPriority; // Lower index in TieBreakOrder = higher priority

        return candidate.Confidence > current.Confidence;
    }

    private static int SeverityRank(string severity) => severity.ToLowerInvariant() switch
    {
        "high" => 3,
        "review" => 2,
        "low" => 1,
        _ => 0,
    };

    private static int CategoryPriority(string category)
    {
        for (int i = 0; i < LighthouseConfig.TieBreakOrder.Count; i++)
        {
            if (string.Equals(LighthouseConfig.TieBreakOrder[i], category, StringComparison.OrdinalIgnoreCase))
                return i;
        }
        return LighthouseConfig.TieBreakOrder.Count;
    }

    public void Dispose()
    {
        foreach (var analyzer in _analyzers)
        {
            if (analyzer is IDisposable disposable)
                disposable.Dispose();
        }
    }
}
