using System.Buffers.Binary;
using System.Collections.Concurrent;
using System.Net;
using System.Net.Sockets;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;
using SproutShield.ChildWindows.Core.Configuration;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Reporting;

namespace SproutShield.ChildWindows.Core.Enforcement.WebFiltering;

/// <summary>
/// In-process loopback DNS proxy (127.0.0.1:53 UDP+TCP) + Windows NRPT + browser DoH policy
/// manager that enforces SproutShield's hybrid local rules and encrypted Cloudflare DoH upstream.
/// </summary>
public sealed class LocalDnsProxyWebBlocker : IWebBlocker, IHostedService, IDisposable
{
    private static readonly TimeSpan BlockAlertCooldown = TimeSpan.FromMinutes(30);
    private static readonly TimeSpan BlockToastCooldown = TimeSpan.FromSeconds(15);

    private readonly IDnsUpstreamResolver _upstreamResolver;
    private readonly IAlertReporter? _alertReporter;
    private readonly BlockedSiteTracker _blockedSiteTracker;
    private readonly Func<string, string, CancellationToken, Task> _toastSender;
    private readonly HostsFileWebBlocker? _hostsCleanup;
    private readonly ILogger<LocalDnsProxyWebBlocker> _logger;
    private readonly ConcurrentDictionary<string, DateTime> _recentBlockAlerts = new(StringComparer.OrdinalIgnoreCase);
    private readonly ConcurrentDictionary<string, DateTime> _recentToastAlerts = new(StringComparer.OrdinalIgnoreCase);
    private readonly object _lifecycleLock = new();

    private readonly string? _controlPlaneHost;

    private volatile DnsPolicyEvaluator _evaluator = DnsPolicyEvaluator.Compile(new Policy());
    private Policy _currentPolicy = new();
    private CancellationTokenSource? _listenerCts;
    private UdpClient? _udpListener;
    private TcpListener? _tcpListener;
    private Task? _udpLoopTask;
    private Task? _tcpLoopTask;
    private string? _boundIp;
    private bool _steeringApplied;
    private bool _hostsCleanedUp;
    private string? _lastAppliedStamp;
    private bool _disposed;

    public LocalDnsProxyWebBlocker(
        IDnsUpstreamResolver upstreamResolver,
        ILogger<LocalDnsProxyWebBlocker> logger,
        IAlertReporter? alertReporter = null,
        BlockedSiteTracker? blockedSiteTracker = null,
        Func<string, string, CancellationToken, Task>? toastSender = null,
        IOptions<AgentSettings>? agentSettings = null)
    {
        _upstreamResolver = upstreamResolver ?? throw new ArgumentNullException(nameof(upstreamResolver));
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
        _alertReporter = alertReporter;
        _blockedSiteTracker = blockedSiteTracker ?? (OperatingSystem.IsWindows() ? BlockedSiteTracker.Shared : new BlockedSiteTracker());
        _toastSender = toastSender ?? ((domain, reason, ct) => LocalTrayPipe.TrySendBlockToastAsync(domain, reason, _logger, ct));
        if (Uri.TryCreate(agentSettings?.Value?.BaseUrl, UriKind.Absolute, out var baseUri))
            _controlPlaneHost = baseUri.Host;
        if (OperatingSystem.IsWindows())
            _hostsCleanup = new HostsFileWebBlocker(Microsoft.Extensions.Logging.Abstractions.NullLogger<HostsFileWebBlocker>.Instance);
    }

    public bool IsAvailable => OperatingSystem.IsWindows();
    public bool IsRunning => _boundIp is not null;
    public string? BoundIp => _boundIp;

    public Task StartAsync(CancellationToken cancellationToken)
    {
        return Task.CompletedTask;
    }

    public Task StopAsync(CancellationToken cancellationToken)
    {
        StopAndCleanup(revertSystemPolicies: true);
        return Task.CompletedTask;
    }

    public void DisableProtection() => StopAndCleanup(revertSystemPolicies: true);

