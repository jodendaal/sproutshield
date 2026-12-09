using System.Drawing;
using System.IO;
using System.IO.Pipes;
using System.Net.Http;
using System.Security.Principal;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Forms;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using Microsoft.Win32;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Configuration;
using SproutShield.ChildWindows.Core.Enforcement.WebFiltering;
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
    private FeedbackPromptWindow? _feedbackPrompt;
    private ToolStripMenuItem? _interactiveItem;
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
        var pairUriArg = e.Args.FirstOrDefault(a => PairingUriParser.TryParse(a, out _));

        _singleInstanceMutex = new Mutex(initiallyOwned: true, SingleInstanceMutexName, out var createdNew);
        if (!createdNew)
        {
            if (pairUriArg is not null)
            {
                LocalTrayPipe.TrySendUriActivationAsync(pairUriArg).GetAwaiter().GetResult();
            }
            else if (IsSetupMode || IsDebugMode)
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
                    Dispatcher.Invoke(() => ShowSettings(requirePin: true));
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
            var credStore = sp.GetRequiredService<ICredentialStore>();
            return new SproutShieldApiClient(client, Options.Create(settings), apiLogger, credStore);
        });

        services.AddSingleton<IOfflineAlertStore>(sp =>
        {
            SharedStoragePaths.MigrateFromLocalAppData("alerts.db");
            return new SqliteOfflineAlertStore(SharedStoragePaths.AlertsDatabasePath);
        });
        services.AddSingleton<ICurrentPolicyProvider, CurrentPolicyProvider>();
        services.AddSingleton<IAlertReporter, AlertReporter>();
        services.AddSingleton<IScreenTextSource, UiAutomationTextSource>();
        services.AddSingleton<TrayScreenTextWorker>();
        services.AddSingleton<AppUsageTracker>();
        services.AddSingleton<DebugLogService>();
        services.AddSingleton<DebugWindow>();
        services.AddSingleton<UsageWindow>();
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
                var selectable = SelectableTextRiskAnalyzer.Create(modelPath);
                var hasV1 = File.Exists(Path.Combine(modelPath, "keeper-v1.onnx"));
                info.Analyzer = selectable;
                info.Loaded = info.FilesExist || hasV1 || File.Exists(Path.Combine(modelPath, ToxicityRiskAnalyzer.ModelFileName));
                info.ActiveAnalyzers = selectable.Name;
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

        // Always show the system tray icon so parents can open settings or debug
        // logs without needing a command line; access is gated behind the Parent PIN
        // once configured.
        InitializeTrayIcon();

        var pairingVm = Services.GetRequiredService<PairingViewModel>();
        pairingVm.PromptRequiredPin = () => PinPromptWindow.PromptSetPin(isChanging: false, required: true);

        var mainWindow = Services.GetRequiredService<MainWindow>();
        mainWindow.Closing += (_, args) =>
        {
            args.Cancel = true;
            mainWindow.Hide();
        };

        StartPipeListeners(ct);

        if (pairUriArg is not null)
        {
            HandlePairingDeepLink(pairUriArg, isPaired);
        }
        else if (IsSetupMode || IsDebugMode || !isPaired)
        {
            ShowSettings(requirePin: false);
        }

        base.OnStartup(e);
    }

    private void StartPipeListeners(CancellationToken ct)
    {
        _ = Task.Run(() => RunPipeListenerAsync(LocalTrayPipe.BlockToastPipeName, line =>
        {
            try
            {
                var msg = JsonSerializer.Deserialize<WebBlockToastMessage>(line);
                if (msg is null || string.IsNullOrWhiteSpace(msg.Domain))
                    return;
                WebBlockToastWindow.ShowToast(msg.Domain, msg.Reason);
            }
            catch
            {
                // Ignore malformed toast message
            }
        }, ct), ct);

        _ = Task.Run(() => RunPipeListenerAsync(LocalTrayPipe.AppBlockNoticePipeName, line =>
        {
            try
            {
                var msg = JsonSerializer.Deserialize<AppBlockNoticeMessage>(line);
                if (msg is null || string.IsNullOrWhiteSpace(msg.AppName))
                    return;
                AppBlockedWindow.ShowNotice(msg.AppName, msg.Reason);
            }
            catch
            {
                // Ignore malformed app block notice message
            }
        }, ct), ct);

        _ = Task.Run(() => RunPipeListenerAsync(LocalTrayPipe.UriActivationPipeName, line =>
        {
            Dispatcher.InvokeAsync(() =>
            {
                var paired = Services.GetRequiredService<PairingViewModel>().IsPaired;
                HandlePairingDeepLink(line, paired);
            });
        }, ct), ct);
    }

    private static async Task RunPipeListenerAsync(string pipeName, Action<string> onMessage, CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            NamedPipeServerStream? server = null;
            try
            {
                server = LocalTrayPipe.CreateServerStream(pipeName);
                await server.WaitForConnectionAsync(ct);

                var connected = server;
                server = null; // Ownership transferred to reader task so a fresh listener opens immediately.
                _ = Task.Run(() => ReadAndDispatchPipeMessageAsync(connected, onMessage, ct), ct);
            }
            catch (OperationCanceledException)
            {
                server?.Dispose();
                break;
            }
            catch
            {
                server?.Dispose();
                await Task.Delay(250, ct);
            }
        }
    }

    private static async Task ReadAndDispatchPipeMessageAsync(
        NamedPipeServerStream server,
        Action<string> onMessage,
        CancellationToken ct)
    {
        await using (server)
        {
            try
            {
                using var reader = new StreamReader(server, Encoding.UTF8);
                var line = await reader.ReadLineAsync(ct);
                if (!string.IsNullOrWhiteSpace(line))
                    onMessage(line);
            }
            catch (OperationCanceledException)
            {
            }
            catch
            {
                // Ignore disconnected or malformed client stream.
            }
        }
    }

    private static void HandlePairingDeepLink(string rawUri, bool isPaired)
    {
        var vm = Services.GetRequiredService<PairingViewModel>();
        if (vm.ApplyPairingDeepLink(rawUri))
        {
            ShowSettings(requirePin: isPaired);
        }
    }

    protected override void OnExit(ExitEventArgs e)
    {
        _signalCts?.Cancel();
        _signalCts?.Dispose();
        _showSettingsEvent?.Dispose();
        if (Services is not null)
        {
            SystemEvents.SessionSwitch -= OnFeedbackSessionSwitch;
            Services.GetRequiredService<DebugLogService>().AlertForReview -= ShowFeedbackPrompt;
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

    private void InitializeTrayIcon()
    {
        _notifyIcon = new NotifyIcon
        {
            Text = "SproutShield",
            Visible = true,
            Icon = LoadTrayIcon(),
        };

        var contextMenu = new ContextMenuStrip();
        var activityItem = new ToolStripMenuItem("My Activity");
        activityItem.Font = new Font(activityItem.Font, System.Drawing.FontStyle.Bold);
        activityItem.Click += (_, _) => ShowUsageWindow();
        contextMenu.Items.Add(activityItem);

        var syncPolicyItem = new ToolStripMenuItem("Sync Policy");
        syncPolicyItem.Click += async (_, _) =>
        {
            syncPolicyItem.Enabled = false;
            syncPolicyItem.Text = "Syncing Policy…";
            try
            {
                await SyncPolicyNowAsync();
                var usageWindow = Services.GetRequiredService<UsageWindow>();
                if (usageWindow.IsVisible)
                    await usageWindow.RefreshUsageAsync(syncPolicy: false);
            }
            finally
            {
                syncPolicyItem.Text = "Sync Policy";
                syncPolicyItem.Enabled = true;
            }
        };
        contextMenu.Items.Add(syncPolicyItem);

        var openItem = new ToolStripMenuItem("Parent Settings");
        openItem.Click += (_, _) => ShowSettings(requirePin: true);
        contextMenu.Items.Add(openItem);

        var debugWindowItem = new ToolStripMenuItem("Open Debug Log");
        debugWindowItem.Click += (_, _) => ShowDebugWindow(requirePin: true);

        var debugModeItem = new ToolStripMenuItem("Debug Mode")
        {
            Checked = Services.GetRequiredService<DebugLogService>().IsEnabled,
        };
        debugModeItem.Click += (_, _) =>
        {
            if (!VerifyParentPinIfSet("change debug mode"))
                return;
            var next = !debugModeItem.Checked;
            debugModeItem.Checked = next;
            Services.GetRequiredService<DebugLogService>().SetEnabled(next);
        };

        var exitItem = new ToolStripMenuItem("Exit");
        exitItem.Click += (_, _) =>
        {
            if (!VerifyParentPinIfSet("exit SproutShield"))
                return;
            Shutdown();
        };

        contextMenu.Items.Add(debugWindowItem);
        contextMenu.Items.Add(debugModeItem);
        var interactiveItem = _interactiveItem = new ToolStripMenuItem("Interactive debug: rate alerts");
        SystemEvents.SessionSwitch += OnFeedbackSessionSwitch;
        interactiveItem.Click += (_, _) =>
        {
            if (!VerifyParentPinIfSet("change interactive debug mode"))
                return;
            var log = Services.GetRequiredService<DebugLogService>();
            if (!interactiveItem.Checked)
            {
                if (System.Windows.MessageBox.Show(
                    "Allow anyone using this unlocked Windows session to review alerts without re-entering the parent PIN? Locking Windows or exiting the tray ends this mode. Saving a rating stores the captured text on this PC.",
                    "Interactive debug", MessageBoxButton.YesNo, MessageBoxImage.Information) != MessageBoxResult.Yes)
                    return;
                log.AlertForReview += ShowFeedbackPrompt;
                interactiveItem.Checked = true;
            }
            else
            {
                EndFeedbackSession();
            }
        };
        contextMenu.Items.Add(interactiveItem);
        var autoLogItem = new ToolStripMenuItem("Auto-log AI verdicts for training")
        {
            Checked = Services.GetRequiredService<DebugLogService>().IsAutoLogLlmFeedbackEnabled,
        };
        autoLogItem.Click += (_, _) =>
        {
            if (!VerifyParentPinIfSet("change AI training feedback logging"))
                return;
            var next = !autoLogItem.Checked;
            if (next && System.Windows.MessageBox.Show(
                "Automatically save AI second-opinion verdicts (confirmed alerts and suppressed false alarms) with captured text to local feedback.jsonl for model training? Use while testing to build an on-device training dataset.",
                "Auto-log AI verdicts", MessageBoxButton.YesNo, MessageBoxImage.Information) != MessageBoxResult.Yes)
                return;
            autoLogItem.Checked = next;
            Services.GetRequiredService<DebugLogService>().SetAutoLogLlmFeedbackEnabled(next);
        };
        contextMenu.Items.Add(autoLogItem);
        contextMenu.Items.Add(new ToolStripSeparator());
        contextMenu.Items.Add(exitItem);

        _notifyIcon.ContextMenuStrip = contextMenu;
        _notifyIcon.DoubleClick += (_, _) => ShowUsageWindow();
    }

    private void OnFeedbackSessionSwitch(object sender, SessionSwitchEventArgs e)
    {
        if (e.Reason is SessionSwitchReason.SessionLock or SessionSwitchReason.SessionLogoff or
            SessionSwitchReason.RemoteDisconnect or SessionSwitchReason.ConsoleDisconnect)
            Dispatcher.InvokeAsync(EndFeedbackSession, System.Windows.Threading.DispatcherPriority.Send);
    }

    private void EndFeedbackSession()
    {
        if (_interactiveItem?.Checked != true)
            return;
        Services.GetRequiredService<DebugLogService>().AlertForReview -= ShowFeedbackPrompt;
        _interactiveItem.Checked = false;
        _feedbackPrompt?.Close();
    }

    private void ShowFeedbackPrompt(DebugLogEntry entry)
    {
        if (_feedbackPrompt is null)
        {
            _feedbackPrompt = new FeedbackPromptWindow(Services.GetRequiredService<DebugLogService>());
            _feedbackPrompt.Closed += (_, _) => _feedbackPrompt = null;
            _feedbackPrompt.Enqueue(entry);
            _feedbackPrompt.Show();
            return;
        }
        _feedbackPrompt.Enqueue(entry);
    }

    private static Icon LoadTrayIcon()
    {
        try
        {
            var streamInfo = GetResourceStream(new Uri("pack://application:,,,/Assets/sproutshield.ico"));
            if (streamInfo is not null)
            {
                using var stream = streamInfo.Stream;
                return new Icon(stream, new System.Drawing.Size(32, 32));
            }
        }
        catch
        {
            // Fall through to executable icon / system fallback.
        }

        try
        {
            var exePath = Environment.ProcessPath;
            if (!string.IsNullOrEmpty(exePath) && File.Exists(exePath))
            {
                var extracted = Icon.ExtractAssociatedIcon(exePath);
                if (extracted is not null)
                    return extracted;
            }
        }
        catch
        {
            // Ignore and use system fallback.
        }

        return SystemIcons.Shield;
    }

    public static bool VerifyParentPinIfSet(string actionDescription)
    {
        if (IsDebugMode)
            return true;

        var settingsStore = Services.GetRequiredService<TraySettingsStore>();
        if (!settingsStore.HasParentPin())
            return true;

        return PinPromptWindow.PromptVerify(actionDescription, settingsStore.VerifyParentPin);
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

    public static void ShowDebugWindow(bool requirePin = false)
    {
        var window = Services.GetRequiredService<DebugWindow>();
        if (requirePin && !window.IsVisible && !VerifyParentPinIfSet("open the Debug Log"))
            return;
        if (!window.IsVisible)
            window.Show();
        if (window.WindowState == WindowState.Minimized)
            window.WindowState = WindowState.Normal;
        window.Activate();
    }

    public static async Task<bool> SyncPolicyNowAsync()
    {
        var serviceTask = LocalTrayPipe.TryRequestServicePolicySyncAsync();
        var trayTask = Services.GetRequiredService<TrayScreenTextWorker>().SyncPolicyNowAsync();
        await Task.WhenAll(serviceTask, trayTask);
        return serviceTask.Result || trayTask.Result;
    }

    public static void ShowUsageWindow()
    {
        var window = Services.GetRequiredService<UsageWindow>();
        if (!window.IsVisible)
            window.Show();
        if (window.WindowState == WindowState.Minimized)
            window.WindowState = WindowState.Normal;
        window.Activate();
        _ = window.RefreshUsageAsync();
    }

    public static void ShowSettings(bool requirePin = true)
    {
        var window = Services.GetRequiredService<MainWindow>();
        if (requirePin && !window.IsVisible && !VerifyParentPinIfSet("open SproutShield settings"))
            return;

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
