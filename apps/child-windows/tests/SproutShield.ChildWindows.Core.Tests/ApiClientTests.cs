using System.Net;
using System.Text.Json;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Configuration;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Security;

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

    [Fact]
    public async Task PairAsync_Sends_PublicKey_And_CheckIn_Attaches_Verifiable_Proof()
    {
        string? capturedPairBody = null;
        string? capturedProof = null;
        string? capturedPath = null;

        var handler = new TestMessageHandler(request =>
        {
            if (request.RequestUri!.AbsolutePath == "/api/v1/devices/pair")
            {
                capturedPairBody = request.Content!.ReadAsStringAsync().GetAwaiter().GetResult();
                return new HttpResponseMessage(HttpStatusCode.OK)
                {
                    Content = new StringContent(JsonSerializer.Serialize(new PairingResult
                    {
                        DeviceId = "dev-pop-1",
                        AccessToken = "access-1",
                        RefreshToken = "refresh-1",
                        ExpiresIn = 3600,
                        FamilyId = "fam-1",
                    })),
                };
            }

            capturedPath = request.RequestUri.AbsolutePath;
            capturedProof = request.Headers.TryGetValues("X-Device-Proof", out var vals) ? vals.Single() : null;
            return new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent("{\"received\": true}"),
            };
        });

        var client = CreateClient(handler);
        var pair = await client.PairAsync("ABCDEFGH", "Kid PC");

        Assert.NotNull(capturedPairBody);
        Assert.Contains("\"public_key\"", capturedPairBody);
        Assert.False(string.IsNullOrWhiteSpace(pair.PrivateKeyPkcs8));
        Assert.False(string.IsNullOrWhiteSpace(pair.PublicKeySpki));
        Assert.Equal("refresh-1", pair.RefreshToken);

        var ok = await client.CheckInAsync("dev-pop-1");
        Assert.True(ok);
        Assert.NotNull(capturedProof);
        Assert.Equal("/api/v1/devices/dev-pop-1/check-in", capturedPath);
        Assert.True(DeviceKeySigner.VerifyProof(pair.PublicKeySpki, capturedProof!, "POST", capturedPath!, "access-1"));
    }

    [Fact]
    public async Task SendAuthorized_Refreshes_Token_On_401_And_Retries_With_Proof()
    {
        var keys = DeviceKeySigner.GenerateKeyPair();
        var calls = new List<string>();
        string? retryAuth = null;
        string? refreshProof = null;

        var handler = new TestMessageHandler(request =>
        {
            var path = request.RequestUri!.AbsolutePath;
            calls.Add(path);

            if (path.EndsWith("/token/refresh"))
            {
                refreshProof = request.Headers.TryGetValues("X-Device-Proof", out var vals) ? vals.Single() : null;
                return new HttpResponseMessage(HttpStatusCode.OK)
                {
                    Content = new StringContent(JsonSerializer.Serialize(new RefreshTokenResponse
                    {
                        AccessToken = "access-2",
                        RefreshToken = "refresh-2",
                        ExpiresIn = 3600,
                    })),
                };
            }

            var auth = request.Headers.Authorization?.Parameter;
            if (auth == "access-1")
                return new HttpResponseMessage(HttpStatusCode.Unauthorized);

            retryAuth = auth;
            return new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(JsonSerializer.Serialize(new Policy { Version = 7 })),
            };
        });

        var client = CreateClient(handler);
        client.SetCredentials("dev-1", "access-1", "refresh-1", keys.PrivateKeyPkcs8Base64);

        var policy = await client.GetPolicyAsync("dev-1");
        Assert.Equal(7, policy.Version);
        Assert.Equal("access-2", retryAuth);
        Assert.NotNull(refreshProof);
        Assert.True(DeviceKeySigner.VerifyProof(keys.PublicKeySpkiBase64, refreshProof!, "POST", "/api/v1/devices/dev-1/token/refresh", "refresh-1"));
        Assert.Equal(new[] { "/api/v1/devices/dev-1/policy", "/api/v1/devices/dev-1/token/refresh", "/api/v1/devices/dev-1/policy" }, calls);
    }

    [Fact]
    public async Task GetLocationHistoryAsync_Parses_Devices_Stops_And_Precision()
    {
        string? capturedQuery = null;
        var handler = new TestMessageHandler(request =>
        {
            capturedQuery = request.RequestUri!.Query;
            var json = """
            {
              "retention_days": 30,
              "from_date": "2026-12-09T00:00:00Z",
              "to_date": "2026-12-09T23:59:59Z",
              "devices": [
                {
                  "device_id": "phone-1",
                  "device_name": "Sam Phone",
                  "person_name": "Sam",
                  "platform": "android",
                  "points": [
                    {
                      "id": "p1",
                      "latitude": 51.5,
                      "longitude": -0.1,
                      "timestamp": "2026-12-09T08:00:00Z",
                      "source": "gps",
                      "precision": "precise",
                      "accuracy_meters": 12.5
                    }
                  ],
                  "stops": [
                    {
                      "id": "s1",
                      "device_id": "phone-1",
                      "latitude": 51.5,
                      "longitude": -0.1,
                      "place_name": "Home",
                      "started_at": "2026-12-09T08:00:00Z",
                      "ended_at": "2026-12-09T08:20:00Z",
                      "duration_seconds": 1200,
                      "point_count": 3,
                      "has_check_in": false,
                      "check_in_notes": []
                    }
                  ],
                  "summary": {
                    "total_distance_meters": 1250.0,
                    "stop_count": 1,
                    "point_count": 1,
                    "moving_seconds": 300
                  }
                }
              ],
              "places": []
            }
            """;
            return new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent(json) };
        });

        var client = CreateClient(handler);
        client.SetAccessToken("tok-1");
        var res = await client.GetLocationHistoryAsync("pc-1", precision: "precise");

        Assert.NotNull(res);
        Assert.Equal(30, res!.RetentionDays);
        Assert.Single(res.Devices);
        Assert.Equal("Home", res.Devices[0].Stops[0].PlaceName);
        Assert.Equal("precise", res.Devices[0].Points[0].Precision);
        Assert.Contains("precision=precise", capturedQuery);
    }
}
