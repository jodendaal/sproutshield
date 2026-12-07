using System.Runtime.InteropServices;
using System.Runtime.Versioning;
using Microsoft.Extensions.Logging;
using Microsoft.Win32;

namespace SproutShield.ChildWindows.Core.Enforcement.WebFiltering;

/// <summary>
/// Manages the global Windows Name Resolution Policy Table (NRPT) rule steering
/// system DNS resolution through SproutShield's local loopback DNS proxy without
/// overwriting per-adapter DHCP/static DNS settings.
/// </summary>
[SupportedOSPlatform("windows")]
public static class WindowsNrptManager
{
    public const string RuleGuid = "{7E2E9E11-8B3B-4A7C-B4A2-5D4F0C1A9001}";
    private const string DnsPolicyConfigPath = @"SYSTEM\CurrentControlSet\Services\Dnscache\Parameters\DnsPolicyConfig";
    private const uint NrptConfigGenericDnsServer = 0x00000008;

    public static bool IsActive { get; private set; }

    public static bool ApplyGlobalRule(string dnsServerIp, ILogger? logger = null)
    {
        if (!OperatingSystem.IsWindows())
            return false;

        try
        {
            using var baseKey = Registry.LocalMachine.CreateSubKey(DnsPolicyConfigPath, writable: true);
            using var ruleKey = baseKey?.CreateSubKey(RuleGuid, writable: true);
            if (ruleKey is null)
                return false;

            var currentVersion = ruleKey.GetValue("Version") as int?;
            var currentNames = ruleKey.GetValue("Name") as string[];
            var currentServers = ruleKey.GetValue("GenericDNSServers") as string;
            var currentOptions = ruleKey.GetValue("ConfigOptions") as int?;
            var currentCa = ruleKey.GetValue("IPSECCARestriction") as string;

            if (currentVersion == 2 &&
                currentNames is ["."] &&
                string.Equals(currentServers, dnsServerIp, StringComparison.OrdinalIgnoreCase) &&
                currentOptions == unchecked((int)NrptConfigGenericDnsServer) &&
                string.Equals(currentCa, string.Empty, StringComparison.Ordinal))
            {
                IsActive = true;
                return true;
            }

            ruleKey.SetValue("Version", 2, RegistryValueKind.DWord);
            ruleKey.SetValue("Name", new[] { "." }, RegistryValueKind.MultiString);
            ruleKey.SetValue("GenericDNSServers", dnsServerIp, RegistryValueKind.String);
            ruleKey.SetValue("ConfigOptions", unchecked((int)NrptConfigGenericDnsServer), RegistryValueKind.DWord);
            ruleKey.SetValue("IPSECCARestriction", string.Empty, RegistryValueKind.String);

            FlushDnsCache();
            IsActive = true;
            logger?.LogInformation("Applied global NRPT rule pointing to {DnsServer}", dnsServerIp);
            return true;
        }
        catch (Exception ex)
        {
            IsActive = false;
            logger?.LogWarning(ex, "Failed to apply global NRPT rule");
            return false;
        }
    }

    public static bool RemoveGlobalRule(ILogger? logger = null)
    {
        if (!OperatingSystem.IsWindows())
            return false;

        try
        {
            using (var readBase = Registry.LocalMachine.OpenSubKey(DnsPolicyConfigPath, writable: false))
            using (var readRule = readBase?.OpenSubKey(RuleGuid, writable: false))
            {
                if (readRule is null)
                {
                    IsActive = false;
                    return true;
                }
            }

            using var baseKey = Registry.LocalMachine.OpenSubKey(DnsPolicyConfigPath, writable: true);
            if (baseKey?.OpenSubKey(RuleGuid) is not null)
            {
                baseKey.DeleteSubKeyTree(RuleGuid, throwOnMissingSubKey: false);
                FlushDnsCache();
                logger?.LogInformation("Removed global NRPT rule");
            }
            IsActive = false;
            return true;
        }
        catch (Exception ex)
        {
            logger?.LogWarning(ex, "Failed to remove global NRPT rule");
            return false;
        }
    }

    public static void FlushDnsCache()
    {
        if (!OperatingSystem.IsWindows())
            return;

        try
        {
            DnsFlushResolverCache();
        }
        catch
        {
            // Ignore P/Invoke failure on unsupported builds
        }
    }

    [DllImport("dnsapi.dll", EntryPoint = "DnsFlushResolverCache")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool DnsFlushResolverCache();
}
