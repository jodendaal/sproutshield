using System.Text.Json.Serialization;

namespace SproutShield.ChildWindows.Core.Models;

/// <summary>
/// On-device ML / screen-text analysis settings.
/// These defaults are conservative to protect battery.
/// </summary>
public sealed class MlSettings
{
    [JsonPropertyName("screen_text_analysis_enabled")]
    public bool ScreenTextAnalysisEnabled { get; set; } = true;

    [JsonPropertyName("scan_mode")]
    public string ScanMode { get; set; } = "all"; // "all" or "selected"

    [JsonPropertyName("scan_packages")]
    public List<string> ScanPackages { get; set; } = new();

    [JsonPropertyName("scan_interval_seconds")]
    public int ScanIntervalSeconds { get; set; } = 5;

    [JsonPropertyName("max_text_length")]
    public int MaxTextLength { get; set; } = 2000;

    [JsonPropertyName("pause_on_low_battery")]
    public bool PauseOnLowBattery { get; set; } = true;

    [JsonPropertyName("pause_when_screen_off")]
    public bool PauseWhenScreenOff { get; set; } = true;

    [JsonPropertyName("risk_threshold")]
    public float RiskThreshold { get; set; } = 0.8f;

    [JsonPropertyName("show_scam_warning_banner")]
    public bool ShowScamWarningBanner { get; set; } = false;

    [JsonPropertyName("llm_analysis_enabled")]
    public bool LlmAnalysisEnabled { get; set; } = false;

    [JsonPropertyName("llm_mode")]
    public string LlmMode { get; set; } = "escalate";

    [JsonPropertyName("llm_pre_threshold")]
    public float LlmPreThreshold { get; set; } = 0.5f;

    [JsonPropertyName("llm_include_screenshot")]
    public bool LlmIncludeScreenshot { get; set; } = false;

    [JsonPropertyName("llm_suppress_false_positives")]
    public bool LlmSuppressFalsePositives { get; set; } = true;

    [JsonPropertyName("llm_cooldown_seconds")]
    public int LlmCooldownSeconds { get; set; } = 30;

    [JsonPropertyName("auto_update_mode")]
    public string AutoUpdateMode { get; set; } = "all";

    [JsonPropertyName("ml_model")]
    public string MlModel { get; set; } = "keeper_v1";
}
