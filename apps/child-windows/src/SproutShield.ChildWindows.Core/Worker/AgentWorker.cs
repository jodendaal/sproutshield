using System.IO.Pipes;
using System.Net;
using System.Text;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Configuration;
using SproutShield.ChildWindows.Core.Enforcement.WebFiltering;
using SproutShield.ChildWindows.Core.Enforcement;
using SproutShield.ChildWindows.Core.Location;
using SproutShield.ChildWindows.Core.ML;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Reporting;
using SproutShield.ChildWindows.Core.Security;
using SproutShield.ChildWindows.Core.Updates;

namespace SproutShield.ChildWindows.Core.Worker;

/// <summary>
/// Background worker that orchestrates pairing, policy sync, location updates,
/// check-ins, and enforcement.
/// </summary>
public sealed class AgentWorker : BackgroundService
{
    private readonly AgentSettings _settings;
    private readonly AgentWorkerOptions _workerOptions;
    private readonly ISproutShieldApiClient _apiClient;
    private readonly ICredentialStore _credentialStore;
    private readonly ILocationProvider _locationProvider;
    private readonly IAppBlocker _appBlocker;
    private readonly IWebBlocker _webBlocker;
    private readonly IAlertReporter _alertReporter;
    private readonly ScreenTextAnalyzer? _screenTextAnalyzer;
    private readonly ICurrentPolicyProvider _policyProvider;
    private readonly ILogger<AgentWorker> _logger;
    private readonly SemaphoreSlim _syncWakeSignal = new(0, 1);
    private volatile bool _forcePolicySync;

    private Policy _cachedPolicy = new();

    public AgentWorker(
        IOptions<AgentSettings> settings,
        IOptions<AgentWorkerOptions> workerOptions,
        ISproutShieldApiClient apiClient,
        ICredentialStore credentialStore,
        ILocationProvider locationProvider,
        IAppBlocker appBlocker,
        IWebBlocker webBlocker,
        IAlertReporter alertReporter,
        ICurrentPolicyProvider policyProvider,
        ScreenTextAnalyzer? screenTextAnalyzer,
        ILogger<AgentWorker> logger)
    {
        _settings = settings?.Value ?? throw new ArgumentNullException(nameof(settings));
        _workerOptions = workerOptions?.Value ?? new AgentWorkerOptions();
        _apiClient = apiClient ?? throw new ArgumentNullException(nameof(apiClient));
        _credentialStore = credentialStore ?? throw new ArgumentNullException(nameof(credentialStore));
        _locationProvider = locationProvider ?? throw new ArgumentNullException(nameof(locationProvider));
        _appBlocker = appBlocker ?? throw new ArgumentNullException(nameof(appBlocker));
        _webBlocker = webBlocker ?? throw new ArgumentNullException(nameof(webBlocker));
        _alertReporter = alertReporter ?? throw new ArgumentNullException(nameof(alertReporter));
        _policyProvider = policyProvider ?? throw new ArgumentNullException(nameof(policyProvider));
        _screenTextAnalyzer = screenTextAnalyzer;
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
    }

    public bool IsPaired => _credentialStore.LoadAsync().GetAwaiter().GetResult() is not null;

    /// <summary>
    /// Pairs this device with the supplied code and persists the credentials.
    /// </summary>
    public async Task<PairingResult> PairAsync(string pairingCode, CancellationToken cancellationToken = default)
    {
        var result = await _apiClient.PairAsync(pairingCode, _workerOptions.DeviceName, cancellationToken);

        await _credentialStore.SaveAsync(new CredentialSet
        {
            DeviceId = result.DeviceId,
            AccessToken = result.AccessToken,
            RefreshToken = result.RefreshToken,
            FamilyId = result.FamilyId,
            PrivateKeyPkcs8 = result.PrivateKeyPkcs8,
            PublicKeySpki = result.PublicKeySpki,
        }, cancellationToken);

        _apiClient.SetAccessToken(result.AccessToken);
        _logger.LogInformation("Device paired: {DeviceId}", result.DeviceId);
        return result;
    }

    /// <summary>
    /// Unpairs this device, removing locally stored credentials.
    /// </summary>
    public async Task UnpairAsync(CancellationToken cancellationToken = default)
    {
        _logger.LogInformation("Unpairing device and clearing local credentials.");
        BlockedSiteTracker.ClearSharedStore();
        _cachedPolicy = new Policy();
        if (_workerOptions.EnforcementEnabled)
            _webBlocker.DisableProtection();
        await _credentialStore.ClearAsync(cancellationToken);
    }

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        _logger.LogInformation("SproutShield child agent started. Base URL: {BaseUrl}", _settings.BaseUrl);

