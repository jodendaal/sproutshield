using System.Text.Json.Serialization;

namespace SproutShield.ChildWindows.Core.Models;

/// <summary>
/// A single application reported for the device app inventory.
/// </summary>
public sealed class AppInventoryItem
{
    [JsonPropertyName("identifier")]
    public string Identifier { get; set; } = string.Empty;

    [JsonPropertyName("display_name")]
    public string DisplayName { get; set; } = string.Empty;

    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "windows";

    [JsonPropertyName("source")]
    public string Source { get; set; } = "installed";

    [JsonPropertyName("category")]
    public string? Category { get; set; }
}

/// <summary>
/// Request body for POST /api/v1/devices/{id}/app-inventory.
/// </summary>
public sealed class AppInventoryPayload
{
    [JsonPropertyName("items")]
    public List<AppInventoryItem> Items { get; set; } = new();

    [JsonPropertyName("replace_all")]
    public bool ReplaceAll { get; set; } = true;
}
