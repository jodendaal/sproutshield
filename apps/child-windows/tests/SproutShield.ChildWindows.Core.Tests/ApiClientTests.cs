using System.Net;
using System.Text.Json;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Configuration;
using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.Tests;

public class ApiClientTests
{
    private static SproutShieldApiClient CreateClient(HttpMessageHandler handler, AgentSettings? settings = null)
    {
        var httpClient = new HttpClient(handler)
        {
            BaseAddress = new Uri("http://localhost:8000"),
        };

        return new SproutShieldApiClient(
            httpClient,
            Options.Create(settings ?? new AgentSettings()),
            NullLogger<SproutShieldApiClient>.Instance);
    }

    [Fact]
    public async Task PairAsync_Returns_Result_On_Success()
    {
        var handler = new TestMessageHandler(request =>
        {
            var response = new PairingResult
            {
                DeviceId = "dev-123",
                AccessToken = "token-456",
                FamilyId = "fam-789",
            };
            return new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(JsonSerializer.Serialize(response)),
            };
        });

        var client = CreateClient(handler);
        var result = await client.PairAsync("ABCDEF", "Kid PC");

        Assert.Equal("dev-123", result.DeviceId);
        Assert.Equal("token-456", result.AccessToken);
        Assert.Equal("fam-789", result.FamilyId);
    }

    [Fact]
    public async Task PairAsync_Throws_On_Invalid_Code()
    {
        var handler = new TestMessageHandler(_ => new HttpResponseMessage(HttpStatusCode.NotFound));
        var client = CreateClient(handler);

        await Assert.ThrowsAsync<SproutShieldApiException>(() => client.PairAsync("BADCODE", "Kid PC"));
    }

    [Fact]
    public async Task GetPolicyAsync_Parses_Rules_And_Rule_Collections()
    {
        var policy = new Policy
        {
            Version = 3,
            Rules = { new PolicyRule { Type = "app", Action = "block", Target = "game.exe" } },
            AppRules = { new AppRule { Name = "Game", Executable = "game.exe" } },
            WebRules = { new WebRule { Host = "blocked.com" } },
        };

        var handler = new TestMessageHandler(_ => new HttpResponseMessage(HttpStatusCode.OK)
        {
            Content = new StringContent(JsonSerializer.Serialize(policy)),
        });

        var client = CreateClient(handler);
        var result = await client.GetPolicyAsync("dev-123");

        Assert.Equal(3, result.Version);
        Assert.Single(result.Rules);
        Assert.Single(result.AppRules);
        Assert.Single(result.WebRules);
    }

    [Fact]
    public async Task GetPolicyAsync_Throws_On_Failure()
    {
        var handler = new TestMessageHandler(_ => new HttpResponseMessage(HttpStatusCode.InternalServerError));
        var client = CreateClient(handler);

        await Assert.ThrowsAsync<SproutShieldApiException>(() => client.GetPolicyAsync("dev-123"));
    }

    [Fact]
    public async Task CheckInAsync_Returns_True_On_Success()
    {
        var handler = new TestMessageHandler(_ => new HttpResponseMessage(HttpStatusCode.OK)
        {
            Content = new StringContent("{\"received\": true}"),
        });

        var client = CreateClient(handler);
        var result = await client.CheckInAsync("dev-123");

        Assert.True(result);
    }

    [Fact]
    public async Task PostAlertAsync_Returns_Response_On_Success()
    {
        var handler = new TestMessageHandler(_ => new HttpResponseMessage(HttpStatusCode.Created)
        {
            Content = new StringContent("{\"id\":\"alert-1\",\"received\":true}"),
        });

        var client = CreateClient(handler);
        var result = await client.PostAlertAsync("dev-123", new AlertPayload
        {
            Category = "test",
            Severity = "low",
            Summary = "summary",
        });

        Assert.NotNull(result);
        Assert.Equal("alert-1", result!.Id);
        Assert.True(result.Received);
    }

    [Fact]
    public async Task PostAlertAsync_Sends_Authorization_Header_When_Token_Set()
    {
        HttpRequestMessage? captured = null;
        var handler = new TestMessageHandler(request =>
        {
            captured = request;
            return new HttpResponseMessage(HttpStatusCode.Created)
            {
                Content = new StringContent("{\"id\":\"alert-1\",\"received\":true}"),
            };
        });

        var client = CreateClient(handler);
        client.SetAccessToken("my-device-token");
        await client.PostAlertAsync("dev-123", new AlertPayload
        {
            Category = "test",
            Severity = "low",
            Summary = "summary",
        });

        Assert.NotNull(captured);
        Assert.NotNull(captured!.Headers.Authorization);
        Assert.Equal("Bearer", captured.Headers.Authorization.Scheme);
        Assert.Equal("my-device-token", captured.Headers.Authorization.Parameter);
    }

    [Fact]
    public async Task PostAlertAsync_Returns_Null_On_Failure()
    {
        var handler = new TestMessageHandler(_ => new HttpResponseMessage(HttpStatusCode.BadRequest));
        var client = CreateClient(handler);

        var result = await client.PostAlertAsync("dev-123", new AlertPayload
        {
            Category = "test",
            Summary = "summary",
        });

        Assert.Null(result);
    }

    [Fact]
    public void ClientVersion_Matches_Root_Version_File()
    {
        // The auto-updater reinstalls whenever ClientVersion < latest release tag, so they must agree.
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir is not null && !File.Exists(Path.Combine(dir.FullName, "VERSION")))
            dir = dir.Parent;

        Assert.NotNull(dir);
        var expected = File.ReadAllText(Path.Combine(dir.FullName, "VERSION")).Trim();
        Assert.Equal(expected, SproutShieldApiClient.ClientVersion);
    }
}
