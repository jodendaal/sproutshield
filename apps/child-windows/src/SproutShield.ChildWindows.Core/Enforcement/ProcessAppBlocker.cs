using System.Collections.Concurrent;
using System.Diagnostics;
using Microsoft.Extensions.Logging;
using SproutShield.ChildWindows.Core.Enforcement.WebFiltering;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Reporting;

namespace SproutShield.ChildWindows.Core.Enforcement;

/// <summary>
/// Blocks processes by executable name. This is an MVP implementation.
///
/// Production hardening should:
/// - Run with sufficient privilege to terminate protected processes.
/// - Use a kernel driver or WFP callout to prevent process start.
/// - Apply time-based and location-based conditions.
/// - Rate-limit scans to avoid CPU churn.
/// </summary>
public sealed class ProcessAppBlocker : IAppBlocker
{
    private static readonly TimeSpan NoticeCooldown = TimeSpan.FromSeconds(5);

    private readonly ILogger<ProcessAppBlocker> _logger;
    private readonly Action<string, string?> _onAppBlocked;
    private readonly Func<DateTimeOffset> _utcNow;
    private readonly HashSet<string> _blockedProcesses = new(StringComparer.OrdinalIgnoreCase);
    private readonly ConcurrentDictionary<string, DateTimeOffset> _lastNoticeByApp = new(StringComparer.OrdinalIgnoreCase);

    public ProcessAppBlocker(
        ILogger<ProcessAppBlocker> logger,
        Action<string, string?>? onAppBlocked = null,
        Func<DateTimeOffset>? utcNow = null)
    {
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
        _onAppBlocked = onAppBlocked ?? ((appName, reason) =>
            _ = LocalTrayPipe.TrySendAppBlockNoticeAsync(appName, reason, _logger));
        _utcNow = utcNow ?? (() => DateTimeOffset.UtcNow);
    }

    public bool IsAvailable => OperatingSystem.IsWindows();

    public EnforcementResult Enforce(IReadOnlyList<AppRule> rules)
    {
        if (!IsAvailable)
            throw new PlatformNotSupportedException("Process blocking is only implemented on Windows.");

        var result = new EnforcementResult();
        var blockedExecutables = rules
            .Where(r => string.Equals(r.Action, "block", StringComparison.OrdinalIgnoreCase))
            .Select(r => NormalizeExecutable(r.Executable))
            .Where(e => !string.IsNullOrWhiteSpace(e))
            .ToHashSet(StringComparer.OrdinalIgnoreCase);

        result.RulesEvaluated = rules.Count;

        lock (_blockedProcesses)
        {
            _blockedProcesses.Clear();
            foreach (var exe in blockedExecutables)
                _blockedProcesses.Add(exe);
        }

        if (_blockedProcesses.Count == 0)
            return result;

        foreach (var process in Process.GetProcesses())
        {
            try
            {
                var name = SafeGetProcessName(process);
                if (!_blockedProcesses.Contains(name))
                    continue;

                _logger.LogInformation("Terminating blocked process {ProcessName} ({ProcessId})",
                    name,
                    process.Id);

                process.Kill(entireProcessTree: true);
                result.ActionsTaken++;
                result.Messages.Add($"Terminated {name}");
                NotifyAppBlocked(name, "blocked_app");
            }
            catch (Exception ex)
            {
                _logger.LogWarning(ex, "Failed to terminate blocked process ({ProcessId})", process.Id);
            }
            finally
            {
                process.Dispose();
            }
        }

        return result;
    }

