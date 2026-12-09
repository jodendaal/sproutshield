using System;
using System.Collections.ObjectModel;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Text.Json;
using SproutShield.ChildWindows.Core.Configuration;
using SproutShield.ChildWindows.Core.ML;

namespace SproutShield.ChildWindows.Tray;

/// <summary>
/// Captures and persists debug information from the tray agent so parents can see
/// exactly what text is being analysed and why an alert was raised.
/// </summary>
public sealed class DebugLogService
{
    private readonly TraySettingsStore _settingsStore;
    private readonly string _logFilePath;
    private readonly string _feedbackFilePath;
    private readonly ObservableCollection<DebugLogEntry> _entries = new();
    private readonly HashSet<string> _seenKeys = new(StringComparer.Ordinal);
    private readonly object _lock = new();
    private HashSet<string>? _promptedText;
    private volatile bool _uniqueTextOnly = true;

    public DebugLogService(TraySettingsStore settingsStore, string? logDirectory = null)
    {
        _settingsStore = settingsStore;
        Entries = new ReadOnlyObservableCollection<DebugLogEntry>(_entries);

        var localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var directory = logDirectory ?? Path.Combine(localAppData, "SproutShield", "child-windows");
        try
        {
            Directory.CreateDirectory(directory);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            directory = SharedStoragePaths.BaseDirectory;
            Directory.CreateDirectory(directory);
        }
        _logFilePath = Path.Combine(directory, "debug.log");
        _feedbackFilePath = Path.Combine(directory, "feedback.jsonl");
    }

    public bool IsEnabled => _settingsStore.Load().DebugModeEnabled;

    public bool IsAutoLogLlmFeedbackEnabled => _settingsStore.Load().AutoLogLlmFeedbackEnabled;

    public bool UniqueTextOnly
    {
        get => _uniqueTextOnly;
        set => _uniqueTextOnly = value;
    }

    public string FeedbackFilePath => _feedbackFilePath;

    public void SetEnabled(bool enabled)
    {
        var settings = _settingsStore.Load();
        settings.DebugModeEnabled = enabled;
        _settingsStore.Save(settings);
    }

    public void SetAutoLogLlmFeedbackEnabled(bool enabled)
    {
        var settings = _settingsStore.Load();
        settings.AutoLogLlmFeedbackEnabled = enabled;
        _settingsStore.Save(settings);
    }

    public static string? MapLlmCategoryToKeeper(string? llmCategory, string? localCategory)
    {
        var localNorm = localCategory?.Trim().ToLowerInvariant() ?? string.Empty;
        var raw = llmCategory?.Trim().ToLowerInvariant().Replace(' ', '_');
        var mapped = raw switch
        {
            "grooming" => "grooming",
            "sextortion" => "sextortion",
            "self_harm" or "self-harm" => "self-harm",
            "violence" => "violence",
            "sexual" or "sexual_content" or "sexual-content" => "sexual-content",
            "scams" => "scams",
            "cyberbullying" or "bullying" => "bullying",
            "drugs" or "substance_use" or "substance-use" => "substance-use",
            "hate" or "hate_speech" or "hate-speech" => "hate-speech",
            "eating_disorders" or "eating-disorders" => "eating-disorders",
            "gambling" => "gambling",
            "graphic_content" or "graphic-content" => "graphic-content",
            "privacy_threats" or "privacy-threats" => "privacy-threats",
            "extremism" => localNorm is "violence" or "hate-speech" ? localNorm : "hate-speech",
            "other" or null or "" => LighthouseConfig.Categories.Contains(localNorm, StringComparer.OrdinalIgnoreCase) ? localNorm : null,
            _ => LighthouseConfig.Categories.FirstOrDefault(c => string.Equals(c, raw.Replace('_', '-'), StringComparison.OrdinalIgnoreCase))
                 ?? (LighthouseConfig.Categories.Contains(localNorm, StringComparer.OrdinalIgnoreCase) ? localNorm : null),
        };
        return mapped is not null && LighthouseConfig.Categories.Contains(mapped, StringComparer.OrdinalIgnoreCase)
            ? mapped
            : null;
    }

