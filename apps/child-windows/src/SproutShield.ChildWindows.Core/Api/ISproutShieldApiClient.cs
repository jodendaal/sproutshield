using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.Api;

/// <summary>
/// Client for the SproutShield device API.
/// </summary>
public interface ISproutShieldApiClient
{
    void SetAccessToken(string accessToken);
    void SetBaseUrl(string baseUrl);
    Task<PairingResult> PairAsync(string pairingCode, string deviceName, CancellationToken cancellationToken = default);
    Task<Policy> GetPolicyAsync(string deviceId, CancellationToken cancellationToken = default);
    Task<bool> PostLocationAsync(string deviceId, LocationUpdate location, CancellationToken cancellationToken = default);
    Task<LocationHistoryResponse?> GetLocationHistoryAsync(
        string deviceId,
        DateTime? fromDate = null,
        DateTime? toDate = null,
        string? targetDeviceId = null,
        string precision = "all",
        bool includeGeoIp = false,
        bool includeFamily = false,
        CancellationToken cancellationToken = default) => Task.FromResult<LocationHistoryResponse?>(new LocationHistoryResponse());
    Task<FamilyLiveLocationsResponse?> GetFamilyLiveLocationsAsync(
        string deviceId,
        CancellationToken cancellationToken = default) => Task.FromResult<FamilyLiveLocationsResponse?>(new FamilyLiveLocationsResponse());
    Task<ChildCheckInResponse?> PostLocationCheckInAsync(
        string deviceId,
        double? latitude,
        double? longitude,
        string? note = null,
        CancellationToken cancellationToken = default) => Task.FromResult<ChildCheckInResponse?>(null);
    Task<TimeRequestDto?> PostTimeRequestAsync(
        string deviceId,
        TimeRequestCreate request,
        CancellationToken cancellationToken = default) => Task.FromResult<TimeRequestDto?>(null);
    Task<IReadOnlyList<TimeRequestDto>> GetRecentTimeRequestsAsync(
        string deviceId,
        CancellationToken cancellationToken = default) => Task.FromResult<IReadOnlyList<TimeRequestDto>>(Array.Empty<TimeRequestDto>());
    Task<bool> CheckInAsync(string deviceId, CancellationToken cancellationToken = default);
    Task<bool> CheckInAsync(string deviceId, ProtectionStatus? protectionStatus, CancellationToken cancellationToken = default) =>
        CheckInAsync(deviceId, cancellationToken);
    Task<AlertResponse?> PostAlertAsync(string deviceId, AlertPayload alert, CancellationToken cancellationToken = default);
    Task<DeviceTriageResponse?> PostTriageAsync(string deviceId, DeviceTriageRequest request, CancellationToken cancellationToken = default);
    Task<bool> PostUsageAsync(string deviceId, IReadOnlyList<AppUsageEntry> entries, CancellationToken cancellationToken = default);
    Task<IReadOnlyList<AppUsageAggregate>> GetUsageAsync(string deviceId, DateTime? fromDate = null, DateTime? toDate = null, CancellationToken cancellationToken = default);
    Task<IReadOnlyList<AppUsageDaily>> GetUsageDailyAsync(string deviceId, DateTime? fromDate = null, DateTime? toDate = null, CancellationToken cancellationToken = default);
    Task<UpdateManifest?> GetLatestUpdateAsync(string platform, string currentVersion, CancellationToken cancellationToken = default);
}

public sealed class AlertResponse
{
    public string Id { get; set; } = string.Empty;
    public bool Received { get; set; }
}
