using SproutShield.ChildWindows.Core.Enforcement;
using SproutShield.ChildWindows.Core.Enforcement.WebFiltering;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Reporting;

namespace SproutShield.ChildWindows.Core.Tests;

public class ScreenTimeTests
{
    [Fact]
    public void Overnight_Bedtime_Schedule_Respects_Start_Weekday()
    {
        // School nights: Sun (7), Mon (1), Tue (2), Wed (3), Thu (4) from 21:00 to 07:00
        var bedtime = new ScheduleRoutine
        {
            Id = "bedtime",
            Name = "School Night Bedtime",
            Enabled = true,
            DaysOfWeek = new List<int> { 7, 1, 2, 3, 4 },
            StartTime = "21:00",
            EndTime = "07:00",
            Mode = "pause_internet",
        };

        // Thu 2026-12-10 22:00 -> active
        Assert.True(ScreenTimeEvaluator.IsScheduleActive(bedtime, new DateTime(2026, 12, 10, 22, 0, 0)));
        // Fri 2026-12-11 06:30 (spillover from Thu night) -> active
        Assert.True(ScreenTimeEvaluator.IsScheduleActive(bedtime, new DateTime(2026, 12, 11, 6, 30, 0)));
        // Fri 2026-12-11 22:00 (Friday night is NOT in DaysOfWeek) -> inactive
        Assert.False(ScreenTimeEvaluator.IsScheduleActive(bedtime, new DateTime(2026, 12, 11, 22, 0, 0)));
        // Sat 2026-12-12 06:30 -> inactive
        Assert.False(ScreenTimeEvaluator.IsScheduleActive(bedtime, new DateTime(2026, 12, 12, 6, 30, 0)));
        // Sun 2026-12-13 21:15 -> active
        Assert.True(ScreenTimeEvaluator.IsScheduleActive(bedtime, new DateTime(2026, 12, 13, 21, 15, 0)));
        // Mon 2026-12-14 06:59 -> active, 07:00 -> inactive
        Assert.True(ScreenTimeEvaluator.IsScheduleActive(bedtime, new DateTime(2026, 12, 14, 6, 59, 0)));
        Assert.False(ScreenTimeEvaluator.IsScheduleActive(bedtime, new DateTime(2026, 12, 14, 7, 0, 0)));
    }

    [Fact]
    public void Instant_Pause_Respects_Expiry_And_Control_Plane_Exemption()
    {
        var now = new DateTimeOffset(2026, 12, 7, 18, 0, 0, TimeSpan.Zero);
        var policy = new Policy
        {
            WebFiltering = new WebFilteringSettings { Enabled = false },
            ScreenTime = new ScreenTimeSettings
            {
                InternetPaused = true,
                PauseUntil = now.AddMinutes(30),
            },
        };

        Assert.True(policy.ShouldRunWebShield(now));

        var evaluator = DnsPolicyEvaluator.Compile(policy, controlPlaneHost: "api.sproutshield.org");

        // Control plane & captive portal remain reachable while paused
        var apiDecision = evaluator.Evaluate("api.sproutshield.org", DnsWireCodec.TypeA, now, now.LocalDateTime);
        Assert.Equal(DnsDecisionKind.AllowClean, apiDecision.Kind);
        Assert.Equal("control_plane", apiDecision.Reason);

        var portalDecision = evaluator.Evaluate("connectivitycheck.gstatic.com", DnsWireCodec.TypeA, now, now.LocalDateTime);
        Assert.Equal(DnsDecisionKind.BypassUpstream, portalDecision.Kind);

        // Public internet is blocked
        var youtubeDecision = evaluator.Evaluate("www.youtube.com", DnsWireCodec.TypeA, now, now.LocalDateTime);
        Assert.Equal(DnsDecisionKind.BlockNxDomain, youtubeDecision.Kind);
        Assert.Equal("internet_paused", youtubeDecision.Reason);

        // Auto-resumes once PauseUntil expires
        var afterExpiry = now.AddMinutes(31);
        Assert.False(ScreenTimeEvaluator.IsInternetPaused(policy.ScreenTime, afterExpiry));
        var resumedDecision = evaluator.Evaluate("www.youtube.com", DnsWireCodec.TypeA, afterExpiry, afterExpiry.LocalDateTime);
        Assert.Equal(DnsDecisionKind.BypassUpstream, resumedDecision.Kind);
    }

