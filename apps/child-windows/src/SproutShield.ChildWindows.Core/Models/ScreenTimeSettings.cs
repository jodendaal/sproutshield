using System.Text.Json.Serialization;

namespace SproutShield.ChildWindows.Core.Models;

public sealed class ScreenTimeSettings
{
    [JsonPropertyName("internet_paused")]
    public bool InternetPaused { get; set; }

    [JsonPropertyName("pause_until")]
    public DateTimeOffset? PauseUntil { get; set; }

    [JsonPropertyName("daily_limit_minutes")]
    public int? DailyLimitMinutes { get; set; }

    [JsonPropertyName("app_limits")]
    public List<AppDailyLimit> AppLimits { get; set; } = new();

    [JsonPropertyName("schedules")]
    public List<ScheduleRoutine> Schedules { get; set; } = new();

    [JsonPropertyName("allow_time_requests")]
    public bool AllowTimeRequests { get; set; } = true;

    [JsonPropertyName("time_grants")]
    public List<TimeGrant> TimeGrants { get; set; } = new();
}

public sealed class TimeGrant
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("scope")]
    public string Scope { get; set; } = "device";

    [JsonPropertyName("target")]
    public string? Target { get; set; }

    [JsonPropertyName("bonus_minutes")]
    public int BonusMinutes { get; set; }

    [JsonPropertyName("granted_at")]
    public DateTimeOffset GrantedAt { get; set; }

    [JsonPropertyName("expires_at")]
    public DateTimeOffset ExpiresAt { get; set; }

    [JsonPropertyName("note")]
    public string? Note { get; set; }
}

public sealed class TimeRequestCreate
{
    [JsonPropertyName("scope")]
    public string Scope { get; set; } = "device";

    [JsonPropertyName("target")]
    public string? Target { get; set; }

    [JsonPropertyName("requested_minutes")]
    public int RequestedMinutes { get; set; } = 15;

    [JsonPropertyName("reason")]
    public string? Reason { get; set; }
}

public sealed class TimeRequestDto
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("device_id")]
    public string DeviceId { get; set; } = string.Empty;

    [JsonPropertyName("scope")]
    public string Scope { get; set; } = "device";

    [JsonPropertyName("target")]
    public string? Target { get; set; }

    [JsonPropertyName("requested_minutes")]
    public int RequestedMinutes { get; set; }

    [JsonPropertyName("granted_minutes")]
    public int? GrantedMinutes { get; set; }

    [JsonPropertyName("reason")]
    public string? Reason { get; set; }

    [JsonPropertyName("status")]
    public string Status { get; set; } = "pending";

    [JsonPropertyName("parent_note")]
    public string? ParentNote { get; set; }
}

public sealed class AppDailyLimit
{
    [JsonPropertyName("target")]
    public string Target { get; set; } = string.Empty;

    [JsonPropertyName("daily_minutes")]
    public int DailyMinutes { get; set; }
}

public sealed class ScheduleRoutine
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("name")]
    public string Name { get; set; } = string.Empty;

    [JsonPropertyName("enabled")]
    public bool Enabled { get; set; } = true;

    [JsonPropertyName("days_of_week")]
    public List<int> DaysOfWeek { get; set; } = new() { 1, 2, 3, 4, 5 };

    [JsonPropertyName("start_time")]
    public string StartTime { get; set; } = "21:00";

    [JsonPropertyName("end_time")]
    public string EndTime { get; set; } = "07:00";

    [JsonPropertyName("mode")]
    public string Mode { get; set; } = "block_selected";

    [JsonPropertyName("blocked_apps")]
    public List<string> BlockedApps { get; set; } = new();

    [JsonPropertyName("allowed_apps")]
    public List<string> AllowedApps { get; set; } = new();

    [JsonPropertyName("blocked_categories")]
    public List<string> BlockedCategories { get; set; } = new();

    [JsonPropertyName("blocked_domains")]
    public List<string> BlockedDomains { get; set; } = new();
}
