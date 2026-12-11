using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;
using SproutShield.ChildWindows.Core.Configuration;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Security;

namespace SproutShield.ChildWindows.Core.Api;

/// <summary>
/// Production HTTP client for the SproutShield backend.
/// </summary>
public sealed class SproutShieldApiClient : ISproutShieldApiClient
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = true,
    };

    private readonly HttpClient _httpClient;
    private readonly ILogger<SproutShieldApiClient> _logger;
    private readonly ICredentialStore? _credentialStore;
    private readonly SemaphoreSlim _refreshLock = new(1, 1);
    private string _baseUrl;
    private string? _deviceId;
    private string? _accessToken;
    private string? _refreshToken;
    private string? _privateKeyPkcs8;
    private string? _publicKeySpki;

    public SproutShieldApiClient(
        HttpClient httpClient,
        IOptions<AgentSettings> options,
        ILogger<SproutShieldApiClient> logger,
        ICredentialStore? credentialStore = null)
    {
        _httpClient = httpClient ?? throw new ArgumentNullException(nameof(httpClient));
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
        _credentialStore = credentialStore;
        _baseUrl = NormalizeBaseUrl(options?.Value.BaseUrl ?? "http://localhost:8000");

        _httpClient.DefaultRequestHeaders.Add("Accept", "application/json");
    }

    public void SetAccessToken(string accessToken)
    {
        _accessToken = accessToken;
    }

    public void SetCredentials(string deviceId, string accessToken, string refreshToken, string privateKeyPkcs8)
    {
        _deviceId = deviceId;
        _accessToken = accessToken;
        _refreshToken = refreshToken;
        _privateKeyPkcs8 = privateKeyPkcs8;
    }

    public void SetBaseUrl(string baseUrl)
    {
        _baseUrl = NormalizeBaseUrl(baseUrl);
    }

    public async Task<PairingResult> PairAsync(string pairingCode, string deviceName, CancellationToken cancellationToken = default)
    {
        var keys = DeviceKeySigner.GenerateKeyPair();
        var request = new PairDeviceRequest
        {
            PairingCode = pairingCode,
            DeviceName = deviceName,
            PublicKey = keys.PublicKeySpkiBase64,
        };

        var response = await _httpClient.PostAsJsonAsync(MakeUri("/api/v1/devices/pair"), request, JsonOptions, cancellationToken);
        await ThrowIfErrorAsync(response, cancellationToken);

        var result = await response.Content.ReadFromJsonAsync<PairingResult>(JsonOptions, cancellationToken: cancellationToken);
        if (result is null)
            throw new InvalidOperationException("Backend returned an empty pairing response.");

        result.PrivateKeyPkcs8 = keys.PrivateKeyPkcs8Base64;
        result.PublicKeySpki = keys.PublicKeySpkiBase64;

        _deviceId = result.DeviceId;
        _accessToken = result.AccessToken;
        _refreshToken = result.RefreshToken;
        _privateKeyPkcs8 = keys.PrivateKeyPkcs8Base64;
        _publicKeySpki = keys.PublicKeySpkiBase64;

        return result;
    }

    public async Task<Policy> GetPolicyAsync(string deviceId, CancellationToken cancellationToken = default)
    {
        var response = await SendAuthorizedAsync(
            HttpMethod.Get,
            $"/api/v1/devices/{Uri.EscapeDataString(deviceId)}/policy",
            cancellationToken);

        await ThrowIfErrorAsync(response, cancellationToken);

        var policy = await response.Content.ReadFromJsonAsync<Policy>(JsonOptions, cancellationToken: cancellationToken);
        return policy ?? new Policy();
    }

    public async Task<bool> PostLocationAsync(string deviceId, LocationUpdate location, CancellationToken cancellationToken = default)
    {
        var response = await SendAuthorizedAsync(
            HttpMethod.Post,
            $"/api/v1/devices/{Uri.EscapeDataString(deviceId)}/location",
            location,
            cancellationToken);

        if (!response.IsSuccessStatusCode)
        {
            _logger.LogWarning("Location update failed: {StatusCode} {Reason}", (int)response.StatusCode, response.ReasonPhrase);
            return false;
        }

        return true;
    }

    public async Task<LocationHistoryResponse?> GetLocationHistoryAsync(
        string deviceId,
        DateTime? fromDate = null,
        DateTime? toDate = null,
        string? targetDeviceId = null,
        string precision = "all",
        bool includeGeoIp = false,
        bool includeFamily = false,
        CancellationToken cancellationToken = default)
    {
        var query = new List<string>();
        if (fromDate.HasValue)
            query.Add($"from_date={Uri.EscapeDataString(fromDate.Value.ToUniversalTime().ToString("O"))}");
        if (toDate.HasValue)
            query.Add($"to_date={Uri.EscapeDataString(toDate.Value.ToUniversalTime().ToString("O"))}");
        if (!string.IsNullOrWhiteSpace(targetDeviceId))
            query.Add($"target_device_id={Uri.EscapeDataString(targetDeviceId)}");
        if (!string.IsNullOrWhiteSpace(precision))
            query.Add($"precision={Uri.EscapeDataString(precision)}");
        if (includeGeoIp)
            query.Add("include_geoip=true");
        if (includeFamily)
            query.Add("include_family=true");

        var qs = query.Count > 0 ? $"?{string.Join("&", query)}" : string.Empty;
        var response = await SendAuthorizedAsync(
            HttpMethod.Get,
            $"/api/v1/devices/{Uri.EscapeDataString(deviceId)}/location/history{qs}",
            cancellationToken);

        await ThrowIfErrorAsync(response, cancellationToken);
        return await response.Content.ReadFromJsonAsync<LocationHistoryResponse>(JsonOptions, cancellationToken: cancellationToken);
    }

    public async Task<FamilyLiveLocationsResponse?> GetFamilyLiveLocationsAsync(
        string deviceId,
        CancellationToken cancellationToken = default)
    {
        var response = await SendAuthorizedAsync(
            HttpMethod.Get,
            $"/api/v1/devices/{Uri.EscapeDataString(deviceId)}/location/family",
            cancellationToken);

        await ThrowIfErrorAsync(response, cancellationToken);
        return await response.Content.ReadFromJsonAsync<FamilyLiveLocationsResponse>(JsonOptions, cancellationToken: cancellationToken);
    }

    public async Task<ChildCheckInResponse?> PostLocationCheckInAsync(
        string deviceId,
        double? latitude,
        double? longitude,
        string? note = null,
        CancellationToken cancellationToken = default)
    {
        var payload = new ChildCheckInRequest
        {
            Latitude = latitude,
            Longitude = longitude,
            Note = note,
        };
        var response = await SendAuthorizedAsync(
            HttpMethod.Post,
            $"/api/v1/devices/{Uri.EscapeDataString(deviceId)}/location/check-in",
            payload,
            cancellationToken);

        if (!response.IsSuccessStatusCode)
        {
            _logger.LogWarning("Location check-in failed: {StatusCode} {Reason}", (int)response.StatusCode, response.ReasonPhrase);
            return null;
        }

        return await response.Content.ReadFromJsonAsync<ChildCheckInResponse>(JsonOptions, cancellationToken: cancellationToken);
    }

    public async Task<TimeRequestDto?> PostTimeRequestAsync(
        string deviceId,
        TimeRequestCreate request,
        CancellationToken cancellationToken = default)
    {
        var response = await SendAuthorizedAsync(
            HttpMethod.Post,
            $"/api/v1/devices/{Uri.EscapeDataString(deviceId)}/time-requests",
            request,
            cancellationToken);

        if (!response.IsSuccessStatusCode)
        {
            _logger.LogWarning("Time request failed: {StatusCode} {Reason}", (int)response.StatusCode, response.ReasonPhrase);
            return null;
        }

        return await response.Content.ReadFromJsonAsync<TimeRequestDto>(JsonOptions, cancellationToken: cancellationToken);
    }

    public async Task<IReadOnlyList<TimeRequestDto>> GetRecentTimeRequestsAsync(
        string deviceId,
        CancellationToken cancellationToken = default)
    {
        var response = await SendAuthorizedAsync(
            HttpMethod.Get,
            $"/api/v1/devices/{Uri.EscapeDataString(deviceId)}/time-requests/recent",
            cancellationToken);

        if (!response.IsSuccessStatusCode)
            return Array.Empty<TimeRequestDto>();

        return await response.Content.ReadFromJsonAsync<List<TimeRequestDto>>(JsonOptions, cancellationToken: cancellationToken)
            ?? new List<TimeRequestDto>();
    }

    public Task<bool> CheckInAsync(string deviceId, CancellationToken cancellationToken = default) =>
        CheckInAsync(deviceId, null, cancellationToken);

    public async Task<bool> CheckInAsync(
        string deviceId,
        ProtectionStatus? protectionStatus,
        CancellationToken cancellationToken = default)
    {
        var response = protectionStatus is null
            ? await SendAuthorizedAsync(
                HttpMethod.Post,
                $"/api/v1/devices/{Uri.EscapeDataString(deviceId)}/check-in",
                cancellationToken)
            : await SendAuthorizedAsync(
                HttpMethod.Post,
                $"/api/v1/devices/{Uri.EscapeDataString(deviceId)}/check-in",
                new CheckInRequest { ProtectionStatus = protectionStatus },
                cancellationToken);

        if (!response.IsSuccessStatusCode)
        {
            _logger.LogWarning("Check-in failed: {StatusCode} {Reason}", (int)response.StatusCode, response.ReasonPhrase);
            return false;
        }

        return true;
    }

    public async Task<bool> PostUsageAsync(string deviceId, IReadOnlyList<AppUsageEntry> entries, CancellationToken cancellationToken = default)
    {
        var response = await SendAuthorizedAsync(
            HttpMethod.Post,
            $"/api/v1/devices/{Uri.EscapeDataString(deviceId)}/usage",
            new AppUsagePayload { Entries = entries.ToList() },
            cancellationToken);

        if (!response.IsSuccessStatusCode)
        {
            _logger.LogWarning("App usage ingestion failed: {StatusCode} {Reason}", (int)response.StatusCode, response.ReasonPhrase);
            return false;
        }

        return true;
    }

    public async Task<IReadOnlyList<AppUsageAggregate>> GetUsageAsync(
        string deviceId,
        DateTime? fromDate = null,
        DateTime? toDate = null,
        CancellationToken cancellationToken = default)
    {
        var query = new List<string>();
        if (fromDate.HasValue)
            query.Add($"from_date={Uri.EscapeDataString(fromDate.Value.ToUniversalTime().ToString("O"))}");
        if (toDate.HasValue)
            query.Add($"to_date={Uri.EscapeDataString(toDate.Value.ToUniversalTime().ToString("O"))}");

        var qs = query.Count > 0 ? "?" + string.Join("&", query) : string.Empty;
        var response = await SendAuthorizedAsync(
            HttpMethod.Get,
            $"/api/v1/devices/{Uri.EscapeDataString(deviceId)}/usage{qs}",
            cancellationToken);

        if (!response.IsSuccessStatusCode)
        {
            _logger.LogWarning("Usage fetch failed: {StatusCode} {Reason}", (int)response.StatusCode, response.ReasonPhrase);
            return Array.Empty<AppUsageAggregate>();
        }

        return await response.Content.ReadFromJsonAsync<List<AppUsageAggregate>>(JsonOptions, cancellationToken: cancellationToken)
               ?? new List<AppUsageAggregate>();
    }

    public async Task<IReadOnlyList<AppUsageDaily>> GetUsageDailyAsync(
        string deviceId,
        DateTime? fromDate = null,
        DateTime? toDate = null,
        CancellationToken cancellationToken = default)
    {
        var query = new List<string>();
        if (fromDate.HasValue)
            query.Add($"from_date={Uri.EscapeDataString(fromDate.Value.ToUniversalTime().ToString("O"))}");
        if (toDate.HasValue)
            query.Add($"to_date={Uri.EscapeDataString(toDate.Value.ToUniversalTime().ToString("O"))}");

        var qs = query.Count > 0 ? "?" + string.Join("&", query) : string.Empty;
        var response = await SendAuthorizedAsync(
            HttpMethod.Get,
            $"/api/v1/devices/{Uri.EscapeDataString(deviceId)}/usage/daily{qs}",
            cancellationToken);

        if (!response.IsSuccessStatusCode)
        {
            _logger.LogWarning("Daily usage fetch failed: {StatusCode} {Reason}", (int)response.StatusCode, response.ReasonPhrase);
            return Array.Empty<AppUsageDaily>();
        }

        return await response.Content.ReadFromJsonAsync<List<AppUsageDaily>>(JsonOptions, cancellationToken: cancellationToken)
               ?? new List<AppUsageDaily>();
    }

    public async Task<UpdateManifest?> GetLatestUpdateAsync(
        string platform,
        string currentVersion,
        CancellationToken cancellationToken = default)
    {
        try
        {
            var response = await SendAuthorizedAsync(
                HttpMethod.Get,
                $"/api/v1/updates/latest?platform={Uri.EscapeDataString(platform)}&current_version={Uri.EscapeDataString(currentVersion)}",
                cancellationToken);

            if (!response.IsSuccessStatusCode)
            {
                _logger.LogWarning("Update check failed: {StatusCode} {Reason}", (int)response.StatusCode, response.ReasonPhrase);
                return null;
            }

            return await response.Content.ReadFromJsonAsync<UpdateManifest>(JsonOptions, cancellationToken: cancellationToken);
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Update check error");
            return null;
        }
    }

    public async Task<AlertResponse?> PostAlertAsync(string deviceId, AlertPayload alert, CancellationToken cancellationToken = default)
    {
        var response = await SendAuthorizedAsync(
            HttpMethod.Post,
            $"/api/v1/devices/{Uri.EscapeDataString(deviceId)}/alerts",
            alert,
            cancellationToken);

        if (!response.IsSuccessStatusCode)
        {
            _logger.LogWarning("Alert ingestion failed: {StatusCode} {Reason}", (int)response.StatusCode, response.ReasonPhrase);
            return null;
        }

        return await response.Content.ReadFromJsonAsync<AlertResponse>(JsonOptions, cancellationToken: cancellationToken);
    }

    public async Task<DeviceTriageResponse?> PostTriageAsync(string deviceId, DeviceTriageRequest request, CancellationToken cancellationToken = default)
    {
        try
        {
            var response = await SendAuthorizedAsync(
                HttpMethod.Post,
                $"/api/v1/devices/{Uri.EscapeDataString(deviceId)}/triage",
                request,
                cancellationToken);

            if (!response.IsSuccessStatusCode)
            {
                _logger.LogWarning("LLM triage failed: {StatusCode} {Reason}", (int)response.StatusCode, response.ReasonPhrase);
                return null;
            }

            return await response.Content.ReadFromJsonAsync<DeviceTriageResponse>(JsonOptions, cancellationToken: cancellationToken);
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "LLM triage request error");
            return null;
        }
    }

    private Uri MakeUri(string relativePath)
    {
        var trimmed = relativePath.TrimStart('/');
        return new Uri($"{_baseUrl}/{trimmed}", UriKind.Absolute);
    }

    private static string NormalizeBaseUrl(string baseUrl)
    {
        var trimmed = (baseUrl ?? "http://localhost:8000").Trim().TrimEnd('/');
        if (!trimmed.StartsWith("http://", StringComparison.OrdinalIgnoreCase) &&
            !trimmed.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
        {
            trimmed = "http://" + trimmed;
        }
        return trimmed;
    }

    public static readonly string ClientVersion = ResolveClientVersion();

    private static string ResolveClientVersion()
    {
        var ver = typeof(SproutShieldApiClient).Assembly.GetName().Version;
        return ver is null ? "0.1.0" : $"{ver.Major}.{ver.Minor}.{ver.Build}";
    }

    private Task<HttpResponseMessage> SendAuthorizedAsync(
        HttpMethod method,
        string relativePath,
        CancellationToken cancellationToken) =>
        SendAuthorizedCoreAsync(method, relativePath, null, cancellationToken);

    private Task<HttpResponseMessage> SendAuthorizedAsync<T>(
        HttpMethod method,
        string relativePath,
        T body,
        CancellationToken cancellationToken) =>
        SendAuthorizedCoreAsync(method, relativePath, () => JsonContent.Create(body, options: JsonOptions), cancellationToken);

    private async Task<HttpResponseMessage> SendAuthorizedCoreAsync(
        HttpMethod method,
        string relativePath,
        Func<HttpContent?>? contentFactory,
        CancellationToken cancellationToken)
    {
        await EnsureCredentialsHydratedAsync(cancellationToken);
        var uri = MakeUri(relativePath);

        HttpRequestMessage BuildRequest()
        {
            var req = new HttpRequestMessage(method, uri);
            if (contentFactory is not null)
                req.Content = contentFactory();
            req.Headers.TryAddWithoutValidation("X-SproutShield-Version", ClientVersion);

            if (!string.IsNullOrEmpty(_accessToken))
            {
                req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", _accessToken);
                if (!string.IsNullOrEmpty(_privateKeyPkcs8))
                {
                    var proof = DeviceKeySigner.SignProof(_privateKeyPkcs8, method.Method, uri.AbsolutePath, _accessToken);
                    req.Headers.TryAddWithoutValidation("X-Device-Proof", proof);
                }
            }
            return req;
        }

        var tokenUsed = _accessToken;
        var response = await _httpClient.SendAsync(BuildRequest(), cancellationToken);
        if (response.StatusCode == HttpStatusCode.Unauthorized &&
            !string.IsNullOrEmpty(_deviceId) &&
            !string.IsNullOrEmpty(_refreshToken) &&
            !string.IsNullOrEmpty(_privateKeyPkcs8))
        {
            if (await TryRefreshTokensAsync(tokenUsed, cancellationToken))
            {
                response.Dispose();
                response = await _httpClient.SendAsync(BuildRequest(), cancellationToken);
            }
        }

        return response;
    }

    private async Task EnsureCredentialsHydratedAsync(CancellationToken cancellationToken)
    {
        if (_credentialStore is null)
            return;

        var stored = await _credentialStore.LoadAsync(cancellationToken);
        if (stored is null)
            return;

        SyncFromCredentialSet(stored, includeAccessToken: true);
    }

    private void SyncFromCredentialSet(CredentialSet stored, bool includeAccessToken)
    {
        if (!string.IsNullOrEmpty(stored.DeviceId))
            _deviceId = stored.DeviceId;
        if (includeAccessToken && !string.IsNullOrEmpty(stored.AccessToken))
            _accessToken = stored.AccessToken;
        if (!string.IsNullOrEmpty(stored.RefreshToken))
            _refreshToken = stored.RefreshToken;
        if (!string.IsNullOrEmpty(stored.PrivateKeyPkcs8))
            _privateKeyPkcs8 = stored.PrivateKeyPkcs8;
        if (!string.IsNullOrEmpty(stored.PublicKeySpki))
            _publicKeySpki = stored.PublicKeySpki;
    }

    private async Task<bool> TryRefreshTokensAsync(string? failedAccessToken, CancellationToken cancellationToken)
    {
        await _refreshLock.WaitAsync(cancellationToken);
        FileStream? crossProcessLock = null;
        try
        {
            if (_credentialStore is not null && OperatingSystem.IsWindows())
                crossProcessLock = await AcquireCrossProcessRefreshLockAsync(cancellationToken);

            if (_credentialStore is not null)
            {
                var latest = await _credentialStore.LoadAsync(cancellationToken);
                if (latest is null)
                {
                    _accessToken = null;
                    _refreshToken = null;
                    return false;
                }

                SyncFromCredentialSet(latest, includeAccessToken: false);

                if (!string.IsNullOrEmpty(latest.AccessToken) &&
                    !string.Equals(latest.AccessToken, failedAccessToken, StringComparison.Ordinal))
                {
                    _accessToken = latest.AccessToken;
                    return true;
                }
            }
            else if (!string.IsNullOrEmpty(_accessToken) &&
                     !string.Equals(_accessToken, failedAccessToken, StringComparison.Ordinal))
            {
                return true;
            }

            if (string.IsNullOrEmpty(_deviceId) ||
                string.IsNullOrEmpty(_refreshToken) ||
                string.IsNullOrEmpty(_privateKeyPkcs8))
            {
                return false;
            }

            var refreshPath = $"/api/v1/devices/{Uri.EscapeDataString(_deviceId)}/token/refresh";
            var refreshUri = MakeUri(refreshPath);
            var req = new HttpRequestMessage(HttpMethod.Post, refreshUri)
            {
                Content = JsonContent.Create(new RefreshTokenRequest { RefreshToken = _refreshToken }, options: JsonOptions),
            };
            req.Headers.TryAddWithoutValidation("X-SproutShield-Version", ClientVersion);
            req.Headers.TryAddWithoutValidation(
                "X-Device-Proof",
                DeviceKeySigner.SignProof(_privateKeyPkcs8, "POST", refreshUri.AbsolutePath, _refreshToken));

            var resp = await _httpClient.SendAsync(req, cancellationToken);
            if (!resp.IsSuccessStatusCode)
            {
                if (resp.StatusCode == HttpStatusCode.Unauthorized)
                {
                    _logger.LogWarning("Device token refresh rejected (401); clearing local credentials for re-pairing.");
                    _accessToken = null;
                    _refreshToken = null;
                    if (_credentialStore is not null)
                        await _credentialStore.ClearAsync(cancellationToken);
                }
                return false;
            }

            var refreshed = await resp.Content.ReadFromJsonAsync<RefreshTokenResponse>(JsonOptions, cancellationToken: cancellationToken);
            if (refreshed is null || string.IsNullOrEmpty(refreshed.AccessToken) || string.IsNullOrEmpty(refreshed.RefreshToken))
                return false;

            _accessToken = refreshed.AccessToken;
            _refreshToken = refreshed.RefreshToken;

            if (_credentialStore is not null)
            {
                var existing = await _credentialStore.LoadAsync(cancellationToken) ?? new CredentialSet { DeviceId = _deviceId };
                existing.AccessToken = refreshed.AccessToken;
                existing.RefreshToken = refreshed.RefreshToken;
                if (!string.IsNullOrEmpty(_privateKeyPkcs8))
                    existing.PrivateKeyPkcs8 = _privateKeyPkcs8;
                if (!string.IsNullOrEmpty(_publicKeySpki))
                    existing.PublicKeySpki = _publicKeySpki;
                await _credentialStore.SaveAsync(existing, cancellationToken);
            }

            return true;
        }
        finally
        {
            crossProcessLock?.Dispose();
            _refreshLock.Release();
        }
    }

    private static async Task<FileStream?> AcquireCrossProcessRefreshLockAsync(CancellationToken cancellationToken)
    {
        var lockPath = Path.Combine(SharedStoragePaths.BaseDirectory, "token-refresh.lock");
        var deadline = DateTime.UtcNow.AddSeconds(5);
        while (DateTime.UtcNow < deadline)
        {
            try
            {
                return new FileStream(lockPath, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
            }
            catch (IOException)
            {
                await Task.Delay(25, cancellationToken);
            }
        }
        return null;
    }

    private static async Task ThrowIfErrorAsync(HttpResponseMessage response, CancellationToken cancellationToken)
    {
        if (response.IsSuccessStatusCode)
            return;

        var body = await response.Content.ReadAsStringAsync(cancellationToken);
        throw new SproutShieldApiException(
            $"Request to {response.RequestMessage?.RequestUri} failed with {(int)response.StatusCode}: {body}",
            response.StatusCode,
            body);
    }
}

public sealed class SproutShieldApiException : Exception
{
    public System.Net.HttpStatusCode StatusCode { get; }
    public string ResponseBody { get; }

    public SproutShieldApiException(string message, System.Net.HttpStatusCode statusCode, string responseBody)
        : base(message)
    {
        StatusCode = statusCode;
        ResponseBody = responseBody;
    }
}
