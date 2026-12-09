using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using System.Windows.Threading;
using Microsoft.Extensions.Logging;
using Microsoft.Win32;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.ML;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Reporting;
using SproutShield.ChildWindows.Core.Security;

namespace SproutShield.ChildWindows.Tray;

/// <summary>
/// Runs inside the user session and periodically captures on-screen text
/// (via UI Automation) for on-device risk analysis.
/// </summary>
public sealed class TrayScreenTextWorker : IDisposable
{
    private readonly ITextRiskAnalyzer? _analyzer;
    private readonly IScreenTextSource _textSource;
    private readonly IAlertReporter _alertReporter;
    private readonly DebugLogService _debugLog;
    private readonly ISproutShieldApiClient _apiClient;
    private readonly ICredentialStore _credentialStore;
    private readonly ICurrentPolicyProvider _policyProvider;
    private readonly ILogger<TrayScreenTextWorker>? _logger;
    private readonly DispatcherTimer _timer;
    private readonly RollingTextWindow _rollingWindow = new();
    private readonly Dictionary<string, string> _lastFingerprints = new(StringComparer.OrdinalIgnoreCase);
    private readonly LlmTriageGate _triageGate = new();

    private int _ticksUntilPolicySync;
    private Policy _policy = new();
    private bool _isTickRunning;
    private volatile bool _isSessionLocked;
    private volatile bool _isSuspended;
    private DateTimeOffset _lastScamWarningShownAt = DateTimeOffset.MinValue;
    private string? _lastScamWarningFingerprint;

    public TrayScreenTextWorker(
        ITextRiskAnalyzer? analyzer,
        IScreenTextSource textSource,
        IAlertReporter alertReporter,
        DebugLogService debugLog,
        ISproutShieldApiClient apiClient,
        ICredentialStore credentialStore,
        ICurrentPolicyProvider policyProvider,
        ILogger<TrayScreenTextWorker>? logger = null)
    {
        _analyzer = analyzer;
        _textSource = textSource;
        _alertReporter = alertReporter;
        _debugLog = debugLog;
        _apiClient = apiClient;
        _credentialStore = credentialStore;
        _policyProvider = policyProvider;
        _logger = logger;
        _timer = new DispatcherTimer(
            TimeSpan.FromSeconds(5),
            DispatcherPriority.Background,
            async (_, _) => await OnTickAsync(),
            Dispatcher.CurrentDispatcher);

        SystemEvents.SessionSwitch += OnSessionSwitch;
        SystemEvents.PowerModeChanged += OnPowerModeChanged;

        if (_textSource is UiAutomationTextSource uiSource)
        {
            uiSource.SourceFilter = src =>
                !string.Equals(src, "SproutShield.ChildWindows.Tray", StringComparison.OrdinalIgnoreCase) &&
                _policy.ShouldScanSource(src);
        }
    }

    public void Start() => _timer.Start();

