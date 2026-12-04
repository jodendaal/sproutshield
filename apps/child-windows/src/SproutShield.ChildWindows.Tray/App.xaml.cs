using System.Drawing;
using System.IO;
using System.Net.Http;
using System.Security.Principal;
using System.Windows;
using System.Windows.Forms;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Configuration;
using SproutShield.ChildWindows.Core.ML;
using SproutShield.ChildWindows.Core.Reporting;
using SproutShield.ChildWindows.Core.Security;
using SproutShield.ChildWindows.Tray.ViewModels;
using Application = System.Windows.Application;

namespace SproutShield.ChildWindows.Tray;

public partial class App : Application
{
    private const string SingleInstanceMutexName = @"Local\SproutShield.ChildWindows.Tray.SingleInstance";
    private const string ShowSettingsEventName = @"Local\SproutShield.ChildWindows.Tray.ShowSettings";

    private NotifyIcon? _notifyIcon;
    private Mutex? _singleInstanceMutex;
    private EventWaitHandle? _showSettingsEvent;
    private CancellationTokenSource? _signalCts;

    public static IServiceProvider Services { get; private set; } = default!;
    public static bool IsDebugMode { get; private set; }
    public static bool IsSetupMode { get; private set; }
    public static bool IsElevated { get; private set; }

    protected override void OnStartup(StartupEventArgs e)
    {
        IsDebugMode = e.Args.Any(a => string.Equals(a, "--debug", StringComparison.OrdinalIgnoreCase));
        IsSetupMode = e.Args.Any(a => string.Equals(a, "--setup", StringComparison.OrdinalIgnoreCase));
        IsElevated = CheckIsElevated();

        _singleInstanceMutex = new Mutex(initiallyOwned: true, SingleInstanceMutexName, out var createdNew);
        if (!createdNew)
        {
            if (IsSetupMode || IsDebugMode)
            {
                try
                {
                    using var existingEvent = EventWaitHandle.OpenExisting(ShowSettingsEventName);
                    existingEvent.Set();
                }
                catch
                {
                    // Ignore if primary instance has not created the wait handle yet.
                }
            }

            _singleInstanceMutex.Dispose();
            _singleInstanceMutex = null;
            Shutdown();
            return;
        }

        _showSettingsEvent = new EventWaitHandle(false, EventResetMode.AutoReset, ShowSettingsEventName);
        _signalCts = new CancellationTokenSource();
        var ct = _signalCts.Token;
        _ = Task.Run(() =>
        {
            var handles = new WaitHandle[] { _showSettingsEvent, ct.WaitHandle };
            while (!ct.IsCancellationRequested)
            {
                var signaled = WaitHandle.WaitAny(handles);
                if (signaled == 0)
                    Dispatcher.Invoke(ShowSettings);
                else
                    break;
            }
        }, ct);

        var services = new ServiceCollection();

        var settingsStore = TraySettingsStore.Default();
        var traySettings = settingsStore.Load();

        var settings = new AgentSettings
        {
            BaseUrl = traySettings.ServerUrl,
            UseMockBackend = false,
        };

        services.AddSingleton(Options.Create(settings));
        services.AddSingleton(settingsStore);
        services.AddSingleton<ICredentialStore>(sp =>
        {
            SharedStoragePaths.MigrateFromLocalAppData("credentials.bin");
            return new DpapiCredentialStore(SharedStoragePaths.CredentialsFilePath);
        });

        services.AddHttpClient();
        services.AddSingleton<ISproutShieldApiClient>(sp =>
        {
            if (settings.UseMockBackend)
            {
                var logger = sp.GetRequiredService<ILogger<MockSproutShieldApiClient>>();
                return new MockSproutShieldApiClient(logger);
            }

            var factory = sp.GetRequiredService<IHttpClientFactory>();
            var client = factory.CreateClient();
            var apiLogger = sp.GetRequiredService<ILogger<SproutShieldApiClient>>();
            return new SproutShieldApiClient(client, Options.Create(settings), apiLogger);
        });

        services.AddSingleton<IOfflineAlertStore>(sp =>
        {
            SharedStoragePaths.MigrateFromLocalAppData("alerts.db");
            return new SqliteOfflineAlertStore(SharedStoragePaths.AlertsDatabasePath);
        });
        services.AddSingleton<IAlertReporter, AlertReporter>();
        services.AddSingleton<IScreenTextSource, UiAutomationTextSource>();
        services.AddSingleton<TrayScreenTextWorker>();
        services.AddSingleton<AppUsageTracker>();
        services.AddSingleton<DebugLogService>();
        services.AddSingleton<DebugWindow>();
        services.AddSingleton(sp =>
        {
            var modelPath = Path.Combine(AppContext.BaseDirectory, "keeper");
            var info = new ModelLoadInfo
            {
                ModelPath = modelPath,
                FilesExist = File.Exists(Path.Combine(modelPath, "keeper.onnx")) && File.Exists(Path.Combine(modelPath, "keeper.spm")),
            };

            try
            {
                var analyzers = new List<ITextRiskAnalyzer>();
                var keeper = TextRiskAnalyzer.Create(modelPath);
                if (keeper is not null)
                    analyzers.Add(keeper);

                var toxic = ToxicityRiskAnalyzer.Create(modelPath);
                if (toxic is not null)
                    analyzers.Add(toxic);

                analyzers.Add(new SafetyPatternAnalyzer());

                var composite = new CompositeTextRiskAnalyzer(analyzers);
                info.Analyzer = composite;
                info.Loaded = keeper is not null || toxic is not null;
                info.ActiveAnalyzers = string.Join(", ", analyzers.Select(a => a.Name));
                if (!info.Loaded)
                    info.ErrorMessage = "ONNX model files not found; running safety pattern rules only.";
            }
            catch (Exception ex)
            {
                info.ErrorMessage = ex.Message;
            }

            return info;
        });
        services.AddSingleton<ITextRiskAnalyzer>(sp =>
            sp.GetRequiredService<ModelLoadInfo>().Analyzer ?? new CompositeTextRiskAnalyzer(new[] { new SafetyPatternAnalyzer() }));
        services.AddSingleton<PairingViewModel>();
        services.AddSingleton<MainWindow>();

        // Provide a no-op logger factory so types that require ILogger<T> can be resolved.
        services.AddSingleton<ILoggerFactory>(new NullLoggerFactory());
        services.AddSingleton(typeof(ILogger<>), typeof(NullLogger<>));

        Services = services.BuildServiceProvider();

        var credentialStore = Services.GetRequiredService<ICredentialStore>();
        var existingCredentials = credentialStore.LoadAsync().GetAwaiter().GetResult();
        var isPaired = existingCredentials is not null;

        // Migrate any existing user-scoped DPAPI credentials to machine scope so the
        // Windows service (LocalSystem) can decrypt them after updates/reinstalls.
        if (existingCredentials is not null)
        {
            _ = Task.Run(async () =>
            {
                try
                {
                    await credentialStore.SaveAsync(existingCredentials);
                }
                catch
                {
                    // ignore migration errors; pairing flow will handle missing credentials
                }
            });
        }

        var screenWorker = Services.GetRequiredService<TrayScreenTextWorker>();
        screenWorker.Start();

        var usageTracker = Services.GetRequiredService<AppUsageTracker>();
        usageTracker.Start();

        // Hide the tray icon in normal paired mode so a child cannot easily close
        // or tamper with screen-text analysis and usage tracking. Parents and
        // developers can pass --setup or --debug (or use the Start Menu shortcut).
        var showTrayIcon = IsDebugMode || IsSetupMode || !isPaired;
        if (showTrayIcon)
            InitializeTrayIcon(allowExitAndDebug: IsDebugMode || IsElevated || !isPaired);

        var mainWindow = Services.GetRequiredService<MainWindow>();
        mainWindow.Closing += (_, args) =>
        {
            args.Cancel = true;
            mainWindow.Hide();
        };

        if (IsSetupMode || IsDebugMode || !isPaired)
            ShowSettings();

        base.OnStartup(e);
    }

