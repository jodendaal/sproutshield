using Microsoft.Extensions.Logging.Abstractions;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Reporting;
using SproutShield.ChildWindows.Core.Security;

namespace SproutShield.ChildWindows.Core.Tests;

public class AlertReporterTests
{
    private static AlertReporter CreateReporter(
        ISproutShieldApiClient api,
        ICredentialStore store,
        IOfflineAlertStore offlineStore,
        bool llmEnabled = false)
    {
        var policyProvider = new CurrentPolicyProvider();
        if (llmEnabled)
        {
            policyProvider.UpdatePolicy(new Policy
            {
                MlSettings = new MlSettings { LlmAnalysisEnabled = true, MlModel = "keeper_v1" }
            });
        }
        return new AlertReporter(api, store, offlineStore, policyProvider, NullLogger<AlertReporter>.Instance);
    }

    [Fact]
    public async Task ReportAsync_Returns_Null_When_Not_Paired()
    {
        var store = new InMemoryCredentialStore();
        var offlineStore = new InMemoryOfflineAlertStore();
        var api = new MockSproutShieldApiClient(NullLogger<MockSproutShieldApiClient>.Instance);
        var reporter = CreateReporter(api, store, offlineStore);

        var result = await reporter.ReportAsync(new AlertPayload
        {
            Category = "test",
            Summary = "test",
        });

        Assert.Null(result);
    }

    [Fact]
    public async Task ReportAsync_Sets_Token_And_Posts_Alert()
    {
        var store = new InMemoryCredentialStore();
        await store.SaveAsync(new CredentialSet
        {
            DeviceId = "dev-1",
            AccessToken = "token-1",
            FamilyId = "fam-1",
        });

        var offlineStore = new InMemoryOfflineAlertStore();
        var api = new MockSproutShieldApiClient(NullLogger<MockSproutShieldApiClient>.Instance);
        var reporter = CreateReporter(api, store, offlineStore);

        var result = await reporter.ReportAsync(new AlertPayload
        {
            Category = "bullying",
            Severity = "high",
            Summary = "Concerning message",
        });

        Assert.NotNull(result);
        Assert.True(result!.Received);
        Assert.Equal("1", result.Id);
    }

    [Fact]
    public async Task ReportAsync_Queues_Failed_Alert()
    {
        var store = new InMemoryCredentialStore();
        await store.SaveAsync(new CredentialSet
        {
            DeviceId = "dev-1",
            AccessToken = "token-1",
            FamilyId = "fam-1",
        });

        var offlineStore = new InMemoryOfflineAlertStore();
        var api = new FailingSproutShieldApiClient();
        var reporter = CreateReporter(api, store, offlineStore);

        var result = await reporter.ReportAsync(new AlertPayload
        {
            Category = "bullying",
            Severity = "high",
            Summary = "Concerning message",
        });

        Assert.Null(result);
        var queued = await offlineStore.DequeueAsync();
        Assert.Single(queued);
        Assert.Equal("bullying", queued[0].Payload.Category);
    }

    [Fact]
    public async Task ReportAsync_Triages_When_Llm_Enabled_And_FeedbackText_Present()
    {
        var store = new InMemoryCredentialStore();
        await store.SaveAsync(new CredentialSet
        {
            DeviceId = "dev-1",
            AccessToken = "token-1",
            FamilyId = "fam-1",
        });

        var offlineStore = new InMemoryOfflineAlertStore();
        var api = new MockSproutShieldApiClient(NullLogger<MockSproutShieldApiClient>.Instance);
        var reporter = CreateReporter(api, store, offlineStore, llmEnabled: true);

        var result = await reporter.ReportAsync(new AlertPayload
        {
            Category = "scams",
            Severity = "high",
            Summary = "Scam detected",
            FeedbackText = "Send me your bank details",
            Source = "Discord",
        });

        Assert.NotNull(result);
        Assert.True(result!.Received);
    }

    [Fact]
    public async Task ReportAsync_Queues_Instead_Of_LocalFallback_When_Triage_Fails()
    {
        var store = new InMemoryCredentialStore();
        await store.SaveAsync(new CredentialSet { DeviceId = "dev-1", AccessToken = "token-1", FamilyId = "fam-1" });
        var offlineStore = new InMemoryOfflineAlertStore();
        var api = new RecordingTriageApiClient { TriageHandler = _ => null };
        var reporter = CreateReporter(api, store, offlineStore, llmEnabled: true);

        var result = await reporter.ReportAsync(new AlertPayload
        {
            Category = "scams",
            Severity = "high",
            Summary = "Scam detected",
            FeedbackText = "Send me your bank details",
            Fingerprint = "fp-1",
            Source = "Discord",
        });

        Assert.Null(result);
        Assert.Equal(1, api.TriageCallCount);
        Assert.Equal(0, api.AlertCallCount);
        var queued = await offlineStore.DequeueAsync();
        Assert.Single(queued);
        Assert.Equal("fp-1", queued[0].Payload.Fingerprint);
    }