    private async Task OnTickAsync()
    {
        if (_isTickRunning)
            return;

        _isTickRunning = true;
        try
        {
            if (_analyzer is null)
                return;

            if (--_ticksUntilPolicySync <= 0)
            {
                _ticksUntilPolicySync = 6; // sync every ~30 seconds
                await SyncPolicyAsync();
            }

            var ml = _policy.MlSettings;
            if (!ml.ScreenTextAnalysisEnabled)
            {
                _debugLog.Log("(policy)", string.Empty, null, null, null, null, false, "Screen text analysis disabled by policy");
                return;
            }

            if (ml.PauseWhenScreenOff && (_isSessionLocked || _isSuspended))
            {
                _debugLog.Log("(power)", string.Empty, null, null, null, null, false, "Paused while session is locked or suspended");
                return;
            }

            if (ml.PauseOnLowBattery && IsLowBattery())
            {
                _debugLog.Log("(power)", string.Empty, null, null, null, null, false, "Paused on low battery");
                return;
            }

            var snapshots = await _textSource.CaptureVisibleAsync();

            if (snapshots.Count == 0)
            {
                _debugLog.Log("(none)", string.Empty, null, null, null, null, false, "No text captured");
                return;
            }

            foreach (var snapshot in snapshots)
            {
                if (string.IsNullOrWhiteSpace(snapshot.Text))
                    continue;

                // Don't scan the tray app's own UI — it creates noise from the analysis/pairing text.
                if (string.Equals(snapshot.Source, "SproutShield.ChildWindows.Tray", StringComparison.OrdinalIgnoreCase))
                {
                    _debugLog.Log(snapshot.Source, snapshot.Text, null, null, null, null, false, "Ignored own UI");
                    continue;
                }

                if (!_policy.ShouldScanSource(snapshot.Source))
                {
                    _debugLog.Log(snapshot.Source, string.Empty, null, null, null, null, false, "Source excluded by policy scan mode");
                    continue;
                }

                var windowResult = _rollingWindow.Append(snapshot.Source, snapshot.Text, ml.MaxTextLength);
                if (!windowResult.HasNewContent || string.IsNullOrWhiteSpace(windowResult.WindowText))
                {
                    _debugLog.Log(snapshot.Source, snapshot.Text, null, null, null, null, false, "No new text in rolling window");
                    continue;
                }

                var fingerprint = Fingerprint(windowResult.WindowText);
                if (_lastFingerprints.TryGetValue(snapshot.Source, out var previousFp) && fingerprint == previousFp)
                {
                    _debugLog.Log(snapshot.Source, windowResult.WindowText, null, null, null, null, false, "Duplicate fingerprint");
                    continue;
                }
                _lastFingerprints[snapshot.Source] = fingerprint;

                var activeProfile = _analyzer is SelectableTextRiskAnalyzer sel ? sel.ActiveProfile : _analyzer.Name;
                var result = await Task.Run(() => _analyzer.Analyze(windowResult.WindowText));
                if (result is null)
                {
                    _debugLog.Log(snapshot.Source, windowResult.WindowText, null, "none", null, null, false, "No risk detected", activeProfile);
                    continue;
                }

                if (result.Severity is not ("high" or "review"))
                {
                    _debugLog.Log(snapshot.Source, windowResult.WindowText, result.Category, result.Severity, result.Confidence, result.Ms, false, "Below alert threshold", activeProfile);
                    continue;
                }

                string? fallbackReason = null;
                bool triageAlreadyAttempted = false;
                if (ml.LlmAnalysisEnabled)
                {
                    var outcome = await TryEscalateToLlmAsync(ml, snapshot, windowResult.WindowText, result, fingerprint, activeProfile);
                    if (outcome == LlmOutcome.Handled)
                        continue;
                    triageAlreadyAttempted = true;
                    if (outcome == LlmOutcome.CooldownFallback)
                        fallbackReason = "LLM cooldown active";
                    else if (outcome == LlmOutcome.UnavailableFallback)
                        fallbackReason = "LLM unavailable/timed out";
                }

                if (!ShouldAlertLocally(result, ml))
                {
                    var detail = fallbackReason is null
                        ? "Below local alert threshold"
                        : $"Below local alert threshold ({fallbackReason})";
                    _debugLog.Log(snapshot.Source, windowResult.WindowText, result.Category, result.Severity, result.Confidence, result.Ms, false, detail, activeProfile);
                    continue;
                }

                var domainSuffix = string.IsNullOrWhiteSpace(snapshot.Domain) ? string.Empty : $" on {snapshot.Domain}";
                var reported = await _alertReporter.ReportAsync(new AlertPayload
                {
                    Category = result.Category,
                    Severity = result.Severity,
                    Summary = $"{char.ToUpperInvariant(result.Category[0])}{result.Category[1..]} detected in {snapshot.Source}{domainSuffix}",
                    Details = $"Confidence: {result.Confidence * 100:F1}%, inference: {result.Ms}ms{(string.IsNullOrWhiteSpace(snapshot.Domain) ? "" : $", domain: {snapshot.Domain}")}, fingerprint: {fingerprint}",
                    Confidence = result.Confidence,
                    Source = snapshot.Source,
                    Domain = snapshot.Domain,
                    Fingerprint = fingerprint,
                    FeedbackText = windowResult.WindowText,
                    TriageAlreadyAttempted = triageAlreadyAttempted,
                });

                var logDetail = reported is not null
                    ? $"Alert sent; fingerprint={fingerprint}"
                    : $"Queued for LLM triage retry ({fallbackReason ?? "offline"}); fingerprint={fingerprint}";
                _debugLog.Log(snapshot.Source, windowResult.WindowText, result.Category, result.Severity, result.Confidence, result.Ms, reported is not null, logDetail, activeProfile);
            }
        }
        catch (Exception ex)
        {
            _logger?.LogWarning(ex, "Tray screen text analysis failed");
        }
        finally
        {
            _isTickRunning = false;
        }
    }

    private void MaybeShowScamWarning(string? sourceApp, string fingerprint)
    {
        var now = DateTimeOffset.UtcNow;
        var sameContent = string.Equals(_lastScamWarningFingerprint, fingerprint, StringComparison.Ordinal);
        var cooldown = sameContent ? TimeSpan.FromMinutes(15) : TimeSpan.FromMinutes(2);
        if (now - _lastScamWarningShownAt < cooldown)
            return;

        if (ScamWarningWindow.ShowIfNotOpen(sourceApp))
        {
            _lastScamWarningShownAt = now;
            _lastScamWarningFingerprint = fingerprint;
        }
    }

