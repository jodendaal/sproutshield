using System.Text.Json.Serialization;

namespace SproutShield.ChildWindows.Core.Models;

/// <summary>
/// Ephemeral payload sent to the server's LLM triage endpoint when enabled by policy.
/// Raw text is analysed in memory on the server and never persisted.
/// </summary>
public sealed class DeviceTriageRequest
{
    [JsonPropertyName("text")]
    public string Text { get; set; } = string.Empty;

    [JsonPropertyName("source")]
    public string Source { get; set; } = string.Empty;

    [JsonPropertyName("domain")]
    public string? Domain { get; set; }

    [JsonPropertyName("local_category")]
    public string? LocalCategory { get; set; }

    [JsonPropertyName("local_severity")]
    public string? LocalSeverity { get; set; }

    [JsonPropertyName("local_confidence")]
    public float? LocalConfidence { get; set; }

    [JsonPropertyName("fingerprint")]
    public string? Fingerprint { get; set; }
}

public sealed class DeviceTriageResponse
{
    [JsonPropertyName("triaged")]
    public bool Triaged { get; set; }

    [JsonPropertyName("alert_created")]
    public bool AlertCreated { get; set; }

    [JsonPropertyName("suppressed")]
    public bool Suppressed { get; set; }

    [JsonPropertyName("alert_id")]
    public string? AlertId { get; set; }

    [JsonPropertyName("category")]
    public string? Category { get; set; }

    [JsonPropertyName("severity")]
    public string? Severity { get; set; }

    [JsonPropertyName("confidence")]
    public float? Confidence { get; set; }
}
