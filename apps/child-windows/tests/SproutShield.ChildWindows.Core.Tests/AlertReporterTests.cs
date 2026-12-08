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
}
