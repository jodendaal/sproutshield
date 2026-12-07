using System.Text.Json;
using SproutShield.ChildWindows.Core.Configuration;

namespace SproutShield.ChildWindows.Core.Enforcement.WebFiltering;

public sealed record BlockedSiteEntry(
    string Key,
    string DisplayDomain,
    string Reason,
    int HitCount,
    long FirstBlockedAtMs,
    long LastBlockedAtMs);

public sealed record BlockedSiteSnapshot(
    long ClearedAtMs,
    List<BlockedSiteEntry> Entries);

public interface IBlockedSiteStore
{
    BlockedSiteSnapshot Load();
    void Save(BlockedSiteSnapshot snapshot);
}

internal sealed class FileBlockedSiteStore : IBlockedSiteStore
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = false,
        PropertyNameCaseInsensitive = true,
    };

    private readonly string _filePath;
    private readonly object _fileLock = new();

    public FileBlockedSiteStore(string? filePath = null)
    {
        _filePath = filePath ?? SharedStoragePaths.BlockedSitesFilePath;
    }

    public BlockedSiteSnapshot Load()
    {
        lock (_fileLock)
        {
            if (!File.Exists(_filePath))
                return new BlockedSiteSnapshot(0, new List<BlockedSiteEntry>());

            for (var attempt = 0; attempt < 3; attempt++)
            {
                try
                {
                    using var stream = new FileStream(_filePath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
                    var snapshot = JsonSerializer.Deserialize<BlockedSiteSnapshot>(stream, JsonOptions);
                    return snapshot is null
                        ? new BlockedSiteSnapshot(0, new List<BlockedSiteEntry>())
                        : new BlockedSiteSnapshot(snapshot.ClearedAtMs, snapshot.Entries ?? new List<BlockedSiteEntry>());
                }
                catch (IOException) when (attempt < 2)
                {
                    Thread.Sleep(15);
                }
                catch
                {
                    return new BlockedSiteSnapshot(0, new List<BlockedSiteEntry>());
                }
            }

            return new BlockedSiteSnapshot(0, new List<BlockedSiteEntry>());
        }
    }

    public void Save(BlockedSiteSnapshot snapshot)
    {
        var dir = Path.GetDirectoryName(_filePath);
        if (!string.IsNullOrEmpty(dir))
            Directory.CreateDirectory(dir);

        var payload = JsonSerializer.Serialize(snapshot, JsonOptions);
        var tempPath = _filePath + "." + Guid.NewGuid().ToString("N") + ".tmp";

        lock (_fileLock)
        {
            try
            {
                File.WriteAllText(tempPath, payload);
                File.Move(tempPath, _filePath, overwrite: true);
            }
            catch
            {
                try
                {
                    if (File.Exists(tempPath))
                        File.Delete(tempPath);
                }
                catch
                {
                    // Best-effort temp cleanup
                }
            }
        }
    }
}

/// <summary>
/// Thread-safe blocked-website tracker matching Android's <c>BlockedSiteTracker</c>.
/// Groups noisy subdomains and companion CDNs onto a single service/rule domain and
/// shares the recent 24-hour feed between the LocalSystem Service and desktop My Activity UI.
/// </summary>
public sealed class BlockedSiteTracker
{
    public const long MaxAgeMs = 24L * 60L * 60_000L;
    public const int MaxEntries = 25;

    private static readonly Dictionary<string, string> CompanionCdnMap = new(StringComparer.OrdinalIgnoreCase)
    {
        ["fbcdn.net"] = "facebook.com",
        ["fbsbx.com"] = "facebook.com",
        ["cdninstagram.com"] = "instagram.com",
        ["tiktokcdn.com"] = "tiktok.com",
        ["tiktokv.com"] = "tiktok.com",
        ["byteoversea.com"] = "tiktok.com",
        ["sc-cdn.net"] = "snapchat.com",
        ["snap-dev.net"] = "snapchat.com",
        ["redd.it"] = "reddit.com",
        ["redditmedia.com"] = "reddit.com",
        ["redditstatic.com"] = "reddit.com",
        ["twimg.com"] = "x.com",
        ["rbxcdn.com"] = "roblox.com",
        ["ytimg.com"] = "youtube.com",
        ["googlevideo.com"] = "youtube.com",
        ["nflxvideo.net"] = "netflix.com",
        ["nflxso.net"] = "netflix.com",
        ["ttvnw.net"] = "twitch.tv",
    };

