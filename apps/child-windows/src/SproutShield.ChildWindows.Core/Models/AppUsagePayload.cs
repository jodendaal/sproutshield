using System.Text.Json.Serialization;

namespace SproutShield.ChildWindows.Core.Models;

/// <summary>
/// Request body for POST /api/v1/devices/{id}/usage.
/// </summary>
public sealed class AppUsagePayload
{
    [JsonPropertyName("entries")]
    public List<AppUsageEntry> Entries { get; set; } = new();
}

/// <summary>
/// Aggregated per-app usage returned by GET /api/v1/devices/{id}/usage.
/// </summary>
public sealed class AppUsageAggregate
{
    [JsonPropertyName("process_name")]
    public string ProcessName { get; set; } = string.Empty;

    [JsonPropertyName("total_seconds")]
    public int TotalSeconds { get; set; }

    [JsonPropertyName("sessions")]
    public int Sessions { get; set; }
}

/// <summary>
/// Per-app segment within a single day's usage returned by GET /api/v1/devices/{id}/usage/daily.
/// </summary>
public sealed class AppUsageDailyApp
{
    [JsonPropertyName("process_name")]
    public string ProcessName { get; set; } = string.Empty;

    [JsonPropertyName("total_seconds")]
    public int TotalSeconds { get; set; }

    [JsonPropertyName("sessions")]
    public int Sessions { get; set; }
}

/// <summary>
/// Daily usage aggregate returned by GET /api/v1/devices/{id}/usage/daily.
/// </summary>
public sealed class AppUsageDaily
{
    [JsonPropertyName("date")]
    public string Date { get; set; } = string.Empty;

    [JsonPropertyName("total_seconds")]
    public int TotalSeconds { get; set; }

    [JsonPropertyName("apps")]
    public List<AppUsageDailyApp> Apps { get; set; } = new();
}
