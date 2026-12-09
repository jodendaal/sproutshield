namespace SproutShield.ChildWindows.Core.Enforcement;

/// <summary>
/// Cross-platform app target matcher and Windows critical-process guard.
/// </summary>
public static class AppTargetMatcher
{
    private static readonly Dictionary<string, string[]> AliasExecutables = new(StringComparer.OrdinalIgnoreCase)
    {
        ["discord"] = new[] { "discord", "com.discord" },
        ["com.discord"] = new[] { "discord" },
        ["youtube"] = new[] { "youtube", "com.google.android.youtube" },
        ["com.google.android.youtube"] = new[] { "youtube" },
        ["tiktok"] = new[] { "tiktok", "com.zhiliaoapp.musically" },
        ["com.zhiliaoapp.musically"] = new[] { "tiktok" },
        ["roblox"] = new[] { "roblox", "robloxplayerbeta", "robloxplayerlauncher", "robloxstudiobeta", "windows10universal", "com.roblox.client" },
        ["com.roblox.client"] = new[] { "roblox", "robloxplayerbeta", "robloxplayerlauncher" },
        ["minecraft"] = new[] { "minecraft", "minecraft.windows", "minecraftlauncher", "javaw", "com.mojang.minecraftpe" },
        ["com.mojang.minecraftpe"] = new[] { "minecraft", "minecraft.windows", "minecraftlauncher", "javaw" },
        ["fortnite"] = new[] { "fortnite", "fortniteclient-win64-shipping", "fortniteclient-win64-shipping_eac_eos", "fortnitelauncher", "com.epicgames.fortnite" },
        ["epicgames"] = new[] { "epicgameslauncher", "fortniteclient-win64-shipping" },
        ["steam"] = new[] { "steam", "steamwebhelper" },
        ["instagram"] = new[] { "instagram", "com.instagram.android" },
        ["com.instagram.android"] = new[] { "instagram" },
        ["snapchat"] = new[] { "snapchat", "com.snapchat.android" },
        ["com.snapchat.android"] = new[] { "snapchat" },
        ["whatsapp"] = new[] { "whatsapp", "com.whatsapp" },
        ["telegram"] = new[] { "telegram", "org.telegram.messenger" },
        ["netflix"] = new[] { "netflix", "com.netflix.mediaclient" },
        ["twitch"] = new[] { "twitch", "tv.twitch.android.app" },
        ["chrome"] = new[] { "chrome", "com.android.chrome" },
        ["msedge"] = new[] { "msedge", "com.microsoft.emmx" },
        ["firefox"] = new[] { "firefox", "org.mozilla.firefox" },
        ["spotify"] = new[] { "spotify", "com.spotify.music" },
    };

    private static readonly HashSet<string> ProtectedSystemProcesses = new(StringComparer.OrdinalIgnoreCase)
    {
        "system",
        "idle",
        "registry",
        "smss",
        "csrss",
        "wininit",
        "services",
        "lsass",
        "lsm",
        "svchost",
        "winlogon",
        "dwm",
        "explorer",
        "sihost",
        "taskhostw",
        "runtimebroker",
        "searchhost",
        "startmenuexperiencehost",
        "shellexperiencehost",
        "textinputhost",
        "ctfmon",
        "conhost",
        "dllhost",
        "audiodg",
        "spoolsv",
        "fontdrvhost",
        "taskmgr",
        "consent",
        "wlanext",
        "smartscreen",
        "securityhealthservice",
        "securityhealthsystray",
        "msmpeng",
        "applicationframehost",
        "sproutshield.childwindows.service",
        "sproutshield.childwindows.tray",
    };

    public static string NormalizeProcessName(string? name)
    {
        if (string.IsNullOrWhiteSpace(name))
            return string.Empty;

        var trimmed = name.Trim();
        return trimmed.EndsWith(".exe", StringComparison.OrdinalIgnoreCase)
            ? trimmed[..^4]
            : trimmed;
    }

    public static bool IsProtectedSystemProcess(string? processName)
    {
        var normalized = NormalizeProcessName(processName);
        if (string.IsNullOrEmpty(normalized))
            return true;

        return ProtectedSystemProcesses.Contains(normalized)
            || normalized.StartsWith("sproutshield.", StringComparison.OrdinalIgnoreCase);
    }

    public static bool Matches(string? target, string? processName)
    {
        var normTarget = NormalizeProcessName(target);
        var normProc = NormalizeProcessName(processName);
        if (string.IsNullOrEmpty(normTarget) || string.IsNullOrEmpty(normProc))
            return false;

        if (string.Equals(normTarget, normProc, StringComparison.OrdinalIgnoreCase))
            return true;

        if (AliasExecutables.TryGetValue(normTarget, out var aliases))
        {
            foreach (var alias in aliases)
            {
                if (string.Equals(alias, normProc, StringComparison.OrdinalIgnoreCase))
                    return true;
            }
        }

        return false;
    }

    private static readonly Dictionary<string, string> FriendlyDisplayNames = new(StringComparer.OrdinalIgnoreCase)
    {
        ["discord"] = "Discord",
        ["youtube"] = "YouTube",
        ["tiktok"] = "TikTok",
        ["roblox"] = "Roblox",
        ["robloxplayerbeta"] = "Roblox",
        ["robloxplayerlauncher"] = "Roblox",
        ["robloxstudiobeta"] = "Roblox Studio",
        ["minecraft"] = "Minecraft",
        ["minecraft.windows"] = "Minecraft",
        ["minecraftlauncher"] = "Minecraft",
        ["fortnite"] = "Fortnite",
        ["fortniteclient-win64-shipping"] = "Fortnite",
        ["fortniteclient-win64-shipping_eac_eos"] = "Fortnite",
        ["fortnitelauncher"] = "Fortnite",
        ["epicgameslauncher"] = "Epic Games Launcher",
        ["steam"] = "Steam",
        ["steamwebhelper"] = "Steam",
        ["instagram"] = "Instagram",
        ["snapchat"] = "Snapchat",
        ["whatsapp"] = "WhatsApp",
        ["telegram"] = "Telegram",
        ["netflix"] = "Netflix",
        ["twitch"] = "Twitch",
        ["chrome"] = "Google Chrome",
        ["msedge"] = "Microsoft Edge",
        ["firefox"] = "Firefox",
        ["spotify"] = "Spotify",
    };

    /// <summary>
    /// Formats a Windows process name into a human-friendly app label for user-facing notices.
    /// </summary>
    public static string FormatDisplayName(string? processName)
    {
        var normalized = NormalizeProcessName(processName);
        if (string.IsNullOrEmpty(normalized))
            return "This app";

        if (FriendlyDisplayNames.TryGetValue(normalized, out var friendly))
            return friendly;

        // Capitalize first letter if all-lowercase (e.g., "notepad" -> "Notepad").
        if (normalized.Length > 1 && char.IsLower(normalized[0]) && normalized.All(c => !char.IsUpper(c)))
            return char.ToUpperInvariant(normalized[0]) + normalized[1..];

        return normalized;
    }
}