    public bool TryAutoLogLlmFeedback(
        string source,
        string text,
        string localCategory,
        string localSeverity,
        float localConfidence,
        long inferenceMs,
        bool alertCreated,
        string? llmCategory,
        string? llmSeverity,
        float? llmConfidence,
        string? alertId = null,
        string? fingerprint = null,
        string? modelProfile = null)
    {
        if (!IsAutoLogLlmFeedbackEnabled || string.IsNullOrWhiteSpace(text))
            return false;

        var localNorm = localCategory.Trim().ToLowerInvariant();
        string tag;
        string expectedCategory;
        string effectiveSeverity;

        if (!alertCreated)
        {
            tag = "false_positive";
            expectedCategory = "none";
            effectiveSeverity = string.IsNullOrWhiteSpace(localSeverity) ? "review" : localSeverity.Trim().ToLowerInvariant();
        }
        else
        {
            var mapped = MapLlmCategoryToKeeper(llmCategory, localNorm);
            if (mapped is null)
                return false;

            tag = string.Equals(mapped, localNorm, StringComparison.OrdinalIgnoreCase)
                ? "true_positive"
                : "wrong_category";
            expectedCategory = mapped;
            var normLlmSev = llmSeverity?.Trim().ToLowerInvariant();
            var normLocalSev = localSeverity.Trim().ToLowerInvariant();
            effectiveSeverity = normLlmSev is "high" or "review"
                ? normLlmSev
                : (normLocalSev is "high" or "review" ? normLocalSev : "review");
        }

        if (!FirstReviewOf(text))
            return false;

        const int previewLimit = 300;
        var preview = text.Length <= previewLimit ? text : text[..previewLimit] + "…";
        preview = preview.Replace('\r', ' ').Replace('\n', ' ').Trim();

        var entry = new DebugLogEntry
        {
            Timestamp = DateTime.Now,
            Source = source,
            ModelProfile = modelProfile,
            TextPreview = preview,
            FullText = text,
            TextLength = text.Length,
            Category = localNorm,
            Severity = effectiveSeverity,
            Confidence = llmConfidence ?? localConfidence,
            InferenceMs = inferenceMs,
            AlertSent = alertCreated,
            Details = alertCreated
                ? $"LLM triage alert created (id={alertId}); fingerprint={fingerprint}"
                : $"Suppressed by LLM triage; fingerprint={fingerprint}",
            FeedbackTag = tag,
            ExpectedCategory = expectedCategory,
            FeedbackNote = alertCreated
                ? $"auto:llm_confirmed(llm={llmCategory ?? localNorm})"
                : $"auto:llm_suppressed(llm={llmCategory ?? "low"})",
        };

        try
        {
            File.AppendAllText(_feedbackFilePath, JsonSerializer.Serialize(entry) + Environment.NewLine);
            return true;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return false;
        }
    }

    public ReadOnlyObservableCollection<DebugLogEntry> Entries { get; }

    public event Action<DebugLogEntry>? EntryAdded;
    public event Action<DebugLogEntry>? AlertForReview;

    public void Log(
        string source,
        string text,
        string? category,
        string? severity,
        float? confidence,
        long? inferenceMs,
        bool alertSent,
        string? details = null,
        string? modelProfile = null)
    {
        var logEnabled = IsEnabled;
        var review = alertSent ? AlertForReview : null;
        if (!logEnabled && review is null)
            return;

        if (_uniqueTextOnly &&
            (string.Equals(details, "No new text in rolling window", StringComparison.Ordinal) ||
             string.Equals(details, "Duplicate fingerprint", StringComparison.Ordinal) ||
             string.Equals(details, "Ignored own UI", StringComparison.Ordinal)))
        {
            return;
        }

        const int previewLimit = 300;
        var preview = text.Length <= previewLimit ? text : text[..previewLimit] + "…";
        preview = preview.Replace('\r', ' ').Replace('\n', ' ').Trim();

        var contentKey = string.IsNullOrWhiteSpace(text) ? (details ?? string.Empty) : text.Trim();
        var dedupeKey = $"{source}|{modelProfile}|{category}|{severity}|{alertSent}|{contentKey}";

        var entry = new DebugLogEntry
        {
            Timestamp = DateTime.Now,
            Source = source,
            ModelProfile = modelProfile,
            TextPreview = preview,
            FullText = text,
            TextLength = text.Length,
            Category = category,
            Severity = severity,
            Confidence = confidence,
            InferenceMs = inferenceMs,
            AlertSent = alertSent,
            Details = details,
        };

        if (review is not null && (string.IsNullOrWhiteSpace(text) || FirstReviewOf(text)))
            review(entry);
        if (!logEnabled)
            return;

        lock (_lock)
        {
            if (_uniqueTextOnly && !_seenKeys.Add(dedupeKey))
                return;

            _entries.Insert(0, entry);
            while (_entries.Count > 200)
                _entries.RemoveAt(_entries.Count - 1);
        }

        AppendToFile(entry);
        EntryAdded?.Invoke(entry);
    }

