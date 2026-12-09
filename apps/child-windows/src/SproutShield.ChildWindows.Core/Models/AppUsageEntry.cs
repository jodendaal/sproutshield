namespace SproutShield.ChildWindows.Core.Models;

/// <summary>
/// A single app-usage session reported by the child agent.
/// </summary>
public sealed class AppUsageEntry
{
    public string ProcessName { get; set; } = string.Empty;
    public string? DisplayName { get; set; }
    public string? WindowTitle { get; set; }
    public DateTime StartedAt { get; set; }
    public int DurationSeconds { get; set; }
}
