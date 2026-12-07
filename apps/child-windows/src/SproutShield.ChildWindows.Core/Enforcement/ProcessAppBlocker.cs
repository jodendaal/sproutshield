using System.Diagnostics;
using Microsoft.Extensions.Logging;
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
    private readonly ILogger<ProcessAppBlocker> _logger;
    private readonly HashSet<string> _blockedProcesses = new(StringComparer.OrdinalIgnoreCase);

    public ProcessAppBlocker(ILogger<ProcessAppBlocker> logger)
    {
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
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

        var candidates = Process.GetProcesses()
            .Select(p => new { Process = p, Name = SafeGetProcessName(p) })
            .Where(x => _blockedProcesses.Contains(x.Name))
            .ToList();

        foreach (var candidate in candidates)
        {
            try
            {
                _logger.LogInformation("Terminating blocked process {ProcessName} ({ProcessId})",
                    candidate.Name,
                    candidate.Process.Id);

                candidate.Process.Kill(entireProcessTree: true);
                result.ActionsTaken++;
                result.Messages.Add($"Terminated {candidate.Name}");
            }
            catch (Exception ex)
            {
                _logger.LogWarning(ex, "Failed to terminate process {ProcessName}", candidate.Name);
            }
            finally
            {
                candidate.Process.Dispose();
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
}
