using System.Text.Json.Serialization;

namespace SproutShield.ChildWindows.Core.Models;

public sealed class CategoryRiskSetting
{
    [JsonPropertyName("enabled")]
    public bool Enabled { get; set; } = true;

    [JsonPropertyName("threshold")]
    public float? Threshold { get; set; }
}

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

    [JsonPropertyName("category_settings")]
    public Dictionary<string, CategoryRiskSetting> CategorySettings { get; set; } = new(StringComparer.OrdinalIgnoreCase);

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

    public static string NormalizeCategoryKey(string? category) =>
        (category ?? string.Empty).Trim().ToLowerInvariant().Replace('_', '-');

    public bool IsCategoryEnabled(string? category)
    {
        var key = NormalizeCategoryKey(category);
        if (string.IsNullOrEmpty(key) || CategorySettings is null)
            return true;

        foreach (var (k, setting) in CategorySettings)
        {
            if (string.Equals(NormalizeCategoryKey(k), key, StringComparison.OrdinalIgnoreCase))
                return setting?.Enabled ?? true;
        }
        return true;
    }

    public float GetEffectiveThreshold(string? category)
    {
        var key = NormalizeCategoryKey(category);
        if (!string.IsNullOrEmpty(key) && CategorySettings is not null)
        {
            foreach (var (k, setting) in CategorySettings)
            {
                if (string.Equals(NormalizeCategoryKey(k), key, StringComparison.OrdinalIgnoreCase) &&
                    setting?.Threshold is { } custom)
                {
                    return Math.Clamp(custom, 0f, 1f);
                }
            }
        }
        return Math.Clamp(RiskThreshold, 0f, 1f);
    }

    public float GetMinPreScreenThreshold()
    {
        float min = Math.Clamp(RiskThreshold, 0f, 1f);
        if (LlmAnalysisEnabled)
            min = Math.Min(min, Math.Clamp(LlmPreThreshold, 0f, 1f));

        if (CategorySettings is not null)
        {
            foreach (var setting in CategorySettings.Values)
            {
                if (setting is not null && setting.Enabled && setting.Threshold is { } custom)
                    min = Math.Min(min, Math.Clamp(custom, 0f, 1f));
            }
        }
        return min;
    }
}
