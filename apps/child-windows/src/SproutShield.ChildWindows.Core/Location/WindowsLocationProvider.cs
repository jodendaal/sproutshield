using Microsoft.Extensions.Logging;
using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.Location;

/// <summary>
/// Location provider that uses the Windows Geolocation API via reflection so the Core
/// library remains buildable on non-Windows machines.
///
/// Requires location permission in Windows privacy settings.
/// Falls back to 0,0 when permission is denied or the sensor is unavailable.
/// </summary>
public sealed class WindowsLocationProvider : ILocationProvider
{
    private readonly ILogger<WindowsLocationProvider> _logger;

    public WindowsLocationProvider(ILogger<WindowsLocationProvider> logger)
    {
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
    }

    public bool IsAvailable => OperatingSystem.IsWindows();

    public async Task<LocationUpdate> GetLocationAsync(CancellationToken cancellationToken = default)
    {
        if (!OperatingSystem.IsWindows())
            throw new PlatformNotSupportedException("Windows geolocation is only available on Windows.");

        try
        {
            // Windows.Devices.Geolocation lives in the Windows Runtime.
            // We use reflection to avoid a compile-time dependency on the Windows SDK,
            // keeping the Core library cross-platform buildable.
            var geolocatorType = Type.GetType(
                "Windows.Devices.Geolocation.Geolocator, Windows, Version=255.255.255.255, Culture=neutral, PublicKeyToken=null, ContentType=WindowsRuntime",
                throwOnError: false)
                ?? Type.GetType(
                "Windows.Devices.Geolocation.Geolocator, Windows.System.Runtime",
                throwOnError: false);

            if (geolocatorType is null)
            {
                _logger.LogWarning("Windows Geolocation API type not found.");
                return ZeroLocation();
            }

            var geolocator = Activator.CreateInstance(geolocatorType);
            var getPositionMethod = geolocatorType.GetMethod("GetGeopositionAsync", Type.EmptyTypes);
            if (geolocator is null || getPositionMethod is null)
                return ZeroLocation();

            var asyncOperation = getPositionMethod.Invoke(geolocator, null);
            if (asyncOperation is null)
                return ZeroLocation();

            var position = await AwaitAsyncOperation(asyncOperation, cancellationToken);

            var coordinate = position.GetType().GetProperty("Coordinate")?.GetValue(position);
            var point = coordinate?.GetType().GetProperty("Point")?.GetValue(coordinate);
            var positionStruct = point?.GetType().GetProperty("Position")?.GetValue(point);

            if (positionStruct is null)
                return ZeroLocation();

            var latitude = (double)(positionStruct.GetType().GetProperty("Latitude")?.GetValue(positionStruct) ?? 0.0);
            var longitude = (double)(positionStruct.GetType().GetProperty("Longitude")?.GetValue(positionStruct) ?? 0.0);
            var accuracyObj = coordinate?.GetType().GetProperty("Accuracy")?.GetValue(coordinate);
            double? accuracy = accuracyObj is double accVal && !double.IsNaN(accVal) ? accVal : null;
            var posSource = coordinate?.GetType().GetProperty("PositionSource")?.GetValue(coordinate)?.ToString()?.ToLowerInvariant();
            var source = posSource switch
            {
                "satellite" => "gps",
                "wifi" => "wifi",
                "cellular" => "network",
                "ipaddress" => "geoip",
                _ => "windows",
            };
            var precision = source == "geoip"
                ? "ip"
                : (accuracy is <= 50.0 ? "precise" : "approximate");

            return new LocationUpdate
            {
                Latitude = latitude,
                Longitude = longitude,
                AccuracyMeters = accuracy,
                Source = source,
                Precision = precision,
            };
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Windows geolocation lookup failed.");
            return ZeroLocation();
        }
    }

    private static LocationUpdate ZeroLocation() => new() { Latitude = 0.0, Longitude = 0.0 };

    private static async Task<object> AwaitAsyncOperation(object asyncOperation, CancellationToken cancellationToken)
    {
        var type = asyncOperation.GetType();
        var statusProperty = type.GetProperty("Status");
        var getResultsMethod = type.GetMethod("GetResults");

        if (statusProperty is null || getResultsMethod is null)
            throw new InvalidOperationException("IAsyncOperation does not expose expected members.");

        const int completed = 1; // AsyncStatus.Completed
        const int error = 2;     // AsyncStatus.Error
        const int canceled = 3;  // AsyncStatus.Canceled

        while (true)
        {
            cancellationToken.ThrowIfCancellationRequested();

            var status = (int)statusProperty.GetValue(asyncOperation)!;
            if (status == completed)
                return getResultsMethod.Invoke(asyncOperation, null)!;

            if (status == error || status == canceled)
                throw new InvalidOperationException($"IAsyncOperation ended with status {status}.");

            await Task.Delay(50, cancellationToken);
        }
    }
}