    public EnforcementResult ApplyRules(IReadOnlyList<WebRule> rules)
    {
        var policy = new Policy
        {
            Version = _currentPolicy.Version,
            WebRules = rules.ToList(),
            WebFiltering = _currentPolicy.WebFiltering,
        };
        return ApplyPolicy(policy);
    }

    public EnforcementResult ApplyPolicy(Policy policy)
    {
        ArgumentNullException.ThrowIfNull(policy);
        var prevPolicy = _currentPolicy;
        var prevStamp = _lastAppliedStamp;
        var nextStamp = ComputePolicyStamp(policy, _controlPlaneHost);

        if (OperatingSystem.IsWindows() && string.Equals(nextStamp, prevStamp, StringComparison.Ordinal))
        {
            var shouldRun = policy.ShouldRunWebShield();
            var wfEnabled = policy.WebFiltering?.Enabled ?? false;
            var healthy = !shouldRun || (IsRunning && (!wfEnabled || WindowsNrptManager.IsActive));
            if (healthy)
            {
                _currentPolicy = policy;
                return new EnforcementResult
                {
                    RulesEvaluated = policy.WebRules.Count,
                    ActionsTaken = IsRunning ? 1 : 0,
                    Messages = { IsRunning ? $"DNS proxy active on {_boundIp}:53 (NRPT={(WindowsNrptManager.IsActive ? "on" : "off")})" : "DNS proxy unavailable" },
                };
            }
        }

        var prevEvaluator = _evaluator;
        var nextEvaluator = DnsPolicyEvaluator.Compile(policy, _controlPlaneHost);

        _currentPolicy = policy;
        _evaluator = nextEvaluator;
        _lastAppliedStamp = nextStamp;

        if (!OperatingSystem.IsWindows())
        {
            return new EnforcementResult { RulesEvaluated = policy.WebRules.Count };
        }

        // Remove legacy hosts-file managed markers once so allowed domains are never left poisoned.
        if (!_hostsCleanedUp)
        {
            try
            {
                _hostsCleanup?.ApplyRules(Array.Empty<WebRule>());
                _hostsCleanedUp = true;
            }
            catch (Exception ex)
            {
                _logger.LogDebug(ex, "Hosts file cleanup skipped");
            }
        }

        var wf = nextEvaluator.Settings;
        if (policy.ShouldRunWebShield())
        {
            EnsureListenerStarted();
            ApplySystemSteering(wf);
        }
        else
        {
            WindowsNrptManager.RemoveGlobalRule(_logger);
            BrowserDohPolicyManager.ClearDohPolicies(_logger);
        }

        if (prevStamp is not null && !string.Equals(prevStamp, nextStamp, StringComparison.Ordinal))
        {
            WindowsNrptManager.FlushDnsCache();
        }

        return new EnforcementResult
        {
            RulesEvaluated = policy.WebRules.Count,
            ActionsTaken = IsRunning ? 1 : 0,
            Messages = { IsRunning ? $"DNS proxy active on {_boundIp}:53 (NRPT={(WindowsNrptManager.IsActive ? "on" : "off")})" : "DNS proxy unavailable" },
        };
    }

