using System.Text.Json.Serialization;

namespace SproutShield.ChildWindows.Core.Models;

/// <summary>
/// Device protection telemetry attached to periodic check-ins.
/// </summary>
public sealed class ProtectionStatus
{
    [JsonPropertyName("web_shield")]
    public string WebShield { get; set; } = "unknown";

    [JsonPropertyName("accessibility")]
    public string Accessibility { get; set; } = "unknown";

    [JsonPropertyName("private_dns_conflict")]
    public bool PrivateDnsConflict { get; set; }

    [JsonPropertyName("private_dns_mode")]
    public string? PrivateDnsMode { get; set; }

    [JsonPropertyName("always_on_vpn")]
    public bool AlwaysOnVpn { get; set; }

    [JsonPropertyName("browser_doh_locked")]
    public bool BrowserDohLocked { get; set; }

    [JsonPropertyName("nrpt_active")]
    public bool NrptActive { get; set; }

    [JsonPropertyName("parent_pin_set")]
    public bool ParentPinSet { get; set; }
}

public sealed class CheckInRequest
{
    [JsonPropertyName("protection_status")]
    public ProtectionStatus? ProtectionStatus { get; set; }
}
