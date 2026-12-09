using Microsoft.Extensions.Hosting.WindowsServices;
using Microsoft.Extensions.Options;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Configuration;
using SproutShield.ChildWindows.Core.Enforcement;
using SproutShield.ChildWindows.Core.Enforcement.WebFiltering;
using SproutShield.ChildWindows.Core.Location;
using SproutShield.ChildWindows.Core.ML;
using SproutShield.ChildWindows.Core.Reporting;
using SproutShield.ChildWindows.Core.Security;
using SproutShield.ChildWindows.Core.Worker;

namespace SproutShield.ChildWindows.Service;

public static class Program
{
    public static void Main(string[] args)
    {
        if (args.Any(a => string.Equals(a, "--cleanup-dns", StringComparison.OrdinalIgnoreCase)))
        {
            if (OperatingSystem.IsWindows())
            {
                WindowsNrptManager.RemoveGlobalRule();
                BrowserDohPolicyManager.ClearDohPolicies();
                WindowsNrptManager.FlushDnsCache();
            }
            return;
        }

        var builder = Host.CreateApplicationBuilder(args);

        builder.Services.Configure<AgentSettings>(builder.Configuration.GetSection("SproutShield"));
        builder.Services.PostConfigure<AgentSettings>(settings =>
        {
            var current = settings.BaseUrl?.Trim().TrimEnd('/');
            if (string.IsNullOrWhiteSpace(current) ||
                string.Equals(current, "http://localhost:8000", StringComparison.OrdinalIgnoreCase))
            {
                var sharedUrl = SharedStoragePaths.TryReadSharedServerUrl();
                if (!string.IsNullOrWhiteSpace(sharedUrl))
                    settings.BaseUrl = sharedUrl;
            }
        });
        builder.Services.Configure<AgentWorkerOptions>(builder.Configuration.GetSection("SproutShield:Worker"));

        builder.Services.AddSingleton<ICredentialStore>(sp =>
        {
            var logger = sp.GetService<ILogger<DpapiCredentialStore>>();
            SharedStoragePaths.MigrateFromLocalAppData("credentials.bin");
            return new DpapiCredentialStore(SharedStoragePaths.CredentialsFilePath, logger);
        });

        builder.Services.AddHttpClient();

        builder.Services.AddSingleton<ISproutShieldApiClient>(sp =>
        {
            var settings = sp.GetRequiredService<IOptions<AgentSettings>>().Value;
            if (settings.UseMockBackend)
            {
                var logger = sp.GetRequiredService<ILogger<MockSproutShieldApiClient>>();
                return new MockSproutShieldApiClient(logger);
            }

            var httpClientFactory = sp.GetRequiredService<IHttpClientFactory>();
            var client = httpClientFactory.CreateClient();
            var apiLogger = sp.GetRequiredService<ILogger<SproutShieldApiClient>>();
            var credStore = sp.GetRequiredService<ICredentialStore>();
            return new SproutShieldApiClient(client, Options.Create(settings), apiLogger, credStore);
        });

        builder.Services.AddSingleton<IAppBlocker, ProcessAppBlocker>();
        builder.Services.AddSingleton<IDnsUpstreamResolver, CloudflareDohClient>();
        builder.Services.AddSingleton<LocalDnsProxyWebBlocker>();
        builder.Services.AddSingleton<IWebBlocker>(sp => sp.GetRequiredService<LocalDnsProxyWebBlocker>());
        builder.Services.AddHostedService(sp => sp.GetRequiredService<LocalDnsProxyWebBlocker>());
        builder.Services.AddSingleton<IOfflineAlertStore>(sp =>
        {
            SharedStoragePaths.MigrateFromLocalAppData("alerts.db");
            var dbPath = SharedStoragePaths.AlertsDatabasePath;
            var logger = sp.GetService<ILogger<SqliteOfflineAlertStore>>();
            return new SqliteOfflineAlertStore(dbPath, logger);
        });
        builder.Services.AddSingleton<ICurrentPolicyProvider, CurrentPolicyProvider>();
        builder.Services.AddSingleton<IAlertReporter, AlertReporter>();
        builder.Services.AddSingleton<ILocationProvider>(sp =>
        {
            var providers = new List<ILocationProvider>();

            var windowsLogger = sp.GetRequiredService<ILogger<WindowsLocationProvider>>();
            providers.Add(new WindowsLocationProvider(windowsLogger));

            // When Windows geolocation is unavailable (returns 0,0), the backend
            // performs throttled server-side IP geolocation instead of calling
            // third-party plain-HTTP services from the child device.
            var chainLogger = sp.GetService<ILogger<LocationProviderChain>>();
            return new LocationProviderChain(providers, chainLogger);
        });

        if (WindowsServiceHelpers.IsWindowsService())
        {
            builder.Services.AddWindowsService(options =>
            {
                options.ServiceName = "SproutShieldChild";
            });
        }

        builder.Services.AddHostedService(sp => new AgentWorker(
            sp.GetRequiredService<IOptions<AgentSettings>>(),
            sp.GetRequiredService<IOptions<AgentWorkerOptions>>(),
            sp.GetRequiredService<ISproutShieldApiClient>(),
            sp.GetRequiredService<ICredentialStore>(),
            sp.GetRequiredService<ILocationProvider>(),
            sp.GetRequiredService<IAppBlocker>(),
            sp.GetRequiredService<IWebBlocker>(),
            sp.GetRequiredService<IAlertReporter>(),
            sp.GetRequiredService<ICurrentPolicyProvider>(),
            null,
            sp.GetRequiredService<ILogger<AgentWorker>>()));

        var host = builder.Build();
        host.Run();
    }
}
