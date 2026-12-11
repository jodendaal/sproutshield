using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Reporting;

namespace SproutShield.ChildWindows.Core.Enforcement;

public readonly record struct AppBlockDecision(bool ShouldBlock, string? Reason = null);

/// <summary>
/// Evaluates instant pause, recurring schedules, and daily time limits deterministically.
/// </summary>
public static class ScreenTimeEvaluator
{
    public static bool IsInternetPaused(ScreenTimeSettings? settings, DateTimeOffset utcNow)
    {
        if (settings is null || !settings.InternetPaused)
            return false;

        if (settings.PauseUntil is null)
            return true;

        return settings.PauseUntil.Value > utcNow;
    }

    public static bool HasDnsEnforcement(ScreenTimeSettings? settings, DateTimeOffset utcNow)
    {
        if (settings is null)
            return false;

        if (IsInternetPaused(settings, utcNow))
            return true;

        return settings.Schedules.Any(s =>
            s.Enabled &&
            (string.Equals(s.Mode, "pause_internet", StringComparison.OrdinalIgnoreCase) ||
             s.BlockedCategories.Count > 0 ||
             s.BlockedDomains.Count > 0));
    }

    public static bool IsScheduleActive(ScheduleRoutine? routine, DateTime localNow)
    {
        if (routine is null || !routine.Enabled || routine.DaysOfWeek.Count == 0)
            return false;

        if (!TryParseMinutes(routine.StartTime, out var startMin) ||
            !TryParseMinutes(routine.EndTime, out var endMin))
            return false;

        var todayIso = ToIsoWeekday(localNow.DayOfWeek);
        var yesterdayIso = todayIso == 1 ? 7 : todayIso - 1;
        var currentMin = localNow.Hour * 60 + localNow.Minute;

        if (startMin < endMin)
            return routine.DaysOfWeek.Contains(todayIso) && currentMin >= startMin && currentMin < endMin;

        if (startMin > endMin)
            return (routine.DaysOfWeek.Contains(todayIso) && currentMin >= startMin)
                || (routine.DaysOfWeek.Contains(yesterdayIso) && currentMin < endMin);

        return routine.DaysOfWeek.Contains(todayIso);
    }

