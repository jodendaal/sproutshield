using System.IO.Pipes;
using System.Net;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Text.Json;
using Microsoft.Extensions.Logging.Abstractions;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Configuration;
using SproutShield.ChildWindows.Core.Enforcement.WebFiltering;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Reporting;

namespace SproutShield.ChildWindows.Core.Tests;

public class LocalDnsFilteringTests
{
    private sealed class FakeUpstreamResolver : IDnsUpstreamResolver
    {
        public readonly List<(string Profile, string QName, ushort QType, string? LocalDnsServer)> Calls = new();
        public bool SimulateLocalDnsResult { get; set; }
        public IPAddress? ReturnedIpOverride { get; set; }

        public Task<byte[]?> ResolveAsync(byte[] queryPacket, string profile, CancellationToken cancellationToken = default)
        {
            DnsWireCodec.TryParseQuestion(queryPacket, out var q);
            Calls.Add((profile, q.QName, q.QType, null));
            var ip = ReturnedIpOverride ?? (q.QType == DnsWireCodec.TypeAaaa
                ? IPAddress.Parse("2001:db8::1")
                : IPAddress.Parse("93.184.216.34"));
            return Task.FromResult<byte[]?>(DnsWireCodec.BuildAddressResponse(queryPacket, q, new[] { ip }, 120));
        }

        public Task<UpstreamDnsResponse?> ResolveWithSourceAsync(
            byte[] queryPacket,
            string profile,
            string? localDnsServer,
            CancellationToken cancellationToken = default)
        {
            DnsWireCodec.TryParseQuestion(queryPacket, out var q);
            Calls.Add((profile, q.QName, q.QType, localDnsServer));
            var ip = ReturnedIpOverride ?? (q.QType == DnsWireCodec.TypeAaaa
                ? IPAddress.Parse("2001:db8::1")
                : IPAddress.Parse("93.184.216.34"));
            var pkt = DnsWireCodec.BuildAddressResponse(queryPacket, q, new[] { ip }, 120);
            return Task.FromResult<UpstreamDnsResponse?>(new UpstreamDnsResponse(pkt, FromLocalDns: SimulateLocalDnsResult && !string.IsNullOrWhiteSpace(localDnsServer)));
        }

        public Task<IReadOnlyList<IPAddress>> ResolveTargetAddressesAsync(
            string targetHost,
            ushort qtype,
            string profile,
            CancellationToken cancellationToken = default)
        {
            Calls.Add((profile, targetHost, qtype, null));
            IReadOnlyList<IPAddress> ips = qtype == DnsWireCodec.TypeAaaa
                ? new[] { IPAddress.Parse("2001:4860:4802:32::78") }
                : new[] { IPAddress.Parse("216.239.38.120") };
            return Task.FromResult(ips);
        }

        public void Dispose()
        {
        }
    }

    [Fact]
    public void DomainTrie_Matches_Exact_And_Subdomains_Without_False_Sibling_Match()
    {
        var trie = new DomainTrie();
        trie.Add("https://www.Example.com/path");

        Assert.True(trie.Matches("example.com"));
        Assert.True(trie.Matches("www.example.com."));
        Assert.True(trie.Matches("cdn.sub.example.com"));
        Assert.False(trie.Matches("notexample.com"));
        Assert.False(trie.Matches("example.org"));
    }

