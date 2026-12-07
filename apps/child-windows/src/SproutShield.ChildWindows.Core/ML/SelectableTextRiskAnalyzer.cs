using Microsoft.Extensions.Logging;
using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.ML;

/// <summary>
/// Runtime-switchable analyzer that lets devices opt into experimental models
/// (such as SproutShield Keeper v1.0) via policy without restarting the app,
/// while keeping the standard ensemble as the default and fallback.
/// </summary>
public sealed class SelectableTextRiskAnalyzer : ITextRiskAnalyzer, IDisposable
{
    public const string StandardProfile = "standard";
    public const string KeeperV1Profile = "keeper_v1";

    private readonly object _lock = new();
    private readonly Dictionary<string, Func<ITextRiskAnalyzer?>> _factories;
    private readonly Dictionary<string, ITextRiskAnalyzer?> _loaded = new(StringComparer.OrdinalIgnoreCase);
    private readonly ITextRiskAnalyzer _fallback;
    private string _activeProfile = StandardProfile;
    private ITextRiskAnalyzer _activeAnalyzer;
    private float _minRisk = LighthouseConfig.DefaultMinRisk;
    private float? _alertThreshold;
    private IReadOnlyDictionary<string, CategoryRiskSetting>? _categorySettings;

    public SelectableTextRiskAnalyzer(
        ITextRiskAnalyzer standardAnalyzer,
        IDictionary<string, Func<ITextRiskAnalyzer?>>? optionalFactories = null)
    {
        _fallback = standardAnalyzer ?? throw new ArgumentNullException(nameof(standardAnalyzer));
        _loaded[StandardProfile] = standardAnalyzer;
        _activeAnalyzer = standardAnalyzer;
        _factories = new Dictionary<string, Func<ITextRiskAnalyzer?>>(StringComparer.OrdinalIgnoreCase);
        if (optionalFactories is not null)
        {
            foreach (var kv in optionalFactories)
                _factories[kv.Key] = kv.Value;
        }
    }

    public string ActiveProfile
    {
        get { lock (_lock) return _activeProfile; }
    }

    public string Name
    {
        get { lock (_lock) return _activeAnalyzer.Name; }
    }

    public float MinRisk
    {
        get { lock (_lock) return _minRisk; }
        set
        {
            var clamped = Math.Clamp(value, 0f, 1f);
            lock (_lock)
            {
                _minRisk = clamped;
                _activeAnalyzer.MinRisk = clamped;
            }
        }
    }

    public float? AlertThreshold
    {
        get { lock (_lock) return _alertThreshold; }
        set
        {
            float? clamped = value is { } v ? Math.Clamp(v, 0f, 1f) : null;
            lock (_lock)
            {
                _alertThreshold = clamped;
                if (_activeAnalyzer is CompositeTextRiskAnalyzer comp)
                    comp.AlertThreshold = clamped;
                else if (_activeAnalyzer is TextRiskAnalyzer tra)
                    tra.DefaultThreshold = clamped;
            }
        }
    }

    public IReadOnlyDictionary<string, CategoryRiskSetting>? CategorySettings
    {
        get { lock (_lock) return _categorySettings; }
        set
        {
            lock (_lock)
            {
                _categorySettings = value;
                if (_activeAnalyzer is CompositeTextRiskAnalyzer comp)
                    comp.CategorySettings = value;
                else if (_activeAnalyzer is TextRiskAnalyzer tra)
                    tra.CategorySettings = value;
            }
        }
    }

    public bool SelectProfile(string? profileId)
    {
        var normalized = string.IsNullOrWhiteSpace(profileId)
            ? StandardProfile
            : profileId.Trim().ToLowerInvariant();

        lock (_lock)
        {
            if (string.Equals(_activeProfile, normalized, StringComparison.OrdinalIgnoreCase))
                return true;

            if (normalized == StandardProfile)
            {
                _activeProfile = StandardProfile;
                _activeAnalyzer = _fallback;
                _activeAnalyzer.MinRisk = _minRisk;
                if (_activeAnalyzer is CompositeTextRiskAnalyzer stdComp)
                {
                    stdComp.AlertThreshold = _alertThreshold;
                    stdComp.CategorySettings = _categorySettings;
                }
                return true;
            }

            if (!_loaded.TryGetValue(normalized, out var candidate))
            {
                candidate = _factories.TryGetValue(normalized, out var factory) ? factory() : null;
                _loaded[normalized] = candidate;
            }

            if (candidate is null)
            {
                _activeProfile = StandardProfile;
                _activeAnalyzer = _fallback;
                _activeAnalyzer.MinRisk = _minRisk;
                if (_activeAnalyzer is CompositeTextRiskAnalyzer fbComp)
                {
                    fbComp.AlertThreshold = _alertThreshold;
                    fbComp.CategorySettings = _categorySettings;
                }
                return false;
            }

            _activeProfile = normalized;
            _activeAnalyzer = candidate;
            _activeAnalyzer.MinRisk = _minRisk;
            if (_activeAnalyzer is CompositeTextRiskAnalyzer candComp)
            {
                candComp.AlertThreshold = _alertThreshold;
                candComp.CategorySettings = _categorySettings;
            }
            return true;
        }
    }

    public RiskResult? Analyze(string text)
    {
        ITextRiskAnalyzer current;
        lock (_lock) current = _activeAnalyzer;
        return current.Analyze(text);
    }

    public static SelectableTextRiskAnalyzer Create(
        string modelDirectory,
        ILogger<TextRiskAnalyzer>? keeperLogger = null,
        ILogger<ToxicityRiskAnalyzer>? toxicLogger = null)
    {
        var standardAnalyzers = new List<ITextRiskAnalyzer>();
        var keeper = TextRiskAnalyzer.Create(modelDirectory, keeperLogger);
        if (keeper is not null)
            standardAnalyzers.Add(keeper);

        var toxic = ToxicityRiskAnalyzer.Create(modelDirectory, toxicLogger);
        if (toxic is not null)
            standardAnalyzers.Add(toxic);

        standardAnalyzers.Add(new SafetyPatternAnalyzer());
        var standard = new CompositeTextRiskAnalyzer(standardAnalyzers);

        var optional = new Dictionary<string, Func<ITextRiskAnalyzer?>>(StringComparer.OrdinalIgnoreCase)
        {
            [KeeperV1Profile] = () =>
            {
                var v1 = TextRiskAnalyzer.Create(
                    modelDirectory,
                    keeperLogger,
                    onnxFileName: "keeper-v1.onnx",
                    metaFileName: "keeper-v1.json",
                    analyzerName: "sproutshield-keeper-v1");
                if (v1 is null)
                    return null;
                return new CompositeTextRiskAnalyzer(new ITextRiskAnalyzer[] { v1, new SafetyPatternAnalyzer() });
            },
        };

        var selectable = new SelectableTextRiskAnalyzer(standard, optional);
        selectable.SelectProfile(KeeperV1Profile);
        return selectable;
    }

    public void Dispose()
    {
        lock (_lock)
        {
            var disposed = new HashSet<object>(ReferenceEqualityComparer.Instance);
            foreach (var analyzer in _loaded.Values)
            {
                if (analyzer is IDisposable d && disposed.Add(d))
                    d.Dispose();
            }
            _loaded.Clear();
        }
    }
}
