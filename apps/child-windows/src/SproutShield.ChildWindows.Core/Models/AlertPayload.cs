using System.Text.Json.Serialization;

namespace SproutShield.ChildWindows.Core.Models;

/// <summary>
/// Payload for POST /api/v1/devices/{id}/alerts.
/// </summary>
public sealed class AlertPayload
{
    [JsonPropertyName("category")]
    public string Category { get; set; } = string.Empty;

    [JsonPropertyName("severity")]
    public string Severity { get; set; } = "medium";

    [JsonPropertyName("summary")]
    public string Summary { get; set; } = string.Empty;

    [JsonPropertyName("details")]
    public string? Details { get; set; }

    [JsonPropertyName("confidence")]
    public float? Confidence { get; set; }

    /// <summary>
    /// App or process that produced the content (e.g. "Discord", "Chrome").
    /// </summary>
    [JsonPropertyName("source")]
    public string? Source { get; set; }

    /// <summary>
    /// Optional domain associated with the content, if known.
    /// </summary>
    [JsonPropertyName("domain")]
    public string? Domain { get; set; }

    /// <summary>
    /// Content fingerprint used for deduplication.
    /// </summary>
    [JsonPropertyName("fingerprint")]
    public string? Fingerprint { get; set; }

    /// <summary>
    /// The raw text that triggered the alert. When present and LLM is enabled,
    /// the alert is sent to /triage first so it can be LLM-reviewed.
    /// </summary>
    [JsonPropertyName("feedback_text")]
    public string? FeedbackText { get; set; }

    /// <summary>
    /// In-memory flag set when the caller already attempted /triage for this payload
    /// in the current cycle so AlertReporter does not immediately call /triage a second time.
    /// </summary>
    [JsonIgnore]
    public bool TriageAlreadyAttempted { get; set; }
}
