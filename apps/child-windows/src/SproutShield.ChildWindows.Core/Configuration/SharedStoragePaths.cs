using System.Security.AccessControl;
using System.Security.Principal;
using System.Text.Json.Nodes;

namespace SproutShield.ChildWindows.Core.Configuration;

/// <summary>
/// Provides shared paths for data that must be readable/writable by both the
/// interactive tray app (running as the logged-in user) and the Windows service
/// (running as LocalSystem).
///
/// CommonApplicationData (%PROGRAMDATA%) is used instead of LocalApplicationData
/// (%LOCALAPPDATA%) because the latter is scoped to the user profile and is
/// therefore different for the service and the tray.
/// </summary>
public static class SharedStoragePaths
{
    public static string BaseDirectory
    {
        get
        {
            if (!OperatingSystem.IsWindows())
                throw new PlatformNotSupportedException("Shared storage is only supported on Windows.");

            var commonAppData = Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData);
            var path = Path.Combine(commonAppData, "SproutShield", "child-windows");
            EnsureDirectory(path);
            return path;
        }
    }

    public static string CredentialsFilePath => Path.Combine(BaseDirectory, "credentials.bin");
    public static string AlertsDatabasePath => Path.Combine(BaseDirectory, "alerts.db");
    public static string SettingsFilePath => Path.Combine(BaseDirectory, "settings.json");
    public static string BlockedSitesFilePath => Path.Combine(BaseDirectory, "blocked-sites.json");
    public static string DailyUsageFilePath => Path.Combine(BaseDirectory, "daily-usage.json");

    /// <summary>
    /// Reads the configured <c>ServerUrl</c> from the shared <c>settings.json</c>
    /// file in ProgramData, returning <see langword="null"/> if the file is missing,
    /// unreadable, malformed, or still set to the default <c>http://localhost:8000</c>.
    /// </summary>
    public static string? TryReadSharedServerUrl(string? settingsFilePath = null)
    {
        try
        {
            var path = settingsFilePath ?? SettingsFilePath;
            if (!File.Exists(path))
                return null;

            var node = JsonNode.Parse(File.ReadAllText(path));
            var url = node?["ServerUrl"]?.GetValue<string>()?.Trim();
            if (string.IsNullOrWhiteSpace(url))
                return null;

            if (string.Equals(url.TrimEnd('/'), "http://localhost:8000", StringComparison.OrdinalIgnoreCase))
                return null;

            return url;
        }
        catch
        {
            return null;
        }
    }

    /// <summary>
    /// Migrates a file from the legacy per-user LocalApplicationData location to
    /// the shared CommonApplicationData location. No action is taken if the new
    /// file already exists.
    /// </summary>
    public static void MigrateFromLocalAppData(string localAppDataFileName)
    {
        if (!OperatingSystem.IsWindows())
            return;

        var localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var oldPath = Path.Combine(localAppData, "SproutShield", "child-windows", localAppDataFileName);
        if (!File.Exists(oldPath))
            return;

        var newPath = Path.Combine(BaseDirectory, localAppDataFileName);
        if (File.Exists(newPath))
            return;

        try
        {
            File.Copy(oldPath, newPath, overwrite: false);
        }
        catch (Exception)
        {
            // Migration is best-effort; the pairing flow can recover from missing data.
        }
    }

    private static void EnsureDirectory(string path)
    {
        if (Directory.Exists(path))
            return;

        Directory.CreateDirectory(path);

        // Best-effort ACL: allow all users on the machine to read/write so that
        // both the tray (user account) and the service (LocalSystem) can access
        // the shared store. The credential file itself is protected by DPAPI.
        try
        {
#pragma warning disable CA1416 // Validate platform compatibility
            var directoryInfo = new DirectoryInfo(path);
            var security = directoryInfo.GetAccessControl();
            security.AddAccessRule(new FileSystemAccessRule(
                new SecurityIdentifier(WellKnownSidType.BuiltinUsersSid, null),
                FileSystemRights.Modify | FileSystemRights.Synchronize,
                InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
                PropagationFlags.None,
                AccessControlType.Allow));
            directoryInfo.SetAccessControl(security);
#pragma warning restore CA1416
        }
        catch
        {
            // If the caller lacks permission to change ACLs, the installer is
            // responsible for setting them. Continue so the app can still run.
        }
    }
}
