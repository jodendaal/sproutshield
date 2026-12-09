using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.Extensions.Logging;
using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.Location;

/// <summary>
/// Fallback location provider that uses a public IP geolocation service.
/// Privacy note: this sends the device's public IP to a third-party service.
/// </summary>
public sealed class IpLocationProvider : ILocationProvider
{
    private readonly HttpClient _httpClient;
    private readonly ILogger<IpLocationProvider> _logger;

    public IpLocationProvider(HttpClient httpClient, ILogger<IpLocationProvider> logger)
    {
        _httpClient = httpClient ?? throw new ArgumentNullException(nameof(httpClient));
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
    }

    public bool IsAvailable => true;

    public async Task<LocationUpdate> GetLocationAsync(CancellationToken cancellationToken = default)
    {
        try
        {
            // ip-api.com provides free non-commercial geolocation. Returns JSON.
            var response = await _httpClient.GetFromJsonAsync<JsonElement>(
                "http://ip-api.com/json/",
                cancellationToken);

            if (response.ValueKind == JsonValueKind.Object &&
                response.TryGetProperty("lat", out var latProp) &&
                response.TryGetProperty("lon", out var lonProp))
            {
                return new LocationUpdate
                {
                    Latitude = latProp.GetDouble(),
                    Longitude = lonProp.GetDouble(),
                    Source = "geoip",
                    Precision = "ip",
                };
            }
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "IP geolocation lookup failed.");
        }

        // Last-resort fallback: report 0,0 so the backend knows we tried.
        return new LocationUpdate { Latitude = 0.0, Longitude = 0.0 };
    }
}
