using Microsoft.Extensions.Logging;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Security;

namespace SproutShield.ChildWindows.Core.Reporting;

/// <summary>
/// Helper that posts alerts to /devices/{device_id}/alerts using the stored device token,
/// queuing failed alerts for retry when the network is unavailable.
/// </summary>
public sealed class AlertReporter : IAlertReporter
{
    private readonly ISproutShieldApiClient _apiClient;
    private readonly ICredentialStore _credentialStore;
    private readonly IOfflineAlertStore _offlineStore;
    private readonly ICurrentPolicyProvider _policyProvider;
    private readonly ILogger<AlertReporter> _logger;

    public AlertReporter(
        ISproutShieldApiClient apiClient,
        ICredentialStore credentialStore,
        IOfflineAlertStore offlineStore,
        ICurrentPolicyProvider policyProvider,
        ILogger<AlertReporter> logger)
    {
        _apiClient = apiClient ?? throw new ArgumentNullException(nameof(apiClient));
        _credentialStore = credentialStore ?? throw new ArgumentNullException(nameof(credentialStore));
        _offlineStore = offlineStore ?? throw new ArgumentNullException(nameof(offlineStore));
        _policyProvider = policyProvider ?? throw new ArgumentNullException(nameof(policyProvider));
        _logger = logger ?? throw new ArgumentNullException(nameof(logger));
    }

    public async Task<AlertResponse?> ReportAsync(AlertPayload alert, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(alert);

        var credentials = await _credentialStore.LoadAsync(cancellationToken);
        if (credentials is null)
        {
            _logger.LogWarning("Cannot report alert: device is not paired.");
            return null;
        }

        _apiClient.SetAccessToken(credentials.AccessToken);

        if (ShouldTriage(alert))
        {
            var triage = await PostTriageAsync(credentials.DeviceId, alert, cancellationToken);
            if (triage is { Triaged: true })
            {
                if (triage.AlertCreated)
                {
                    _logger.LogInformation("Alert triaged and created: {Category} ({Summary})", alert.Category, alert.Summary);
                    return new AlertResponse { Id = triage.AlertId ?? string.Empty, Received = true };
                }

                _logger.LogInformation("Alert triaged and suppressed: {Category} ({Summary})", alert.Category, alert.Summary);
                return null;
            }
        }

        try
        {
            var response = await _apiClient.PostAlertAsync(credentials.DeviceId, alert, cancellationToken);

            if (response is { Received: true })
            {
                _logger.LogInformation("Alert reported: {Category} ({Summary})", alert.Category, alert.Summary);
                return response;
            }
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Alert report failed; queueing for retry.");
        }

        await _offlineStore.EnqueueAsync(alert, cancellationToken);
        return null;
    }

    public async Task FlushAsync(CancellationToken cancellationToken = default)
    {
        var credentials = await _credentialStore.LoadAsync(cancellationToken);
        if (credentials is null)
        {
            _logger.LogWarning("Cannot flush alert queue: device is not paired.");
            return;
        }

        _apiClient.SetAccessToken(credentials.AccessToken);
        var queued = await _offlineStore.DequeueAsync(cancellationToken);
        foreach (var item in queued)
        {
            try
            {
                if (ShouldTriage(item.Payload))
                {
                    var triage = await PostTriageAsync(credentials.DeviceId, item.Payload, cancellationToken);
                    if (triage is { Triaged: true })
                    {
                        await _offlineStore.RemoveAsync(item, cancellationToken);
                        if (triage.AlertCreated)
                        {
                            _logger.LogInformation("Flushed queued alert via triage: {Category}", item.Payload.Category);
                        }
                        else
                        {
                            _logger.LogInformation("Queued alert suppressed by triage: {Category}", item.Payload.Category);
                        }
                        continue;
                    }
                }

                var response = await _apiClient.PostAlertAsync(credentials.DeviceId, item.Payload, cancellationToken);
                if (response is { Received: true })
                {
                    await _offlineStore.RemoveAsync(item, cancellationToken);
                    _logger.LogInformation("Flushed queued alert: {Category}", item.Payload.Category);
                }
                else
                {
                    break;
                }
            }
            catch (Exception ex)
            {
                _logger.LogWarning(ex, "Failed to flush queued alert; will retry later.");
                break;
            }
        }

        await _offlineStore.PruneAsync(TimeSpan.FromDays(7), cancellationToken);
    }

    private bool ShouldTriage(AlertPayload alert)
    {
        if (string.IsNullOrWhiteSpace(alert.FeedbackText))
            return false;

        var ml = _policyProvider.GetCurrentPolicy().MlSettings;
        return ml.LlmAnalysisEnabled && !string.IsNullOrWhiteSpace(ml.MlModel);
    }

    private async Task<DeviceTriageResponse?> PostTriageAsync(string deviceId, AlertPayload alert, CancellationToken cancellationToken)
    {
        try
        {
            return await _apiClient.PostTriageAsync(
                deviceId,
                new DeviceTriageRequest
                {
                    Text = alert.FeedbackText!,
                    Source = alert.Source ?? "unknown",
                    Domain = alert.Domain,
                    LocalCategory = alert.Category,
                    LocalSeverity = alert.Severity,
                    LocalConfidence = alert.Confidence,
                    Fingerprint = alert.Fingerprint,
                },
                cancellationToken);
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Triage request failed; will fall back to direct alert.");
            return null;
        }
    }
}