    [Fact]
    public void Active_Schedule_Enforces_Blocked_Domains_And_Categories_Even_When_WebFiltering_Off()
    {
        var school = new ScheduleRoutine
        {
            Id = "school",
            Name = "School Hours",
            Enabled = true,
            DaysOfWeek = new List<int> { 1, 2, 3, 4, 5 },
            StartTime = "08:30",
            EndTime = "15:30",
            Mode = "block_selected",
            BlockedDomains = new List<string> { "twitch.tv" },
            BlockedCategories = new List<string> { "gaming" },
        };
        var policy = new Policy
        {
            WebFiltering = new WebFilteringSettings { Enabled = false },
            WebRules = new List<WebRule>
            {
                new() { Host = "scratch.mit.edu", Action = "allow" },
            },
            ScreenTime = new ScreenTimeSettings { Schedules = new List<ScheduleRoutine> { school } },
        };

        var evaluator = DnsPolicyEvaluator.Compile(policy);
        var monSchool = new DateTime(2026, 12, 7, 10, 0, 0);
        var monEvening = new DateTime(2026, 12, 7, 19, 0, 0);

        Assert.Equal(
            DnsDecisionKind.BlockNxDomain,
            evaluator.Evaluate("www.twitch.tv", DnsWireCodec.TypeA, DateTimeOffset.UtcNow, monSchool).Kind);
        Assert.Equal(
            DnsDecisionKind.BlockNxDomain,
            evaluator.Evaluate("www.roblox.com", DnsWireCodec.TypeA, DateTimeOffset.UtcNow, monSchool).Kind);
        Assert.Equal(
            DnsDecisionKind.BypassUpstream,
            evaluator.Evaluate("www.twitch.tv", DnsWireCodec.TypeA, DateTimeOffset.UtcNow, monEvening).Kind);
    }

    [Fact]
    public void EvaluateApp_Handles_Aliases_Protected_Processes_AllowOnly_And_Daily_Limits()
    {
        var utcNow = new DateTimeOffset(2026, 12, 7, 16, 30, 0, TimeSpan.Zero);
        var localNow = new DateTime(2026, 12, 7, 16, 30, 0);

        var policy = new Policy
        {
            ScreenTime = new ScreenTimeSettings
            {
                DailyLimitMinutes = 120,
                AppLimits = new List<AppDailyLimit>
                {
                    new() { Target = "roblox", DailyMinutes = 30 },
                },
                Schedules = new List<ScheduleRoutine>
                {
                    new()
                    {
                        Id = "focus",
                        Name = "Homework",
                        Enabled = true,
                        DaysOfWeek = new List<int> { 1, 2, 3, 4, 5 },
                        StartTime = "16:00",
                        EndTime = "17:00",
                        Mode = "allow_only",
                        AllowedApps = new List<string> { "msedge" },
                    },
                },
            },
        };

        // Protected Windows processes and SproutShield are never blocked
        Assert.False(ScreenTimeEvaluator.EvaluateApp(policy, "explorer", true, null, utcNow, localNow).ShouldBlock);
        Assert.False(ScreenTimeEvaluator.EvaluateApp(policy, "SproutShield.ChildWindows.Tray", true, null, utcNow, localNow).ShouldBlock);

        // Allow-only blocks interactive non-allowed apps, but allows msedge
        Assert.False(ScreenTimeEvaluator.EvaluateApp(policy, "msedge", true, null, utcNow, localNow).ShouldBlock);
        var steamDecision = ScreenTimeEvaluator.EvaluateApp(policy, "steam", true, null, utcNow, localNow);
        Assert.True(steamDecision.ShouldBlock);
        Assert.Equal("schedule:Homework", steamDecision.Reason);

        // Outside schedule: test per-app daily limit via alias (roblox -> RobloxPlayerBeta) & total daily limit
        var eveningLocal = new DateTime(2026, 12, 7, 19, 0, 0);
        var usage = new DailyUsageSnapshot
        {
            Date = "2026-12-07",
            TotalSeconds = 3600,
            AppSeconds = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase)
            {
                ["RobloxPlayerBeta"] = 1800,
            },
        };
        var robloxDecision = ScreenTimeEvaluator.EvaluateApp(policy, "RobloxPlayerBeta", true, usage, utcNow, eveningLocal);
        Assert.True(robloxDecision.ShouldBlock);
        Assert.Equal("daily_app_limit:roblox", robloxDecision.Reason);

