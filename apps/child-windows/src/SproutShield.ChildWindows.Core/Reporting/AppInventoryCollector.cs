using System.Diagnostics;
using Microsoft.Win32;
using SproutShield.ChildWindows.Core.Enforcement;
using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.Reporting;

/// <summary>
/// Collects the set of applications present on a child Windows device.
/// </summary>
public interface IAppInventoryCollector
{
    Task<IReadOnlyList<AppInventoryItem>> CollectAsync(CancellationToken cancellationToken = default);
}

/// <summary>
/// Windows-specific collector that reads installed applications from the registry
/// and currently running interactive processes.
/// </summary>
public sealed class WindowsAppInventoryCollector : IAppInventoryCollector
{
    public Task<IReadOnlyList<AppInventoryItem>> CollectAsync(CancellationToken cancellationToken = default)
    {
        if (!OperatingSystem.IsWindows())
            return Task.FromResult<IReadOnlyList<AppInventoryItem>>(Array.Empty<AppInventoryItem>());

        var items = new Dictionary<string, AppInventoryItem>(StringComparer.OrdinalIgnoreCase);

        foreach (var item in CollectInstalledApps())
        {
            cancellationToken.ThrowIfCancellationRequested();
            items[item.Identifier] = item;
        }

        foreach (var item in CollectRunningApps())
        {
            cancellationToken.ThrowIfCancellationRequested();
            // Prefer the installed entry for the same identifier because it has a
            // friendlier display name; keep running apps that are not installed.
            if (!items.ContainsKey(item.Identifier))
                items[item.Identifier] = item;
        }

        return Task.FromResult<IReadOnlyList<AppInventoryItem>>(items.Values.ToList());
    }

    private static List<AppInventoryItem> CollectInstalledApps()
    {
        var items = new List<AppInventoryItem>();
        var baseKeyNames = new[]
        {
            @"Software\Microsoft\Windows\CurrentVersion\Uninstall",
            @"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
        };

        foreach (var baseKeyName in baseKeyNames)
        {
            using var baseKey = Registry.LocalMachine.OpenSubKey(baseKeyName);
            if (baseKey is null)
                continue;

            foreach (var subKeyName in baseKey.GetSubKeyNames())
            {
                using var subKey = baseKey.OpenSubKey(subKeyName);
                if (subKey is null)
                    continue;

                var displayName = subKey.GetValue("DisplayName") as string;
                var installLocation = subKey.GetValue("InstallLocation") as string;
                var uninstallString = subKey.GetValue("UninstallString") as string;
                var displayIcon = subKey.GetValue("DisplayIcon") as string;

                if (string.IsNullOrWhiteSpace(displayName))
                    continue;

                if (string.IsNullOrWhiteSpace(installLocation) && string.IsNullOrWhiteSpace(uninstallString))
                    continue;

                var identifier = TryResolveExecutableIdentifier(displayName, installLocation, displayIcon);
                if (string.IsNullOrWhiteSpace(identifier))
                    continue;

                items.Add(new AppInventoryItem
                {
                    Identifier = identifier,
                    DisplayName = displayName.Trim(),
                    Platform = "windows",
                    Source = "installed",
                });
            }
        }

        return items;
    }

    private static string? TryResolveExecutableIdentifier(string displayName, string? installLocation, string? displayIcon)
    {
        if (!string.IsNullOrWhiteSpace(displayIcon))
        {
            var iconPath = StripIconIndex(displayIcon);
            if (string.Equals(Path.GetExtension(iconPath), ".exe", StringComparison.OrdinalIgnoreCase))
            {
                return AppTargetMatcher.NormalizeProcessName(Path.GetFileName(iconPath));
            }
        }

        if (!string.IsNullOrWhiteSpace(installLocation) && Directory.Exists(installLocation))
        {
            var executable = TryFindMainExecutable(installLocation, displayName);
            if (!string.IsNullOrWhiteSpace(executable))
                return AppTargetMatcher.NormalizeProcessName(Path.GetFileName(executable));
        }

        // Last resort: derive a stable identifier from the display name so the
        // inventory is still useful even when the executable cannot be located.
        return SlugifyDisplayName(displayName);
    }

    private static string StripIconIndex(string displayIcon)
    {
        var commaIndex = displayIcon.IndexOf(',');
        return commaIndex >= 0 ? displayIcon[..commaIndex].Trim() : displayIcon.Trim();
    }

    private static string? TryFindMainExecutable(string directory, string displayName)
    {
        try
        {
            var executables = Directory.EnumerateFiles(directory, "*.exe", SearchOption.TopDirectoryOnly).ToList();
            if (executables.Count == 0)
                return null;

            if (executables.Count == 1)
                return executables[0];

            var normalizedDisplay = displayName.ToLowerInvariant();
            var match = executables.FirstOrDefault(e =>
            {
                var name = Path.GetFileNameWithoutExtension(e).ToLowerInvariant();
                return normalizedDisplay.Contains(name) || name.Contains(normalizedDisplay);
            });

            if (!string.IsNullOrWhiteSpace(match))
                return match;

            // Prefer the shortest name; helpers and updaters tend to have longer names.
            return executables.OrderBy(e => Path.GetFileNameWithoutExtension(e).Length).First();
        }
        catch
        {
            return null;
        }
    }

    private static string? SlugifyDisplayName(string displayName)
    {
        var slug = string.Concat(displayName.ToLowerInvariant()
            .Where(c => char.IsLetterOrDigit(c) || c == ' '))
            .Trim();

        if (string.IsNullOrWhiteSpace(slug))
            return null;

        return slug.Replace(' ', '-');
    }

    private static List<AppInventoryItem> CollectRunningApps()
    {
        var items = new List<AppInventoryItem>();

        foreach (var process in Process.GetProcesses())
        {
            try
            {
                var name = AppTargetMatcher.NormalizeProcessName(process.ProcessName);
                if (string.IsNullOrWhiteSpace(name))
                    continue;

                if (AppTargetMatcher.IsProtectedSystemProcess(name))
                    continue;

                if (process.SessionId == 0)
                    continue;

                if (process.MainWindowHandle == IntPtr.Zero)
                    continue;

                var displayName = GetProcessDisplayName(process) ?? name;

                items.Add(new AppInventoryItem
                {
                    Identifier = name,
                    DisplayName = displayName,
                    Platform = "windows",
                    Source = "running",
                });
            }
            catch
            {
                // Ignore individual process errors.
            }
            finally
            {
                process.Dispose();
            }
        }

        return items;
    }

    private static string? GetProcessDisplayName(Process process)
    {
        try
        {
            var fileInfo = process.MainModule?.FileVersionInfo;
            if (!string.IsNullOrWhiteSpace(fileInfo?.FileDescription))
                return fileInfo.FileDescription;

            if (!string.IsNullOrWhiteSpace(fileInfo?.ProductName))
                return fileInfo.ProductName;
        }
        catch
        {
            // MainModule access can be restricted; fall back to the process name.
        }

        return null;
    }
}
