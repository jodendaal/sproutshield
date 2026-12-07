using System.Collections.Concurrent;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Sockets;
using Microsoft.Extensions.Logging;

namespace SproutShield.ChildWindows.Core.Enforcement.WebFiltering;

public readonly record struct UpstreamDnsResponse(byte[] Packet, bool FromLocalDns);

public interface IDnsUpstreamResolver : IDisposable
{
    Task<byte[]?> ResolveAsync(byte[] queryPacket, string profile, CancellationToken cancellationToken = default);
    Task<IReadOnlyList<IPAddress>> ResolveTargetAddressesAsync(string targetHost, ushort qtype, string profile, CancellationToken cancellationToken = default);

    async Task<UpstreamDnsResponse?> ResolveWithSourceAsync(
        byte[] queryPacket,
        string profile,
        string? localDnsServer,
        CancellationToken cancellationToken = default)
    {
        var packet = await ResolveAsync(queryPacket, profile, cancellationToken);
        return packet is null ? null : new UpstreamDnsResponse(packet, FromLocalDns: false);
    }
}

/// <summary>
/// Encrypted RFC 8484 DNS-over-HTTPS forwarder to Cloudflare endpoints using
/// direct anycast bootstrap IPs (avoiding Windows NRPT self-loops and ISP DNS hijacking)
/// while keeping TLS SNI/certificate hostname verification intact.
/// </summary>
public sealed class CloudflareDohClient : IDnsUpstreamResolver
{
    private sealed record ProfileEndpoint(string Host, string[] BootstrapIps);

    private sealed record CachedResponse(byte[] Packet, DateTime ExpiresAtUtc);
    private sealed record CachedTargetAddresses(IReadOnlyList<IPAddress> Addresses, DateTime ExpiresAtUtc);

    private static readonly Dictionary<string, ProfileEndpoint> Profiles = new(StringComparer.OrdinalIgnoreCase)
    {
        ["family"] = new("family.cloudflare-dns.com", new[] { "1.1.1.3", "1.0.0.3" }),
        ["malware"] = new("security.cloudflare-dns.com", new[] { "1.1.1.2", "1.0.0.2" }),
        ["clean"] = new("cloudflare-dns.com", new[] { "1.1.1.1", "1.0.0.1" }),
    };

    private static readonly Dictionary<string, string[]> HostBootstrapMap = new(StringComparer.OrdinalIgnoreCase)
    {
        ["family.cloudflare-dns.com"] = new[] { "1.1.1.3", "1.0.0.3" },
        ["security.cloudflare-dns.com"] = new[] { "1.1.1.2", "1.0.0.2" },
        ["cloudflare-dns.com"] = new[] { "1.1.1.1", "1.0.0.1" },
    };

    private readonly HttpClient _httpClient;
    private readonly ILogger? _logger;
    private readonly ConcurrentDictionary<string, CachedResponse> _queryCache = new(StringComparer.OrdinalIgnoreCase);
    private readonly ConcurrentDictionary<string, CachedTargetAddresses> _targetCache = new(StringComparer.OrdinalIgnoreCase);
    private readonly ConcurrentDictionary<string, DateTime> _localDnsBackoffUntilUtc = new(StringComparer.OrdinalIgnoreCase);

    public CloudflareDohClient(ILogger<CloudflareDohClient>? logger = null)
    {
        _logger = logger;
        var handler = new SocketsHttpHandler
        {
            PooledConnectionLifetime = TimeSpan.FromMinutes(10),
            ConnectTimeout = TimeSpan.FromSeconds(4),
            ConnectCallback = ConnectToBootstrapIpAsync,
        };
        _httpClient = new HttpClient(handler)
        {
            Timeout = TimeSpan.FromSeconds(5),
        };
    }

