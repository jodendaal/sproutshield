using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.Extensions.Logging;

namespace SproutShield.ChildWindows.Core.Security;

/// <summary>
/// Credential store that protects the pairing blob with Windows DPAPI at the local-machine
/// scope and persists it to the local application data folder.
///
/// Local-machine scope lets both the tray app (running as the logged-in child) and the
/// service (running as LocalSystem) decrypt the same credential file, which avoids
/// re-pairing after service reinstalls.
/// </summary>
public sealed class DpapiCredentialStore : ICredentialStore
{
    private readonly string _filePath;
    private readonly ILogger<DpapiCredentialStore>? _logger;
    private readonly object _cacheLock = new();
    private CredentialSet? _cached;
    private DateTime _cachedWriteUtc;
    private bool _cachedExists;

    public DpapiCredentialStore(string filePath, ILogger<DpapiCredentialStore>? logger = null)
    {
        _filePath = filePath ?? throw new ArgumentNullException(nameof(filePath));
        _logger = logger;
    }

    public bool IsAvailable => OperatingSystem.IsWindows();

    public async Task SaveAsync(CredentialSet credentials, CancellationToken cancellationToken = default)
    {
        if (!IsAvailable)
            throw new PlatformNotSupportedException("DPAPI is only available on Windows.");

        var json = JsonSerializer.Serialize(credentials);
        var bytes = Encoding.UTF8.GetBytes(json);

#pragma warning disable CA1416 // Validate platform compatibility
        var encrypted = ProtectedData.Protect(bytes, null, DataProtectionScope.LocalMachine);
#pragma warning restore CA1416

        var dir = Path.GetDirectoryName(_filePath)!;
        Directory.CreateDirectory(dir);
        var tmpPath = $"{_filePath}.{Guid.NewGuid():N}.tmp";
        await File.WriteAllBytesAsync(tmpPath, encrypted, cancellationToken);
        File.Move(tmpPath, _filePath, overwrite: true);
        lock (_cacheLock)
        {
            _cached = credentials;
            _cachedExists = true;
            _cachedWriteUtc = File.GetLastWriteTimeUtc(_filePath);
        }
    }

    public Task<CredentialSet?> LoadAsync(CancellationToken cancellationToken = default)
    {
        if (!IsAvailable)
            throw new PlatformNotSupportedException("DPAPI is only available on Windows.");

        lock (_cacheLock)
        {
            var exists = File.Exists(_filePath);
            var writeUtc = exists ? File.GetLastWriteTimeUtc(_filePath) : DateTime.MinValue;
            if (exists == _cachedExists && writeUtc == _cachedWriteUtc)
                return Task.FromResult(_cached);
            if (!exists)
            {
                _cached = null;
                _cachedExists = false;
                _cachedWriteUtc = DateTime.MinValue;
                return Task.FromResult<CredentialSet?>(null);
            }
        }

        return Task.Run(() =>
        {
            for (var attempt = 0; attempt < 3; attempt++)
            {
                try
                {
                    var writeUtc = File.GetLastWriteTimeUtc(_filePath);
                    var encrypted = File.ReadAllBytes(_filePath);
#pragma warning disable CA1416 // Validate platform compatibility
                    var decrypted = ProtectedData.Unprotect(encrypted, null, DataProtectionScope.LocalMachine);
#pragma warning restore CA1416
                    var json = Encoding.UTF8.GetString(decrypted);
                    var parsed = JsonSerializer.Deserialize<CredentialSet>(json);
                    lock (_cacheLock)
                    {
                        _cached = parsed;
                        _cachedExists = true;
                        _cachedWriteUtc = writeUtc;
                    }
                    return parsed;
                }
                catch (IOException) when (attempt < 2)
                {
                    Thread.Sleep(25);
                }
                catch (Exception ex)
                {
                    _logger?.LogError(ex, "Failed to load or decrypt stored credentials.");
                    return null;
                }
            }
            return null;
        }, cancellationToken);
    }

    public Task ClearAsync(CancellationToken cancellationToken = default)
    {
        if (!IsAvailable)
            throw new PlatformNotSupportedException("DPAPI is only available on Windows.");

        lock (_cacheLock)
        {
            _cached = null;
            _cachedExists = false;
            _cachedWriteUtc = DateTime.MinValue;
        }

        if (File.Exists(_filePath))
            File.Delete(_filePath);

        return Task.CompletedTask;
    }
}
