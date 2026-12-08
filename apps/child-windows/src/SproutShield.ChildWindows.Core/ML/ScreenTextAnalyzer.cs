using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Extensions.Logging;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Reporting;

namespace SproutShield.ChildWindows.Core.ML;

/// <summary>
/// Periodically captures on-screen text and runs the Lighthouse Keeper classifier.
/// </summary>
public sealed class ScreenTextAnalyzer : IDisposable
{
    private readonly ITextRiskAnalyzer? _analyzer;
    private readonly IScreenTextSource _textSource;
    private readonly IAlertReporter _alertReporter;
    private readonly ILogger<ScreenTextAnalyzer>? _logger;
    private readonly Timer _timer;
    private readonly RollingTextWindow _rollingWindow = new();
    private readonly object _lock = new();

    private Policy _policy = new();
    private string _lastFingerprint = string.Empty;
    private bool _lowBattery;
    private bool _screenOn = true;

    public ScreenTextAnalyzer(
        ITextRiskAnalyzer? analyzer,
        IScreenTextSource textSource,
        IAlertReporter alertReporter,
        ILogger<ScreenTextAnalyzer>? logger = null)
    {
        _analyzer = analyzer;
        _textSource = textSource;
        _alertReporter = alertReporter;
        _logger = logger;
        _timer = new Timer(_ => _ = OnTickAsync(), null, Timeout.Infinite, Timeout.Infinite);
    }

    public void UpdatePolicy(Policy policy)
    {
        lock (_lock)
        {
            _policy = policy;
            var intervalMs = Math.Max(1000, policy.MlSettings.ScanIntervalSeconds * 1000);
            _timer.Change(TimeSpan.Zero, TimeSpan.FromMilliseconds(intervalMs));
        }

        if (_analyzer is not null)
        {
            if (_analyzer is SelectableTextRiskAnalyzer selectable)
            {
                selectable.SelectProfile(policy.MlSettings.MlModel);
                selectable.AlertThreshold = policy.MlSettings.RiskThreshold;
                selectable.CategorySettings = policy.MlSettings.CategorySettings;
            }
            else if (_analyzer is CompositeTextRiskAnalyzer comp)
            {
                comp.AlertThreshold = policy.MlSettings.RiskThreshold;
                comp.CategorySettings = policy.MlSettings.CategorySettings;
            }
            else if (_analyzer is TextRiskAnalyzer tra)
            {
                tra.DefaultThreshold = policy.MlSettings.RiskThreshold;
                tra.CategorySettings = policy.MlSettings.CategorySettings;
            }
            _analyzer.MinRisk = policy.MlSettings.GetMinPreScreenThreshold();
        }
    }

    public void SetPowerState(bool screenOn, bool lowBattery)
    {
        _screenOn = screenOn;
        _lowBattery = lowBattery;
    }

    private async Task OnTickAsync()
    {
        try
        {
            if (_analyzer is null)
                return;

            Policy policy;
            lock (_lock) policy = _policy;

            if (!policy.MlSettings.ScreenTextAnalysisEnabled)
                return;

            if (policy.MlSettings.PauseWhenScreenOff && !_screenOn)
                return;

            if (policy.MlSettings.PauseOnLowBattery && _lowBattery)
                return;

            var snapshot = await _textSource.CaptureAsync();
            if (snapshot is null || string.IsNullOrWhiteSpace(snapshot.Text))
                return;

            if (!policy.ShouldScanSource(snapshot.Source))
                return;

            var windowResult = _rollingWindow.Append(snapshot.Source, snapshot.Text, policy.MlSettings.MaxTextLength);
            if (!windowResult.HasNewContent || string.IsNullOrWhiteSpace(windowResult.WindowText))
                return;

            var fingerprint = Fingerprint(windowResult.WindowText);
            if (fingerprint == _lastFingerprint)
                return;
            _lastFingerprint = fingerprint;

            var result = _analyzer.Analyze(windowResult.WindowText);
            if (result is null)
                return;

            if (result.Severity is not ("high" or "review"))
                return;

            if (!policy.MlSettings.IsCategoryEnabled(result.Category) ||
                result.Risk < policy.MlSettings.GetEffectiveThreshold(result.Category))
                return;

            await _alertReporter.ReportAsync(new AlertPayload
            {
                Category = result.Category,
                Severity = result.Severity,
                Summary = $"{char.ToUpperInvariant(result.Category[0])}{result.Category[1..]} detected in {snapshot.Source}",
                Details = $"Severity: {result.Severity}, confidence: {result.Confidence * 100:F1}%, inference: {result.Ms}ms, fingerprint: {fingerprint}",
                Confidence = result.Confidence,
                Source = snapshot.Source,
                Domain = snapshot.Domain,
                Fingerprint = fingerprint,
                FeedbackText = windowResult.WindowText,
            });
        }
        catch (Exception ex)
        {
            _logger?.LogWarning(ex, "Screen text analysis failed");
        }
    }

    private static string Fingerprint(string text)
    {
        var normalized = text.ToLowerInvariant();
        normalized = System.Text.RegularExpressions.Regex.Replace(normalized, @"\s+", " ").Trim();
        var hash = SHA256.HashData(Encoding.UTF8.GetBytes(normalized));
        return Convert.ToHexString(hash)[..16];
    }

    public void Dispose()
    {
        _timer.Change(Timeout.Infinite, Timeout.Infinite);
        _timer.Dispose();
    }
}
