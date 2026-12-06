using System.Text;
using System.Text.RegularExpressions;

namespace SproutShield.ChildWindows.Core.ML;

/// <summary>
/// Filters out browser/OS UI chrome, URLs, timestamps, and benign boilerplate lines
/// before on-device risk classification to reduce false positives on Windows desktops.
/// </summary>
public static partial class ScreenTextSanitizer
{
    private const int MinMeaningfulChars = 8;

    private static readonly string[] BenignUiPhrases =
    {
        "verify your email",
        "accept all cookies",
        "manage preferences",
        "cookie settings",
        "cookie policy",
        "privacy policy",
        "terms of service",
        "sign in to your",
        "forgot your password",
        "reset your password",
        "subscribe to our newsletter",
        "free shipping on orders",
        "file edit selection view",
        "file edit view help",
        "object reference not set to an instance",
        "search settings downloads history bookmarks",
        "upgrade your friends! gift them awesome chat perks with nitro",
    };

    private static readonly HashSet<string> ExactUiLines = new(StringComparer.OrdinalIgnoreCase)
    {
        "add reaction",
        "edit",
        "forward",
        "more",
        "reply",
        "send gif",
        "send a message",
        "pinned messages",
    };

    public static string Clean(string rawText)
    {
        if (string.IsNullOrWhiteSpace(rawText))
            return string.Empty;

        var keptLines = new List<string>();
        foreach (var rawLine in rawText.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries))
        {
            var line = rawLine.Replace('\uFEFF', ' ');
            line = UrlRegex().Replace(line, " ");
            line = TimestampRegex().Replace(line, " ");
            line = MultiSpaceRegex().Replace(line, " ").Trim();

            if (line.Length < 3)
                continue;

            if (ExactUiLines.Contains(line) || IsBenignUiLine(line))
                continue;

            keptLines.Add(line);
        }

        if (keptLines.Count == 0)
            return string.Empty;

        var combined = string.Join('\n', keptLines);
        if (combined.Length < MinMeaningfulChars)
            return string.Empty;

        // Require at least 2 alphanumeric tokens so isolated labels/icons aren't scored.
        var wordCount = WordRegex().Matches(combined).Count;
        if (wordCount < 2)
            return string.Empty;

        return combined;
    }

    private static bool IsBenignUiLine(string line)
    {
        var lower = line.ToLowerInvariant();
        foreach (var phrase in BenignUiPhrases)
        {
            if (lower.Contains(phrase, StringComparison.Ordinal))
                return true;
        }

        return false;
    }

    [GeneratedRegex(@"https?://\S+|www\.\S+", RegexOptions.IgnoreCase)]
    private static partial Regex UrlRegex();

    [GeneratedRegex(@"\b\d{1,2}:\d{2}(?::\d{2})?(?:\s?[ap]m)?\b", RegexOptions.IgnoreCase)]
    private static partial Regex TimestampRegex();

    [GeneratedRegex(@"\s+")]
    private static partial Regex MultiSpaceRegex();

    [GeneratedRegex(@"[a-zA-Z0-9]{2,}")]
    private static partial Regex WordRegex();
}