    [Fact]
    public async Task ReportAsync_Skips_Duplicate_TriageCall_When_TriageAlreadyAttempted()
    {
        var store = new InMemoryCredentialStore();
        await store.SaveAsync(new CredentialSet { DeviceId = "dev-1", AccessToken = "token-1", FamilyId = "fam-1" });
        var offlineStore = new InMemoryOfflineAlertStore();
        var api = new RecordingTriageApiClient();
        var reporter = CreateReporter(api, store, offlineStore, llmEnabled: true);

        var result = await reporter.ReportAsync(new AlertPayload
        {
            Category = "scams",
            Severity = "high",
            Summary = "Scam detected",
            FeedbackText = "Send me your bank details",
            Fingerprint = "fp-dup-triage",
            TriageAlreadyAttempted = true,
        });

        Assert.Null(result);
        Assert.Equal(0, api.TriageCallCount);
        Assert.Equal(0, api.AlertCallCount);
        Assert.Single(await offlineStore.DequeueAsync());
    }

    [Fact]
    public async Task ReportAsync_Deduplicates_Queued_Alerts_By_Fingerprint()
    {
        var store = new InMemoryCredentialStore();
        await store.SaveAsync(new CredentialSet { DeviceId = "dev-1", AccessToken = "token-1", FamilyId = "fam-1" });
        var offlineStore = new InMemoryOfflineAlertStore();
        var api = new RecordingTriageApiClient { TriageHandler = _ => null };
        var reporter = CreateReporter(api, store, offlineStore, llmEnabled: true);

        var payload = new AlertPayload
        {
            Category = "scams",
            Severity = "high",
            Summary = "Scam detected",
            FeedbackText = "Send me your bank details",
            Fingerprint = "fp-same",
            TriageAlreadyAttempted = true,
        };

        await reporter.ReportAsync(payload);
        await reporter.ReportAsync(payload);

        Assert.Single(await offlineStore.DequeueAsync());
    }

    [Fact]
    public async Task FlushAsync_Retries_Triage_And_Removes_When_Succeeded()
    {
        var store = new InMemoryCredentialStore();
        await store.SaveAsync(new CredentialSet { DeviceId = "dev-1", AccessToken = "token-1", FamilyId = "fam-1" });
        var offlineStore = new InMemoryOfflineAlertStore();
        await offlineStore.EnqueueAsync(new AlertPayload
        {
            Category = "scams",
            Severity = "high",
            Summary = "Scam 1",
            FeedbackText = "text 1",
            Fingerprint = "fp-a",
        });
        await offlineStore.EnqueueAsync(new AlertPayload
        {
            Category = "grooming",
            Severity = "review",
            Summary = "Grooming 2",
            FeedbackText = "text 2",
            Fingerprint = "fp-b",
        });

        var api = new RecordingTriageApiClient
        {
            TriageHandler = req => new DeviceTriageResponse
            {
                Triaged = true,
                AlertCreated = req.Fingerprint == "fp-a",
                Suppressed = req.Fingerprint != "fp-a",
                AlertId = req.Fingerprint == "fp-a" ? "srv-1" : null,
            }
        };
        var reporter = CreateReporter(api, store, offlineStore, llmEnabled: true);

        await reporter.FlushAsync();

        Assert.Equal(2, api.TriageCallCount);
        Assert.Equal(0, api.AlertCallCount);
        Assert.Empty(await offlineStore.DequeueAsync());
    }

    [Fact]
    public async Task FlushAsync_Keeps_Item_Queued_When_Triage_Fails_Within_Ttl()
    {
        var store = new InMemoryCredentialStore();
        await store.SaveAsync(new CredentialSet { DeviceId = "dev-1", AccessToken = "token-1", FamilyId = "fam-1" });
        var offlineStore = new InMemoryOfflineAlertStore();
        var now = DateTimeOffset.UtcNow;
        await offlineStore.EnqueueAsync(new AlertPayload
        {
            Category = "scams",
            Severity = "high",
            Summary = "Scam 1",
            FeedbackText = "text 1",
            Fingerprint = "fp-within-ttl",
        });

        var policyProvider = new CurrentPolicyProvider();
        policyProvider.UpdatePolicy(new Policy { MlSettings = new MlSettings { LlmAnalysisEnabled = true, MlModel = "keeper_v1" } });
        var api = new RecordingTriageApiClient { TriageHandler = _ => null };
        var reporter = new AlertReporter(
            api,
            store,
            offlineStore,
            policyProvider,
            NullLogger<AlertReporter>.Instance,
            triageFallbackTtl: TimeSpan.FromMinutes(20),
            utcNow: () => now.AddMinutes(5));

        await reporter.FlushAsync();

        Assert.Equal(1, api.TriageCallCount);
        Assert.Equal(0, api.AlertCallCount);
        Assert.Single(await offlineStore.DequeueAsync());
    }

