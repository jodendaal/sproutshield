using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;
using SproutShield.ChildWindows.Core.Configuration;
using SproutShield.ChildWindows.Core.Models;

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
    private string _baseUrl;
    private string? _accessToken;

    public SproutShieldApiClient(HttpClient httpClient, IOptions<AgentSettings> options, ILogger<SproutShieldApiClient> logger)
    {
        _httpClient = httpClient ?? throw new ArgumentNullException(nameof(httpClient));
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
        _baseUrl = NormalizeBaseUrl(options?.Value.BaseUrl ?? "http://localhost:8000");

        _httpClient.DefaultRequestHeaders.Add("Accept", "application/json");
    }

    public void SetAccessToken(string accessToken)
    {
        _accessToken = accessToken;
    }

    public void SetBaseUrl(string baseUrl)
    {
        _baseUrl = NormalizeBaseUrl(baseUrl);
    }

    public async Task<PairingResult> PairAsync(string pairingCode, string deviceName, CancellationToken cancellationToken = default)
    {
        var request = new PairDeviceRequest
        {
            PairingCode = pairingCode,
            DeviceName = deviceName,
        };

        var response = await _httpClient.PostAsJsonAsync(MakeUri("/api/v1/devices/pair"), request, JsonOptions, cancellationToken);
        await ThrowIfErrorAsync(response, cancellationToken);

        var result = await response.Content.ReadFromJsonAsync<PairingResult>(JsonOptions, cancellationToken: cancellationToken);
        if (result is null)
            throw new InvalidOperationException("Backend returned an empty pairing response.");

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

    private async Task<HttpResponseMessage> SendAuthorizedAsync(
        HttpMethod method,
        string relativePath,
        CancellationToken cancellationToken)
    {
        var request = new HttpRequestMessage(method, MakeUri(relativePath));
        request.Headers.TryAddWithoutValidation("X-SproutShield-Version", ClientVersion);

        if (!string.IsNullOrEmpty(_accessToken))
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", _accessToken);

        return await _httpClient.SendAsync(request, cancellationToken);
    }

    private async Task<HttpResponseMessage> SendAuthorizedAsync<T>(
        HttpMethod method,
        string relativePath,
        T body,
        CancellationToken cancellationToken)
    {
        var request = new HttpRequestMessage(method, MakeUri(relativePath));
        request.Content = JsonContent.Create(body, options: JsonOptions);
        request.Headers.TryAddWithoutValidation("X-SproutShield-Version", ClientVersion);

        if (!string.IsNullOrEmpty(_accessToken))
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", _accessToken);

        return await _httpClient.SendAsync(request, cancellationToken);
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
