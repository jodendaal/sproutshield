using System.Text.Json.Serialization;

namespace SproutShield.ChildWindows.Core.Models;

/// <summary>
/// Protective DNS, SafeSearch, category, and anti-bypass configuration synced from the server.
/// </summary>
public sealed class WebFilteringSettings
{
    [JsonPropertyName("enabled")]
    public bool Enabled { get; set; } = true;

    [JsonPropertyName("dns_profile")]
    public string DnsProfile { get; set; } = "family"; // "off" | "malware" | "family" | "clean"

    [JsonPropertyName("blocked_categories")]
    public List<string> BlockedCategories { get; set; } = new() { "adult", "malware_phishing", "gambling" };

    [JsonPropertyName("safesearch_enabled")]
    public bool SafesearchEnabled { get; set; } = true;

    [JsonPropertyName("youtube_restricted_mode")]
    public string YoutubeRestrictedMode { get; set; } = "off"; // "off" | "moderate" | "strict"

    [JsonPropertyName("block_doh_bypass")]
    public bool BlockDohBypass { get; set; } = true;

    [JsonPropertyName("friendly_block_alerts")]
    public bool FriendlyBlockAlerts { get; set; } = true;

    [JsonPropertyName("local_dns_server")]
    public string? LocalDnsServer { get; set; }
}