    private static readonly HashSet<string> TwoPartPublicSuffixPrefixes = new(StringComparer.OrdinalIgnoreCase)
    {
        "co", "com", "org", "net", "ac", "gov", "edu",
    };

    private static readonly Lazy<BlockedSiteTracker> DefaultShared = new(() =>
        new BlockedSiteTracker(new FileBlockedSiteStore()));

    private readonly IBlockedSiteStore? _store;
    private readonly Func<long> _clock;
    private readonly object _lock = new();
    private readonly Dictionary<string, BlockedSiteEntry> _entries = new(StringComparer.OrdinalIgnoreCase);
    private long _clearedAtMs;
    private long _lastDiskSyncMs;
    private Task _pendingPersist = Task.CompletedTask;

    public static BlockedSiteTracker Shared => DefaultShared.Value;

    public BlockedSiteTracker(IBlockedSiteStore? store = null, Func<long>? clock = null)
    {
        _store = store;
        _clock = clock ?? (() => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds());

        if (_store is not null)
        {
            var initial = _store.Load();
            _clearedAtMs = initial.ClearedAtMs;
            var now = _clock();
            foreach (var entry in initial.Entries
                .Where(e => !string.IsNullOrWhiteSpace(e.DisplayDomain) &&
                            e.LastBlockedAtMs >= _clearedAtMs &&
                            now - e.LastBlockedAtMs <= MaxAgeMs)
                .OrderByDescending(e => e.LastBlockedAtMs)
                .Take(MaxEntries))
            {
                _entries[entry.Key] = entry;
            }
        }
    }

    public IReadOnlyList<BlockedSiteEntry> GetEntries()
    {
        var now = _clock();
        lock (_lock)
        {
            PruneLocked(now);
            return _entries.Values
                .OrderByDescending(e => e.LastBlockedAtMs)
                .ToList();
        }
    }

    public BlockedSiteEntry? Record(string domain, string? reason)
    {
        if (string.Equals(reason, "doh_bypass_guard", StringComparison.Ordinal))
            return null;

        var displayDomain = CanonicalDisplayDomain(domain, reason);
        if (string.IsNullOrEmpty(displayDomain))
            return null;

        var cleanReason = string.IsNullOrWhiteSpace(reason) ? "blocked" : reason;
        var key = $"{displayDomain}|{cleanReason}";
        var now = _clock();

        // Throttled check in case the interactive tray cleared history since our last disk sync.
        if (_store is not null && now - Interlocked.Read(ref _lastDiskSyncMs) >= 2_000L)
        {
            Interlocked.Exchange(ref _lastDiskSyncMs, now);
            var diskSnapshot = _store.Load();
            lock (_lock)
            {
                if (diskSnapshot.ClearedAtMs > _clearedAtMs)
                {
                    _clearedAtMs = diskSnapshot.ClearedAtMs;
                    foreach (var staleKey in _entries.Where(kv => kv.Value.LastBlockedAtMs < _clearedAtMs).Select(kv => kv.Key).ToList())
                    {
                        _entries.Remove(staleKey);
                    }
                }
            }
        }

        BlockedSiteEntry result;
        BlockedSiteSnapshot snapshot;
        lock (_lock)
        {
            PruneLocked(now);
            result = _entries.TryGetValue(key, out var existing)
                ? existing with { HitCount = existing.HitCount + 1, LastBlockedAtMs = now }
                : new BlockedSiteEntry(key, displayDomain, cleanReason, 1, now, now);

            _entries[key] = result;

            if (_entries.Count > MaxEntries)
            {
                var oldestKey = _entries.Values.OrderBy(e => e.LastBlockedAtMs).FirstOrDefault()?.Key;
                if (oldestKey is not null)
                    _entries.Remove(oldestKey);
            }

            snapshot = new BlockedSiteSnapshot(
                _clearedAtMs,
                _entries.Values.OrderByDescending(e => e.LastBlockedAtMs).ToList());
        }

        PersistSnapshot(snapshot);
        return result;
    }

    public void Clear()
    {
        var now = _clock();
        BlockedSiteSnapshot snapshot;
        lock (_lock)
        {
            _clearedAtMs = now;
            _entries.Clear();
            snapshot = new BlockedSiteSnapshot(_clearedAtMs, new List<BlockedSiteEntry>());
        }

        _store?.Save(snapshot);
    }