        // Yesterday's snapshot does not trigger today's limit
        var staleUsage = new DailyUsageSnapshot
        {
            Date = "2026-12-06",
            TotalSeconds = 99999,
            AppSeconds = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase)
            {
                ["RobloxPlayerBeta"] = 99999,
            },
        };
        Assert.False(ScreenTimeEvaluator.EvaluateApp(policy, "RobloxPlayerBeta", true, staleUsage, utcNow, eveningLocal).ShouldBlock);
    }

    [Fact]
    public void Bonus_Time_Grants_Extend_Device_App_And_Schedule_Until_Expiry()
    {
        var localNow = new DateTime(2026, 12, 10, 21, 10, 0, DateTimeKind.Local);
        var utcNow = new DateTimeOffset(localNow).ToUniversalTime();

        var policy = new Policy
        {
            Version = 2,
            ScreenTime = new ScreenTimeSettings
            {
                DailyLimitMinutes = 60,
                AppLimits = new List<AppDailyLimit>
                {
                    new() { Target = "roblox", DailyMinutes = 30 },
                },
                Schedules = new List<ScheduleRoutine>
                {
                    new()
                    {
                        Id = "bedtime",
                        Name = "Bedtime",
                        Enabled = true,
                        DaysOfWeek = new List<int> { 4 },
                        StartTime = "21:00",
                        EndTime = "07:00",
                        Mode = "block_selected",
                        BlockedApps = new List<string> { "roblox" },
                    },
                },
                AllowTimeRequests = true,
                TimeGrants = new List<TimeGrant>
                {
                    new()
                    {
                        Id = "g-dev",
                        Scope = "device",
                        BonusMinutes = 15,
                        GrantedAt = utcNow.AddMinutes(-1),
                        ExpiresAt = utcNow.AddHours(12),
                    },
                    new()
                    {
                        Id = "g-app",
                        Scope = "app",
                        Target = "roblox",
                        BonusMinutes = 15,
                        GrantedAt = utcNow.AddMinutes(-1),
                        ExpiresAt = utcNow.AddHours(12),
                    },
                    new()
                    {
                        Id = "g-sched",
                        Scope = "schedule",
                        Target = "Bedtime",
                        BonusMinutes = 15,
                        GrantedAt = utcNow.AddMinutes(-1),
                        ExpiresAt = utcNow.AddMinutes(15),
                    },
                },
            },
        };

        var usage = new DailyUsageSnapshot
        {
            Date = "2026-12-10",
            TotalSeconds = 65 * 60,
            AppSeconds = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase)
            {
                ["RobloxPlayerBeta"] = 40 * 60,
            },
        };

        // Allowed while all 3 grants are active
        Assert.False(ScreenTimeEvaluator.EvaluateApp(policy, "RobloxPlayerBeta", true, usage, utcNow, localNow).ShouldBlock);

        // Once schedule bypass expires (+20m), Bedtime blocks Roblox again
        var afterSchedExpiry = ScreenTimeEvaluator.EvaluateApp(
            policy, "RobloxPlayerBeta", true, usage, utcNow.AddMinutes(20), localNow.AddMinutes(20));
        Assert.True(afterSchedExpiry.ShouldBlock);
        Assert.Equal("schedule:Bedtime", afterSchedExpiry.Reason);

        // When only per-app limits are set (no overall DailyLimitMinutes), a device-wide bonus grant also extends the app limit
        var appOnlyPolicy = new Policy
        {
            Version = 3,
            ScreenTime = new ScreenTimeSettings
            {
                DailyLimitMinutes = null,
                AppLimits = new List<AppDailyLimit> { new() { Target = "youtube", DailyMinutes = 5 } },
                TimeGrants = new List<TimeGrant>
                {
                    new()
                    {
                        Id = "g-dev-only",
                        Scope = "device",
                        BonusMinutes = 15,
                        GrantedAt = utcNow.AddMinutes(-1),
                        ExpiresAt = utcNow.AddHours(12),
                    },
                },
            },
        };
        var ytUsage = new DailyUsageSnapshot
        {
            Date = "2026-12-10",
            TotalSeconds = 10 * 60,
            AppSeconds = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase) { ["youtube"] = 10 * 60 },
        };
        Assert.False(ScreenTimeEvaluator.EvaluateApp(appOnlyPolicy, "youtube", true, ytUsage, utcNow, localNow).ShouldBlock);
    }
}
