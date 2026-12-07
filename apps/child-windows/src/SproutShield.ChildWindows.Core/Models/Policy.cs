using System.Text.Json.Serialization;

namespace SproutShield.ChildWindows.Core.Models;

/// <summary>
/// Device policy returned by GET /api/v1/devices/{id}/policy.
/// </summary>
public sealed class Policy
{
    [JsonPropertyName("version")]
    public int Version { get; set; } = 1;

    [JsonPropertyName("rules")]
    public List<PolicyRule> Rules { get; set; } = new();

    [JsonPropertyName("app_rules")]
    public List<AppRule> AppRules { get; set; } = new();

    [JsonPropertyName("web_rules")]
    public List<WebRule> WebRules { get; set; } = new();

    [JsonPropertyName("time_rules")]
    public List<TimeRule> TimeRules { get; set; } = new();

    [JsonPropertyName("location_rules")]
    public List<LocationRule> LocationRules { get; set; } = new();

    [JsonPropertyName("ml_settings")]
    public MlSettings MlSettings { get; set; } = new();

    [JsonPropertyName("web_filtering")]
    public WebFilteringSettings WebFiltering { get; set; } = new();

    [JsonPropertyName("screen_time")]
    public ScreenTimeSettings ScreenTime { get; set; } = new();

    public bool ShouldRunWebShield(DateTimeOffset? utcNow = null) =>
        WebFiltering.Enabled || Enforcement.ScreenTimeEvaluator.HasDnsEnforcement(ScreenTime, utcNow ?? DateTimeOffset.UtcNow);

    /// <summary>
    /// True if screen-text analysis is enabled for the given process name or window class.
    /// </summary>
    public bool ShouldScanSource(string sourceName)
    {
        if (!MlSettings.ScreenTextAnalysisEnabled)
            return false;

        return MlSettings.ScanMode.ToLowerInvariant() switch
        {
            "selected" => MlSettings.ScanPackages.Contains(sourceName, StringComparer.OrdinalIgnoreCase),
            _ => true
        };
    }
}

public sealed class AppRule
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = string.Empty;

    [JsonPropertyName("executable")]
    public string Executable { get; set; } = string.Empty;

    [JsonPropertyName("action")]
    public string Action { get; set; } = "block";

    [JsonPropertyName("details")]
    public Dictionary<string, object> Details { get; set; } = new();
}

public sealed class WebRule
{
    [JsonPropertyName("host")]
    public string Host { get; set; } = string.Empty;

    [JsonPropertyName("action")]
    public string Action { get; set; } = "block";

    [JsonPropertyName("details")]
    public Dictionary<string, object> Details { get; set; } = new();
}

public sealed class TimeRule
{
    [JsonPropertyName("day_of_week")]
    public int? DayOfWeek { get; set; }

    [JsonPropertyName("start_minute")]
    public int StartMinute { get; set; }

    [JsonPropertyName("end_minute")]
    public int EndMinute { get; set; }

    [JsonPropertyName("action")]
    public string Action { get; set; } = "allow";
}

public sealed class LocationRule
{
    [JsonPropertyName("latitude")]
    public double Latitude { get; set; }

    [JsonPropertyName("longitude")]
    public double Longitude { get; set; }

    [JsonPropertyName("radius_meters")]
    public double RadiusMeters { get; set; }

    [JsonPropertyName("action")]
    public string Action { get; set; } = "allow";
}