    protected override void OnExit(ExitEventArgs e)
    {
        _signalCts?.Cancel();
        _signalCts?.Dispose();
        _showSettingsEvent?.Dispose();
        if (Services is not null)
        {
            Services.GetRequiredService<AppUsageTracker>().Dispose();
            Services.GetRequiredService<TrayScreenTextWorker>().Dispose();
        }
        _notifyIcon?.Dispose();
        if (_singleInstanceMutex is not null)
        {
            try { _singleInstanceMutex.ReleaseMutex(); } catch { }
            _singleInstanceMutex.Dispose();
        }
        base.OnExit(e);
    }

    private void InitializeTrayIcon(bool allowExitAndDebug)
    {
        _notifyIcon = new NotifyIcon
        {
            Text = "SproutShield Child Agent",
            Visible = true,
            // Fallback to the stock information icon if no custom icon is present.
            Icon = SystemIcons.Information,
        };

        var contextMenu = new ContextMenuStrip();
        var openItem = new ToolStripMenuItem("Open Settings");
        openItem.Click += (_, _) => ShowSettings();
        contextMenu.Items.Add(openItem);

        if (allowExitAndDebug)
        {
            var debugWindowItem = new ToolStripMenuItem("Open Debug Log");
            debugWindowItem.Click += (_, _) => ShowDebugWindow();

            var debugModeItem = new ToolStripMenuItem("Debug Mode")
            {
                CheckOnClick = true,
                Checked = Services.GetRequiredService<DebugLogService>().IsEnabled,
            };
            debugModeItem.CheckedChanged += (_, _) =>
            {
                Services.GetRequiredService<DebugLogService>().SetEnabled(debugModeItem.Checked);
            };

            var exitItem = new ToolStripMenuItem("Exit");
            exitItem.Click += (_, _) => Shutdown();

            contextMenu.Items.Add(debugWindowItem);
            contextMenu.Items.Add(debugModeItem);
            contextMenu.Items.Add(new ToolStripSeparator());
            contextMenu.Items.Add(exitItem);
        }

        _notifyIcon.ContextMenuStrip = contextMenu;
        _notifyIcon.DoubleClick += (_, _) => ShowSettings();
    }

    private static bool CheckIsElevated()
    {
        try
        {
            using var identity = WindowsIdentity.GetCurrent();
            var principal = new WindowsPrincipal(identity);
            return principal.IsInRole(WindowsBuiltInRole.Administrator);
        }
        catch
        {
            return false;
        }
    }

    public static void ShowDebugWindow()
    {
        var window = Services.GetRequiredService<DebugWindow>();
        if (!window.IsVisible)
            window.Show();
        if (window.WindowState == WindowState.Minimized)
            window.WindowState = WindowState.Normal;
        window.Activate();
    }

    private static void ShowSettings()
    {
        var window = Services.GetRequiredService<MainWindow>();
        if (window.IsVisible)
        {
            window.Activate();
        }
        else
        {
            window.Show();
            window.WindowState = WindowState.Normal;
            window.Activate();
        }
    }
}