    [Fact]
    public void Evaluator_Honours_Strict_Precedence_And_SafeSearch_Https_Suppression()
    {
        var policy = new Policy
        {
            WebRules =
            {
                new WebRule { Host = "reddit.com", Action = "block" },
                new WebRule { Host = "docs.reddit.com", Action = "allow" },
            },
            WebFiltering = new WebFilteringSettings
            {
                Enabled = true,
                DnsProfile = "family",
                BlockedCategories = new() { "gaming", "social_media" },
                SafesearchEnabled = true,
                YoutubeRestrictedMode = "moderate",
                BlockDohBypass = true,
            },
        };

        var evaluator = DnsPolicyEvaluator.Compile(policy);

        Assert.Equal(DnsDecisionKind.BypassUpstream, evaluator.Evaluate("connectivitycheck.gstatic.com", DnsWireCodec.TypeA).Kind);
        Assert.Equal(DnsDecisionKind.BypassUpstream, evaluator.Evaluate("printer.local", DnsWireCodec.TypeA).Kind);
        Assert.Equal(DnsDecisionKind.BlockNxDomain, evaluator.Evaluate("use-application-dns.net", DnsWireCodec.TypeA).Kind);
        Assert.Equal(DnsDecisionKind.AllowClean, evaluator.Evaluate("docs.reddit.com", DnsWireCodec.TypeA).Kind);
        Assert.Equal(DnsDecisionKind.BlockNxDomain, evaluator.Evaluate("old.reddit.com", DnsWireCodec.TypeA).Kind);
        Assert.Equal(DnsDecisionKind.BlockNxDomain, evaluator.Evaluate("www.roblox.com", DnsWireCodec.TypeA).Kind);

        var googleA = evaluator.Evaluate("www.google.com", DnsWireCodec.TypeA);
        Assert.Equal(DnsDecisionKind.SafeSearchRewrite, googleA.Kind);
        Assert.Equal("forcesafesearch.google.com", googleA.TargetCname);

        var googleHttps = evaluator.Evaluate("www.google.com", DnsWireCodec.TypeHttps);
        Assert.Equal(DnsDecisionKind.BlockHttpsNoData, googleHttps.Kind);

        var yt = evaluator.Evaluate("www.youtube.com", DnsWireCodec.TypeA);
        Assert.Equal(DnsDecisionKind.SafeSearchRewrite, yt.Kind);
        Assert.Equal("restrictmoderate.youtube.com", yt.TargetCname);

        var normal = evaluator.Evaluate("wikipedia.org", DnsWireCodec.TypeA);
        Assert.Equal(DnsDecisionKind.ForwardProtective, normal.Kind);
        Assert.Equal("family", normal.DnsProfile);
    }

    [Fact]
    public async Task LocalDnsProxyWebBlocker_Processes_Wire_Queries_End_To_End()
    {
        var upstream = new FakeUpstreamResolver();
        using var blocker = new LocalDnsProxyWebBlocker(upstream, NullLogger<LocalDnsProxyWebBlocker>.Instance);

        var policy = new Policy
        {
            Version = 2,
            WebRules =
            {
                new WebRule { Host = "blocked-site.test", Action = "block" },
                new WebRule { Host = "bbc.co.uk", Action = "allow" },
            },
            WebFiltering = new WebFilteringSettings
            {
                Enabled = true,
                DnsProfile = "family",
                SafesearchEnabled = true,
                BlockDohBypass = true,
                FriendlyBlockAlerts = false,
            },
        };

        // Update internal evaluator cleanly (on Windows ApplyPolicy also touches registry if enabled; test evaluator via Reflection or disabled ApplyRules)
        blocker.GetType()
            .GetField("_evaluator", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance)!
            .SetValue(blocker, DnsPolicyEvaluator.Compile(policy));

        // 1. Blocked domain -> NXDOMAIN (RCODE=3) without touching upstream
        var blockedQuery = DnsWireCodec.BuildEncodedQuery("sub.blocked-site.test", DnsWireCodec.TypeA, transactionId: 0x4242);
        var blockedReply = await blocker.HandleDnsPacketAsync(blockedQuery);
        Assert.Equal((byte)0x42, blockedReply[0]);
        Assert.Equal((byte)0x42, blockedReply[1]);
        Assert.Equal(3, blockedReply[3] & 0x0F); // NXDOMAIN
        Assert.Empty(upstream.Calls);

        // 2. Explicit allow -> clean Cloudflare upstream
        var allowQuery = DnsWireCodec.BuildEncodedQuery("news.bbc.co.uk", DnsWireCodec.TypeA, transactionId: 0x1111);
        var allowReply = await blocker.HandleDnsPacketAsync(allowQuery);
        Assert.Equal(0, allowReply[3] & 0x0F);
        Assert.Single(upstream.Calls);
        Assert.Equal("clean", upstream.Calls[0].Profile);

        // 3. SafeSearch rewrite -> resolved VIP + HTTPS NODATA
        var searchQuery = DnsWireCodec.BuildEncodedQuery("www.google.com", DnsWireCodec.TypeA);
        var searchReply = await blocker.HandleDnsPacketAsync(searchQuery);
        var ips = DnsWireCodec.ExtractAnswerAddresses(searchReply, out _);
        Assert.Contains(IPAddress.Parse("216.239.38.120"), ips);

        var httpsQuery = DnsWireCodec.BuildEncodedQuery("www.google.com", DnsWireCodec.TypeHttps);
        var httpsReply = await blocker.HandleDnsPacketAsync(httpsQuery);
        Assert.Equal(0, httpsReply[3] & 0x0F);
        Assert.Empty(DnsWireCodec.ExtractAnswerAddresses(httpsReply, out _));
    }

