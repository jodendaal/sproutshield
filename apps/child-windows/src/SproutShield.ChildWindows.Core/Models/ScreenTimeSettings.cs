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