    public static IReadOnlyList<BlockedSiteEntry> LoadFromSharedStore(long? nowMs = null)
    {
        if (!OperatingSystem.IsWindows())
            return Array.Empty<BlockedSiteEntry>();

        var store = new FileBlockedSiteStore();
        var snapshot = store.Load();
        var now = nowMs ?? DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
        return snapshot.Entries
            .Where(e => !string.IsNullOrWhiteSpace(e.DisplayDomain) &&
                        e.LastBlockedAtMs >= snapshot.ClearedAtMs &&
                        now - e.LastBlockedAtMs <= MaxAgeMs)
            .OrderByDescending(e => e.LastBlockedAtMs)
            .Take(MaxEntries)
            .ToList();
    }

    public static void ClearSharedStore()
    {
        if (!OperatingSystem.IsWindows())
            return;

        var store = new FileBlockedSiteStore();
        var now = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
        store.Save(new BlockedSiteSnapshot(now, new List<BlockedSiteEntry>()));
    }

    public static string CanonicalDisplayDomain(string? rawDomain, string? reason = null)
    {
        if (!string.IsNullOrWhiteSpace(reason) && reason.StartsWith("blocked_domain:", StringComparison.OrdinalIgnoreCase))
        {
            var ruleDomain = DomainTrie.NormalizeDomain(reason["blocked_domain:".Length..], stripWww: true);
            if (!string.IsNullOrEmpty(ruleDomain))
                return CompanionCdnMap.TryGetValue(ruleDomain, out var mappedRule) ? mappedRule : ruleDomain;
        }

        var host = DomainTrie.NormalizeDomain(rawDomain, stripWww: true);
        if (string.IsNullOrEmpty(host))
            return string.Empty;

        var root = ExtractRegistrableDomain(host);
        return CompanionCdnMap.TryGetValue(root, out var mapped) ? mapped : root;
    }

    public static string FormatReasonLabel(string? reason)
    {
        if (string.IsNullOrWhiteSpace(reason))
            return "Family policy";
        if (reason.StartsWith("blocked_domain:", StringComparison.OrdinalIgnoreCase))
            return "Blocked site rule";
        if (string.Equals(reason, "category:social_media", StringComparison.OrdinalIgnoreCase))
            return "Social media";
        if (string.Equals(reason, "category:gaming", StringComparison.OrdinalIgnoreCase))
            return "Gaming";
        if (string.Equals(reason, "category:video_streaming", StringComparison.OrdinalIgnoreCase))
            return "Video streaming";
        if (string.Equals(reason, "category:gambling", StringComparison.OrdinalIgnoreCase))
            return "Gambling";
        if (string.Equals(reason, "category:ai_companions", StringComparison.OrdinalIgnoreCase))
            return "AI companions";
        if (string.Equals(reason, "category:adult", StringComparison.OrdinalIgnoreCase))
            return "Adult content";
        if (string.Equals(reason, "category:malware_phishing", StringComparison.OrdinalIgnoreCase))
            return "Security threat";
        if (reason.StartsWith("category:", StringComparison.OrdinalIgnoreCase))
        {
            var suffix = reason["category:".Length..].Replace('_', ' ');
            return suffix.Length == 0 ? "Category filtering" : char.ToUpperInvariant(suffix[0]) + suffix[1..];
        }
        if (string.Equals(reason, "cloudflare_family", StringComparison.OrdinalIgnoreCase))
            return "Family safe DNS";
        if (string.Equals(reason, "cloudflare_malware", StringComparison.OrdinalIgnoreCase))
            return "Malware protection";

        return "Family policy";
    }

    private static string ExtractRegistrableDomain(string host)
    {
        var parts = host.Split('.', StringSplitOptions.RemoveEmptyEntries);
        if (parts.Length <= 2)
            return host;

        var tld = parts[^1];
        var sld = parts[^2];
        return tld.Length == 2 && TwoPartPublicSuffixPrefixes.Contains(sld) && parts.Length >= 3
            ? string.Join('.', parts[^3], sld, tld)
            : string.Join('.', sld, tld);
    }

    private void PruneLocked(long nowMs)
    {
        foreach (var staleKey in _entries.Where(kv => nowMs - kv.Value.LastBlockedAtMs > MaxAgeMs).Select(kv => kv.Key).ToList())
        {
            _entries.Remove(staleKey);
        }
    }

    private void PersistSnapshot(BlockedSiteSnapshot snapshot)
    {
        if (_store is null)
            return;

        lock (_lock)
        {
            _pendingPersist = _pendingPersist.ContinueWith(_ => _store.Save(snapshot), TaskScheduler.Default);
        }
    }
}
