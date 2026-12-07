using System.Collections.Concurrent;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Sockets;
using Microsoft.Extensions.Logging;

namespace SproutShield.ChildWindows.Core.Enforcement.WebFiltering;

public interface IDnsUpstreamResolver : IDisposable
{
    Task<byte[]?> ResolveAsync(byte[] queryPacket, string profile, CancellationToken cancellationToken = default);
    Task<IReadOnlyList<IPAddress>> ResolveTargetAddressesAsync(string targetHost, ushort qtype, string profile, CancellationToken cancellationToken = default);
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
        catch (Exception ex) when (ex is not OperationCanceledException)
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

    public void Dispose()
    {
        _httpClient.Dispose();
    }
}
