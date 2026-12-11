using System.Net;
using Microsoft.Extensions.Logging;
using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.Api;

/// <summary>
/// In-memory mock backend for offline development and unit tests.
/// Never contacts a real server.
/// </summary>
public sealed class MockSproutShieldApiClient : ISproutShieldApiClient
{
    private readonly ILogger<MockSproutShieldApiClient> _logger;
    private string? _accessToken;
    private int _alertSequence;

    public MockSproutShieldApiClient(ILogger<MockSproutShieldApiClient> logger)
    {
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
    }

    public void SetAccessToken(string accessToken)
    {
        _accessToken = accessToken;
    }

    public void SetBaseUrl(string baseUrl)
    {
        _logger.LogInformation("Mock base URL set to {BaseUrl}", baseUrl);
    }

    public Task<PairingResult> PairAsync(string pairingCode, string deviceName, CancellationToken cancellationToken = default)
    {
        _logger.LogInformation("Mock pair: code={PairingCode}, name={DeviceName}", pairingCode, deviceName);

        if (pairingCode.Length < 6)
            throw new SproutShieldApiException("Invalid pairing code", HttpStatusCode.BadRequest, "{}");

        return Task.FromResult(new PairingResult
        {
            DeviceId = $"mock-device-{Guid.NewGuid():N}",
            AccessToken = $"mock-token-{Guid.NewGuid():N}",
            RefreshToken = $"mock-refresh-{Guid.NewGuid():N}",
            ExpiresIn = 3600,
            FamilyId = $"mock-family-{Guid.NewGuid():N}",
            PrivateKeyPkcs8 = "mock-private-key",
            PublicKeySpki = "mock-public-key",
        });
    }

    public Task<Policy> GetPolicyAsync(string deviceId, CancellationToken cancellationToken = default)
    {
        _logger.LogInformation("Mock policy sync for {DeviceId}", deviceId);
        return Task.FromResult(new Policy
        {
            Version = 1,
            AppRules =
            {
                new AppRule { Name = "Mock Blocked App", Executable = "notepad.exe", Action = "block" },
            },
            WebRules =
            {
                new WebRule { Host = "example-blocked.com", Action = "block" },
            },
        });
    }

    public Task<bool> PostLocationAsync(string deviceId, LocationUpdate location, CancellationToken cancellationToken = default)
    {
        _logger.LogInformation("Mock location: {Latitude}, {Longitude}", location.Latitude, location.Longitude);
        return Task.FromResult(true);
    }

    public Task<LocationHistoryResponse?> GetLocationHistoryAsync(
        string deviceId,
        DateTime? fromDate = null,
        DateTime? toDate = null,
        string? targetDeviceId = null,
        string precision = "all",
        bool includeGeoIp = false,
        bool includeFamily = false,
        CancellationToken cancellationToken = default)
    {
        return Task.FromResult<LocationHistoryResponse?>(new LocationHistoryResponse
        {
            FromDate = (fromDate ?? DateTime.UtcNow.AddDays(-1)).ToString("O"),
            ToDate = (toDate ?? DateTime.UtcNow).ToString("O"),
        });
    }

    public Task<FamilyLiveLocationsResponse?> GetFamilyLiveLocationsAsync(
        string deviceId,
        CancellationToken cancellationToken = default)
    {
        return Task.FromResult<FamilyLiveLocationsResponse?>(new FamilyLiveLocationsResponse());
    }

    public Task<bool> CheckInAsync(string deviceId, CancellationToken cancellationToken = default) =>
        CheckInAsync(deviceId, null, cancellationToken);

    public Task<bool> CheckInAsync(string deviceId, ProtectionStatus? protectionStatus, CancellationToken cancellationToken = default)
    {
        _logger.LogInformation("Mock check-in for {DeviceId} (webShield={WebShield})", deviceId, protectionStatus?.WebShield ?? "none");
        return Task.FromResult(true);
    }

    public Task<AlertResponse?> PostAlertAsync(string deviceId, AlertPayload alert, CancellationToken cancellationToken = default)
    {
        var id = Interlocked.Increment(ref _alertSequence);
        _logger.LogInformation("Mock alert #{AlertId}: [{Category}] {Summary}", id, alert.Category, alert.Summary);
        return Task.FromResult<AlertResponse?>(new AlertResponse { Id = id.ToString(), Received = true });
    }

    public Task<DeviceTriageResponse?> PostTriageAsync(string deviceId, DeviceTriageRequest request, CancellationToken cancellationToken = default)
    {
        var id = Interlocked.Increment(ref _alertSequence);
        _logger.LogInformation("Mock triage #{AlertId}: source={Source}, localCategory={Category}", id, request.Source, request.LocalCategory);
        return Task.FromResult<DeviceTriageResponse?>(new DeviceTriageResponse
        {
            Triaged = true,
            AlertCreated = true,
            Suppressed = false,
            AlertId = id.ToString(),
            Category = request.LocalCategory ?? "other",
            Severity = request.LocalSeverity ?? "review",
            Confidence = request.LocalConfidence ?? 0.8f,
        });
    }

    public Task<bool> PostUsageAsync(string deviceId, IReadOnlyList<AppUsageEntry> entries, CancellationToken cancellationToken = default)
    {
        _logger.LogInformation("Mock usage: {Count} entries for {DeviceId}", entries.Count, deviceId);
        return Task.FromResult(true);
    }

    public Task<IReadOnlyList<AppUsageAggregate>> GetUsageAsync(
        string deviceId,
        DateTime? fromDate = null,
        DateTime? toDate = null,
        CancellationToken cancellationToken = default)
    {
        return Task.FromResult<IReadOnlyList<AppUsageAggregate>>(new[]
        {
            new AppUsageAggregate { ProcessName = "msedge", TotalSeconds = 2700, Sessions = 4 },
            new AppUsageAggregate { ProcessName = "discord", TotalSeconds = 1200, Sessions = 3 },
        });
    }

    public Task<IReadOnlyList<AppUsageDaily>> GetUsageDailyAsync(
        string deviceId,
        DateTime? fromDate = null,
        DateTime? toDate = null,
        CancellationToken cancellationToken = default)
    {
        var today = DateTime.Now.Date;
        var days = new List<AppUsageDaily>();
        var random = new Random(42);
        var apps = new[] { "msedge", "discord", "code", "spotify" };
        var startDay = fromDate?.Date ?? today.AddDays(-6);
        var endDay = toDate?.Date ?? today;
        for (var day = startDay; day <= endDay; day = day.AddDays(1))
        {
            var dayApps = new List<AppUsageDailyApp>();
            var total = 0;
            foreach (var app in apps)
            {
                var secs = random.Next(60, 2400);
                dayApps.Add(new AppUsageDailyApp { ProcessName = app, TotalSeconds = secs, Sessions = random.Next(1, 6) });
                total += secs;
            }
            days.Add(new AppUsageDaily { Date = day.ToString("yyyy-MM-dd"), TotalSeconds = total, Apps = dayApps });
        }
        return Task.FromResult<IReadOnlyList<AppUsageDaily>>(days);
    }

    public Task<UpdateManifest?> GetLatestUpdateAsync(
        string platform,
        string currentVersion,
        CancellationToken cancellationToken = default)
    {
        return Task.FromResult<UpdateManifest?>(new UpdateManifest
        {
            Platform = platform,
            LatestVersion = currentVersion,
            MinSupportedVersion = currentVersion,
            CurrentVersion = currentVersion,
            UpdateAvailable = false,
            Required = false,
        });
    }
}