    public async Task<UpstreamDnsResponse?> ResolveWithSourceAsync(
        byte[] queryPacket,
        string profile,
        string? localDnsServer,
        CancellationToken cancellationToken = default)
    {
        if (TryParseLocalDnsEndpoint(localDnsServer, out var localEndPoint, out var endpointKey))
        {
            if (!_localDnsBackoffUntilUtc.TryGetValue(endpointKey, out var backoffUntil) || DateTime.UtcNow >= backoffUntil)
            {
                var localReply = await TryResolveViaLocalDnsAsync(queryPacket, localEndPoint, endpointKey, cancellationToken);
                if (localReply is not null)
                    return new UpstreamDnsResponse(localReply, FromLocalDns: true);
            }
        }

        var dohReply = await ResolveAsync(queryPacket, profile, cancellationToken);
        return dohReply is null ? null : new UpstreamDnsResponse(dohReply, FromLocalDns: false);
    }

    public async Task<byte[]?> ResolveAsync(byte[] queryPacket, string profile, CancellationToken cancellationToken = default)
    {
        if (!DnsWireCodec.TryParseQuestion(queryPacket, out var question))
            return null;

        var resolvedProfile = Profiles.TryGetValue(profile, out var endpoint)
            ? endpoint
            : Profiles["family"];

        var cacheKey = $"{profile}:{question.QType}:{question.QName}";
        if (_queryCache.TryGetValue(cacheKey, out var cached) && cached.ExpiresAtUtc > DateTime.UtcNow)
        {
            var clone = (byte[])cached.Packet.Clone();
            DnsWireCodec.RewriteTransactionId(clone, question.TransactionId);
            return clone;
        }

        try
        {
            using var content = new ByteArrayContent(queryPacket);
            content.Headers.ContentType = new MediaTypeHeaderValue("application/dns-message");

            using var request = new HttpRequestMessage(HttpMethod.Post, $"https://{resolvedProfile.Host}/dns-query")
            {
                Content = content,
            };
            request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/dns-message"));

            using var response = await _httpClient.SendAsync(request, cancellationToken);
            if (!response.IsSuccessStatusCode)
            {
                _logger?.LogWarning("Cloudflare DoH returned HTTP {StatusCode} for {QName}", (int)response.StatusCode, question.QName);
                return null;
            }

            var responseBytes = await response.Content.ReadAsByteArrayAsync(cancellationToken);
            if (responseBytes.Length >= 12)
            {
                DnsWireCodec.ExtractAnswerAddresses(responseBytes, out var ttl);
                if (_queryCache.Count > 2048)
                    _queryCache.Clear();

                _queryCache[cacheKey] = new CachedResponse(
                    (byte[])responseBytes.Clone(),
                    DateTime.UtcNow.AddSeconds(Math.Clamp(ttl, 15u, 300u)));
            }

            return responseBytes;
        }
        catch (Exception ex) when (ex is not OperationCanceledException || !cancellationToken.IsCancellationRequested)
        {
            _logger?.LogWarning(ex, "Cloudflare DoH query failed for {QName}", question.QName);
            return null;
        }
    }

    public async Task<IReadOnlyList<IPAddress>> ResolveTargetAddressesAsync(
        string targetHost,
        ushort qtype,
        string profile,
        CancellationToken cancellationToken = default)
    {
        var cacheKey = $"{targetHost}:{qtype}";
        if (_targetCache.TryGetValue(cacheKey, out var cached) && cached.ExpiresAtUtc > DateTime.UtcNow)
            return cached.Addresses;

        var wireQuery = DnsWireCodec.BuildEncodedQuery(targetHost, qtype);
        var reply = await ResolveAsync(wireQuery, "clean", cancellationToken);
        if (reply is null)
            return Array.Empty<IPAddress>();

        var ips = DnsWireCodec.ExtractAnswerAddresses(reply, out var ttl);
        if (ips.Count > 0)
        {
            _targetCache[cacheKey] = new CachedTargetAddresses(ips, DateTime.UtcNow.AddSeconds(Math.Clamp(ttl, 60u, 600u)));
        }
        return ips;
    }