        // Load existing credentials if available.
        var credentials = await _credentialStore.LoadAsync(stoppingToken);
        if (credentials is not null)
        {
            _apiClient.SetAccessToken(credentials.AccessToken);
            _logger.LogInformation("Loaded credentials for device {DeviceId}", credentials.DeviceId);
        }
        else
        {
            _logger.LogInformation("No stored credentials. Waiting for pairing.");
        }

        var lastPolicySync = DateTime.MinValue;
        var lastLocationUpdate = DateTime.MinValue;
        var lastCheckIn = DateTime.MinValue;
        var lastTrayCheck = DateTime.MinValue;
        var lastUpdateCheck = DateTime.UtcNow.AddHours(-6).AddMinutes(2); // first check ~2 min after boot, then every 6h
        var unpairedCleanupDone = false;

        if (OperatingSystem.IsWindows() && _workerOptions.EnforcementEnabled)
            _ = Task.Run(() => RunPolicySyncPipeListenerAsync(stoppingToken), stoppingToken);

        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                if (_workerOptions.EnforcementEnabled && ShouldRun(ref lastTrayCheck, TimeSpan.FromMinutes(1)))
                    TrayWatchdog.EnsureTrayRunning(_logger);

                credentials = await _credentialStore.LoadAsync(stoppingToken);