    [Fact]
    public async Task FlushAsync_Falls_Back_To_Direct_Alert_After_Ttl_Expires()
    {
        var store = new InMemoryCredentialStore();
        await store.SaveAsync(new CredentialSet { DeviceId = "dev-1", AccessToken = "token-1", FamilyId = "fam-1" });
        var offlineStore = new InMemoryOfflineAlertStore();
        var now = DateTimeOffset.UtcNow;
        await offlineStore.EnqueueAsync(new AlertPayload
        {
            Category = "scams",
            Severity = "high",
            Summary = "Scam 1",
            FeedbackText = "text 1",
            Fingerprint = "fp-expired",
        });

        var policyProvider = new CurrentPolicyProvider();
        policyProvider.UpdatePolicy(new Policy { MlSettings = new MlSettings { LlmAnalysisEnabled = true, MlModel = "keeper_v1" } });
        var api = new RecordingTriageApiClient { TriageHandler = _ => null };
        var reporter = new AlertReporter(
            api,
            store,
            offlineStore,
            policyProvider,
            NullLogger<AlertReporter>.Instance,
            triageFallbackTtl: TimeSpan.FromMinutes(20),
            utcNow: () => now.AddMinutes(25));

        await reporter.FlushAsync();

        Assert.Equal(1, api.TriageCallCount);
        Assert.Equal(1, api.AlertCallCount);
        Assert.Empty(await offlineStore.DequeueAsync());
    }

    private sealed class RecordingTriageApiClient : ISproutShieldApiClient
    {
        public int TriageCallCount { get; private set; }
        public int AlertCallCount { get; private set; }
        public Func<DeviceTriageRequest, DeviceTriageResponse?>? TriageHandler { get; init; }

        public void SetAccessToken(string accessToken) { }
        public void SetBaseUrl(string baseUrl) { }

        public Task<DeviceTriageResponse?> PostTriageAsync(string deviceId, DeviceTriageRequest request, CancellationToken cancellationToken = default)
        {
            TriageCallCount++;
            return Task.FromResult(TriageHandler is not null ? TriageHandler(request) : null);
        }

        public Task<AlertResponse?> PostAlertAsync(string deviceId, AlertPayload alert, CancellationToken cancellationToken = default)
        {
            AlertCallCount++;
            return Task.FromResult<AlertResponse?>(new AlertResponse { Id = AlertCallCount.ToString(), Received = true });
        }

        public Task<PairingResult> PairAsync(string pairingCode, string deviceName, CancellationToken cancellationToken = default) => Task.FromResult(new PairingResult());
        public Task<Policy> GetPolicyAsync(string deviceId, CancellationToken cancellationToken = default) => Task.FromResult(new Policy());
        public Task<bool> PostLocationAsync(string deviceId, LocationUpdate location, CancellationToken cancellationToken = default) => Task.FromResult(true);
        public Task<bool> CheckInAsync(string deviceId, CancellationToken cancellationToken = default) => Task.FromResult(true);
        public Task<bool> PostUsageAsync(string deviceId, IReadOnlyList<AppUsageEntry> entries, CancellationToken cancellationToken = default) => Task.FromResult(true);
        public Task<IReadOnlyList<AppUsageAggregate>> GetUsageAsync(string deviceId, DateTime? fromDate = null, DateTime? toDate = null, CancellationToken cancellationToken = default) => Task.FromResult<IReadOnlyList<AppUsageAggregate>>(Array.Empty<AppUsageAggregate>());
        public Task<IReadOnlyList<AppUsageDaily>> GetUsageDailyAsync(string deviceId, DateTime? fromDate = null, DateTime? toDate = null, CancellationToken cancellationToken = default) => Task.FromResult<IReadOnlyList<AppUsageDaily>>(Array.Empty<AppUsageDaily>());
        public Task<UpdateManifest?> GetLatestUpdateAsync(string platform, string currentVersion, CancellationToken cancellationToken = default) => Task.FromResult<UpdateManifest?>(null);
    }
}