    private static string ComputePolicyStamp(Policy policy, string? controlPlaneHost)
    {
        var sb = new System.Text.StringBuilder(256);
        var wf = policy.WebFiltering ?? new WebFilteringSettings();
        var st = policy.ScreenTime;
        var nowUtc = DateTimeOffset.UtcNow;
        var nowLocal = DateTime.Now;

        sb.Append(controlPlaneHost ?? string.Empty).Append('|')
            .Append(policy.Version).Append('|')
            .Append(policy.ShouldRunWebShield()).Append('|')
            .Append(ScreenTimeEvaluator.IsInternetPaused(st, nowUtc)).Append('|')
            .Append(wf.Enabled).Append('|')
            .Append(wf.DnsProfile).Append('|')
            .Append(wf.LocalDnsServer).Append('|')
            .Append(wf.SafesearchEnabled).Append('|')
            .Append(wf.YoutubeRestrictedMode).Append('|')
            .Append(wf.BlockDohBypass).Append('|')
            .Append(wf.FriendlyBlockAlerts).Append('|');

        if (wf.BlockedCategories is not null)
        {
            foreach (var c in wf.BlockedCategories)
                sb.Append(c).Append(',');
        }
        sb.Append('|');

        foreach (var r in policy.WebRules)
            sb.Append(r.Action).Append(':').Append(r.Host).Append(';');
        sb.Append('|');

        foreach (var r in policy.Rules)
        {
            if (string.Equals(r.Type, "web", StringComparison.OrdinalIgnoreCase))
                sb.Append(r.Action).Append(':').Append(r.Target).Append(';');
        }
        sb.Append('|');

        if (st?.Schedules is not null)
        {
            foreach (var s in st.Schedules)
            {
                sb.Append(s.Id).Append(':')
                    .Append(s.Enabled).Append(':')
                    .Append(s.Mode).Append(':')
                    .Append(ScreenTimeEvaluator.IsScheduleActive(s, nowLocal)).Append(':')
                    .Append(string.Join(",", s.BlockedCategories)).Append(':')
                    .Append(string.Join(",", s.BlockedDomains)).Append(';');
            }
        }

        return sb.ToString();
    }

    public ProtectionStatus GetProtectionStatus(bool parentPinSet)
    {
        var enabled = _evaluator.Settings.Enabled;
        var shieldState = !enabled
            ? "off"
            : (IsRunning && WindowsNrptManager.IsActive ? "active" : "error");

        return new ProtectionStatus
        {
            WebShield = shieldState,
            Accessibility = "unknown",
            PrivateDnsConflict = false,
            AlwaysOnVpn = false,
            BrowserDohLocked = BrowserDohPolicyManager.IsDohPolicyApplied,
            NrptActive = WindowsNrptManager.IsActive,
            ParentPinSet = parentPinSet,
        };
    }

    /// <summary>
    /// Evaluates a raw DNS wire query packet and returns a DNS wire response packet.
    /// Exposed as internal so unit tests can exercise the full pipeline deterministically.
    /// </summary>
    internal async Task<byte[]> HandleDnsPacketAsync(byte[] queryPacket, CancellationToken cancellationToken = default)
    {
        if (!DnsWireCodec.TryParseQuestion(queryPacket, out var question))
            return Array.Empty<byte>();

        var evaluator = _evaluator;
        var decision = evaluator.Evaluate(question.QName, question.QType);

        switch (decision.Kind)
        {
            case DnsDecisionKind.BlockNxDomain:
                if (!string.Equals(decision.Reason, "doh_bypass_guard", StringComparison.Ordinal))
                {
                    NotifyBlocked(question.QName, decision.Reason ?? "blocked", evaluator.Settings.FriendlyBlockAlerts);
                }
                return DnsWireCodec.BuildNxDomainResponse(queryPacket, question);

            case DnsDecisionKind.BlockHttpsNoData:
                return DnsWireCodec.BuildNoDataResponse(queryPacket, question);

            case DnsDecisionKind.SafeSearchRewrite:
                if (question.QType is DnsWireCodec.TypeA or DnsWireCodec.TypeAaaa && decision.TargetCname is not null)
                {
                    var ips = await _upstreamResolver.ResolveTargetAddressesAsync(
                        decision.TargetCname,
                        question.QType,
                        "clean",
                        cancellationToken);
                    if (ips.Count > 0)
                        return DnsWireCodec.BuildAddressResponse(queryPacket, question, ips, ttlSeconds: 60);
                    return DnsWireCodec.BuildEmptyResponse(queryPacket, question, rcode: 2);
                }
                return DnsWireCodec.BuildNoDataResponse(queryPacket, question);

            case DnsDecisionKind.BypassUpstream:
            case DnsDecisionKind.AllowClean:
            case DnsDecisionKind.ForwardProtective:
            default:
                var upstreamResult = await _upstreamResolver.ResolveWithSourceAsync(
                    queryPacket,
                    decision.DnsProfile,
                    decision.LocalDnsServer,
                    cancellationToken);
                if (upstreamResult is null)
                    return DnsWireCodec.BuildEmptyResponse(queryPacket, question, rcode: 2);

                if (decision.Kind == DnsDecisionKind.ForwardProtective &&
                    !upstreamResult.Value.FromLocalDns &&
                    decision.DnsProfile is "family" or "malware")
                {
                    var answers = DnsWireCodec.ExtractAnswerAddresses(upstreamResult.Value.Packet, out _);
                    if (answers.Any(ip => IPAddress.Any.Equals(ip) || IPAddress.IPv6Any.Equals(ip)))
                    {
                        NotifyBlocked(question.QName, $"cloudflare_{decision.DnsProfile}", evaluator.Settings.FriendlyBlockAlerts);
                    }
                }
                return upstreamResult.Value.Packet;
        }
    }