                if (credentials is not null)
                {
                    unpairedCleanupDone = false;
                    _apiClient.SetAccessToken(credentials.AccessToken);

                    var stillPaired = true;
                    var forceSync = _forcePolicySync;
                    if (forceSync)
                    {
                        _forcePolicySync = false;
                        lastPolicySync = DateTime.UtcNow;
                        stillPaired = await SyncPolicyAsync(credentials.DeviceId, stoppingToken);
                    }
                    else if (ShouldRun(ref lastPolicySync, _settings.PolicySyncInterval))
                    {
                        stillPaired = await SyncPolicyAsync(credentials.DeviceId, stoppingToken);
                    }

                    if (stillPaired)
                    {
                        if (ShouldRun(ref lastLocationUpdate, _settings.LocationUpdateInterval))
                            await PostLocationAsync(credentials.DeviceId, stoppingToken);

                        if (ShouldRun(ref lastCheckIn, _settings.CheckInInterval))
                            await CheckInAsync(credentials.DeviceId, stoppingToken);

                        if (_workerOptions.EnforcementEnabled && ShouldRun(ref lastUpdateCheck, TimeSpan.FromHours(6)))
                            await WindowsAutoUpdater.CheckAndApplyAsync(_apiClient, _cachedPolicy.MlSettings.AutoUpdateMode, _logger, stoppingToken);

                        if (_workerOptions.EnforcementEnabled)
                            EnforcePolicy();

                        await _alertReporter.FlushAsync(stoppingToken);
                    }
                    else
                    {
                        unpairedCleanupDone = true;
                    }
                }
                else
                {
                    if (!unpairedCleanupDone)
                    {
                        _cachedPolicy = new Policy();
                        if (_workerOptions.EnforcementEnabled)
                            _webBlocker.DisableProtection();
                        unpairedCleanupDone = true;
                    }
                    _logger.LogDebug("Skipping sync: device is not paired.");
                }
            }
            catch (Exception ex) when (ex is not OperationCanceledException)
            {
                _logger.LogError(ex, "Unexpected error in agent worker loop.");
            }

            try
            {
                await _syncWakeSignal.WaitAsync(TimeSpan.FromSeconds(5), stoppingToken);
            }
            catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested)
            {
                break;
            }
        }
    }

    /// <summary>
    /// Requests an immediate policy sync and enforcement pass on the next wakeup.
    /// </summary>
    public void RequestImmediatePolicySync()
    {
        _forcePolicySync = true;
        if (_syncWakeSignal.CurrentCount == 0)
        {
            try { _syncWakeSignal.Release(); } catch (SemaphoreFullException) { }
        }
    }

    private async Task RunPolicySyncPipeListenerAsync(CancellationToken ct)
    {
        if (!OperatingSystem.IsWindows())
            return;

        while (!ct.IsCancellationRequested)
        {
            NamedPipeServerStream? server = null;
            try
            {
                server = LocalTrayPipe.CreateServiceServerStream(LocalTrayPipe.ServiceSyncPolicyPipeName);
                await server.WaitForConnectionAsync(ct);

                var connected = server;
                server = null;
                _ = Task.Run(async () =>
                {
                    await using (connected)
                    {
                        try
                        {
                            using var reader = new StreamReader(connected, Encoding.UTF8);
                            var line = await reader.ReadLineAsync(ct);
                            if (string.Equals(line?.Trim(), "sync", StringComparison.OrdinalIgnoreCase))
                            {
                                _logger.LogInformation("Immediate policy sync requested from tray.");
                                RequestImmediatePolicySync();
                            }
                        }
                        catch (OperationCanceledException) { }
                        catch { }
                    }
                }, ct);
            }
            catch (OperationCanceledException)
            {
                server?.Dispose();
                break;
            }
            catch (Exception ex)
            {
                server?.Dispose();
                _logger.LogDebug(ex, "Policy sync pipe listener hit transient error; retrying.");
                try { await Task.Delay(500, ct); } catch (OperationCanceledException) { break; }
            }
        }
    }

    private async Task<bool> SyncPolicyAsync(string deviceId, CancellationToken cancellationToken)
    {
        try
        {
            var policy = await _apiClient.GetPolicyAsync(deviceId, cancellationToken);
            _cachedPolicy = policy;
            _policyProvider.UpdatePolicy(policy);
            _screenTextAnalyzer?.UpdatePolicy(policy);
            _logger.LogInformation("Policy synced: version {Version}", policy.Version);
            return true;
        }
        catch (SproutShieldApiException ex) when (ex.StatusCode == HttpStatusCode.Unauthorized)
        {
            _logger.LogError("Device token rejected. Pairing may have been revoked.");
            await _credentialStore.ClearAsync(cancellationToken);
            BlockedSiteTracker.ClearSharedStore();
            _cachedPolicy = new Policy();
            if (_workerOptions.EnforcementEnabled)
                _webBlocker.DisableProtection();
            return false;
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Policy sync failed.");
            return true;
        }
    }

    private async Task PostLocationAsync(string deviceId, CancellationToken cancellationToken)
    {
        try
        {
            var location = await _locationProvider.GetLocationAsync(cancellationToken);
            await _apiClient.PostLocationAsync(deviceId, location, cancellationToken);
            _logger.LogDebug("Location posted: {Latitude}, {Longitude}", location.Latitude, location.Longitude);
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Location update failed.");
        }
    }

    private async Task CheckInAsync(string deviceId, CancellationToken cancellationToken)
    {
        try
        {
            var protectionStatus = _webBlocker.GetProtectionStatus(ReadParentPinSet());
            await _apiClient.CheckInAsync(deviceId, protectionStatus, cancellationToken);
            _logger.LogDebug("Check-in posted for {DeviceId}", deviceId);
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Check-in failed.");
        }
    }

    private void EnforcePolicy()
    {
        try
        {
            var hasLimits = (_cachedPolicy.ScreenTime?.DailyLimitMinutes is > 0) ||
                            (_cachedPolicy.ScreenTime?.AppLimits.Count > 0);
            var dailyUsage = OperatingSystem.IsWindows() && hasLimits
                ? DailyUsageSnapshotStore.ReadForDate(DateTime.Now.ToString("yyyy-MM-dd"))
                : null;
            _appBlocker.EnforcePolicy(_cachedPolicy, dailyUsage);
            _webBlocker.ApplyPolicy(_cachedPolicy);
        }
        catch (PlatformNotSupportedException ex)
        {
            _logger.LogWarning(ex, "Enforcement is not supported on this platform.");
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Policy enforcement failed.");
        }
    }

    private static bool ReadParentPinSet()
    {
        if (!OperatingSystem.IsWindows())
            return false;
        try
        {
            var settingsPath = SharedStoragePaths.SettingsFilePath;
            if (!File.Exists(settingsPath))
                return false;
            var node = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(settingsPath));
            return !string.IsNullOrWhiteSpace(node?["ParentPinHash"]?.GetValue<string>());
        }
        catch
        {
            return false;
        }
    }

    private static bool ShouldRun(ref DateTime lastRun, TimeSpan interval)
    {
        var now = DateTime.UtcNow;
        if (now - lastRun < interval)
            return false;

        lastRun = now;
        return true;
    }
}