    private void OnSessionSwitch(object sender, SessionSwitchEventArgs e)
    {
        switch (e.Reason)
        {
            case SessionSwitchReason.SessionLock:
            case SessionSwitchReason.ConsoleDisconnect:
            case SessionSwitchReason.RemoteDisconnect:
                _isSessionLocked = true;
                break;
            case SessionSwitchReason.SessionUnlock:
            case SessionSwitchReason.ConsoleConnect:
            case SessionSwitchReason.RemoteConnect:
                _isSessionLocked = false;
                break;
        }
    }

    private void OnPowerModeChanged(object sender, PowerModeChangedEventArgs e)
    {
        if (e.Mode == PowerModes.Suspend)
            _isSuspended = true;
        else if (e.Mode == PowerModes.Resume)
            _isSuspended = false;
    }

    private static bool IsLowBattery()
    {
        try
        {
            var status = SystemInformation.PowerStatus;
            if (status.PowerLineStatus != PowerLineStatus.Offline)
                return false;

            if (status.BatteryChargeStatus.HasFlag(BatteryChargeStatus.NoSystemBattery))
                return false;

            if (status.BatteryChargeStatus.HasFlag(BatteryChargeStatus.Low) ||
                status.BatteryChargeStatus.HasFlag(BatteryChargeStatus.Critical))
                return true;

            return status.BatteryLifePercent >= 0f && status.BatteryLifePercent <= 0.2f;
        }
        catch
        {
            return false;
        }
    }

    private static string Fingerprint(string text)
    {
        var normalized = text.ToLowerInvariant();
        normalized = Regex.Replace(normalized, @"\s+", " ").Trim();
        var hash = SHA256.HashData(Encoding.UTF8.GetBytes(normalized));
        return Convert.ToHexString(hash)[..16];
    }

    public void Dispose()
    {
        _timer.Stop();
        SystemEvents.SessionSwitch -= OnSessionSwitch;
        SystemEvents.PowerModeChanged -= OnPowerModeChanged;
    }

    public Task<bool> SyncPolicyNowAsync()
    {
        _ticksUntilPolicySync = 6;
        return SyncPolicyAsync();
    }

    private async Task<bool> SyncPolicyAsync()
    {
        try
        {
            var credentials = await _credentialStore.LoadAsync();
            if (credentials is null)
                return false;

            _apiClient.SetAccessToken(credentials.AccessToken);
            var policy = await _apiClient.GetPolicyAsync(credentials.DeviceId);
            _policy = policy;
            _policyProvider.UpdatePolicy(policy);

            var intervalSeconds = Math.Max(1, policy.MlSettings.ScanIntervalSeconds);
            var interval = TimeSpan.FromSeconds(intervalSeconds);
            if (_timer.Interval != interval)
                _timer.Interval = interval;

            if (_textSource is UiAutomationTextSource uiSource)
            {
                uiSource.MaxTextLength = policy.MlSettings.MaxTextLength;
                uiSource.ExtraBackgroundSources = policy.MlSettings.ScanPackages;
                uiSource.SourceFilter = src =>
                    !string.Equals(src, "SproutShield.ChildWindows.Tray", StringComparison.OrdinalIgnoreCase) &&
                    _policy.ShouldScanSource(src);
            }

            if (_analyzer is not null)
            {
                if (_analyzer is SelectableTextRiskAnalyzer selectable)
                {
                    var prev = selectable.ActiveProfile;
                    var ok = selectable.SelectProfile(policy.MlSettings.MlModel);
                    if (!string.Equals(prev, selectable.ActiveProfile, StringComparison.OrdinalIgnoreCase))
                    {
                        _debugLog.Log("(policy)", string.Empty, null, null, null, null, false,
                            $"Switched ML model profile: {prev} -> {selectable.ActiveProfile} ({selectable.Name})");
                    }
                    else if (!ok)
                    {
                        _debugLog.Log("(policy)", string.Empty, null, null, null, null, false,
                            $"Requested ML model '{policy.MlSettings.MlModel}' unavailable; using {selectable.ActiveProfile}");
                    }
                }

                _analyzer.MinRisk = policy.MlSettings.GetMinPreScreenThreshold();
                if (_analyzer is SelectableTextRiskAnalyzer selThresh)
                {
                    selThresh.AlertThreshold = policy.MlSettings.RiskThreshold;
                    selThresh.CategorySettings = policy.MlSettings.CategorySettings;
                }
                else if (_analyzer is CompositeTextRiskAnalyzer compThresh)
                {
                    compThresh.AlertThreshold = policy.MlSettings.RiskThreshold;
                    compThresh.CategorySettings = policy.MlSettings.CategorySettings;
                }
            }

            try
            {
                await _alertReporter.FlushAsync();
            }
            catch (Exception flushEx)
            {
                _logger?.LogWarning(flushEx, "Failed to flush queued alerts after policy sync");
            }

            return true;
        }
        catch (Exception ex)
        {
            _logger?.LogWarning(ex, "Policy sync failed");
            return false;
        }
    }