    private void NotifyBlocked(string domain, string reason, bool showPopup)
    {
        var entry = _blockedSiteTracker.Record(domain, reason);
        if (entry is null)
            return;

        var now = DateTime.UtcNow;

        if (showPopup &&
            (!_recentToastAlerts.TryGetValue(entry.Key, out var lastToast) || now - lastToast >= BlockToastCooldown))
        {
            if (_recentToastAlerts.Count > 512)
                _recentToastAlerts.Clear();
            _recentToastAlerts[entry.Key] = now;
            _ = _toastSender(entry.DisplayDomain, reason, CancellationToken.None);
        }

        if (_recentBlockAlerts.TryGetValue(entry.Key, out var last) && now - last < BlockAlertCooldown)
            return;

        if (_recentBlockAlerts.Count > 512)
            _recentBlockAlerts.Clear();
        _recentBlockAlerts[entry.Key] = now;

        if (_alertReporter is not null && !string.Equals(reason, "cloudflare_family", StringComparison.Ordinal))
        {
            _ = _alertReporter.ReportAsync(new AlertPayload
            {
                Category = "web_blocked",
                Severity = "low",
                Summary = $"Blocked access to {entry.DisplayDomain}",
                Details = $"Policy rule: {reason}",
            });
        }
    }

    private void EnsureListenerStarted()
    {
        if (_boundIp is not null)
            return;

        lock (_lifecycleLock)
        {
            if (_boundIp is not null || _disposed)
                return;

            foreach (var candidateIp in new[] { "127.0.0.1", "127.0.0.53" })
            {
                try
                {
                    var ip = IPAddress.Parse(candidateIp);
                    var udp = new UdpClient(new IPEndPoint(ip, 53));
                    var tcp = new TcpListener(ip, 53);
                    tcp.Start();

                    _udpListener = udp;
                    _tcpListener = tcp;
                    _boundIp = candidateIp;
                    _listenerCts = new CancellationTokenSource();

                    var token = _listenerCts.Token;
                    _udpLoopTask = Task.Run(() => RunUdpLoopAsync(udp, token), token);
                    _tcpLoopTask = Task.Run(() => RunTcpLoopAsync(tcp, token), token);
                    _logger.LogInformation("Local DNS proxy listening on {Ip}:53 (UDP+TCP)", candidateIp);
                    return;
                }
                catch (Exception ex)
                {
                    _logger.LogWarning(ex, "Could not bind DNS proxy on {Ip}:53", candidateIp);
                }
            }

            _logger.LogError("Failed to bind local DNS proxy on loopback port 53.");
        }
    }

    private void ApplySystemSteering(WebFilteringSettings wf)
    {
        if (!OperatingSystem.IsWindows())
            return;

        _steeringApplied = true;

        if (_boundIp is not null && wf.Enabled)
        {
            WindowsNrptManager.ApplyGlobalRule(_boundIp, _logger);
        }

        if (wf.Enabled && wf.BlockDohBypass)
        {
            BrowserDohPolicyManager.EnsureDohDisabled(_logger);
        }
        else
        {
            BrowserDohPolicyManager.ClearDohPolicies(_logger);
        }
    }

