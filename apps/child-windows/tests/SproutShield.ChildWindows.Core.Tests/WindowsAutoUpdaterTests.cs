using System.ComponentModel;
using System.Diagnostics;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Configuration;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Updates;

namespace SproutShield.ChildWindows.Core.Tests;

public class WindowsAutoUpdaterTests
{
    private static readonly byte[] InstallerBytes = Encoding.UTF8.GetBytes("Test installer; never executed.");

    private static UpdateManifest Manifest() => new()
    {
        Platform = "windows",
        LatestVersion = $"0.0.0.{Guid.NewGuid():N}",
        UpdateAvailable = true,
        DownloadUrl = "https://example.test/installer.exe",
        Sha256 = Convert.ToHexString(SHA256.HashData(InstallerBytes)),
    };

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task Verified_Installer_Uses_Interactive_Elevation_Or_Silent_Service_Mode(bool interactive)
    {
        using var client = new HttpClient(new TestMessageHandler(_ => new HttpResponseMessage(HttpStatusCode.OK)
        {
            Content = new ByteArrayContent(InstallerBytes),
        }));
        ProcessStartInfo? launched = null;
        try
        {
            await WindowsAutoUpdater.DownloadAndLaunchInstallerAsync(Manifest(), interactive, client, info => launched = info);

            Assert.NotNull(launched);
            Assert.Equal(InstallerBytes, await File.ReadAllBytesAsync(launched.FileName));
            Assert.Equal(interactive, launched.UseShellExecute);
            Assert.Equal(interactive ? "runas" : string.Empty, launched.Verb);
            Assert.Equal(!interactive, launched.CreateNoWindow);
            Assert.Equal(!interactive, launched.Arguments.Contains("/VERYSILENT"));
            Assert.Contains("/NORESTART", launched.Arguments);
        }
        finally
        {
            if (launched is not null)
                File.Delete(launched.FileName);
        }
    }

    [Theory]
    [InlineData("http://example.test/installer.exe", true)]
    [InlineData("https://", true)]
    [InlineData("https://example.test/installer.exe", false)]
    public async Task Invalid_Manifest_Is_Rejected_Before_Download(string url, bool validHash)
    {
        var handler = new TestMessageHandler(_ => throw new InvalidOperationException("Must not download."));
        using var client = new HttpClient(handler);
        var manifest = Manifest();
        manifest.DownloadUrl = url;
        if (!validHash)
            manifest.Sha256 = new string('x', 64);

        await Assert.ThrowsAsync<InvalidOperationException>(() =>
            WindowsAutoUpdater.DownloadAndLaunchInstallerAsync(manifest, true, client, _ => Assert.Fail("Must not launch.")));
        Assert.Empty(handler.Requests);
    }

    [Fact]
    public async Task Checksum_Mismatch_Deletes_Download_And_Does_Not_Launch()
    {
        using var client = new HttpClient(new TestMessageHandler(_ => new HttpResponseMessage(HttpStatusCode.OK)
        {
            Content = new StringContent("Corrupted download"),
        }));
        var manifest = Manifest();

        var error = await Assert.ThrowsAsync<InvalidOperationException>(() =>
            WindowsAutoUpdater.DownloadAndLaunchInstallerAsync(manifest, true, client, _ => Assert.Fail("Must not launch.")));

        Assert.Contains("checksum mismatch", error.Message);
        Assert.Empty(Directory.GetFiles(Path.GetTempPath(), $"sproutshield-update-{manifest.LatestVersion}-*.exe"));
    }

    [Fact]
    public async Task Declined_Elevation_Is_Reported_And_Download_Is_Cleaned_Up()
    {
        using var client = new HttpClient(new TestMessageHandler(_ => new HttpResponseMessage(HttpStatusCode.OK)
        {
            Content = new ByteArrayContent(InstallerBytes),
        }));
        ProcessStartInfo? attempted = null;

        var error = await Assert.ThrowsAsync<Win32Exception>(() =>
            WindowsAutoUpdater.DownloadAndLaunchInstallerAsync(Manifest(), true, client, info =>
            {
                attempted = info;
                throw new Win32Exception(1223);
            }));

        Assert.Equal(1223, error.NativeErrorCode);
        Assert.NotNull(attempted);
        Assert.False(File.Exists(attempted.FileName));
    }

    [Theory]
    [InlineData("off", 0)]
    [InlineData("required_only", 1)]
    public async Task Automatic_Update_Policy_Still_Skips_Optional_Updates(string mode, int requests)
    {
        var handler = new TestMessageHandler(_ => new HttpResponseMessage(HttpStatusCode.OK)
        {
            Content = new StringContent(JsonSerializer.Serialize(Manifest())),
        });
        using var httpClient = new HttpClient(handler);
        var api = new SproutShieldApiClient(httpClient, Options.Create(new AgentSettings()), NullLogger<SproutShieldApiClient>.Instance);

        Assert.False(await WindowsAutoUpdater.CheckAndApplyAsync(api, mode));
        Assert.Equal(requests, handler.Requests.Count);
    }
}
