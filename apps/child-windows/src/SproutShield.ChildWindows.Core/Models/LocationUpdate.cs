using System.Text.Json.Serialization;

namespace SproutShield.ChildWindows.Core.Models;

/// <summary>
/// Payload for POST /api/v1/devices/{id}/location.
/// </summary>
public sealed class LocationUpdate
{
    [JsonPropertyName("latitude")]
    public double Latitude { get; set; }

    [JsonPropertyName("longitude")]
    public double Longitude { get; set; }

    [JsonPropertyName("accuracy_meters")]
    public double? AccuracyMeters { get; set; }

    [JsonPropertyName("source")]
    public string? Source { get; set; }

    [JsonPropertyName("precision")]
    public string? Precision { get; set; }
}

public sealed class ChildCheckInRequest
{
    [JsonPropertyName("latitude")]
    public double? Latitude { get; set; }

    [JsonPropertyName("longitude")]
    public double? Longitude { get; set; }

    [JsonPropertyName("note")]
    public string? Note { get; set; }
}

public sealed class ChildCheckInResponse
{
    [JsonPropertyName("received")]
    public bool Received { get; set; }

    [JsonPropertyName("alert_id")]
    public string AlertId { get; set; } = string.Empty;

    [JsonPropertyName("matched_place")]
    public string? MatchedPlace { get; set; }

    [JsonPropertyName("summary")]
    public string Summary { get; set; } = string.Empty;
}
