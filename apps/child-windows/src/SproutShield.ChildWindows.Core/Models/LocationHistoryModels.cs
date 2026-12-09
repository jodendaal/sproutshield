using System.Text.Json.Serialization;

namespace SproutShield.ChildWindows.Core.Models;

public sealed class LocationHistoryPoint
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("latitude")]
    public double Latitude { get; set; }

    [JsonPropertyName("longitude")]
    public double Longitude { get; set; }

    [JsonPropertyName("timestamp")]
    public string Timestamp { get; set; } = string.Empty;

    [JsonPropertyName("source")]
    public string Source { get; set; } = "gps";

    [JsonPropertyName("precision")]
    public string Precision { get; set; } = "unknown";

    [JsonPropertyName("accuracy_meters")]
    public double? AccuracyMeters { get; set; }

    [JsonPropertyName("place_name")]
    public string? PlaceName { get; set; }

    [JsonPropertyName("note")]
    public string? Note { get; set; }
}

public sealed class LocationHistoryStop
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("device_id")]
    public string DeviceId { get; set; } = string.Empty;

    [JsonPropertyName("latitude")]
    public double Latitude { get; set; }

    [JsonPropertyName("longitude")]
    public double Longitude { get; set; }

    [JsonPropertyName("place_name")]
    public string? PlaceName { get; set; }

    [JsonPropertyName("started_at")]
    public string StartedAt { get; set; } = string.Empty;

    [JsonPropertyName("ended_at")]
    public string EndedAt { get; set; } = string.Empty;

    [JsonPropertyName("duration_seconds")]
    public int DurationSeconds { get; set; }

    [JsonPropertyName("point_count")]
    public int PointCount { get; set; }

    [JsonPropertyName("has_check_in")]
    public bool HasCheckIn { get; set; }

    [JsonPropertyName("check_in_notes")]
    public List<string> CheckInNotes { get; set; } = new();
}

public sealed class LocationHistorySummary
{
    [JsonPropertyName("total_distance_meters")]
    public double TotalDistanceMeters { get; set; }

    [JsonPropertyName("stop_count")]
    public int StopCount { get; set; }

    [JsonPropertyName("point_count")]
    public int PointCount { get; set; }

    [JsonPropertyName("moving_seconds")]
    public int MovingSeconds { get; set; }
}

public sealed class DeviceLocationHistory
{
    [JsonPropertyName("device_id")]
    public string DeviceId { get; set; } = string.Empty;

    [JsonPropertyName("device_name")]
    public string DeviceName { get; set; } = string.Empty;

    [JsonPropertyName("person_name")]
    public string? PersonName { get; set; }

    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "android";

    [JsonPropertyName("points")]
    public List<LocationHistoryPoint> Points { get; set; } = new();

    [JsonPropertyName("stops")]
    public List<LocationHistoryStop> Stops { get; set; } = new();

    [JsonPropertyName("summary")]
    public LocationHistorySummary Summary { get; set; } = new();
}

public sealed class LocationSavedPlace
{
    [JsonPropertyName("id")]
    public string Id { get; set; } = string.Empty;

    [JsonPropertyName("name")]
    public string Name { get; set; } = string.Empty;

    [JsonPropertyName("latitude")]
    public double Latitude { get; set; }

    [JsonPropertyName("longitude")]
    public double Longitude { get; set; }

    [JsonPropertyName("radius_meters")]
    public double RadiusMeters { get; set; } = 150.0;
}

public sealed class LocationHistoryResponse
{
    [JsonPropertyName("retention_days")]
    public int? RetentionDays { get; set; }

    [JsonPropertyName("from_date")]
    public string FromDate { get; set; } = string.Empty;

    [JsonPropertyName("to_date")]
    public string ToDate { get; set; } = string.Empty;

    [JsonPropertyName("devices")]
    public List<DeviceLocationHistory> Devices { get; set; } = new();

    [JsonPropertyName("places")]
    public List<LocationSavedPlace> Places { get; set; } = new();
}
