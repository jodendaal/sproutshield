using System.Diagnostics;
using System.Security.Cryptography;
using Microsoft.Extensions.Logging;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.Updates;

/// <summary>
/// Checks for newer SproutShield Windows releases, verifies SHA-256 checksums,
/// and invokes Inno Setup silently from the service or with administrator approval
/// for a manual update from the tray app.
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

        try
        {
            await DownloadAndLaunchInstallerAsync(manifest, interactive: false, logger, cancellationToken);
            return true;
        }
        catch (Exception ex)
        {
            logger?.LogWarning(ex, "Windows auto-update to v{Version} failed.", manifest.LatestVersion);
            return false;
        }
    }

    public static Task DownloadAndLaunchInstallerAsync(
        UpdateManifest manifest,
        bool interactive = true,
        ILogger? logger = null,
        CancellationToken cancellationToken = default) =>
        DownloadAndLaunchInstallerAsync(manifest, interactive, DownloadClient, startInfo =>
        {
            using var process = Process.Start(startInfo)
                ?? throw new InvalidOperationException("The update installer could not be started.");
        }, logger, cancellationToken);

    internal static async Task DownloadAndLaunchInstallerAsync(
        UpdateManifest manifest,
        bool interactive,
        HttpClient downloadClient,
        Action<ProcessStartInfo> launchInstaller,
        ILogger? logger = null,
        CancellationToken cancellationToken = default)
    {
        if (!OperatingSystem.IsWindows())
            throw new PlatformNotSupportedException("The Windows installer requires Windows.");

        if (!Uri.TryCreate(manifest.DownloadUrl, UriKind.Absolute, out var downloadUri) ||
            downloadUri.Scheme != Uri.UriSchemeHttps)
            throw new InvalidOperationException("Refusing to update without a valid HTTPS download URL.");

        var expectedHash = manifest.Sha256?.Trim();
        if (expectedHash is null || expectedHash.Length != 64 || !expectedHash.All(Uri.IsHexDigit))
            throw new InvalidOperationException("Refusing to update without a valid SHA-256 checksum.");

        var safeVersion = new string(manifest.LatestVersion.Where(c => char.IsLetterOrDigit(c) || c == '.').ToArray());
        if (string.IsNullOrWhiteSpace(safeVersion))
            safeVersion = "latest";

        // Manual and service-triggered downloads must not overwrite one another.
        var tempInstaller = Path.Combine(Path.GetTempPath(), $"sproutshield-update-{safeVersion}-{Guid.NewGuid():N}.exe");
        try
        {
            logger?.LogInformation("Downloading SproutShield v{Version} from {Url}...", manifest.LatestVersion, manifest.DownloadUrl);
            using (var resp = await downloadClient.GetAsync(downloadUri, HttpCompletionOption.ResponseHeadersRead, cancellationToken))
            {
                resp.EnsureSuccessStatusCode();
                await using var fs = File.Create(tempInstaller);
                await resp.Content.CopyToAsync(fs, cancellationToken);
            }

            // Verify SHA-256 before executing anything with administrator privileges.
            string actualHash;
            await using (var fs = File.OpenRead(tempInstaller))
            {
                var hashBytes = await SHA256.HashDataAsync(fs, cancellationToken);
                actualHash = Convert.ToHexString(hashBytes).ToLowerInvariant();
            }

            if (!string.Equals(actualHash, expectedHash, StringComparison.OrdinalIgnoreCase))
            {
                logger?.LogError("SHA-256 mismatch for v{Version}: expected {Expected}, got {Actual}. Aborting update.",
                    manifest.LatestVersion, expectedHash, actualHash);
                throw new InvalidOperationException("SHA-256 checksum mismatch. The update was not installed.");
            }

            cancellationToken.ThrowIfCancellationRequested();
            logger?.LogInformation("SHA-256 verified for v{Version}. Launching installer (interactive: {Interactive})...", manifest.LatestVersion, interactive);
            launchInstaller(new ProcessStartInfo
            {
                FileName = tempInstaller,
                Arguments = interactive
                    ? "/NORESTART /CLOSEAPPLICATIONS"
                    : "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS",
                UseShellExecute = interactive,
                Verb = interactive ? "runas" : string.Empty,
                CreateNoWindow = !interactive,
            });
        }
        catch
        {
            TryDelete(tempInstaller);
            throw;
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
