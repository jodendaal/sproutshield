using System;
using System.Collections.ObjectModel;
using System.IO;
using System.Text.Json;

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
    private volatile bool _uniqueTextOnly = true;

    public DebugLogService(TraySettingsStore settingsStore)
    {
        _settingsStore = settingsStore;
        Entries = new ReadOnlyObservableCollection<DebugLogEntry>(_entries);

        var localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var directory = Path.Combine(localAppData, "SproutShield", "child-windows");
        Directory.CreateDirectory(directory);
        _logFilePath = Path.Combine(directory, "debug.log");
        _feedbackFilePath = Path.Combine(directory, "feedback.jsonl");
    }

    public bool IsEnabled => _settingsStore.Load().DebugModeEnabled;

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

    public ReadOnlyObservableCollection<DebugLogEntry> Entries { get; }

    public event Action<DebugLogEntry>? EntryAdded;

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
        if (!IsEnabled)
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

    public void SetFeedback(DebugLogEntry entry, string? tag, string? expectedCategory = null, string? note = null)
    {
        entry.FeedbackTag = string.IsNullOrWhiteSpace(tag) ? null : tag.Trim();
        entry.ExpectedCategory = string.IsNullOrWhiteSpace(expectedCategory) ? null : expectedCategory.Trim();
        entry.FeedbackNote = string.IsNullOrWhiteSpace(note) ? null : note.Trim();

        if (!string.IsNullOrWhiteSpace(entry.FeedbackTag))
            AppendFeedbackToFile(entry);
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

    private void AppendFeedbackToFile(DebugLogEntry entry)
    {
        try
        {
            var line = JsonSerializer.Serialize(entry);
            File.AppendAllText(_feedbackFilePath, line + Environment.NewLine);
        }
        catch
        {
            // ignore
        }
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
