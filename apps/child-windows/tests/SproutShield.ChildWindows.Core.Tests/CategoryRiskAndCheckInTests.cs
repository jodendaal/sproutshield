using System.Net;
using System.Text;
using System.Text.Json;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Configuration;
using SproutShield.ChildWindows.Core.ML;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Security;

namespace SproutShield.ChildWindows.Core.Tests;

public class CategoryRiskAndCheckInTests
{
    [Fact]
    public void EvaluateProbs_Skips_Disabled_Top_Category_And_Returns_Second_Highest()
    {
        // Category 5 = hate-speech, Category 12 = bullying
        var probs = Enumerable.Range(0, LighthouseConfig.Categories.Count)
            .Select(_ => new[] { 0.99f, 0.01f, 0f, 0f })
            .ToArray();

        int hateIdx = LighthouseConfig.Categories.ToList().IndexOf("hate-speech");
        int bullyingIdx = LighthouseConfig.Categories.ToList().IndexOf("bullying");

        probs[hateIdx] = new[] { 0.05f, 0.01f, 0.02f, 0.92f }; // hate-speech high (0.95 risk)
        probs[bullyingIdx] = new[] { 0.10f, 0.02f, 0.03f, 0.85f }; // bullying high (0.90 risk)

        var settings = new Dictionary<string, CategoryRiskSetting>
        {
            ["hate_speech"] = new CategoryRiskSetting { Enabled = false },
        };

        var result = TextRiskAnalyzer.EvaluateProbs(probs, 0.8f, 5, settings, defaultThreshold: 0.8f);
        Assert.NotNull(result);
        Assert.Equal("bullying", result!.Category);
        Assert.Equal("high", result.Severity);
    }

    [Fact]
    public void EvaluateProbs_Uses_Lower_PerCategory_Threshold_When_Configured()
    {
        // Category 7 = scams
        var probs = Enumerable.Range(0, LighthouseConfig.Categories.Count)
            .Select(_ => new[] { 0.99f, 0.01f, 0f, 0f })
            .ToArray();
        int scamsIdx = LighthouseConfig.Categories.ToList().IndexOf("scams");
        probs[scamsIdx] = new[] { 0.30f, 0.02f, 0.68f, 0f }; // scams review (0.70 risk)

        var ml = new MlSettings
        {
            RiskThreshold = 0.8f,
            CategorySettings = new Dictionary<string, CategoryRiskSetting>
            {
                ["scams"] = new CategoryRiskSetting { Enabled = true, Threshold = 0.65f },
            },
        };

        // Global minRisk would reject 0.70, but minPreScreenThreshold allows 0.65 through
        var preGate = ml.GetMinPreScreenThreshold();
        Assert.Equal(0.65f, preGate);

        var result = TextRiskAnalyzer.EvaluateProbs(probs, preGate, 3, ml.CategorySettings, ml.RiskThreshold);
        Assert.NotNull(result);
        Assert.Equal("scams", result!.Category);
        Assert.True(ml.IsCategoryEnabled(result.Category));
        Assert.True(result.Risk >= ml.GetEffectiveThreshold(result.Category));
    }

    [Fact]
    public async Task PostLocationCheckInAsync_Posts_Payload_And_Parses_Response()
    {
        string? capturedBody = null;
        string? capturedPath = null;
        var handler = new TestMessageHandler(req =>
        {
            capturedPath = req.RequestUri?.AbsolutePath;
            capturedBody = req.Content!.ReadAsStringAsync().GetAwaiter().GetResult();
            var json = JsonSerializer.Serialize(new
            {
                received = true,
                alert_id = "alert-123",
                matched_place = "School",
                summary = "Sam Phone checked in at School: Arrived safely",
            });
            return new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(json, Encoding.UTF8, "application/json"),
            };
        });

        using var httpClient = new HttpClient(handler);
        var client = new SproutShieldApiClient(
            httpClient,
            Options.Create(new AgentSettings { BaseUrl = "http://localhost:8000", ApiVersion = "api/v1" }),
            NullLogger<SproutShieldApiClient>.Instance,
            new InMemoryCredentialStore());
        client.SetAccessToken("test-token");

        var response = await client.PostLocationCheckInAsync("dev-1", 51.51, -0.12, "Arrived safely");

        Assert.Equal("/api/v1/devices/dev-1/location/check-in", capturedPath);
        Assert.NotNull(capturedBody);
        Assert.Contains("Arrived safely", capturedBody);
        Assert.NotNull(response);
        Assert.True(response!.Received);
        Assert.Equal("School", response.MatchedPlace);
        Assert.Equal("alert-123", response.AlertId);
    }
}
