using System.ComponentModel;
using System.Net;
using System.Text.Json;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Configuration;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Reporting;
using SproutShield.ChildWindows.Core.Security;
using SproutShield.ChildWindows.Tray;
using SproutShield.ChildWindows.Tray.ViewModels;

namespace SproutShield.ChildWindows.Core.Tests;

public class UpdateCheckViewModelTests
{
    [Theory]
    [InlineData(false, false)]
    [InlineData(true, false)]
    [InlineData(true, true)]
    public async Task Check_Shows_Result_And_Only_Offers_Install_For_Available_Updates(bool available, bool required)
    {
        using var httpClient = new HttpClient(new TestMessageHandler(request =>
        {
            Assert.Equal($"/api/v1/updates/latest?platform=windows&current_version={SproutShieldApiClient.ClientVersion}", request.RequestUri!.PathAndQuery);
            return Response(available, required);
        }));
        var viewModel = CreateViewModel(httpClient);

        await CheckAsync(viewModel);

        Assert.False(viewModel.IsUpdateBusy);
        Assert.Equal(available, viewModel.HasAvailableUpdate);
        Assert.Equal(available, viewModel.InstallUpdateCommand.CanExecute(null));
        Assert.Contains(available ? "available: v99.0.0" : "You're up to date", viewModel.UpdateStatus);
        if (required)
            Assert.StartsWith("Required update", viewModel.UpdateStatus);
    }

    [Fact]
    public async Task Recheck_Clears_Stale_Update_And_Failure_Does_Not_Report_Up_To_Date()
    {
        var handler = new DeferredHandler();
        using var httpClient = new HttpClient(handler);
        var viewModel = CreateViewModel(httpClient);
        var firstCheck = CheckAsync(viewModel);

        Assert.True(viewModel.IsUpdateBusy);
        Assert.False(viewModel.CheckForUpdatesCommand.CanExecute(null));
        Assert.False(viewModel.InstallUpdateCommand.CanExecute(null));
        Assert.Equal("Checking for updates...", viewModel.UpdateStatus);

        handler.Response.SetResult(Response(available: true));
        await firstCheck;
        Assert.True(viewModel.HasAvailableUpdate);

        handler.Response = new(TaskCreationOptions.RunContinuationsAsynchronously);
        var retry = CheckAsync(viewModel);
        Assert.False(viewModel.HasAvailableUpdate);
        handler.Response.SetResult(new HttpResponseMessage(HttpStatusCode.ServiceUnavailable));
        await retry;

        Assert.Contains("Could not check for updates", viewModel.UpdateStatus);
        Assert.False(viewModel.HasAvailableUpdate);
        Assert.False(viewModel.InstallUpdateCommand.CanExecute(null));
        Assert.True(viewModel.CheckForUpdatesCommand.CanExecute(null));
    }

    private static HttpResponseMessage Response(bool available, bool required = false) => new(HttpStatusCode.OK)
    {
        Content = new StringContent(JsonSerializer.Serialize(new UpdateManifest
        {
            Platform = "windows",
            LatestVersion = "99.0.0",
            UpdateAvailable = available,
            Required = required,
        })),
    };

    private static PairingViewModel CreateViewModel(HttpClient httpClient)
    {
        var api = new SproutShieldApiClient(httpClient, Options.Create(new AgentSettings()), NullLogger<SproutShieldApiClient>.Instance);
        return new PairingViewModel(api, new InMemoryCredentialStore(), new UnusedAlertReporter(),
            settingsStore: new TraySettingsStore(Path.Combine(Path.GetTempPath(), $"sproutshield-test-{Guid.NewGuid():N}.json")));
    }

    private static async Task CheckAsync(PairingViewModel viewModel)
    {
        var finished = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        void OnChanged(object? sender, PropertyChangedEventArgs args)
        {
            if (args.PropertyName == nameof(viewModel.IsUpdateBusy) && !viewModel.IsUpdateBusy)
                finished.TrySetResult();
        }
        viewModel.PropertyChanged += OnChanged;
        try
        {
            viewModel.CheckForUpdatesCommand.Execute(null);
            await finished.Task.WaitAsync(TimeSpan.FromSeconds(10));
        }
        finally
        {
            viewModel.PropertyChanged -= OnChanged;
        }
    }

    private sealed class DeferredHandler : HttpMessageHandler
    {
        public TaskCompletionSource<HttpResponseMessage> Response { get; set; } = new(TaskCreationOptions.RunContinuationsAsynchronously);

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken) =>
            Response.Task;
    }

    private sealed class UnusedAlertReporter : IAlertReporter
    {
        public Task<AlertResponse?> ReportAsync(AlertPayload alert, CancellationToken cancellationToken = default) =>
            throw new NotSupportedException();

        public Task FlushAsync(CancellationToken cancellationToken = default) => throw new NotSupportedException();
    }
}
