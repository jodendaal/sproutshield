namespace SproutShield.ChildWindows.Core.Configuration;

/// <summary>
/// Resolves a writable user-data folder for Microsoft Edge WebView2.
///
/// When running normally as the logged-in child user, prefers
/// <c>%LOCALAPPDATA%\SproutShield\WebView2</c>. When elevated (for example,
/// if an administrator launched the tray app via over-the-shoulder UAC on a
/// standard child account), skips <c>%LOCALAPPDATA%</c> so WebView2 never
/// attempts to access the admin's profile directory from the child's session.
/// </summary>
public static class WebViewDataDirectoryResolver
{
    public static string? ResolveForCurrentProcess(bool isElevated)
    {
        string? localAppData = null;
        string? sharedBaseDir = null;
        string? tempDir = null;

        try { localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData); } catch { }
        try { sharedBaseDir = SharedStoragePaths.BaseDirectory; } catch { }
        try { tempDir = Path.GetTempPath(); } catch { }

        return Resolve(isElevated, localAppData, sharedBaseDir, tempDir, Environment.UserName);
    }

    public static string? Resolve(
        bool isElevated,
        string? localAppData,
        string? sharedBaseDir,
        string? tempDir,
        string? userName = null)
    {
        var safeUser = SanitizeSegment(userName, "user");
        var candidates = new List<string>();

        if (!isElevated && !string.IsNullOrWhiteSpace(localAppData))
        {
            candidates.Add(Path.Combine(localAppData, "SproutShield", "WebView2"));
        }

        var sharedLeaf = isElevated ? "elevated" : safeUser;
        if (!string.IsNullOrWhiteSpace(sharedBaseDir))
        {
            candidates.Add(Path.Combine(sharedBaseDir, "WebView2", sharedLeaf));
        }

        if (!string.IsNullOrWhiteSpace(tempDir))
        {
            candidates.Add(Path.Combine(tempDir, "SproutShield", "WebView2", sharedLeaf));
        }

        foreach (var candidate in candidates)
        {
            if (IsDirectoryWritable(candidate))
                return candidate;
        }

        return null;
    }

    private static string SanitizeSegment(string? value, string fallback)
    {
        if (string.IsNullOrWhiteSpace(value))
            return fallback;

        var invalid = Path.GetInvalidFileNameChars();
        var cleaned = new string(value.Trim().Where(c => !invalid.Contains(c)).ToArray());
        return string.IsNullOrWhiteSpace(cleaned) ? fallback : cleaned;
    }

    private static bool IsDirectoryWritable(string path)
    {
        try
        {
            Directory.CreateDirectory(path);
            var probe = Path.Combine(path, $".write-test-{Guid.NewGuid():N}");
            using (File.Create(probe)) { }
            File.Delete(probe);
            return true;
        }
        catch
        {
            return false;
        }
    }
}
