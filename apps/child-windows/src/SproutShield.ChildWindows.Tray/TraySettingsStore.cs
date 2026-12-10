using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using SproutShield.ChildWindows.Core.Configuration;

namespace SproutShield.ChildWindows.Tray;

/// <summary>
/// Persistent tray app settings stored in %PROGRAMDATA%\SproutShield\child-windows\settings.json
/// so all Windows user accounts on the PC (parent admin setup and child standard account)
/// share the same ServerUrl.
/// </summary>
public sealed class TraySettingsStore
{
    private static readonly JsonSerializerOptions JsonOptions = new() { WriteIndented = true };
    private readonly string _path;
    private readonly object _cacheLock = new();
    private TraySettings? _cached;
    private DateTime _cachedWriteUtc;
    private bool _cachedExists;

    public TraySettingsStore(string path)
    {
        _path = path ?? throw new ArgumentNullException(nameof(path));
    }

    public static TraySettingsStore Default()
    {
        SharedStoragePaths.MigrateFromLocalAppData("settings.json");
        return new TraySettingsStore(SharedStoragePaths.SettingsFilePath);
    }

    public TraySettings Load()
    {
        lock (_cacheLock)
        {
            var exists = File.Exists(_path);
            var writeUtc = exists ? File.GetLastWriteTimeUtc(_path) : DateTime.MinValue;
            if (_cached is not null && exists == _cachedExists && writeUtc == _cachedWriteUtc)
                return CloneSettings(_cached);

            TraySettings loaded;
            if (!exists)
            {
                loaded = new TraySettings { ServerUrl = ReadServiceBaseUrlFallback() ?? "http://localhost:8000" };
            }
            else
            {
                try
                {
                    var json = File.ReadAllText(_path);
                    loaded = JsonSerializer.Deserialize<TraySettings>(json, JsonOptions) ?? new TraySettings();
                }
                catch
                {
                    loaded = new TraySettings();
                }
            }

            _cached = CloneSettings(loaded);
            _cachedExists = exists;
            _cachedWriteUtc = writeUtc;
            return loaded;
        }
    }

    private static TraySettings CloneSettings(TraySettings s) => new()
    {
        ServerUrl = s.ServerUrl,
        DebugModeEnabled = s.DebugModeEnabled,
        AutoLogLlmFeedbackEnabled = s.AutoLogLlmFeedbackEnabled,
        ParentPinHash = s.ParentPinHash,
    };

    private static string? ReadServiceBaseUrlFallback()
    {
        try
        {
            var path = Path.Combine(AppContext.BaseDirectory, "appsettings.json");
            if (!File.Exists(path))
                return null;
            var node = JsonNode.Parse(File.ReadAllText(path));
            var url = node?["SproutShield"]?["BaseUrl"]?.GetValue<string>();
            return string.IsNullOrWhiteSpace(url) ? null : url;
        }
        catch
        {
            return null;
        }
    }

    public void Save(TraySettings settings)
    {
        var directory = Path.GetDirectoryName(_path);
        if (!string.IsNullOrEmpty(directory))
            Directory.CreateDirectory(directory);

        var json = JsonSerializer.Serialize(settings, JsonOptions);
        lock (_cacheLock)
        {
            File.WriteAllText(_path, json);
            _cached = CloneSettings(settings);
            _cachedExists = true;
            _cachedWriteUtc = File.GetLastWriteTimeUtc(_path);
        }
    }

    public bool HasParentPin() => !string.IsNullOrWhiteSpace(Load().ParentPinHash);

    public void SetParentPin(string pin)
    {
        var settings = Load();
        settings.ParentPinHash = HashPin(pin);
        Save(settings);
    }

    public void ClearParentPin()
    {
        var settings = Load();
        settings.ParentPinHash = null;
        Save(settings);
    }

    private const string Pbkdf2Prefix = "pbkdf2$";
    private const int Pbkdf2Iterations = 120_000;
    private const int MinPbkdf2Iterations = 10_000;
    private const int SaltBytes = 16;
    private const int KeyBytes = 32;

    public bool VerifyParentPin(string pin)
    {
        var stored = Load().ParentPinHash;
        if (string.IsNullOrWhiteSpace(stored))
            return false;

        if (stored.StartsWith(Pbkdf2Prefix, StringComparison.Ordinal))
        {
            var parts = stored.Split('$');
            if (parts.Length != 4 ||
                !int.TryParse(parts[1], out var iterations) ||
                iterations < MinPbkdf2Iterations)
            {
                return false;
            }

            try
            {
                var salt = Convert.FromHexString(parts[2]);
                var expected = Convert.FromHexString(parts[3]);
                var computed = Rfc2898DeriveBytes.Pbkdf2(
                    Encoding.UTF8.GetBytes(pin.Trim()),
                    salt,
                    iterations,
                    HashAlgorithmName.SHA256,
                    expected.Length);
                return CryptographicOperations.FixedTimeEquals(computed, expected);
            }
            catch (FormatException)
            {
                return false;
            }
        }

        // Legacy static-salt SHA-256 format — verify constant-time and transparently upgrade
        try
        {
            var expectedLegacy = Convert.FromHexString(stored);
            var computedLegacy = SHA256.HashData(Encoding.UTF8.GetBytes("sproutshield-pin-v1:" + pin.Trim()));
            if (!CryptographicOperations.FixedTimeEquals(computedLegacy, expectedLegacy))
                return false;

            SetParentPin(pin);
            return true;
        }
        catch (FormatException)
        {
            return false;
        }
    }

    private static string HashPin(string pin)
    {
        var salt = RandomNumberGenerator.GetBytes(SaltBytes);
        var derived = Rfc2898DeriveBytes.Pbkdf2(
            Encoding.UTF8.GetBytes(pin.Trim()),
            salt,
            Pbkdf2Iterations,
            HashAlgorithmName.SHA256,
            KeyBytes);
        return string.Join('$', "pbkdf2", Pbkdf2Iterations.ToString(), Convert.ToHexString(salt), Convert.ToHexString(derived));
    }
}

public sealed class TraySettings
{
    public string ServerUrl { get; set; } = "http://localhost:8000";
    public bool DebugModeEnabled { get; set; }
    public bool AutoLogLlmFeedbackEnabled { get; set; }
    public string? ParentPinHash { get; set; }
}