    public EnforcementResult EnforcePolicy(
        Policy policy,
        DailyUsageSnapshot? dailyUsage = null,
        DateTimeOffset? utcNow = null,
        DateTime? localNow = null)
    {
        ArgumentNullException.ThrowIfNull(policy);
        if (!IsAvailable)
            throw new PlatformNotSupportedException("Process blocking is only implemented on Windows.");

        var nowUtc = utcNow ?? DateTimeOffset.UtcNow;
        var nowLocal = localNow ?? DateTime.Now;
        var result = new EnforcementResult
        {
            RulesEvaluated = policy.AppRules.Count + (policy.ScreenTime?.Schedules.Count ?? 0) + (policy.ScreenTime?.AppLimits.Count ?? 0),
        };

        if (!CanAnyRuleBlockNow(policy, dailyUsage, nowLocal))
            return result;

        foreach (var process in Process.GetProcesses())
        {
            try
            {
                if (process.SessionId == 0)
                    continue;

                var procName = SafeGetProcessName(process);
                if (string.IsNullOrWhiteSpace(procName))
                    continue;

                bool isInteractiveWindow = false;
                try
                {
                    isInteractiveWindow = process.MainWindowHandle != IntPtr.Zero;
                }
                catch
                {
                    isInteractiveWindow = false;
                }

                var decision = ScreenTimeEvaluator.EvaluateApp(
                    policy,
                    procName,
                    isInteractiveWindow,
                    dailyUsage,
                    nowUtc,
                    nowLocal);

                if (!decision.ShouldBlock)
                    continue;

                _logger.LogInformation(
                    "Terminating process {ProcessName} ({ProcessId}) due to {Reason}",
                    procName,
                    process.Id,
                    decision.Reason ?? "policy");

                process.Kill(entireProcessTree: true);
                result.ActionsTaken++;
                result.Messages.Add($"Terminated {procName} ({decision.Reason})");
                NotifyAppBlocked(procName, decision.Reason ?? "blocked_app");
            }
            catch (Exception ex)
            {
                _logger.LogDebug(ex, "Failed to inspect or terminate process {ProcessId}", process.Id);
            }
            finally
            {
                process.Dispose();
            }
        }

        return result;
    }

    private static bool CanAnyRuleBlockNow(Policy policy, DailyUsageSnapshot? dailyUsage, DateTime nowLocal)
    {
        if (policy.AppRules.Any(r => string.Equals(r.Action, "block", StringComparison.OrdinalIgnoreCase)))
            return true;

        if (policy.Rules.Any(r =>
            string.Equals(r.Type, "app", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(r.Action, "block", StringComparison.OrdinalIgnoreCase)))
            return true;

        var st = policy.ScreenTime;
        if (st is null)
            return false;

        if (st.Schedules.Any(s => ScreenTimeEvaluator.IsScheduleActive(s, nowLocal)))
            return true;

        var today = nowLocal.ToString("yyyy-MM-dd");
        if (dailyUsage is not null && string.Equals(dailyUsage.Date, today, StringComparison.Ordinal))
        {
            if (st.DailyLimitMinutes is int dailyCap && dailyCap > 0 && dailyUsage.TotalSeconds >= dailyCap * 60)
                return true;

            if (st.AppLimits.Any(l => l.DailyMinutes > 0) && dailyUsage.TotalSeconds > 0)
                return true;
        }

        return false;
    }

    private static string SafeGetProcessName(Process process)
    {
        try
        {
            return process.ProcessName;
        }
        catch
        {
            return string.Empty;
        }
    }

    private static string NormalizeExecutable(string executable)
    {
        if (string.IsNullOrWhiteSpace(executable))
            return string.Empty;

        var trimmed = executable.Trim();
        return trimmed.EndsWith(".exe", StringComparison.OrdinalIgnoreCase)
            ? trimmed[..^4]
            : trimmed;
    }

    internal bool NotifyAppBlocked(string processName, string? reason)
    {
        var displayName = AppTargetMatcher.FormatDisplayName(processName);
        var now = _utcNow();

        if (_lastNoticeByApp.TryGetValue(displayName, out var lastSent) && (now - lastSent) < NoticeCooldown)
            return false;

        _lastNoticeByApp[displayName] = now;
        try
        {
            _onAppBlocked(displayName, reason);
            return true;
        }
        catch (Exception ex)
        {
            _logger.LogDebug(ex, "App block notification callback failed for {AppName}", displayName);
            return false;
        }
    }
}