    [Fact]
    public void BrowserDohPolicyManager_Updates_And_Cleans_Firefox_Policy_Json()
    {
        if (!OperatingSystem.IsWindows())
            return;

        var tempDir = Path.Combine(Path.GetTempPath(), "sproutshield-ff-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(tempDir);
        try
        {
            var distDir = Path.Combine(tempDir, "distribution");
            Directory.CreateDirectory(distDir);
            var jsonPath = Path.Combine(distDir, "policies.json");
            File.WriteAllText(jsonPath, """{"policies":{"DisableTelemetry":true}}""");

            BrowserDohPolicyManager.ApplyFirefoxPolicy(tempDir, disableDoh: true);
            var enabledText = File.ReadAllText(jsonPath);
            Assert.Contains("DNSOverHTTPS", enabledText);
            Assert.Contains("DisableTelemetry", enabledText);

            BrowserDohPolicyManager.ApplyFirefoxPolicy(tempDir, disableDoh: false);
            var clearedText = File.ReadAllText(jsonPath);
            Assert.DoesNotContain("DNSOverHTTPS", clearedText);
            Assert.Contains("DisableTelemetry", clearedText);
        }
        finally
        {
            Directory.Delete(tempDir, recursive: true);
        }
    }

    [Fact]
    public void PairingUriParser_Extracts_Code_And_Server()
    {
        Assert.True(PairingUriParser.TryParse("sproutshield://pair?code=ab12cd&server=https%3A%2F%2Fapi.example.com%2F", out var parsed));
        Assert.Equal("AB12CD", parsed.Code);
        Assert.Equal("https://api.example.com", parsed.ServerUrl);

        Assert.False(PairingUriParser.TryParse("https://example.com/pair?code=123456", out _));
        Assert.False(PairingUriParser.TryParse("sproutshield://pair?server=https://api.example.com", out _));
    }

    [Fact]
    public async Task LocalTrayPipe_CreateServerStream_GrantsLocalSystem_And_RoundTripsToast()
    {
        if (!OperatingSystem.IsWindows())
            return;

        var pipeName = "SproutShield.PipeTest." + Guid.NewGuid().ToString("N");
        using var server = LocalTrayPipe.CreateServerStream(pipeName, maxNumberOfServerInstances: 1);

        var security = server.GetAccessControl();
        var systemSid = new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null);
        var rules = security.GetAccessRules(includeExplicit: true, includeInherited: false, typeof(SecurityIdentifier))
            .Cast<PipeAccessRule>()
            .ToList();
        Assert.Contains(rules, r =>
            r.IdentityReference.Equals(systemSid) &&
            r.AccessControlType == AccessControlType.Allow &&
            r.PipeAccessRights.HasFlag(PipeAccessRights.ReadWrite));

        using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(5));
        var readTask = Task.Run(async () =>
        {
            await server.WaitForConnectionAsync(cts.Token);
            using var reader = new StreamReader(server, Encoding.UTF8);
            return await reader.ReadLineAsync(cts.Token);
        }, cts.Token);

