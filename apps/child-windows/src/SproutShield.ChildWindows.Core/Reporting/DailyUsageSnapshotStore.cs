using System.Text.Json;
using SproutShield.ChildWindows.Core.Configuration;

namespace SproutShield.ChildWindows.Core.Reporting;

public sealed class DailyUsageSnapshot
{
    public string Date { get; set; } = string.Empty;
    public int TotalSeconds { get; set; }
    public Dictionary<string, int> AppSeconds { get; set; } = new(StringComparer.OrdinalIgnoreCase);
}

/// <summary>
/// Persists a lightweight local-day screen-time tally shared between the interactive
/// Tray usage tracker and the LocalSystem Windows Service for daily limit enforcement.
/// </summary>
public static class DailyUsageSnapshotStore
{
    private static readonly object FileLock = new();
    private static readonly JsonSerializerOptions JsonOptions = new() { WriteIndented = false };

    public static DailyUsageSnapshot ReadForDate(string localDate, string? customPath = null)
    {
        var path = customPath ?? (OperatingSystem.IsWindows() ? SharedStoragePaths.DailyUsageFilePath : null);
        if (string.IsNullOrWhiteSpace(path))
            return new DailyUsageSnapshot { Date = localDate };

        lock (FileLock)
        {
            return ReadUnlocked(path, localDate);
        }
    }

    public static DailyUsageSnapshot RecordDelta(
        DateTime localNow,
        string processName,
        int deltaSeconds,
        string? customPath = null)
    {
        var localDate = localNow.ToString("yyyy-MM-dd");
        var path = customPath ?? (OperatingSystem.IsWindows() ? SharedStoragePaths.DailyUsageFilePath : null);
        if (string.IsNullOrWhiteSpace(path) || deltaSeconds <= 0)
            return new DailyUsageSnapshot { Date = localDate };

        var normalized = NormalizeProcessKey(processName);
        lock (FileLock)
        {
            var snapshot = ReadUnlocked(path, localDate);
            snapshot.TotalSeconds += deltaSeconds;
            if (!string.IsNullOrWhiteSpace(normalized))
            {
                snapshot.AppSeconds.TryGetValue(normalized, out var existing);
                snapshot.AppSeconds[normalized] = existing + deltaSeconds;
            }
            WriteUnlocked(path, snapshot);
            return snapshot;
        }
    }

    private static DailyUsageSnapshot ReadUnlocked(string path, string localDate)
    {
        try
        {
            if (!File.Exists(path))
                return new DailyUsageSnapshot { Date = localDate };

            var json = File.ReadAllText(path);
            var parsed = JsonSerializer.Deserialize<DailyUsageSnapshot>(json);
            if (parsed is null || !string.Equals(parsed.Date, localDate, StringComparison.Ordinal))
                return new DailyUsageSnapshot { Date = localDate };

            // Ensure case-insensitive dictionary after JSON deserialization.
            var normalizedMap = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
            foreach (var (key, value) in parsed.AppSeconds)
            {
                if (!string.IsNullOrWhiteSpace(key) && value > 0)
                    normalizedMap[key] = value;
            }
            parsed.AppSeconds = normalizedMap;
            return parsed;
        }
        catch
        {
            return new DailyUsageSnapshot { Date = localDate };
        }
    }

    private static void WriteUnlocked(string path, DailyUsageSnapshot snapshot)
    {
        try
        {
            var dir = Path.GetDirectoryName(path);
            if (!string.IsNullOrEmpty(dir))
                Directory.CreateDirectory(dir);

            var tmp = $"{path}.{Guid.NewGuid():N}.tmp";
            File.WriteAllText(tmp, JsonSerializer.Serialize(snapshot, JsonOptions));
            File.Move(tmp, path, overwrite: true);
        }
        catch
        {
            // Best-effort persistence; enforcement continues cleanly if file is locked.
        }
    }

    private static string NormalizeProcessKey(string processName)
    {
        var trimmed = (processName ?? string.Empty).Trim();
        return trimmed.EndsWith(".exe", StringComparison.OrdinalIgnoreCase)
            ? trimmed[..^4]
            : trimmed;
    }
}
