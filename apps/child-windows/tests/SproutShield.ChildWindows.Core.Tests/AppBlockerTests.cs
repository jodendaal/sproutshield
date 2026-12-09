using System.IO.Pipes;
using System.Text;
using System.Text.Json;
using Microsoft.Extensions.Logging.Abstractions;
using SproutShield.ChildWindows.Core.Enforcement;
using SproutShield.ChildWindows.Core.Enforcement.WebFiltering;
using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.Tests;

public class AppBlockerTests
{
    [Fact]
    public void Enforce_Throws_On_NonWindows()
    {
        if (OperatingSystem.IsWindows())
            return;

        var blocker = new ProcessAppBlocker(NullLogger<ProcessAppBlocker>.Instance);
        Assert.Throws<PlatformNotSupportedException>(() => blocker.Enforce(new List<AppRule>()));
    }

    [Fact]
    public void IsAvailable_Matches_Platform()
    {
        var blocker = new ProcessAppBlocker(NullLogger<ProcessAppBlocker>.Instance);
        Assert.Equal(OperatingSystem.IsWindows(), blocker.IsAvailable);
    }

    [Theory]
    [InlineData("discord", "Discord")]
    [InlineData("Discord.exe", "Discord")]
    [InlineData("RobloxPlayerBeta", "Roblox")]
    [InlineData("FortniteClient-Win64-Shipping", "Fortnite")]
    [InlineData("msedge", "Microsoft Edge")]
    [InlineData("steamwebhelper", "Steam")]
    [InlineData("notepad", "Notepad")]
    [InlineData("", "This app")]
    public void FormatDisplayName_MapsKnownExecutablesAndCapitalizesFallback(string input, string expected)
    {
        Assert.Equal(expected, AppTargetMatcher.FormatDisplayName(input));
    }

    [Fact]
    public void NotifyAppBlocked_DeduplicatesWithinCooldownPerApp()
    {
        var now = new DateTimeOffset(2026, 12, 9, 12, 0, 0, TimeSpan.Zero);
        var sent = new List<(string App, string? Reason)>();
        var blocker = new ProcessAppBlocker(
            NullLogger<ProcessAppBlocker>.Instance,
            onAppBlocked: (app, reason) => sent.Add((app, reason)),
            utcNow: () => now);

        // Two Roblox helper processes killed at once -> only one notice
        Assert.True(blocker.NotifyAppBlocked("RobloxPlayerBeta", "blocked_app"));
        Assert.False(blocker.NotifyAppBlocked("RobloxPlayerLauncher", "blocked_app"));

        // Different app is not suppressed
        Assert.True(blocker.NotifyAppBlocked("discord", "schedule:Homework"));

        // After cooldown elapses, Roblox notifies again
        now = now.AddSeconds(6);
        Assert.True(blocker.NotifyAppBlocked("RobloxPlayerBeta", "blocked_app"));

        Assert.Equal(3, sent.Count);
        Assert.Equal(("Roblox", "blocked_app"), sent[0]);
        Assert.Equal(("Discord", "schedule:Homework"), sent[1]);
        Assert.Equal(("Roblox", "blocked_app"), sent[2]);
    }

    [Fact]
    public async Task LocalTrayPipe_AppBlockNotice_RoundTripsOverNamedPipe()
    {
        if (!OperatingSystem.IsWindows())
            return;

        var pipeName = $"SproutShield.Test.AppBlockNotice.{Guid.NewGuid():N}";
        using var server = LocalTrayPipe.CreateServerStream(pipeName, maxNumberOfServerInstances: 1);

        var readTask = Task.Run(async () =>
        {
            await server.WaitForConnectionAsync();
            using var reader = new StreamReader(server, Encoding.UTF8);
            return await reader.ReadLineAsync();
        });

        var sent = await LocalTrayPipe.TrySendAppBlockNoticeToPipeAsync(
            pipeName,
            "Discord",
            "blocked_app",
            NullLogger.Instance);

        Assert.True(sent);
        var line = await readTask;
        Assert.NotNull(line);

        var msg = JsonSerializer.Deserialize<AppBlockNoticeMessage>(line!);
        Assert.NotNull(msg);
        Assert.Equal("Discord", msg!.AppName);
        Assert.Equal("blocked_app", msg.Reason);
    }

    [Fact]
    public async Task LocalTrayPipe_ServicePolicySync_RoundTripsOverNamedPipe()
    {
        if (!OperatingSystem.IsWindows())
            return;

        var pipeName = $"SproutShield.Test.ServiceSyncPolicy.{Guid.NewGuid():N}";
        using var server = LocalTrayPipe.CreateServiceServerStream(pipeName, maxNumberOfServerInstances: 1);

        var readTask = Task.Run(async () =>
        {
            await server.WaitForConnectionAsync();
            using var reader = new StreamReader(server, Encoding.UTF8);
            return await reader.ReadLineAsync();
        });

        var sent = await LocalTrayPipe.TryRequestServicePolicySyncToPipeAsync(pipeName, NullLogger.Instance);

        Assert.True(sent);
        var line = await readTask;
        Assert.Equal("sync", line);
    }
}