        var sent = await LocalTrayPipe.TrySendBlockToastToPipeAsync(
            pipeName,
            "bbc.co.uk",
            "blocked_domain:bbc.co.uk",
            NullLogger.Instance,
            cts.Token);
        Assert.True(sent);

        var line = await readTask;
        Assert.NotNull(line);
        var payload = JsonSerializer.Deserialize<WebBlockToastMessage>(line!);
        Assert.NotNull(payload);
        Assert.Equal("bbc.co.uk", payload!.Domain);
        Assert.Equal("blocked_domain:bbc.co.uk", payload.Reason);
    }

    private sealed class RecordingAlertReporter : IAlertReporter
    {
        public List<AlertPayload> Alerts { get; } = new();

        public Task<AlertResponse?> ReportAsync(AlertPayload alert, CancellationToken cancellationToken = default)
        {
            Alerts.Add(alert);
            return Task.FromResult<AlertResponse?>(new AlertResponse { Received = true });
        }

        public Task FlushAsync(CancellationToken cancellationToken = default) => Task.CompletedTask;
    }

    private sealed class InMemoryBlockedSiteStore : IBlockedSiteStore
    {
        public BlockedSiteSnapshot Snapshot { get; set; } = new(0, new List<BlockedSiteEntry>());
        public BlockedSiteSnapshot Load() => Snapshot;
        public void Save(BlockedSiteSnapshot snapshot) => Snapshot = snapshot;
    }

    [Fact]
    public void BlockedSiteTracker_Collapses_Subdomains_And_Companion_Cdns()
    {
        var now = 1_000_000L;
        var store = new InMemoryBlockedSiteStore();
        var tracker = new BlockedSiteTracker(store, () => now);

        Assert.Null(tracker.Record("use-application-dns.net", "doh_bypass_guard"));

        tracker.Record("facebook.com", "category:social_media");
        now += 1000;
        tracker.Record("web.facebook.com", "category:social_media");
        now += 1000;
        tracker.Record("chat-e2ee-mini.facebook.com", "category:social_media");
        now += 1000;
        tracker.Record("sonar6.xy.fbcdn.net", "category:social_media");
        now += 1000;
        tracker.Record("scontent-lhr8-1.cdninstagram.com", "category:social_media");

        var entries = tracker.GetEntries();
        Assert.Equal(2, entries.Count);
        Assert.Equal("instagram.com", entries[0].DisplayDomain);
        Assert.Equal(1, entries[0].HitCount);
        Assert.Equal("facebook.com", entries[1].DisplayDomain);
        Assert.Equal(4, entries[1].HitCount);

        tracker.Clear();
        Assert.Empty(tracker.GetEntries());
    }

    [Fact]
    public async Task LocalDnsProxyWebBlocker_Reports_To_ParentPortal_When_Popups_Disabled_And_Deduplicates_Toasts()
    {
        var upstream = new FakeUpstreamResolver();
        var reporter = new RecordingAlertReporter();
        var tracker = new BlockedSiteTracker(new InMemoryBlockedSiteStore());
        var sentToasts = new List<(string Domain, string Reason)>();

        using var blocker = new LocalDnsProxyWebBlocker(
            upstream,
            NullLogger<LocalDnsProxyWebBlocker>.Instance,
            reporter,
            tracker,
            (domain, reason, _) =>
            {
                sentToasts.Add((domain, reason));
                return Task.CompletedTask;
            });

        // 1. FriendlyBlockAlerts = false: NO popup toast, still logs to BlockedSiteTracker + Parent Portal once for facebook group.
        var silentPolicy = new Policy
        {
            Version = 4,
            WebFiltering = new WebFilteringSettings
            {
                Enabled = true,
                BlockedCategories = new() { "social_media" },
                FriendlyBlockAlerts = false,
            },
        };
        blocker.GetType()
            .GetField("_evaluator", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance)!
            .SetValue(blocker, DnsPolicyEvaluator.Compile(silentPolicy));

        await blocker.HandleDnsPacketAsync(DnsWireCodec.BuildEncodedQuery("web.facebook.com", DnsWireCodec.TypeA));
        await blocker.HandleDnsPacketAsync(DnsWireCodec.BuildEncodedQuery("chat-e2ee-mini.facebook.com", DnsWireCodec.TypeA));
        await blocker.HandleDnsPacketAsync(DnsWireCodec.BuildEncodedQuery("sonar6.xy.fbcdn.net", DnsWireCodec.TypeA));

        Assert.Empty(sentToasts);
        var silentEntries = tracker.GetEntries();
        Assert.Single(silentEntries);
        Assert.Equal("facebook.com", silentEntries[0].DisplayDomain);
        Assert.Equal(3, silentEntries[0].HitCount);
        Assert.Single(reporter.Alerts);
        Assert.Equal("web_blocked", reporter.Alerts[0].Category);
        Assert.Equal("Blocked access to facebook.com", reporter.Alerts[0].Summary);

        // 2. FriendlyBlockAlerts = true: sends ONE deduplicated toast for instagram group without re-spamming.
        var popupPolicy = new Policy
        {
            Version = 5,
            WebFiltering = new WebFilteringSettings
            {
                Enabled = true,
                BlockedCategories = new() { "social_media" },
                FriendlyBlockAlerts = true,
            },
        };
        blocker.GetType()
            .GetField("_evaluator", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance)!
            .SetValue(blocker, DnsPolicyEvaluator.Compile(popupPolicy));

        await blocker.HandleDnsPacketAsync(DnsWireCodec.BuildEncodedQuery("www.instagram.com", DnsWireCodec.TypeA));
        await blocker.HandleDnsPacketAsync(DnsWireCodec.BuildEncodedQuery("scontent.cdninstagram.com", DnsWireCodec.TypeA));

        Assert.Single(sentToasts);
        Assert.Equal("instagram.com", sentToasts[0].Domain);
        Assert.Equal(2, reporter.Alerts.Count);
    }

    [Fact]
    public void LocalDnsEndpointParser_Rejects_Loopback53_Unspecified_And_VpnIps()
    {
        Assert.False(CloudflareDohClient.TryParseLocalDnsEndpoint(null, out _, out _));
        Assert.False(CloudflareDohClient.TryParseLocalDnsEndpoint("127.0.0.1", out _, out _));
        Assert.False(CloudflareDohClient.TryParseLocalDnsEndpoint("127.0.0.53", out _, out _));
        Assert.False(CloudflareDohClient.TryParseLocalDnsEndpoint("0.0.0.0", out _, out _));
        Assert.False(CloudflareDohClient.TryParseLocalDnsEndpoint("10.10.0.2", out _, out _));
        Assert.False(CloudflareDohClient.TryParseLocalDnsEndpoint("not-an-ip", out _, out _));

        Assert.True(CloudflareDohClient.TryParseLocalDnsEndpoint("192.168.1.10", out var ep, out _));
        Assert.Equal(53, ep.Port);
        Assert.Equal(IPAddress.Parse("192.168.1.10"), ep.Address);

        Assert.True(CloudflareDohClient.TryParseLocalDnsEndpoint("127.0.0.1:5353", out var testEp, out _));
        Assert.Equal(5353, testEp.Port);
    }

    [Fact]
    public async Task LocalDns_Forwards_When_Reachable_And_Suppresses_AdBlock_Notifications()
    {
        using var mockPihole = new System.Net.Sockets.UdpClient(new IPEndPoint(IPAddress.Loopback, 0));
        var port = ((IPEndPoint)mockPihole.Client.LocalEndPoint!).Port;
        using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(5));

        var serverTask = Task.Run(async () =>
        {
            var req = await mockPihole.ReceiveAsync(cts.Token);
            DnsWireCodec.TryParseQuestion(req.Buffer, out var q);
            var reply = DnsWireCodec.BuildAddressResponse(req.Buffer, q, new[] { IPAddress.Parse("192.168.1.42") }, 60);
            await mockPihole.SendAsync(reply, req.RemoteEndPoint, cts.Token);
        }, cts.Token);

        using var client = new CloudflareDohClient();
        var query = DnsWireCodec.BuildEncodedQuery("nas.home.arpa", DnsWireCodec.TypeA);
        var result = await client.ResolveWithSourceAsync(query, "family", $"127.0.0.1:{port}", cts.Token);
        await serverTask;

        Assert.NotNull(result);
        Assert.True(result.Value.FromLocalDns);
        var ips = DnsWireCodec.ExtractAnswerAddresses(result.Value.Packet, out _);
        Assert.Contains(IPAddress.Parse("192.168.1.42"), ips);

        // Verify 0.0.0.0 returned from local Pi-hole does NOT trigger a protective-DNS toast or alert.
        var fakeResolver = new FakeUpstreamResolver
        {
            SimulateLocalDnsResult = true,
            ReturnedIpOverride = IPAddress.Any,
        };
        var tracker = new BlockedSiteTracker(new InMemoryBlockedSiteStore());
        var reporter = new RecordingAlertReporter();
        var sentToasts = new List<(string Domain, string Reason)>();
        using var blocker = new LocalDnsProxyWebBlocker(
            fakeResolver,
            NullLogger<LocalDnsProxyWebBlocker>.Instance,
            reporter,
            tracker,
            (domain, reason, _) =>
            {
                sentToasts.Add((domain, reason));
                return Task.CompletedTask;
            });

        var piholePolicy = new Policy
        {
            Version = 10,
            WebFiltering = new WebFilteringSettings
            {
                Enabled = true,
                DnsProfile = "family",
                LocalDnsServer = "192.168.1.10",
                FriendlyBlockAlerts = true,
            },
        };
        blocker.GetType()
            .GetField("_evaluator", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance)!
            .SetValue(blocker, DnsPolicyEvaluator.Compile(piholePolicy));

        var adReply = await blocker.HandleDnsPacketAsync(DnsWireCodec.BuildEncodedQuery("ads.example.com", DnsWireCodec.TypeA));
        Assert.Contains(IPAddress.Any, DnsWireCodec.ExtractAnswerAddresses(adReply, out _));
        Assert.Empty(sentToasts);
        Assert.Empty(tracker.GetEntries());
        Assert.Empty(reporter.Alerts);
        Assert.Equal("192.168.1.10", fakeResolver.Calls.Last().LocalDnsServer);
    }

    [Fact]
    public async Task LocalDns_Falls_Back_When_Servfail_Returned()
    {
        using var failingPihole = new System.Net.Sockets.UdpClient(new IPEndPoint(IPAddress.Loopback, 0));
        var port = ((IPEndPoint)failingPihole.Client.LocalEndPoint!).Port;
        using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(5));

        var serverTask = Task.Run(async () =>
        {
            var req = await failingPihole.ReceiveAsync(cts.Token);
            DnsWireCodec.TryParseQuestion(req.Buffer, out var q);
            var servfail = DnsWireCodec.BuildEmptyResponse(req.Buffer, q, rcode: 2);
            await failingPihole.SendAsync(servfail, req.RemoteEndPoint, cts.Token);
        }, cts.Token);

        using var client = new CloudflareDohClient();
        var query = DnsWireCodec.BuildEncodedQuery("example.com", DnsWireCodec.TypeA);
        // After SERVFAIL, client falls back to Cloudflare DoH (or null if offline); either way FromLocalDns is false.
        var result = await client.ResolveWithSourceAsync(query, "family", $"127.0.0.1:{port}", cts.Token);
        await serverTask;

        if (result is not null)
        {
            Assert.False(result.Value.FromLocalDns);
        }
    }
}