    private static async ValueTask<Stream> ConnectToBootstrapIpAsync(
        SocketsHttpConnectionContext context,
        CancellationToken cancellationToken)
    {
        var host = context.DnsEndPoint.Host;
        var port = context.DnsEndPoint.Port;

        if (!HostBootstrapMap.TryGetValue(host, out var candidates))
        {
            var socket = new Socket(SocketType.Stream, ProtocolType.Tcp);
            try
            {
                await socket.ConnectAsync(host, port, cancellationToken);
                return new NetworkStream(socket, ownsSocket: true);
            }
            catch
            {
                socket.Dispose();
                throw;
            }
        }

        Exception? lastError = null;
        foreach (var ipText in candidates)
        {
            var socket = new Socket(SocketType.Stream, ProtocolType.Tcp);
            try
            {
                await socket.ConnectAsync(IPAddress.Parse(ipText), port, cancellationToken);
                return new NetworkStream(socket, ownsSocket: true);
            }
            catch (Exception ex)
            {
                socket.Dispose();
                lastError = ex;
            }
        }

        throw lastError ?? new SocketException((int)SocketError.HostUnreachable);
    }

    private async Task<byte[]?> TryResolveViaLocalDnsAsync(
        byte[] queryPacket,
        IPEndPoint endpoint,
        string endpointKey,
        CancellationToken cancellationToken)
    {
        if (!DnsWireCodec.TryParseQuestion(queryPacket, out var question))
            return null;

        var cacheKey = $"local:{endpointKey}:{question.QType}:{question.QName}";
        if (_queryCache.TryGetValue(cacheKey, out var cached) && cached.ExpiresAtUtc > DateTime.UtcNow)
        {
            var clone = (byte[])cached.Packet.Clone();
            DnsWireCodec.RewriteTransactionId(clone, question.TransactionId);
            return clone;
        }

        try
        {
            var reply = await QueryUdpAsync(queryPacket, endpoint, cancellationToken);
            if (reply is not null && reply.Length >= 12 && (reply[2] & 0x02) != 0)
            {
                // TC (truncated) flag set — retry over TCP.
                var tcpReply = await QueryTcpAsync(queryPacket, endpoint, cancellationToken);
                if (tcpReply is not null)
                    reply = tcpReply;
            }

            if (reply is null || reply.Length < 12)
            {
                SetLocalBackoff(endpointKey);
                return null;
            }

            // Must be a DNS response (QR=1) matching the original transaction ID.
            if ((reply[2] & 0x80) == 0 || reply[0] != queryPacket[0] || reply[1] != queryPacket[1])
            {
                SetLocalBackoff(endpointKey);
                return null;
            }

            var rcode = reply[3] & 0x0F;
            if (rcode is 2 or 5) // SERVFAIL or REFUSED
            {
                SetLocalBackoff(endpointKey);
                _logger?.LogWarning("Local DNS {Endpoint} returned RCODE {Rcode} for {QName}; falling back to Cloudflare DoH", endpointKey, rcode, question.QName);
                return null;
            }

            if (rcode is 0 or 3)
            {
                DnsWireCodec.ExtractAnswerAddresses(reply, out var ttl);
                if (_queryCache.Count > 2048)
                    _queryCache.Clear();

                _queryCache[cacheKey] = new CachedResponse(
                    (byte[])reply.Clone(),
                    DateTime.UtcNow.AddSeconds(Math.Clamp(ttl, 15u, 120u)));
            }

            _localDnsBackoffUntilUtc.TryRemove(endpointKey, out _);
            return reply;
        }
        catch (Exception ex) when (ex is not OperationCanceledException || !cancellationToken.IsCancellationRequested)
        {
            SetLocalBackoff(endpointKey);
            _logger?.LogDebug(ex, "Local DNS {Endpoint} unreachable for {QName}; falling back to Cloudflare DoH", endpointKey, question.QName);
            return null;
        }
    }

    private void SetLocalBackoff(string endpointKey)
    {
        _localDnsBackoffUntilUtc[endpointKey] = DateTime.UtcNow.AddSeconds(20);
    }

