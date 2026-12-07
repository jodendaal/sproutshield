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

    private SelectableTextRiskAnalyzer(
        Func<ITextRiskAnalyzer> standardFactory,
        IDictionary<string, Func<ITextRiskAnalyzer?>> optionalFactories,
        string initialProfile)
    {
        _fallback = new CompositeTextRiskAnalyzer(new ITextRiskAnalyzer[] { new SafetyPatternAnalyzer() });
        _factories = new Dictionary<string, Func<ITextRiskAnalyzer?>>(StringComparer.OrdinalIgnoreCase)
        {
            [StandardProfile] = standardFactory,
        };
        foreach (var kv in optionalFactories)
            _factories[kv.Key] = kv.Value;

        var initial = _factories.TryGetValue(initialProfile, out var f) ? f() : null;
        if (initial is not null)
        {
            _activeProfile = initialProfile;
            _activeAnalyzer = initial;
            _loaded[initialProfile] = initial;
        }
        else
        {
            var std = standardFactory();
            _activeProfile = StandardProfile;
            _activeAnalyzer = std;
            _loaded[StandardProfile] = std;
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

            var prevProfile = _activeProfile;
            var prevAnalyzer = _activeAnalyzer;

            if (!_loaded.TryGetValue(normalized, out var candidate))
            {
                candidate = _factories.TryGetValue(normalized, out var factory) ? factory() : null;
                if (normalized == StandardProfile && candidate is null)
                    candidate = _fallback;
                _loaded[normalized] = candidate;
            }

            if (candidate is null)
            {
                if (!_loaded.TryGetValue(StandardProfile, out var std) || std is null)
                {
                    std = _factories.TryGetValue(StandardProfile, out var stdFactory) ? stdFactory() : null;
                    std ??= _fallback;
                    _loaded[StandardProfile] = std;
                }
                _activeProfile = StandardProfile;
                _activeAnalyzer = std;
                ApplySettingsLocked(_activeAnalyzer);
                if (!ReferenceEquals(prevAnalyzer, _activeAnalyzer) && _factories.ContainsKey(prevProfile))
                    DisposeProfileLocked(prevProfile, prevAnalyzer);
                return false;
            }

            _activeProfile = normalized;
            _activeAnalyzer = candidate;
            ApplySettingsLocked(_activeAnalyzer);
            if (!ReferenceEquals(prevAnalyzer, _activeAnalyzer) && _factories.ContainsKey(prevProfile))
                DisposeProfileLocked(prevProfile, prevAnalyzer);
            return true;
        }
    }

    private void ApplySettingsLocked(ITextRiskAnalyzer target)
    {
        target.MinRisk = _minRisk;
        if (target is CompositeTextRiskAnalyzer comp)
        {
            comp.AlertThreshold = _alertThreshold;
            comp.CategorySettings = _categorySettings;
        }
        else if (target is TextRiskAnalyzer tra)
        {
            tra.DefaultThreshold = _alertThreshold;
            tra.CategorySettings = _categorySettings;
        }
    }

    private void DisposeProfileLocked(string profile, ITextRiskAnalyzer analyzer)
    {
        _loaded.Remove(profile);
        if (!ReferenceEquals(analyzer, _fallback) && analyzer is IDisposable d)
            d.Dispose();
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
        Func<ITextRiskAnalyzer> standardFactory = () =>
        {
            var standardAnalyzers = new List<ITextRiskAnalyzer>();
            var keeper = TextRiskAnalyzer.Create(modelDirectory, keeperLogger);
            if (keeper is not null)
                standardAnalyzers.Add(keeper);

            var toxic = ToxicityRiskAnalyzer.Create(modelDirectory, toxicLogger);
            if (toxic is not null)
                standardAnalyzers.Add(toxic);

            standardAnalyzers.Add(new SafetyPatternAnalyzer());
            return new CompositeTextRiskAnalyzer(standardAnalyzers);
        };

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

        var hasV1 = File.Exists(Path.Combine(modelDirectory, "keeper-v1.onnx")) &&
                    File.Exists(Path.Combine(modelDirectory, "keeper.spm"));
        var initialProfile = hasV1 ? KeeperV1Profile : StandardProfile;
        return new SelectableTextRiskAnalyzer(standardFactory, optional, initialProfile);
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
