using System.Runtime.Versioning;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Extensions.Logging;
using Microsoft.Win32;

namespace SproutShield.ChildWindows.Core.Enforcement.WebFiltering;

/// <summary>
/// Configures HKLM browser policies (Chrome/Edge/Brave) and Firefox enterprise policies.json
/// to disable browser-internal DNS-over-HTTPS so all browser traffic honours the local OS resolver.
/// Cleanly reverts its own entries when disabled or uninstalled.
/// </summary>
[SupportedOSPlatform("windows")]
public static class BrowserDohPolicyManager
{
    private static readonly string[] ChromiumPolicyPaths =
    {
        @"SOFTWARE\Policies\Google\Chrome",
        @"SOFTWARE\Policies\Microsoft\Edge",
        @"SOFTWARE\Policies\BraveSoftware\Brave",
    };

    private const string PolicyValueName = "DnsOverHttpsMode";
    private const string PolicyValueOff = "off";

    public static bool IsDohPolicyApplied { get; private set; }

    public static bool EnsureDohDisabled(ILogger? logger = null)
    {
        if (!OperatingSystem.IsWindows())
            return false;

        var anyApplied = false;
        foreach (var path in ChromiumPolicyPaths)
        {
            try
            {
                using var key = Registry.LocalMachine.CreateSubKey(path, writable: true);
                if (key is null)
                    continue;
                var current = key.GetValue(PolicyValueName) as string;
                if (!string.Equals(current, PolicyValueOff, StringComparison.Ordinal))
                {
                    key.SetValue(PolicyValueName, PolicyValueOff, RegistryValueKind.String);
                    logger?.LogInformation(@"Configured HKLM\{Path}\{Name}=off", path, PolicyValueName);
                }
                anyApplied = true;
            }
            catch (Exception ex)
            {
                logger?.LogWarning(ex, @"Failed writing HKLM\{Path}", path);
            }
        }

        foreach (var firefoxDir in GetInstalledFirefoxDirectories())
        {
            try
            {
                ApplyFirefoxPolicy(firefoxDir, disableDoh: true, logger);
                anyApplied = true;
            }
            catch (Exception ex)
            {
                logger?.LogWarning(ex, "Failed updating Firefox policies.json in {Dir}", firefoxDir);
            }
        }

        IsDohPolicyApplied = anyApplied;
        return anyApplied;
    }

    public static void ClearDohPolicies(ILogger? logger = null)
    {
        if (!OperatingSystem.IsWindows())
            return;

        foreach (var path in ChromiumPolicyPaths)
        {
            try
            {
                using var key = Registry.LocalMachine.OpenSubKey(path, writable: true);
                if (key?.GetValue(PolicyValueName) is string current &&
                    string.Equals(current, PolicyValueOff, StringComparison.Ordinal))
                {
                    key.DeleteValue(PolicyValueName, throwOnMissingValue: false);
                    logger?.LogInformation(@"Removed HKLM\{Path}\{Name}", path, PolicyValueName);
                }
            }
            catch (Exception ex)
            {
                logger?.LogWarning(ex, @"Failed clearing HKLM\{Path}", path);
            }
        }

        foreach (var firefoxDir in GetInstalledFirefoxDirectories())
        {
            try
            {
                ApplyFirefoxPolicy(firefoxDir, disableDoh: false, logger);
            }
            catch (Exception ex)
            {
                logger?.LogWarning(ex, "Failed clearing Firefox policies.json in {Dir}", firefoxDir);
            }
        }

        IsDohPolicyApplied = false;
    }

    internal static void ApplyFirefoxPolicy(string firefoxInstallDir, bool disableDoh, ILogger? logger = null)
    {
        var distributionDir = Path.Combine(firefoxInstallDir, "distribution");
        var policiesPath = Path.Combine(distributionDir, "policies.json");

        JsonObject root;
        if (File.Exists(policiesPath))
        {
            try
            {
                root = JsonNode.Parse(File.ReadAllText(policiesPath)) as JsonObject ?? new JsonObject();
            }
            catch
            {
                root = new JsonObject();
            }
        }
        else
        {
            if (!disableDoh)
                return;
            root = new JsonObject();
        }

        var policiesObj = root["policies"] as JsonObject ?? new JsonObject();
        root["policies"] = policiesObj;

        if (disableDoh)
        {
            if (policiesObj["DNSOverHTTPS"] is JsonObject existingDoh &&
                existingDoh["Enabled"]?.GetValue<bool>() == false &&
                existingDoh["Locked"]?.GetValue<bool>() == true)
            {
                return;
            }

            policiesObj["DNSOverHTTPS"] = new JsonObject
            {
                ["Enabled"] = false,
                ["Locked"] = true,
            };
            Directory.CreateDirectory(distributionDir);
            var json = root.ToJsonString(new JsonSerializerOptions { WriteIndented = true });
            File.WriteAllText(policiesPath, json);
            logger?.LogInformation("Updated Firefox DNSOverHTTPS policy in {Path}", policiesPath);
        }
        else
        {
            if (policiesObj.Remove("DNSOverHTTPS"))
            {
                if (policiesObj.Count == 0 && root.Count == 1)
                {
                    File.Delete(policiesPath);
                }
                else
                {
                    var json = root.ToJsonString(new JsonSerializerOptions { WriteIndented = true });
                    File.WriteAllText(policiesPath, json);
                }
                logger?.LogInformation("Removed Firefox DNSOverHTTPS policy from {Path}", policiesPath);
            }
        }
    }

    private static IEnumerable<string> GetInstalledFirefoxDirectories()
    {
        var candidates = new[]
        {
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Mozilla Firefox"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), "Mozilla Firefox"),
        };
        return candidates.Where(d => !string.IsNullOrEmpty(d) && Directory.Exists(d)).Distinct(StringComparer.OrdinalIgnoreCase);
    }
}