    private static async Task<byte[]?> QueryUdpAsync(byte[] queryPacket, IPEndPoint endpoint, CancellationToken cancellationToken)
    {
        using var udp = new UdpClient(endpoint.AddressFamily);
        using var timeoutCts = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeoutCts.CancelAfter(TimeSpan.FromMilliseconds(450));

        await udp.SendAsync(queryPacket, queryPacket.Length, endpoint);
        var received = await udp.ReceiveAsync(timeoutCts.Token);
        return received.Buffer;
    }

    private static async Task<byte[]?> QueryTcpAsync(byte[] queryPacket, IPEndPoint endpoint, CancellationToken cancellationToken)
    {
        using var tcp = new TcpClient(endpoint.AddressFamily);
        using var timeoutCts = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeoutCts.CancelAfter(TimeSpan.FromMilliseconds(600));

        await tcp.ConnectAsync(endpoint.Address, endpoint.Port, timeoutCts.Token);
        await using var stream = tcp.GetStream();

        var lenBuf = new byte[2];
        lenBuf[0] = (byte)(queryPacket.Length >> 8);
        lenBuf[1] = (byte)(queryPacket.Length & 0xFF);
        await stream.WriteAsync(lenBuf, timeoutCts.Token);
        await stream.WriteAsync(queryPacket, timeoutCts.Token);
        await stream.FlushAsync(timeoutCts.Token);

        var respLenBuf = new byte[2];
        if (!await ReadExactAsync(stream, respLenBuf, 2, timeoutCts.Token))
            return null;

        var respLen = (respLenBuf[0] << 8) | respLenBuf[1];
        if (respLen < 12 || respLen > 4096)
            return null;

        var resp = new byte[respLen];
        if (!await ReadExactAsync(stream, resp, respLen, timeoutCts.Token))
            return null;
        return resp;
    }

    private static async Task<bool> ReadExactAsync(NetworkStream stream, byte[] buffer, int count, CancellationToken ct)
    {
        var offset = 0;
        while (offset < count)
        {
            var read = await stream.ReadAsync(buffer.AsMemory(offset, count - offset), ct);
            if (read == 0)
                return false;
            offset += read;
        }
        return true;
    }

    internal static bool TryParseLocalDnsEndpoint(string? raw, out IPEndPoint endpoint, out string key)
    {
        endpoint = default!;
        key = string.Empty;
        if (string.IsNullOrWhiteSpace(raw))
            return false;

        var trimmed = raw.Trim();
        var port = 53;
        var host = trimmed;

        // Support optional :port (used by unit tests on ephemeral loopback ports).
        if (trimmed.StartsWith("[", StringComparison.Ordinal))
        {
            var closeBracket = trimmed.IndexOf(']');
            if (closeBracket > 1)
            {
                host = trimmed[1..closeBracket];
                if (closeBracket + 2 < trimmed.Length && trimmed[closeBracket + 1] == ':' &&
                    int.TryParse(trimmed[(closeBracket + 2)..], out var parsedPort) &&
                    parsedPort is > 0 and <= 65535)
                {
                    port = parsedPort;
                }
            }
        }
        else
        {
            var lastColon = trimmed.LastIndexOf(':');
            if (lastColon > 0 && trimmed.IndexOf(':') == lastColon &&
                int.TryParse(trimmed[(lastColon + 1)..], out var parsedPort) &&
                parsedPort is > 0 and <= 65535)
            {
                host = trimmed[..lastColon];
                port = parsedPort;
            }
        }

        if (!IPAddress.TryParse(host, out var ip))
            return false;

        if (IPAddress.Any.Equals(ip) || IPAddress.IPv6Any.Equals(ip))
            return false;

        // Reject loopback on port 53 to avoid NRPT self-loops; allow non-53 loopback for tests.
        if (IPAddress.IsLoopback(ip) && port == 53)
            return false;

        var ipStr = ip.ToString();
        if (ipStr is "10.10.0.1" or "10.10.0.2" or "fd00:10:10::1" or "fd00:10:10::2")
            return false;

        endpoint = new IPEndPoint(ip, port);
        key = $"{ipStr}:{port}";
        return true;
    }

    public void Dispose()
    {
        _httpClient.Dispose();
    }
}