    private static string ReviewKey(string text) => Convert.ToHexString(SHA256.HashData(
        Encoding.UTF8.GetBytes(Regex.Replace(text.Trim(), @"\s+", " ").ToUpperInvariant())));

    private bool FirstReviewOf(string text)
    {
        lock (_lock)
        {
            _promptedText ??= GetLabeledEntries()
                .Select(e => ReviewKey(string.IsNullOrEmpty(e.FullText) ? e.TextPreview : e.FullText))
                .ToHashSet(StringComparer.Ordinal);
            return _promptedText.Add(ReviewKey(text));
        }
    }

    public bool TrySetFeedback(DebugLogEntry entry, string? tag, string? expectedCategory = null, string? note = null)
    {
        var previous = (entry.FeedbackTag, entry.ExpectedCategory, entry.FeedbackNote);
        entry.FeedbackTag = string.IsNullOrWhiteSpace(tag) ? null : tag.Trim();
        entry.ExpectedCategory = string.IsNullOrWhiteSpace(expectedCategory) ? null : expectedCategory.Trim();
        entry.FeedbackNote = string.IsNullOrWhiteSpace(note) ? null : note.Trim();

        try
        {
            if (!string.IsNullOrWhiteSpace(entry.FeedbackTag))
            {
                File.AppendAllText(_feedbackFilePath, JsonSerializer.Serialize(entry) + Environment.NewLine);
                lock (_lock)
                    _promptedText?.Add(ReviewKey(string.IsNullOrEmpty(entry.FullText) ? entry.TextPreview : entry.FullText));
            }
            return true;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            (entry.FeedbackTag, entry.ExpectedCategory, entry.FeedbackNote) = previous;
            System.Windows.MessageBox.Show($"Could not save feedback: {ex.Message}", "Training feedback",
                System.Windows.MessageBoxButton.OK, System.Windows.MessageBoxImage.Error);
            return false;
        }
    }

    public IReadOnlyList<DebugLogEntry> GetLabeledEntries()
    {
        var byId = new Dictionary<string, DebugLogEntry>(StringComparer.OrdinalIgnoreCase);

        try
        {
            if (File.Exists(_feedbackFilePath))
            {
                foreach (var line in File.ReadLines(_feedbackFilePath))
                {
                    if (string.IsNullOrWhiteSpace(line)) continue;
                    try
                    {
                        var item = JsonSerializer.Deserialize<DebugLogEntry>(line);
                        if (item is not null && !string.IsNullOrWhiteSpace(item.FeedbackTag))
                            byId[item.Id] = item;
                    }
                    catch
                    {
                        // skip malformed lines
                    }
                }
            }
        }
        catch
        {
            // ignore read errors
        }

        lock (_lock)
        {
            foreach (var entry in _entries)
            {
                if (!string.IsNullOrWhiteSpace(entry.FeedbackTag))
                    byId[entry.Id] = entry;
            }
        }

        return byId.Values.OrderBy(e => e.Timestamp).ToList();
    }

    public void Clear()
    {
        lock (_lock)
        {
            _entries.Clear();
            _seenKeys.Clear();
        }

        try
        {
            if (File.Exists(_logFilePath))
                File.Delete(_logFilePath);
        }
        catch
        {
            // ignore
        }
    }

    private void AppendToFile(DebugLogEntry entry)
    {
        try
        {
            var line = JsonSerializer.Serialize(entry);
            File.AppendAllText(_logFilePath, line + Environment.NewLine);
        }
        catch
        {
            // ignore
        }
    }
}
