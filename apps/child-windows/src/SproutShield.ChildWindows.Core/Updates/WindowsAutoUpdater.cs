using System.Diagnostics;
using System.Security.Cryptography;
using Microsoft.Extensions.Logging;
using SproutShield.ChildWindows.Core.Api;

namespace SproutShield.ChildWindows.Core.Updates;

/// <summary>
/// Checks for newer SproutShield Windows releases, verifies SHA-256 checksums,
/// and invokes the Inno Setup installer silently when permitted by device policy.
/// Runs inside the LocalSystem Windows Service.
/// </summary>
public static class WindowsAutoUpdater
{
    private static readonly HttpClient DownloadClient = new()
    {
        Timeout = TimeSpan.FromMinutes(5),
    };

    public static async Task<bool> CheckAndApplyAsync(
        ISproutShieldApiClient apiClient,
        string autoUpdateMode,
        ILogger? logger = null,
        CancellationToken cancellationToken = default)
    {
        if (!OperatingSystem.IsWindows())
            return false;

        var mode = (autoUpdateMode ?? "all").Trim().ToLowerInvariant();
        if (mode == "off")
            return false;

        var manifest = await apiClient.GetLatestUpdateAsync(
            "windows",
            SproutShieldApiClient.ClientVersion,
            cancellationToken);

        if (manifest is null || !manifest.UpdateAvailable)
            return false;

        if (mode == "required_only" && !manifest.Required)
        {
            logger?.LogInformation("Optional update v{Version} available, skipping (auto_update_mode=required_only).", manifest.LatestVersion);
            return false;
        }

        if (string.IsNullOrWhiteSpace(manifest.DownloadUrl) ||
            !manifest.DownloadUrl.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
        {
            logger?.LogWarning("Refusing to auto-update without an HTTPS download URL.");
            return false;
        }

        if (string.IsNullOrWhiteSpace(manifest.Sha256) || manifest.Sha256.Trim().Length != 64)
        {
            logger?.LogWarning("Refusing to auto-update v{Version} without a valid SHA-256 checksum.", manifest.LatestVersion);
            return false;
        }

        var safeVersion = new string(manifest.LatestVersion.Where(c => char.IsLetterOrDigit(c) || c == '.').ToArray());
        if (string.IsNullOrWhiteSpace(safeVersion))
            safeVersion = "latest";

        var tempInstaller = Path.Combine(Path.GetTempPath(), $"sproutshield-update-{safeVersion}.exe");
        try
        {
            logger?.LogInformation("Downloading SproutShield v{Version} from {Url}...", manifest.LatestVersion, manifest.DownloadUrl);
            using (var resp = await DownloadClient.GetAsync(manifest.DownloadUrl, HttpCompletionOption.ResponseHeadersRead, cancellationToken))
            {
                resp.EnsureSuccessStatusCode();
                await using var fs = File.Create(tempInstaller);
                await resp.Content.CopyToAsync(fs, cancellationToken);
            }

            // Verify SHA-256 before executing anything as LocalSystem.
            string actualHash;
            await using (var fs = File.OpenRead(tempInstaller))
            {
                var hashBytes = await SHA256.HashDataAsync(fs, cancellationToken);
                actualHash = Convert.ToHexString(hashBytes).ToLowerInvariant();
            }

            var expectedHash = manifest.Sha256.Trim().ToLowerInvariant();
            if (!string.Equals(actualHash, expectedHash, StringComparison.Ordinal))
            {
                logger?.LogError(
                    "SHA-256 mismatch for v{Version}: expected {Expected}, got {Actual}. Aborting auto-update.",
                    manifest.LatestVersion,
                    expectedHash,
                    actualHash);
                TryDelete(tempInstaller);
                return false;
            }

            logger?.LogInformation("SHA-256 verified for v{Version}. Launching silent installer...", manifest.LatestVersion);
            Process.Start(new ProcessStartInfo
            {
                FileName = tempInstaller,
                Arguments = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS",
                UseShellExecute = false,
                CreateNoWindow = true,
            });
            return true;
        }
        catch (Exception ex)
        {
            logger?.LogWarning(ex, "Windows auto-update to v{Version} failed.", manifest.LatestVersion);
            TryDelete(tempInstaller);
            return false;
        }
    }

    private static void TryDelete(string path)
    {
        try
        {
            if (File.Exists(path))
                File.Delete(path);
        }
        catch
        {
            // Ignore cleanup failure.
        }
    }
}
