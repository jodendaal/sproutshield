using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.Tests;

public sealed class FailingSproutShieldApiClient : ISproutShieldApiClient
{
    public void SetAccessToken(string accessToken) { }

    public void SetBaseUrl(string baseUrl) { }

    public Task<PairingResult> PairAsync(string pairingCode, string deviceName, CancellationToken cancellationToken = default)
        => throw new InvalidOperationException("Simulated failure");

    public Task<Policy> GetPolicyAsync(string deviceId, CancellationToken cancellationToken = default)
        => throw new InvalidOperationException("Simulated failure");

    public Task<bool> PostLocationAsync(string deviceId, LocationUpdate location, CancellationToken cancellationToken = default)
        => throw new InvalidOperationException("Simulated failure");

    public Task<bool> CheckInAsync(string deviceId, CancellationToken cancellationToken = default)
        => throw new InvalidOperationException("Simulated failure");

    public Task<AlertResponse?> PostAlertAsync(string deviceId, AlertPayload alert, CancellationToken cancellationToken = default)
        => throw new InvalidOperationException("Simulated failure");

    public Task<DeviceTriageResponse?> PostTriageAsync(string deviceId, DeviceTriageRequest request, CancellationToken cancellationToken = default)
        => throw new InvalidOperationException("Simulated failure");

    public Task<bool> PostUsageAsync(string deviceId, IReadOnlyList<AppUsageEntry> entries, CancellationToken cancellationToken = default)
        => throw new InvalidOperationException("Simulated failure");

    public Task<bool> PostAppInventoryAsync(string deviceId, IReadOnlyList<AppInventoryItem> items, CancellationToken cancellationToken = default)
        => throw new InvalidOperationException("Simulated failure");

    public Task<IReadOnlyList<AppUsageAggregate>> GetUsageAsync(
        string deviceId,
        DateTime? fromDate = null,
        DateTime? toDate = null,
        CancellationToken cancellationToken = default)
        => throw new InvalidOperationException("Simulated failure");

    public Task<IReadOnlyList<AppUsageDaily>> GetUsageDailyAsync(
        string deviceId,
        DateTime? fromDate = null,
        DateTime? toDate = null,
        CancellationToken cancellationToken = default)
        => throw new InvalidOperationException("Simulated failure");

    public Task<UpdateManifest?> GetLatestUpdateAsync(
        string platform,
        string currentVersion,
        CancellationToken cancellationToken = default)
        => throw new InvalidOperationException("Simulated failure");
}