    private async Task RunUdpLoopAsync(UdpClient udp, CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            try
            {
                var received = await udp.ReceiveAsync(ct);
                _ = Task.Run(async () =>
                {
                    try
                    {
                        var reply = await HandleDnsPacketAsync(received.Buffer, ct);
                        if (reply.Length > 0)
                            await udp.SendAsync(reply, received.RemoteEndPoint, ct);
                    }
                    catch (OperationCanceledException)
                    {
                    }
                    catch (Exception ex)
                    {
                        _logger.LogDebug(ex, "UDP DNS request error");
                    }
                }, ct);
            }
            catch (OperationCanceledException)
            {
                break;
            }
            catch (ObjectDisposedException)
            {
                break;
            }
            catch (Exception ex)
            {
                _logger.LogWarning(ex, "UDP DNS accept error");
            }
        }
    }

    private async Task RunTcpLoopAsync(TcpListener tcp, CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            try
            {
                var client = await tcp.AcceptTcpClientAsync(ct);
                _ = Task.Run(() => HandleTcpClientAsync(client, ct), ct);
            }
            catch (OperationCanceledException)
            {
                break;
            }
            catch (ObjectDisposedException)
            {
                break;
            }
            catch (Exception ex)
            {
                _logger.LogWarning(ex, "TCP DNS accept error");
            }
        }
    }

    private async Task HandleTcpClientAsync(TcpClient client, CancellationToken ct)
    {
        using (client)
        {
            try
            {
                await using var stream = client.GetStream();
                var lenBuf = new byte[2];
                if (!await ReadExactAsync(stream, lenBuf, 2, ct))
                    return;

                var queryLen = BinaryPrimitives.ReadUInt16BigEndian(lenBuf);
                if (queryLen < 12 || queryLen > 4096)
                    return;

                var query = new byte[queryLen];
                if (!await ReadExactAsync(stream, query, queryLen, ct))
                    return;

                var reply = await HandleDnsPacketAsync(query, ct);
                if (reply.Length == 0)
                    return;

                var replyBuf = new byte[2 + reply.Length];
                BinaryPrimitives.WriteUInt16BigEndian(replyBuf.AsSpan(0, 2), (ushort)reply.Length);
                reply.CopyTo(replyBuf, 2);
                await stream.WriteAsync(replyBuf, ct);
                await stream.FlushAsync(ct);
            }
            catch (OperationCanceledException)
            {
            }
            catch (Exception ex)
            {
                _logger.LogDebug(ex, "TCP DNS client error");
            }
        }
    }

    private static async Task<bool> ReadExactAsync(NetworkStream stream, byte[] buffer, int length, CancellationToken ct)
    {
        var read = 0;
        while (read < length)
        {
            var chunk = await stream.ReadAsync(buffer.AsMemory(read, length - read), ct);
            if (chunk == 0)
                return false;
            read += chunk;
        }
        return true;
    }

    private void StopAndCleanup(bool revertSystemPolicies)
    {
        lock (_lifecycleLock)
        {
            _listenerCts?.Cancel();
            try { _udpListener?.Dispose(); } catch { }
            try { _tcpListener?.Stop(); } catch { }
            _udpListener = null;
            _tcpListener = null;
            _boundIp = null;
            _listenerCts?.Dispose();
            _listenerCts = null;
        }

        if (revertSystemPolicies && OperatingSystem.IsWindows())
        {
            WindowsNrptManager.RemoveGlobalRule(_logger);
            BrowserDohPolicyManager.ClearDohPolicies(_logger);
            WindowsNrptManager.FlushDnsCache();
            _steeringApplied = false;
        }
    }

    public void Dispose()
    {
        if (_disposed)
            return;
        _disposed = true;
        StopAndCleanup(revertSystemPolicies: _steeringApplied);
    }
}