    public static AppBlockDecision EvaluateApp(
        Policy policy,
        string processName,
        bool isInteractiveUserWindow,
        DailyUsageSnapshot? usage,
        DateTimeOffset utcNow,
        DateTime localNow)
    {
        ArgumentNullException.ThrowIfNull(policy);

        if (AppTargetMatcher.IsProtectedSystemProcess(processName))
            return new AppBlockDecision(false);

        // 1. Static app blocks (from typed AppRules and legacy flat Rules).
        foreach (var rule in policy.AppRules)
        {
            if (!string.Equals(rule.Action, "block", StringComparison.OrdinalIgnoreCase))
                continue;

            var target = !string.IsNullOrWhiteSpace(rule.Executable) ? rule.Executable : rule.Name;
            if (AppTargetMatcher.Matches(target, processName))
                return new AppBlockDecision(true, "blocked_app");
        }

        foreach (var rule in policy.Rules)
        {
            if (string.Equals(rule.Type, "app", StringComparison.OrdinalIgnoreCase) &&
                string.Equals(rule.Action, "block", StringComparison.OrdinalIgnoreCase) &&
                AppTargetMatcher.Matches(rule.Target, processName))
            {
                return new AppBlockDecision(true, "blocked_app");
            }
        }

        var st = policy.ScreenTime;
        if (st is null)
            return new AppBlockDecision(false);

        var activeGrants = st.TimeGrants
            .Where(g => g.ExpiresAt > utcNow && g.BonusMinutes > 0)
            .ToList();

        // 2. Active recurring schedules (honoring temporary schedule bypass grants).
        foreach (var schedule in st.Schedules)
        {
            if (!IsScheduleActive(schedule, localNow))
                continue;

            var bypassed = activeGrants.Any(g =>
                string.Equals(g.Scope, "schedule", StringComparison.OrdinalIgnoreCase) &&
                (string.IsNullOrWhiteSpace(g.Target) ||
                 string.Equals(g.Target, schedule.Name, StringComparison.OrdinalIgnoreCase)));
            if (bypassed)
                continue;

            if (string.Equals(schedule.Mode, "allow_only", StringComparison.OrdinalIgnoreCase))
            {
                if (isInteractiveUserWindow &&
                    !schedule.AllowedApps.Any(a => AppTargetMatcher.Matches(a, processName)))
                {
                    return new AppBlockDecision(true, $"schedule:{schedule.Name}");
                }
            }
            else if (schedule.BlockedApps.Any(b => AppTargetMatcher.Matches(b, processName)))
            {
                return new AppBlockDecision(true, $"schedule:{schedule.Name}");
            }
        }

        // 3. Daily time limits (per-app & total device budget, including today's bonus grants).
        var today = localNow.ToString("yyyy-MM-dd");
        if (usage is not null && string.Equals(usage.Date, today, StringComparison.Ordinal))
        {
            var hasDeviceCap = st.DailyLimitMinutes is int cap && cap > 0;
            var deviceBonusMinutes = activeGrants
                .Where(g =>
                    string.Equals(g.Scope, "device", StringComparison.OrdinalIgnoreCase) &&
                    IsSameLocalDay(g, localNow))
                .Sum(g => g.BonusMinutes);

            foreach (var limit in st.AppLimits)
            {
                if (limit.DailyMinutes <= 0 || !AppTargetMatcher.Matches(limit.Target, processName))
                    continue;

                var usedSeconds = 0;
                foreach (var (procKey, sec) in usage.AppSeconds)
                {
                    if (AppTargetMatcher.Matches(limit.Target, procKey))
                        usedSeconds += sec;
                }

                var appBonusMinutes = activeGrants
                    .Where(g =>
                        string.Equals(g.Scope, "app", StringComparison.OrdinalIgnoreCase) &&
                        IsSameLocalDay(g, localNow) &&
                        !string.IsNullOrWhiteSpace(g.Target) &&
                        (AppTargetMatcher.Matches(g.Target, processName) ||
                         string.Equals(g.Target, limit.Target, StringComparison.OrdinalIgnoreCase)))
                    .Sum(g => g.BonusMinutes);

                var fallbackDeviceBonus = hasDeviceCap ? 0 : deviceBonusMinutes;
                if (usedSeconds >= (limit.DailyMinutes + appBonusMinutes + fallbackDeviceBonus) * 60)
                    return new AppBlockDecision(true, $"daily_app_limit:{limit.Target}");
            }

            if (st.DailyLimitMinutes is int dailyCap &&
                dailyCap > 0 &&
                isInteractiveUserWindow)
            {
                var totalAppBonusMinutes = activeGrants
                    .Where(g =>
                        string.Equals(g.Scope, "app", StringComparison.OrdinalIgnoreCase) &&
                        IsSameLocalDay(g, localNow))
                    .Sum(g => g.BonusMinutes);

                if (usage.TotalSeconds >= (dailyCap + deviceBonusMinutes + totalAppBonusMinutes) * 60)
                    return new AppBlockDecision(true, "daily_device_limit");
            }
        }

        return new AppBlockDecision(false);
    }

    private static bool IsSameLocalDay(TimeGrant grant, DateTime localNow) =>
        grant.GrantedAt.ToLocalTime().Date == localNow.Date;

    private static int ToIsoWeekday(DayOfWeek day) =>
        day == DayOfWeek.Sunday ? 7 : (int)day;

    private static bool TryParseMinutes(string? hhmm, out int minutes)
    {
        minutes = 0;
        if (string.IsNullOrWhiteSpace(hhmm))
            return false;

        var parts = hhmm.Trim().Split(':');
        if (parts.Length != 2 ||
            !int.TryParse(parts[0], out var hour) ||
            !int.TryParse(parts[1], out var min) ||
            hour < 0 || hour > 23 ||
            min < 0 || min > 59)
            return false;

        minutes = hour * 60 + min;
        return true;
    }
}