    public static bool ShouldAlertLocally(RiskResult result, float riskThreshold) =>
        result.Severity is "high" or "review" && result.Risk >= riskThreshold;

    public static bool ShouldAlertLocally(RiskResult result, MlSettings ml) =>
        result.Severity is "high" or "review" &&
        ml.IsCategoryEnabled(result.Category) &&
        result.Risk >= ml.GetEffectiveThreshold(result.Category);

    private enum LlmOutcome
    {
        Handled,
        CooldownFallback,
        UnavailableFallback,
    }

    private async Task<LlmOutcome> TryEscalateToLlmAsync(
        MlSettings ml,
        TextSnapshot snapshot,
        string windowText,
        RiskResult localResult,
        string fingerprint,
        string activeProfile)
    {
        var now = DateTimeOffset.UtcNow;
        var cooldown = TimeSpan.FromSeconds(Math.Clamp(ml.LlmCooldownSeconds, 5, 300));
        var decision = _triageGate.Evaluate(snapshot.Source, fingerprint, localResult.Risk, ml.GetEffectiveThreshold(localResult.Category), cooldown, now);
        if (decision == TriageGateDecision.SkipCachedSuppressed)
        {
            _debugLog.Log(snapshot.Source, windowText, localResult.Category, "low", localResult.Confidence, localResult.Ms, false, $"Suppressed by cached LLM triage; fingerprint={fingerprint}", activeProfile);
            return LlmOutcome.Handled;
        }
        if (decision == TriageGateDecision.SkipCachedAlerted)
        {
            _debugLog.Log(snapshot.Source, windowText, localResult.Category, localResult.Severity, localResult.Confidence, localResult.Ms, false, $"Alert already sent recently; fingerprint={fingerprint}", activeProfile);
            return LlmOutcome.Handled;
        }
        if (decision == TriageGateDecision.CooldownFallback)
        {
            return LlmOutcome.CooldownFallback;
        }

        var credentials = await _credentialStore.LoadAsync();
        if (credentials is null || string.IsNullOrWhiteSpace(credentials.DeviceId))
            return LlmOutcome.UnavailableFallback;

        _apiClient.SetAccessToken(credentials.AccessToken);

        var triage = await _apiClient.PostTriageAsync(
            credentials.DeviceId,
            new DeviceTriageRequest
            {
                Text = windowText,
                Source = snapshot.Source,
                Domain = snapshot.Domain,
                LocalCategory = localResult.Category,
                LocalSeverity = localResult.Severity,
                LocalConfidence = localResult.Confidence,
                Fingerprint = fingerprint,
            });

        if (triage is null || !triage.Triaged)
        {
            return LlmOutcome.UnavailableFallback;
        }

        _triageGate.Record(snapshot.Source, fingerprint, triage.AlertCreated, now);

        _debugLog.TryAutoLogLlmFeedback(
            snapshot.Source,
            windowText,
            localResult.Category,
            localResult.Severity,
            localResult.Confidence,
            localResult.Ms,
            triage.AlertCreated,
            triage.Category,
            triage.Severity,
            triage.Confidence,
            triage.AlertId,
            fingerprint,
            activeProfile);

        if (triage.AlertCreated)
        {
            if (ml.ShowScamWarningBanner &&
                string.Equals(triage.Category, "scams", StringComparison.OrdinalIgnoreCase) &&
                string.Equals(triage.Severity, "high", StringComparison.OrdinalIgnoreCase))
            {
                MaybeShowScamWarning(snapshot.Source, fingerprint);
            }

            _debugLog.Log(
                snapshot.Source,
                windowText,
                triage.Category ?? localResult.Category,
                triage.Severity ?? localResult.Severity,
                triage.Confidence ?? localResult.Confidence,
                localResult.Ms,
                true,
                $"LLM triage alert created (id={triage.AlertId}); fingerprint={fingerprint}",
                activeProfile);
            return LlmOutcome.Handled;
        }

        _debugLog.Log(
            snapshot.Source,
            windowText,
            triage.Category ?? localResult.Category,
            triage.Severity ?? "low",
            triage.Confidence ?? localResult.Confidence,
            localResult.Ms,
            false,
            $"Suppressed by LLM triage; fingerprint={fingerprint}",
            activeProfile);
        return LlmOutcome.Handled;
    }
}
