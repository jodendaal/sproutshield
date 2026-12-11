using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Shapes;
using System.Windows.Threading;
using SproutShield.ChildWindows.Core;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Enforcement.WebFiltering;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Security;
using Brush = System.Windows.Media.Brush;
using Brushes = System.Windows.Media.Brushes;
using Button = System.Windows.Controls.Button;
using Color = System.Windows.Media.Color;
using Point = System.Windows.Point;
using Rectangle = System.Windows.Shapes.Rectangle;
using Size = System.Windows.Size;

namespace SproutShield.ChildWindows.Tray;

public partial class UsageWindow : Window
{
    private static readonly Dictionary<string, string> AppDisplayNames = new(StringComparer.OrdinalIgnoreCase)
    {
        ["msedge"] = "Microsoft Edge",
        ["chrome"] = "Google Chrome",
        ["firefox"] = "Mozilla Firefox",
        ["discord"] = "Discord",
        ["slack"] = "Slack",
        ["teams"] = "Microsoft Teams",
        ["outlook"] = "Microsoft Outlook",
        ["notepad"] = "Notepad",
        ["spotify"] = "Spotify",
        ["steam"] = "Steam",
        ["robloxplayerbeta"] = "Roblox",
        ["roblox"] = "Roblox",
        ["minecraft"] = "Minecraft",
        ["fortnite"] = "Fortnite",
        ["code"] = "VS Code",
        ["explorer"] = "Windows Explorer",
    };

    private static readonly (string Category, string[] Keywords)[] CategoryRules =
    {
        ("Social & Chat", new[] { "discord", "slack", "teams", "whatsapp", "instagram", "snapchat", "tiktok", "facebook", "messenger", "twitter", "reddit", "telegram", "signal" }),
        ("Games", new[] { "roblox", "minecraft", "fortnite", "steam", "epicgames", "leagueoflegends", "valorant", "xbox", "origin", "battle.net" }),
        ("Video & Music", new[] { "youtube", "spotify", "netflix", "twitch", "prime video", "vlc", "disney" }),
        ("Browsing", new[] { "chrome", "msedge", "firefox", "safari", "brave", "opera", "arc" }),
        ("Productivity", new[] { "notepad", "code", "word", "excel", "powerpnt", "outlook", "gmail", "calculator", "onenote", "docs", "powershell", "cmd", "vmconnect", "explorer" }),
    };

    private static readonly Dictionary<string, Brush> CategoryBrushes = new(StringComparer.OrdinalIgnoreCase)
    {
        ["Social & Chat"] = new SolidColorBrush(Color.FromRgb(0x63, 0x66, 0xF1)),
        ["Games"] = new SolidColorBrush(Color.FromRgb(0xF5, 0x9E, 0x0B)),
        ["Video & Music"] = new SolidColorBrush(Color.FromRgb(0xEC, 0x48, 0x99)),
        ["Browsing"] = new SolidColorBrush(Color.FromRgb(0x0E, 0xA5, 0xE9)),
        ["Productivity"] = new SolidColorBrush(Color.FromRgb(0x10, 0xB9, 0x81)),
        ["Other"] = new SolidColorBrush(Color.FromRgb(0x94, 0xA3, 0xB8)),
    };

    private static readonly Brush[] AppSegmentBrushes =
    {
        new SolidColorBrush(Color.FromRgb(0x0F, 0x76, 0x6E)),
        new SolidColorBrush(Color.FromRgb(0x63, 0x66, 0xF1)),
        new SolidColorBrush(Color.FromRgb(0xEC, 0x48, 0x99)),
        new SolidColorBrush(Color.FromRgb(0xF5, 0x9E, 0x0B)),
        new SolidColorBrush(Color.FromRgb(0x0E, 0xA5, 0xE9)),
        new SolidColorBrush(Color.FromRgb(0x10, 0xB9, 0x81)),
        new SolidColorBrush(Color.FromRgb(0x8B, 0x5C, 0xF6)),
        new SolidColorBrush(Color.FromRgb(0xF4, 0x3F, 0x5E)),
    };

    private static readonly Brush ActiveBg = Brushes.White;
    private static readonly Brush ActiveFg = new SolidColorBrush(Color.FromRgb(0x0F, 0x17, 0x2A));
    private static readonly Brush ActiveBorder = new SolidColorBrush(Color.FromRgb(0xCB, 0xD5, 0xE1));
    private static readonly Brush InactiveBg = Brushes.Transparent;
    private static readonly Brush InactiveFg = new SolidColorBrush(Color.FromRgb(0x64, 0x74, 0x8B));
    private static readonly Brush InactiveBorder = Brushes.Transparent;

    private readonly ISproutShieldApiClient _apiClient;
    private readonly ICredentialStore _credentialStore;
    private int _rangeDays = 1;
    private bool _blockedExpanded;
    private IReadOnlyList<SproutShield.ChildWindows.Core.Models.AppUsageDaily>? _lastDailyItems;

    private bool _isLocationTab;
    private bool _isLiveMode;
    private string _locPreset = "today";
    private int _locDayOffset;
    private bool _webViewInitialized;
    private bool _webViewUnavailable;
    private Task? _webViewInitTask;
    private bool _suppressLocFilterChange;
    private LocationHistoryResponse? _lastLocationHistory;
    private LocationHistoryResponse? _filteredLocationHistory;
    private FamilyLiveLocationsResponse? _lastFamilyLive;
    private string _lastDeviceComboSignature = string.Empty;
    private HashSet<string>? _selectedHistoryPeople;
    private string? _currentDeviceId;
    private long _playbackMinMs;
    private long _playbackMaxMs;
    private long _playbackCurrentMs;
    private double _playbackProgress;
    private double _playbackSpeed = 0.5;
    private DistanceUnit _distanceUnit = LoadDistanceUnitPreference();
    private double _lastTotalDistanceMeters;
    private bool _hasLoadedDistance;
    private bool _isPlaying;
    private List<long> _playbackStepTimes = new();
    private bool _suppressPlaybackSliderChange;
    private readonly DispatcherTimer _playbackTimer = new() { Interval = TimeSpan.FromMilliseconds(LocationPlaybackPacer.TickMs) };

    public UsageWindow(ISproutShieldApiClient apiClient, ICredentialStore credentialStore)
    {
        _apiClient = apiClient;
        _credentialStore = credentialStore;
        InitializeComponent();
        var webViewDataDir = SproutShield.ChildWindows.Core.Configuration.WebViewDataDirectoryResolver
            .ResolveForCurrentProcess(App.IsElevated);
        if (webViewDataDir is not null)
        {
            LocationWebView.CreationProperties = new Microsoft.Web.WebView2.Wpf.CoreWebView2CreationProperties
            {
                UserDataFolder = webViewDataDir,
            };
        }
        else
        {
            _webViewUnavailable = true;
            LocationWebView.Visibility = Visibility.Collapsed;
            WebViewFallbackText.Text = "Interactive map unavailable (no writable WebView2 data directory). Your stops timeline is shown below.";
            WebViewFallbackBanner.Visibility = Visibility.Visible;
        }
        VersionRun.Text = SproutShieldApiClient.ClientVersion;
        UpdateRangeButtonStyles();
        UpdatePrimaryTabStyles();
        UpdateLocPresetStyles();
        _playbackTimer.Tick += PlaybackTimer_Tick;
        DailyBarCanvas.SizeChanged += (_, _) =>
        {
            if (_rangeDays > 1 && DailyUsageCard.Visibility == Visibility.Visible && _lastDailyItems is not null)
                RenderDailyChart(_lastDailyItems);
        };
        Closing += (_, e) =>
        {
            _isPlaying = false;
            _playbackTimer.Stop();
            e.Cancel = true;
            Hide();
        };
    }

    public async Task RefreshUsageAsync(bool syncPolicy = false)
    {
        RefreshBlockedSites();
        SetStatus(syncPolicy ? "Syncing policy & refreshing…" : "Refreshing…");
        var policySynced = false;
        try
        {
            if (syncPolicy)
                policySynced = await App.SyncPolicyNowAsync();

            var credentials = await _credentialStore.LoadAsync();
            if (credentials is null)
            {
                TotalTimeText.Text = "—";
                AppsCountText.Text = "—";
                UsageItemsControl.Visibility = Visibility.Collapsed;
                EmptyStateText.Visibility = Visibility.Visible;
                EmptyStateText.Text = "This PC is not paired yet. Open Parent Settings to pair it.";
                SetStatus(string.Empty);
                return;
            }

            _apiClient.SetAccessToken(credentials.AccessToken);
            var now = DateTime.Now;
            var fromDate = _rangeDays == 1
                ? new DateTime(now.Year, now.Month, now.Day, 0, 0, 0, DateTimeKind.Local)
                : new DateTime(now.Year, now.Month, now.Day, 0, 0, 0, DateTimeKind.Local).AddDays(-(_rangeDays - 1));

            var items = await _apiClient.GetUsageAsync(credentials.DeviceId, fromDate, now);
            var dailyItems = _rangeDays > 1
                ? await _apiClient.GetUsageDailyAsync(credentials.DeviceId, fromDate, now)
                : new List<SproutShield.ChildWindows.Core.Models.AppUsageDaily>();
            var ordered = items
                .Where(i => i.TotalSeconds > 0)
                .OrderByDescending(i => i.TotalSeconds)
                .ToList();

            var totalSeconds = ordered.Sum(i => i.TotalSeconds);
            TotalTimeText.Text = FormatDuration(totalSeconds);
            AppsCountText.Text = ordered.Count.ToString();

            if (ordered.Count == 0)
            {
                _lastDailyItems = null;
                DailyBarCanvas.Children.Clear();
                CategoryCard.Visibility = Visibility.Collapsed;
                DailyUsageCard.Visibility = Visibility.Collapsed;
                UsageItemsControl.Visibility = Visibility.Collapsed;
                EmptyStateText.Visibility = Visibility.Visible;
                EmptyStateText.Text = _rangeDays == 1
                    ? "No screen time recorded yet today."
                    : $"No screen time recorded in the last {_rangeDays} days.";
            }
            else
            {
                var maxSeconds = Math.Max(1, ordered[0].TotalSeconds);
                UsageItemsControl.ItemsSource = ordered.Select(i =>
                {
                    var cat = GetCategory(i.ProcessName);
                    return new UsageDisplayRow
                    {
                        DisplayName = FormatAppName(i.ProcessName),
                        Category = cat,
                        FormattedDuration = FormatDuration(i.TotalSeconds),
                        Percentage = Math.Max(4, (double)i.TotalSeconds / maxSeconds * 100.0),
                        BarBrush = GetCategoryBrush(cat),
                    };
                }).ToList();

                RenderCategoryChart(ordered, totalSeconds);
                CategoryCard.Visibility = Visibility.Visible;
                if (_rangeDays > 1 && dailyItems.Any(d => d.TotalSeconds > 0))
                {
                    _lastDailyItems = dailyItems;
                    DailyUsageCard.Visibility = Visibility.Visible;
                    RenderDailyChart(dailyItems);
                }
                else
                {
                    _lastDailyItems = null;
                    DailyBarCanvas.Children.Clear();
                    DailyUsageCard.Visibility = Visibility.Collapsed;
                }
                EmptyStateText.Visibility = Visibility.Collapsed;
                UsageItemsControl.Visibility = Visibility.Visible;
            }

            SetStatus(policySynced
                ? $"Policy synced · Last refreshed at {DateTime.Now:HH:mm}"
                : $"Last refreshed at {DateTime.Now:HH:mm}");
        }
        catch
        {
            SetStatus("Could not load usage right now.");
            if (UsageItemsControl.Visibility != Visibility.Visible)
            {
                EmptyStateText.Visibility = Visibility.Visible;
                EmptyStateText.Text = "Unable to reach the SproutShield server right now.";
            }
        }
    }

    private void SetStatus(string status) =>
        StatusRun.Text = status.Length == 0 ? string.Empty : $" · {status}";

    private void UpdateRangeButtonStyles()
    {
        SetRangeButtonStyle(TodayButton, _rangeDays == 1);
        SetRangeButtonStyle(WeekButton, _rangeDays == 7);
        SetRangeButtonStyle(Days14Button, _rangeDays == 14);
        SetRangeButtonStyle(Days30Button, _rangeDays == 30);
    }

    private static void SetRangeButtonStyle(System.Windows.Controls.Button button, bool active)
    {
        button.Background = active ? ActiveBg : InactiveBg;
        button.Foreground = active ? ActiveFg : InactiveFg;
        button.BorderBrush = active ? ActiveBorder : InactiveBorder;
    }

    private async void TodayButton_Click(object sender, RoutedEventArgs e)
    {
        _rangeDays = 1;
        UpdateRangeButtonStyles();
        await RefreshUsageAsync();
    }

    private async void WeekButton_Click(object sender, RoutedEventArgs e)
    {
        _rangeDays = 7;
        UpdateRangeButtonStyles();
        await RefreshUsageAsync();
    }

    private async void Days14Button_Click(object sender, RoutedEventArgs e)
    {
        _rangeDays = 14;
        UpdateRangeButtonStyles();
        await RefreshUsageAsync();
    }

    private async void Days30Button_Click(object sender, RoutedEventArgs e)
    {
        _rangeDays = 30;
        UpdateRangeButtonStyles();
        await RefreshUsageAsync();
    }

    private async void RefreshButton_Click(object sender, RoutedEventArgs e)
    {
        if (_isLocationTab)
        {
            if (_isLiveMode)
                await RefreshFamilyLiveAsync();
            else
                await RefreshLocationHistoryAsync();
        }
        else
            await RefreshUsageAsync(syncPolicy: true);
    }

    private async void RequestTimeButton_Click(object sender, RoutedEventArgs e)
    {
        var credentials = await _credentialStore.LoadAsync();
        if (credentials is null || string.IsNullOrWhiteSpace(credentials.DeviceId))
        {
            System.Windows.MessageBox.Show(this, "This device is not paired yet.", "SproutShield", MessageBoxButton.OK, MessageBoxImage.Information);
            return;
        }

        _apiClient.SetAccessToken(credentials.AccessToken);

        Policy? currentPolicy = null;
        try
        {
            currentPolicy = await _apiClient.GetPolicyAsync(credentials.DeviceId);
            if (currentPolicy?.ScreenTime is not null && !currentPolicy.ScreenTime.AllowTimeRequests)
            {
                RequestTimeButton.Visibility = Visibility.Collapsed;
                System.Windows.MessageBox.Show(this, "Time requests are turned off by your family policy.", "SproutShield", MessageBoxButton.OK, MessageBoxImage.Information);
                return;
            }
        }
        catch
        {
            // Fall through and let server validate on submit.
        }

        var appLimits = currentPolicy?.ScreenTime?.AppLimits ?? new List<AppDailyLimit>();
        var dialog = new Window
        {
            Title = "Request More Time",
            Width = 360,
            Height = appLimits.Count > 0 ? 310 : 250,
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
            Owner = this,
            ResizeMode = ResizeMode.NoResize,
            Background = Brushes.White,
            FontFamily = new System.Windows.Media.FontFamily("Segoe UI"),
        };

        var targetCombo = new System.Windows.Controls.ComboBox { Margin = new Thickness(0, 6, 0, 12), SelectedIndex = 0 };
        targetCombo.Items.Add(new ComboBoxItem { Content = "All screen time", Tag = "__device__" });
        foreach (var limit in appLimits)
        {
            var friendly = AppDisplayNames.TryGetValue(limit.Target, out var label) ? label : limit.Target;
            targetCombo.Items.Add(new ComboBoxItem { Content = $"App: {friendly}", Tag = limit.Target });
        }

        var minsCombo = new System.Windows.Controls.ComboBox { Margin = new Thickness(0, 6, 0, 12), SelectedIndex = 0 };
        minsCombo.Items.Add(new ComboBoxItem { Content = "+15 minutes", Tag = 15 });
        minsCombo.Items.Add(new ComboBoxItem { Content = "+30 minutes", Tag = 30 });
        minsCombo.Items.Add(new ComboBoxItem { Content = "+1 hour", Tag = 60 });

        var reasonBox = new System.Windows.Controls.TextBox { Margin = new Thickness(0, 6, 0, 14), MaxLength = 120, Padding = new Thickness(6, 5, 6, 5) };

        var sendBtn = new Button
        {
            Content = "Send Request",
            Padding = new Thickness(14, 6, 14, 6),
            Background = new SolidColorBrush(Color.FromRgb(0x15, 0x80, 0x3D)),
            Foreground = Brushes.White,
            BorderThickness = new Thickness(0),
            Margin = new Thickness(8, 0, 0, 0),
        };
        var cancelBtn = new Button { Content = "Cancel", Padding = new Thickness(12, 6, 12, 6) };

        var submitted = false;
        sendBtn.Click += (_, _) => { submitted = true; dialog.Close(); };
        cancelBtn.Click += (_, _) => dialog.Close();

        var btnRow = new StackPanel { Orientation = System.Windows.Controls.Orientation.Horizontal, HorizontalAlignment = System.Windows.HorizontalAlignment.Right };
        btnRow.Children.Add(cancelBtn);
        btnRow.Children.Add(sendBtn);

        var stack = new StackPanel { Margin = new Thickness(18) };
        if (appLimits.Count > 0)
        {
            stack.Children.Add(new TextBlock { Text = "What do you need more time for?", FontWeight = FontWeights.SemiBold });
            stack.Children.Add(targetCombo);
        }
        stack.Children.Add(new TextBlock { Text = "How much extra time do you need?", FontWeight = FontWeights.SemiBold });
        stack.Children.Add(minsCombo);
        stack.Children.Add(new TextBlock { Text = "Reason (optional):", FontWeight = FontWeights.SemiBold });
        stack.Children.Add(reasonBox);
        stack.Children.Add(btnRow);
        dialog.Content = stack;
        dialog.ShowDialog();

        if (!submitted) return;

        var selectedTargetTag = (targetCombo.SelectedItem as ComboBoxItem)?.Tag?.ToString() ?? "__device__";
        var reqScope = selectedTargetTag == "__device__" ? "device" : "app";
        var reqTarget = selectedTargetTag == "__device__" ? null : selectedTargetTag;
        var requestedMinutes = (minsCombo.SelectedItem as ComboBoxItem)?.Tag is int m ? m : 15;
        var created = await _apiClient.PostTimeRequestAsync(credentials.DeviceId, new TimeRequestCreate
        {
            Scope = reqScope,
            Target = reqTarget,
            RequestedMinutes = requestedMinutes,
            Reason = string.IsNullOrWhiteSpace(reasonBox.Text) ? null : reasonBox.Text.Trim(),
        });

        if (created is not null)
        {
            AppBlockedWindow.RecordPendingRequest(reqScope, reqTarget, created.RequestedMinutes);
            System.Windows.MessageBox.Show(
                this,
                $"Sent request for +{created.RequestedMinutes} minutes to your parent. Click Refresh after they approve.",
                "Request Sent",
                MessageBoxButton.OK,
                MessageBoxImage.Information);
        }
        else
        {
            System.Windows.MessageBox.Show(
                this,
                "Could not send time request right now. Time requests may be disabled or the server is unreachable.",
                "SproutShield",
                MessageBoxButton.OK,
                MessageBoxImage.Warning);
        }
    }

    private async void ScreenTimeTabButton_Click(object sender, RoutedEventArgs e)
    {
        _isLocationTab = false;
        _isPlaying = false;
        _playbackTimer.Stop();
        UpdatePrimaryTabStyles();
        ScreenTimeScrollViewer.Visibility = Visibility.Visible;
        LocationPanel.Visibility = Visibility.Collapsed;
        await RefreshUsageAsync();
    }

    private async void LocationTabButton_Click(object sender, RoutedEventArgs e)
    {
        _isLocationTab = true;
        UpdatePrimaryTabStyles();
        UpdateLocModeUi();
        ScreenTimeScrollViewer.Visibility = Visibility.Collapsed;
        LocationPanel.Visibility = Visibility.Visible;
        await EnsureWebViewInitializedAsync();
        if (_isLiveMode)
            await RefreshFamilyLiveAsync();
        else
            await RefreshLocationHistoryAsync();
    }

    private void UpdateLocModeUi()
    {
        ApplySegmentStyle(LocModeHistoryBtn, !_isLiveMode);
        ApplySegmentStyle(LocModeLiveBtn, _isLiveMode);

        var histVis = _isLiveMode ? Visibility.Collapsed : Visibility.Visible;
        var liveVis = _isLiveMode ? Visibility.Visible : Visibility.Collapsed;

        LocDateRangeBorder.Visibility = histVis;
        if (_isLiveMode)
        {
            LocPeopleBar.Visibility = Visibility.Collapsed;
            LocDayStepperPanel.Visibility = Visibility.Collapsed;
            LocCustomDatesPanel.Visibility = Visibility.Collapsed;
            LocDeviceCombo.Visibility = Visibility.Collapsed;
            LocOffBanner.Visibility = Visibility.Collapsed;
            LocPlaybackCard.Visibility = Visibility.Collapsed;
        }
        else
        {
            LocPeopleBar.Visibility = LocPeoplePanel.Children.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
            UpdateLocPresetStyles();
        }
        LocPrecisionCombo.Visibility = histVis;
        LocViewModeCombo.Visibility = histVis;
        LocMetricsGrid.Visibility = histVis;
        LocShowDesktopsCheck.Visibility = liveVis;
        LocFamilyRefreshBtn.Visibility = liveVis;
        LocSidebarTitle.Text = _isLiveMode ? "Family Members" : "Stops & Check-ins";
    }

    private async void LocModeHistoryBtn_Click(object sender, RoutedEventArgs e)
    {
        if (!_isLiveMode) return;
        _isLiveMode = false;
        UpdateLocModeUi();
        await RefreshLocationHistoryAsync();
    }

    private async void LocModeLiveBtn_Click(object sender, RoutedEventArgs e)
    {
        if (_isLiveMode) return;
        _isLiveMode = true;
        _isPlaying = false;
        _playbackTimer.Stop();
        LocPlayPauseBtn.Content = "▶ Play";
        UpdateLocModeUi();
        await RefreshFamilyLiveAsync();
    }

    private void LocShowDesktopsCheck_Changed(object sender, RoutedEventArgs e)
    {
        if (_isLocationTab && _isLiveMode && _lastFamilyLive is not null)
        {
            RenderFamilyLive(_lastFamilyLive);
        }
    }

    private async void LocFamilyRefreshBtn_Click(object sender, RoutedEventArgs e)
    {
        if (_isLocationTab && _isLiveMode)
        {
            await RefreshFamilyLiveAsync();
        }
    }

    private void UpdatePrimaryTabStyles()
    {
        ApplySegmentStyle(ScreenTimeTabButton, !_isLocationTab);
        ApplySegmentStyle(LocationTabButton, _isLocationTab);
    }

    private void UpdateLocPresetStyles()
    {
        ApplySegmentStyle(LocTodayBtn, _locPreset == "today");
        ApplySegmentStyle(LocYesterdayBtn, _locPreset == "yesterday");
        ApplySegmentStyle(Loc7dBtn, _locPreset == "7d");
        ApplySegmentStyle(Loc30dBtn, _locPreset == "30d");
        ApplySegmentStyle(LocCustomBtn, _locPreset == "custom");
        LocDayStepperPanel.Visibility = (_locPreset == "today" || _locPreset == "yesterday") ? Visibility.Visible : Visibility.Collapsed;
        LocCustomDatesPanel.Visibility = _locPreset == "custom" ? Visibility.Visible : Visibility.Collapsed;
        LocNextDayBtn.IsEnabled = _locPreset == "today" ? _locDayOffset < 0 : _locDayOffset < 1;
    }

    private static void ApplySegmentStyle(Button btn, bool active)
    {
        btn.Background = active ? ActiveBg : InactiveBg;
        btn.Foreground = active ? ActiveFg : InactiveFg;
        btn.BorderBrush = active ? ActiveBorder : InactiveBorder;
    }

    private Task EnsureWebViewInitializedAsync()
    {
        if (_webViewInitialized || _webViewUnavailable) return Task.CompletedTask;
        return _webViewInitTask ??= InitializeWebViewCoreAsync();
    }

    private async Task InitializeWebViewCoreAsync()
    {
        try
        {
            await LocationWebView.EnsureCoreWebView2Async();

            var assetsDir = System.IO.Path.Combine(AppContext.BaseDirectory, "Assets");
            var htmlPath = System.IO.Path.Combine(assetsDir, "location-map.html");
            if (File.Exists(htmlPath))
            {
                LocationWebView.CoreWebView2.Settings.UserAgent =
                    $"SproutShield/{SproutShieldApiClient.ClientVersion} (Windows; https://sproutshield.org)";
                LocationWebView.CoreWebView2.SetVirtualHostNameToFolderMapping(
                    "appassets.sproutshield.local",
                    assetsDir,
                    Microsoft.Web.WebView2.Core.CoreWebView2HostResourceAccessKind.Allow);
                LocationWebView.NavigationCompleted += (_, _) =>
                {
                    if (_isLiveMode && _lastFamilyLive is not null)
                        RenderFamilyLive(_lastFamilyLive);
                    else if (_filteredLocationHistory is not null)
                        PostMapRender(_filteredLocationHistory);
                    else if (_lastLocationHistory is not null)
                        PostMapRender(_lastLocationHistory);
                };
                LocationWebView.CoreWebView2.Navigate("https://appassets.sproutshield.local/location-map.html");
                _webViewInitialized = true;
            }
            else
            {
                _webViewUnavailable = true;
                LocationWebView.Visibility = Visibility.Collapsed;
                WebViewFallbackText.Text = $"Map asset not found at: {htmlPath}";
                WebViewFallbackBanner.Visibility = Visibility.Visible;
            }
        }
        catch (Microsoft.Web.WebView2.Core.WebView2RuntimeNotFoundException)
        {
            _webViewUnavailable = true;
            LocationWebView.Visibility = Visibility.Collapsed;
            WebViewFallbackText.Text = "Interactive map requires Microsoft Edge WebView2 Runtime. Your stops timeline is shown below.";
            WebViewFallbackBanner.Visibility = Visibility.Visible;
        }
        catch (Exception ex)
        {
            _webViewUnavailable = true;
            LocationWebView.Visibility = Visibility.Collapsed;
            WebViewFallbackText.Text = $"Interactive map unavailable ({ex.Message}). Your stops timeline is shown below.";
            WebViewFallbackBanner.Visibility = Visibility.Visible;
        }
    }

    private (DateTime fromUtc, DateTime toUtc) ComputeLocationWindow()
    {
        var today = DateTime.Today;
        DateTime startLocal;
        DateTime endLocal;
        switch (_locPreset)
        {
            case "yesterday":
                startLocal = today.AddDays(-1 + _locDayOffset);
                endLocal = startLocal.AddDays(1).AddSeconds(-1);
                break;
            case "7d":
                startLocal = today.AddDays(-6);
                endLocal = today.AddDays(1).AddSeconds(-1);
                break;
            case "30d":
                startLocal = today.AddDays(-29);
                endLocal = today.AddDays(1).AddSeconds(-1);
                break;
            case "custom":
                startLocal = (LocFromPicker.SelectedDate ?? today).Date;
                endLocal = (LocToPicker.SelectedDate ?? startLocal).Date.AddDays(1).AddSeconds(-1);
                break;
            default:
                startLocal = today.AddDays(_locDayOffset);
                endLocal = startLocal.AddDays(1).AddSeconds(-1);
                break;
        }
        return (startLocal.ToUniversalTime(), endLocal.ToUniversalTime());
    }

    private async Task RefreshLocationHistoryAsync()
    {
        try
        {
            var credentials = await _credentialStore.LoadAsync();
            if (credentials is null)
            {
                LocStopsEmptyText.Visibility = Visibility.Visible;
                LocStopsEmptyText.Text = "This PC is not paired yet.";
                return;
            }

            _apiClient.SetAccessToken(credentials.AccessToken);
            _currentDeviceId = credentials.DeviceId;
            var (fromUtc, toUtc) = ComputeLocationWindow();
            var precision = (LocPrecisionCombo.SelectedItem as ComboBoxItem)?.Tag?.ToString() ?? "precise";

            var res = await _apiClient.GetLocationHistoryAsync(
                credentials.DeviceId,
                fromUtc,
                toUtc,
                targetDeviceId: null,
                precision: precision,
                includeFamily: true);

            _lastLocationHistory = res;
            if (res is null) return;

            LocOffBanner.Visibility = res.RetentionDays == 0 ? Visibility.Visible : Visibility.Collapsed;
            RebuildHistoryPeopleBar(res);
            ApplyHistoryFilterAndRender();
        }
        catch (Exception ex)
        {
            LocStopsEmptyText.Visibility = Visibility.Visible;
            LocStopsEmptyText.Text = $"Could not load location history: {ex.Message}";
        }
    }

    private void RebuildHistoryPeopleBar(LocationHistoryResponse res)
    {
        LocPeoplePanel.Children.Clear();
        var people = FamilyLocationHelper.GetHistoryPeople(res.Devices, _currentDeviceId);
        if (people.Count <= 1)
        {
            LocPeopleBar.Visibility = Visibility.Collapsed;
            return;
        }

        // Prune stale keys if a member stopped sharing
        var validKeys = people.Select(p => p.PersonKey).ToHashSet(StringComparer.Ordinal);
        if (_selectedHistoryPeople is not null)
        {
            _selectedHistoryPeople.IntersectWith(validKeys);
            if (_selectedHistoryPeople.Count == 0)
            {
                _selectedHistoryPeople = null;
            }
        }

        var defaultKeys = people.Where(p => p.IsSelf).Select(p => p.PersonKey).ToHashSet(StringComparer.Ordinal);
        if (defaultKeys.Count == 0 && people.Count > 0)
        {
            defaultKeys.Add(people[0].PersonKey);
        }
        var activeKeys = _selectedHistoryPeople ?? defaultKeys;

        LocPeoplePanel.Children.Add(new TextBlock
        {
            Text = "Showing:",
            FontSize = 12,
            FontWeight = FontWeights.SemiBold,
            Foreground = new SolidColorBrush(Color.FromRgb(0x64, 0x74, 0x8B)),
            VerticalAlignment = VerticalAlignment.Center,
            Margin = new Thickness(0, 0, 8, 0),
        });

        var pillStyle = TryFindResource("SegmentPillStyle") as Style;
        foreach (var person in people)
        {
            var isChecked = activeKeys.Contains(person.PersonKey);
            var btn = new Button
            {
                Content = person.Label,
                Tag = person.PersonKey,
                Margin = new Thickness(0, 2, 6, 2),
                Padding = new Thickness(10, 4, 10, 4),
            };
            if (pillStyle is not null) btn.Style = pillStyle;
            ApplySegmentStyle(btn, isChecked);
            btn.Click += (_, _) =>
            {
                var next = _selectedHistoryPeople is not null
                    ? new HashSet<string>(_selectedHistoryPeople, StringComparer.Ordinal)
                    : new HashSet<string>(defaultKeys, StringComparer.Ordinal);

                if (next.Contains(person.PersonKey))
                {
                    if (next.Count > 1) next.Remove(person.PersonKey);
                }
                else
                {
                    next.Add(person.PersonKey);
                }

                _selectedHistoryPeople = next;
                if (_lastLocationHistory is not null)
                {
                    RebuildHistoryPeopleBar(_lastLocationHistory);
                    ApplyHistoryFilterAndRender();
                }
            };
            LocPeoplePanel.Children.Add(btn);
        }

        LocPeopleBar.Visibility = _isLiveMode ? Visibility.Collapsed : Visibility.Visible;
    }

    private void ApplyHistoryFilterAndRender()
    {
        if (_lastLocationHistory is null) return;
        var res = _lastLocationHistory;

        var visibleDevices = FamilyLocationHelper.ResolveVisibleHistoryDevices(
            res.Devices,
            _selectedHistoryPeople,
            _currentDeviceId);

        var targetDevId = (LocDeviceCombo.SelectedItem as LocDeviceOption)?.DeviceId;
        if (!string.IsNullOrEmpty(targetDevId) && visibleDevices.All(d => d.DeviceId != targetDevId))
        {
            targetDevId = null;
        }

        var hasMultiplePeople = visibleDevices
            .Select(d => d.PersonName)
            .Where(n => !string.IsNullOrWhiteSpace(n))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .Count() > 1;

        var signature = string.Join("|", visibleDevices.Select(d => $"{d.DeviceId}:{d.PersonName}:{d.DeviceName}"));
        if (visibleDevices.Count > 1 && signature != _lastDeviceComboSignature)
        {
            _lastDeviceComboSignature = signature;
            var prevSelected = targetDevId ?? string.Empty;
            _suppressLocFilterChange = true;
            LocDeviceCombo.Items.Clear();
            LocDeviceCombo.Items.Add(new LocDeviceOption { DeviceId = string.Empty, Label = hasMultiplePeople ? "All shown devices" : "All my devices" });
            foreach (var d in visibleDevices)
            {
                var label = hasMultiplePeople && !string.IsNullOrWhiteSpace(d.PersonName)
                    ? $"{d.PersonName} · {d.DeviceName}"
                    : d.DeviceName;
                LocDeviceCombo.Items.Add(new LocDeviceOption { DeviceId = d.DeviceId, Label = label });
            }
            var idx = 0;
            for (int i = 0; i < LocDeviceCombo.Items.Count; i++)
            {
                if ((LocDeviceCombo.Items[i] as LocDeviceOption)?.DeviceId == prevSelected)
                {
                    idx = i;
                    break;
                }
            }
            LocDeviceCombo.SelectedIndex = idx;
            LocDeviceCombo.Visibility = Visibility.Visible;
            _suppressLocFilterChange = false;
        }
        else if (visibleDevices.Count <= 1)
        {
            _lastDeviceComboSignature = signature;
            LocDeviceCombo.Visibility = Visibility.Collapsed;
            targetDevId = null;
        }

        var displayDevices = string.IsNullOrEmpty(targetDevId)
            ? visibleDevices
            : visibleDevices.Where(d => d.DeviceId == targetDevId).ToList();

        var filteredRes = new LocationHistoryResponse
        {
            RetentionDays = res.RetentionDays,
            FromDate = res.FromDate,
            ToDate = res.ToDate,
            Devices = displayDevices,
            Places = res.Places,
        };
        _filteredLocationHistory = filteredRes;

        var totalDist = displayDevices.Sum(d => d.Summary.TotalDistanceMeters);
        var totalStops = displayDevices.Sum(d => d.Summary.StopCount);
        var totalPoints = displayDevices.Sum(d => d.Summary.PointCount);

        _lastTotalDistanceMeters = totalDist;
        _hasLoadedDistance = true;
        LocDistanceText.Text = LocationPlaybackPacer.FormatDistance(totalDist, _distanceUnit);
        LocStopsCountText.Text = totalStops.ToString();
        LocPointsCountText.Text = totalPoints.ToString();

        var stopRows = displayDevices
            .SelectMany(d => d.Stops.Select(s => new
            {
                Stop = s,
                Label = hasMultiplePeople && !string.IsNullOrWhiteSpace(d.PersonName)
                    ? $"{d.PersonName} · {d.DeviceName}"
                    : d.DeviceName
            }))
            .OrderByDescending(x => DateTimeOffset.TryParse(x.Stop.StartedAt, out var dt) ? dt : DateTimeOffset.MinValue)
            .Select(x =>
            {
                var mins = Math.Max(1, x.Stop.DurationSeconds / 60);
                var startLabel = DateTimeOffset.TryParse(x.Stop.StartedAt, out var dt)
                    ? dt.ToLocalTime().ToString("MMM d, HH:mm")
                    : x.Stop.StartedAt;
                var noteSuffix = x.Stop.CheckInNotes.Count > 0 ? $" · “{x.Stop.CheckInNotes[0]}”" : string.Empty;
                return new LocStopRow
                {
                    Latitude = x.Stop.Latitude,
                    Longitude = x.Stop.Longitude,
                    StartedAt = x.Stop.StartedAt,
                    Title = (x.Stop.PlaceName ?? "Stop") + (x.Stop.HasCheckIn ? " ★" : string.Empty),
                    DurationLabel = $"{mins}m",
                    Subtitle = $"{x.Label} · {startLabel}{noteSuffix}",
                };
            })
            .ToList();

        LocationStopsItemsControl.ItemsSource = stopRows;
        LocStopsEmptyText.Visibility = stopRows.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        if (stopRows.Count == 0)
        {
            LocStopsEmptyText.Text = totalPoints > 0
                ? "Location points recorded, but no stops longer than 10 minutes or check-ins in this range."
                : "No location history recorded in this range.";
        }

        // Setup playback bounds
        var allTimes = displayDevices
            .SelectMany(d => d.Points)
            .Select(p => DateTimeOffset.TryParse(p.Timestamp, out var dt) ? dt.ToUnixTimeMilliseconds() : 0L)
            .Where(t => t > 0)
            .ToList();

        _isPlaying = false;
        _playbackTimer.Stop();
        LocPlayPauseBtn.Content = "▶ Play";

        var collapsedSteps = LocationPlaybackPacer.BuildStepTimestamps(
            displayDevices.Select(d => d.Points.Select(p => (
                p.Latitude,
                p.Longitude,
                DateTimeOffset.TryParse(p.Timestamp, out var dt) ? dt.ToUnixTimeMilliseconds() : 0L,
                string.Equals(p.Source, "check_in", StringComparison.OrdinalIgnoreCase)))));
        if (collapsedSteps.Count >= 2)
        {
            _playbackStepTimes = collapsedSteps;
        }
        else if (allTimes.Count >= 2)
        {
            var minT = allTimes.Min();
            var maxT = allTimes.Max();
            _playbackStepTimes = maxT > minT ? new List<long> { minT, maxT } : new List<long>();
        }
        else
        {
            _playbackStepTimes = new List<long>();
        }
        if (_playbackStepTimes.Count >= 2 && _playbackStepTimes[^1] > _playbackStepTimes[0])
        {
            _playbackMinMs = _playbackStepTimes[0];
            _playbackMaxMs = _playbackStepTimes[^1];
            SetPlaybackTime(_playbackMinMs, updateSlider: true, notifyMap: false);
            LocPlaybackCard.Visibility = Visibility.Visible;
        }
        else
        {
            _playbackStepTimes.Clear();
            LocPlaybackCard.Visibility = Visibility.Collapsed;
        }

        PostMapRender(filteredRes);
    }

    private async Task RefreshFamilyLiveAsync()
    {
        try
        {
            var credentials = await _credentialStore.LoadAsync();
            if (credentials is null)
            {
                LocStopsEmptyText.Visibility = Visibility.Visible;
                LocStopsEmptyText.Text = "This PC is not paired yet.";
                return;
            }

            _apiClient.SetAccessToken(credentials.AccessToken);
            var res = await _apiClient.GetFamilyLiveLocationsAsync(credentials.DeviceId);
            _lastFamilyLive = res;
            if (res is null) return;
            RenderFamilyLive(res);
        }
        catch (Exception ex)
        {
            LocStopsEmptyText.Visibility = Visibility.Visible;
            LocStopsEmptyText.Text = $"Could not load family locations: {ex.Message}";
        }
    }

    private void RenderFamilyLive(FamilyLiveLocationsResponse res)
    {
        var showDesktops = LocShowDesktopsCheck.IsChecked == true;
        var mapPins = new List<object>();
        var rows = new List<LocStopRow>();

        foreach (var member in res.Members)
        {
            var primary = FamilyLocationHelper.SelectPrimaryDevice(member.Devices, showDesktops);
            var displayName = member.IsSelf ? $"{member.Name} (You)" : member.Name;
            if (primary is not null)
            {
                mapPins.Add(new
                {
                    user_id = member.UserId,
                    name = member.Name,
                    is_self = member.IsSelf,
                    device_name = primary.DeviceName,
                    latitude = primary.Latitude,
                    longitude = primary.Longitude,
                    updated_at = primary.UpdatedAt,
                    place_name = primary.PlaceName,
                });

                var whenLabel = DateTimeOffset.TryParse(primary.UpdatedAt, out var dt)
                    ? dt.ToLocalTime().ToString("MMM d, HH:mm")
                    : primary.UpdatedAt;
                rows.Add(new LocStopRow
                {
                    Latitude = primary.Latitude,
                    Longitude = primary.Longitude,
                    StartedAt = primary.UpdatedAt,
                    Title = displayName,
                    DurationLabel = primary.PlaceName ?? string.Empty,
                    Subtitle = $"{primary.DeviceName} · {whenLabel}",
                });
            }
            else
            {
                rows.Add(new LocStopRow
                {
                    Latitude = 0,
                    Longitude = 0,
                    StartedAt = string.Empty,
                    Title = displayName,
                    DurationLabel = string.Empty,
                    Subtitle = "No mobile location yet",
                });
            }
        }

        LocationStopsItemsControl.ItemsSource = rows;
        var hasOtherOptedIn = res.Members.Any(m => !m.IsSelf);
        if (!hasOtherOptedIn)
        {
            LocStopsEmptyText.Visibility = Visibility.Visible;
            LocStopsEmptyText.Text = "No other family members are sharing their location yet. A parent can turn on opt-in sharing per person in the Parent Portal.";
        }
        else if (rows.Count == 0)
        {
            LocStopsEmptyText.Visibility = Visibility.Visible;
            LocStopsEmptyText.Text = "No family locations available.";
        }
        else
        {
            LocStopsEmptyText.Visibility = Visibility.Collapsed;
        }

        if (_webViewInitialized && !_webViewUnavailable && LocationWebView.CoreWebView2 is not null)
        {
            var payload = new
            {
                type = "render",
                payload = new
                {
                    mode = "live",
                    liveMembers = mapPins,
                    places = res.Places,
                }
            };
            LocationWebView.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(payload));
        }
    }

    private void PostMapRender(LocationHistoryResponse res, double? focusLat = null, double? focusLon = null)
    {
        if (!_webViewInitialized || _webViewUnavailable || LocationWebView.CoreWebView2 is null) return;
        var viewMode = (LocViewModeCombo.SelectedItem as ComboBoxItem)?.Tag?.ToString() ?? "heatmap";
        var payload = new
        {
            type = "render",
            payload = new
            {
                viewMode,
                devices = res.Devices,
                places = res.Places,
                playbackTs = (long?)null,
                focus = focusLat.HasValue && focusLon.HasValue
                    ? new { latitude = focusLat.Value, longitude = focusLon.Value }
                    : null,
            }
        };
        LocationWebView.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(payload));
    }

    private void PostMapPlayback(long tsMs)
    {
        if (!_webViewInitialized || _webViewUnavailable || LocationWebView.CoreWebView2 is null) return;
        LocationWebView.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(new { type = "playback", playbackTs = tsMs }));
    }

    private async void LocTodayBtn_Click(object sender, RoutedEventArgs e) { _locPreset = "today"; _locDayOffset = 0; UpdateLocPresetStyles(); await RefreshLocationHistoryAsync(); }
    private async void LocYesterdayBtn_Click(object sender, RoutedEventArgs e) { _locPreset = "yesterday"; _locDayOffset = 0; UpdateLocPresetStyles(); await RefreshLocationHistoryAsync(); }
    private async void Loc7dBtn_Click(object sender, RoutedEventArgs e) { _locPreset = "7d"; _locDayOffset = 0; UpdateLocPresetStyles(); await RefreshLocationHistoryAsync(); }
    private async void Loc30dBtn_Click(object sender, RoutedEventArgs e) { _locPreset = "30d"; _locDayOffset = 0; UpdateLocPresetStyles(); await RefreshLocationHistoryAsync(); }
    private void LocCustomBtn_Click(object sender, RoutedEventArgs e)
    {
        _locPreset = "custom";
        LocFromPicker.SelectedDate ??= DateTime.Today;
        LocToPicker.SelectedDate ??= DateTime.Today;
        UpdateLocPresetStyles();
    }

    private async void LocPrevDay_Click(object sender, RoutedEventArgs e) { _locDayOffset -= 1; UpdateLocPresetStyles(); await RefreshLocationHistoryAsync(); }
    private async void LocNextDay_Click(object sender, RoutedEventArgs e) { _locDayOffset += 1; UpdateLocPresetStyles(); await RefreshLocationHistoryAsync(); }
    private async void LocDatePicker_Changed(object sender, SelectionChangedEventArgs e) { if (_locPreset == "custom" && _isLocationTab) await RefreshLocationHistoryAsync(); }
    private async void LocFilter_Changed(object sender, SelectionChangedEventArgs e)
    {
        if (_suppressLocFilterChange || !_isLocationTab) return;
        if (ReferenceEquals(sender, LocDeviceCombo) && _lastLocationHistory is not null)
        {
            ApplyHistoryFilterAndRender();
            return;
        }
        await RefreshLocationHistoryAsync();
    }
    private void LocViewMode_Changed(object sender, SelectionChangedEventArgs e)
    {
        if (!_isLocationTab) return;
        var res = _filteredLocationHistory ?? _lastLocationHistory;
        if (res is not null) PostMapRender(res);
    }

    private void UpdatePlaybackStepButtons()
    {
        var maxIndex = _playbackStepTimes.Count - 1;
        var (prevIndex, nextIndex) = LocationPlaybackPacer.GetAdjacentIndices(_playbackProgress, maxIndex);
        LocPrevStepBtn.IsEnabled = prevIndex.HasValue;
        LocNextStepBtn.IsEnabled = nextIndex.HasValue;
    }

    private void SetPlaybackProgress(double progress, bool updateSlider = true, bool notifyMap = true)
    {
        if (_playbackStepTimes.Count < 2 || _playbackMaxMs <= _playbackMinMs) return;
        var maxIndex = _playbackStepTimes.Count - 1;
        _playbackProgress = Math.Clamp(progress, 0.0, maxIndex);
        _playbackCurrentMs = Math.Clamp(
            LocationPlaybackPacer.TimestampAtProgress(_playbackStepTimes, _playbackProgress),
            _playbackMinMs,
            _playbackMaxMs);
        LocPlaybackTimeText.Text = DateTimeOffset.FromUnixTimeMilliseconds(_playbackCurrentMs).ToLocalTime().ToString("MMM d, HH:mm");
        UpdatePlaybackStepButtons();

        if (updateSlider)
        {
            var frac = _playbackProgress / maxIndex;
            _suppressPlaybackSliderChange = true;
            try
            {
                LocPlaybackSlider.Value = Math.Clamp(frac * 1000.0, 0.0, 1000.0);
            }
            finally
            {
                _suppressPlaybackSliderChange = false;
            }
        }

        if (notifyMap)
        {
            PostMapPlayback(_playbackCurrentMs);
        }
    }

    private void SetPlaybackTime(long tsMs, bool updateSlider = true, bool notifyMap = true)
    {
        if (_playbackStepTimes.Count < 2 || _playbackMaxMs <= _playbackMinMs) return;
        var progress = LocationPlaybackPacer.ProgressFromTimestamp(_playbackStepTimes, tsMs);
        SetPlaybackProgress(progress, updateSlider, notifyMap);
    }

    private void LocPrevStepBtn_Click(object sender, RoutedEventArgs e)
    {
        if (_playbackStepTimes.Count < 2 || _playbackMaxMs <= _playbackMinMs) return;
        var (prevIndex, _) = LocationPlaybackPacer.GetAdjacentIndices(_playbackProgress, _playbackStepTimes.Count - 1);
        if (!prevIndex.HasValue) return;

        if (_isPlaying)
        {
            _isPlaying = false;
            _playbackTimer.Stop();
            LocPlayPauseBtn.Content = "▶ Play";
        }
        SetPlaybackProgress(prevIndex.Value);
    }

    private void LocNextStepBtn_Click(object sender, RoutedEventArgs e)
    {
        if (_playbackStepTimes.Count < 2 || _playbackMaxMs <= _playbackMinMs) return;
        var (_, nextIndex) = LocationPlaybackPacer.GetAdjacentIndices(_playbackProgress, _playbackStepTimes.Count - 1);
        if (!nextIndex.HasValue) return;

        if (_isPlaying)
        {
            _isPlaying = false;
            _playbackTimer.Stop();
            LocPlayPauseBtn.Content = "▶ Play";
        }
        SetPlaybackProgress(nextIndex.Value);
    }

    private void LocPlayPauseBtn_Click(object sender, RoutedEventArgs e)
    {
        if (_playbackStepTimes.Count < 2 || _playbackMaxMs <= _playbackMinMs) return;
        var maxIndex = _playbackStepTimes.Count - 1;
        if (!_isPlaying && _playbackProgress >= maxIndex)
            SetPlaybackProgress(0.0);
        _isPlaying = !_isPlaying;
        LocPlayPauseBtn.Content = _isPlaying ? "⏸ Pause" : "▶ Play";
        if (_isPlaying) _playbackTimer.Start();
        else _playbackTimer.Stop();
    }

    private void LocSpeedBtn_Click(object sender, RoutedEventArgs e)
    {
        _playbackSpeed = _playbackSpeed switch { 0.5 => 1.0, 1.0 => 2.0, 2.0 => 5.0, 5.0 => 10.0, _ => 0.5 };
        LocSpeedBtn.Content = _playbackSpeed == 0.5 ? "0.5x" : $"{(int)_playbackSpeed}x";
    }

    private void LocPlaybackSlider_ValueChanged(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (_suppressPlaybackSliderChange || _playbackStepTimes.Count < 2 || _playbackMaxMs <= _playbackMinMs) return;
        var frac = Math.Clamp(e.NewValue / 1000.0, 0.0, 1.0);
        var progress = (_playbackStepTimes.Count - 1) * frac;
        SetPlaybackProgress(progress, updateSlider: false, notifyMap: true);
    }

    private void PlaybackTimer_Tick(object? sender, EventArgs e)
    {
        if (!_isPlaying || _playbackStepTimes.Count < 2 || _playbackMaxMs <= _playbackMinMs) return;
        var maxIndex = _playbackStepTimes.Count - 1;
        var (next, finished) = LocationPlaybackPacer.AdvanceProgress(_playbackProgress, maxIndex, _playbackSpeed);
        if (finished)
        {
            _isPlaying = false;
            _playbackTimer.Stop();
            LocPlayPauseBtn.Content = "▶ Play";
            SetPlaybackProgress(maxIndex);
        }
        else
        {
            SetPlaybackProgress(next);
        }
    }

    private static string UiPrefsFilePath => System.IO.Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "SproutShield",
        "ui-prefs.json");

    private static DistanceUnit LoadDistanceUnitPreference()
    {
        try
        {
            if (!File.Exists(UiPrefsFilePath)) return DistanceUnit.Km;
            using var doc = JsonDocument.Parse(File.ReadAllText(UiPrefsFilePath));
            if (doc.RootElement.TryGetProperty("distanceUnit", out var prop) &&
                string.Equals(prop.GetString(), "mi", StringComparison.OrdinalIgnoreCase))
            {
                return DistanceUnit.Mi;
            }
        }
        catch
        {
            // Ignore preference read errors
        }
        return DistanceUnit.Km;
    }

    private static void SaveDistanceUnitPreference(DistanceUnit unit)
    {
        try
        {
            var dir = System.IO.Path.GetDirectoryName(UiPrefsFilePath);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            var payload = JsonSerializer.Serialize(new { distanceUnit = unit == DistanceUnit.Mi ? "mi" : "km" });
            File.WriteAllText(UiPrefsFilePath, payload);
        }
        catch
        {
            // Ignore preference write errors
        }
    }

    private void LocDistanceCard_Click(object sender, System.Windows.Input.MouseButtonEventArgs e)
    {
        _distanceUnit = _distanceUnit == DistanceUnit.Km ? DistanceUnit.Mi : DistanceUnit.Km;
        SaveDistanceUnitPreference(_distanceUnit);
        if (_hasLoadedDistance)
        {
            LocDistanceText.Text = LocationPlaybackPacer.FormatDistance(_lastTotalDistanceMeters, _distanceUnit);
        }
    }

    private void LocStopRow_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button btn && btn.Tag is LocStopRow row && _webViewInitialized && !_webViewUnavailable && LocationWebView.CoreWebView2 is not null)
        {
            if (row.Latitude == 0 && row.Longitude == 0) return;
            LocationWebView.CoreWebView2.PostWebMessageAsJson(
                JsonSerializer.Serialize(new { type = "focus", latitude = row.Latitude, longitude = row.Longitude }));
            if (!_isLiveMode && DateTimeOffset.TryParse(row.StartedAt, out var dt) && _playbackMaxMs > _playbackMinMs)
            {
                if (_isPlaying)
                {
                    _isPlaying = false;
                    _playbackTimer.Stop();
                    LocPlayPauseBtn.Content = "▶ Play";
                }
                SetPlaybackTime(dt.ToUnixTimeMilliseconds());
            }
        }
    }

    private sealed class LocDeviceOption
    {
        public string DeviceId { get; init; } = string.Empty;
        public string Label { get; init; } = string.Empty;
        public override string ToString() => Label;
    }

    private sealed class LocStopRow
    {
        public double Latitude { get; init; }
        public double Longitude { get; init; }
        public string StartedAt { get; init; } = string.Empty;
        public string Title { get; init; } = string.Empty;
        public string DurationLabel { get; init; } = string.Empty;
        public string Subtitle { get; init; } = string.Empty;
    }

    private void ParentSettingsButton_Click(object sender, RoutedEventArgs e) => App.ShowSettings(requirePin: true);

    private void ClearBlockedSitesButton_Click(object sender, RoutedEventArgs e)
    {
        BlockedSiteTracker.ClearSharedStore();
        _blockedExpanded = false;
        RefreshBlockedSites();
    }

    private void ToggleBlockedExpandButton_Click(object sender, RoutedEventArgs e)
    {
        _blockedExpanded = !_blockedExpanded;
        RefreshBlockedSites();
    }

    private void RefreshBlockedSites()
    {
        var nowMs = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
        var entries = BlockedSiteTracker.LoadFromSharedStore(nowMs);
        if (entries.Count == 0)
        {
            BlockedSitesCard.Visibility = Visibility.Collapsed;
            BlockedSitesItemsControl.ItemsSource = null;
            ToggleBlockedExpandButton.Visibility = Visibility.Collapsed;
            return;
        }

        var visible = _blockedExpanded || entries.Count <= 5
            ? entries
            : entries.Take(5).ToList();

        BlockedSitesItemsControl.ItemsSource = visible.Select(entry => new BlockedSiteDisplayRow
        {
            DisplayDomain = entry.DisplayDomain,
            DetailLine = $"{BlockedSiteTracker.FormatReasonLabel(entry.Reason)} · {FormatRelativeTime(entry.LastBlockedAtMs, nowMs)}",
            BadgeText = entry.HitCount > 1 ? $"{entry.HitCount}×" : "Blocked",
        }).ToList();

        if (entries.Count > 5)
        {
            ToggleBlockedExpandButton.Content = _blockedExpanded ? "Show fewer" : $"Show all ({entries.Count})";
            ToggleBlockedExpandButton.Visibility = Visibility.Visible;
        }
        else
        {
            ToggleBlockedExpandButton.Visibility = Visibility.Collapsed;
        }

        BlockedSitesCard.Visibility = Visibility.Visible;
    }

    private static string FormatRelativeTime(long timestampMs, long nowMs)
    {
        var diffMs = Math.Max(0L, nowMs - timestampMs);
        if (diffMs < 60_000L)
            return "Just now";
        var mins = diffMs / 60_000L;
        if (mins < 60L)
            return $"{mins}m ago";
        var hours = mins / 60L;
        return $"{hours}h ago";
    }

    private static string FormatAppName(string processName)
    {
        if (string.IsNullOrWhiteSpace(processName))
            return "Unknown";
        var trimmed = processName.EndsWith(".exe", StringComparison.OrdinalIgnoreCase)
            ? processName[..^4]
            : processName;
        return AppDisplayNames.TryGetValue(trimmed, out var friendly) ? friendly : trimmed;
    }

    private static string FormatDuration(int totalSeconds)
    {
        if (totalSeconds < 60)
            return $"{totalSeconds}s";
        var mins = totalSeconds / 60;
        var hours = mins / 60;
        var remMins = mins % 60;
        return hours > 0 ? $"{hours}h {remMins}m" : $"{mins}m";
    }

    private void RenderCategoryChart(IReadOnlyList<SproutShield.ChildWindows.Core.Models.AppUsageAggregate> items, int totalSeconds)
    {
        CategoryPieCanvas.Children.Clear();
        if (totalSeconds <= 0)
            return;

        var grouped = items
            .GroupBy(i => GetCategory(i.ProcessName))
            .Select(g => new { Name = g.Key, Seconds = g.Sum(x => x.TotalSeconds) })
            .Where(g => g.Seconds > 0)
            .OrderByDescending(g => g.Seconds)
            .ToList();

        CategoryLegendItems.ItemsSource = grouped.Select(g => new CategoryLegendRow
        {
            Name = g.Name,
            FormattedDuration = FormatDuration(g.Seconds),
            FormattedPercent = $"{Math.Round((double)g.Seconds / totalSeconds * 100.0):0}%",
            ColorBrush = GetCategoryBrush(g.Name),
        }).ToList();

        const double size = 136.0;
        const double cx = size / 2.0;
        const double cy = size / 2.0;
        const double outerR = 64.0;
        const double innerR = 36.0;

        if (grouped.Count == 1)
        {
            var fullCircle = new Ellipse
            {
                Width = outerR * 2,
                Height = outerR * 2,
                Fill = GetCategoryBrush(grouped[0].Name),
            };
            Canvas.SetLeft(fullCircle, cx - outerR);
            Canvas.SetTop(fullCircle, cy - outerR);
            CategoryPieCanvas.Children.Add(fullCircle);
        }
        else
        {
            double startAngle = -90.0;
            foreach (var slice in grouped)
            {
                double sweep = (double)slice.Seconds / totalSeconds * 360.0;
                if (sweep <= 0.1)
                    continue;
                // Avoid degenerate 360° arc
                if (sweep >= 359.9)
                    sweep = 359.9;

                double endAngle = startAngle + sweep;
                var startRad = startAngle * Math.PI / 180.0;
                var endRad = endAngle * Math.PI / 180.0;

                var startPt = new Point(cx + outerR * Math.Cos(startRad), cy + outerR * Math.Sin(startRad));
                var endPt = new Point(cx + outerR * Math.Cos(endRad), cy + outerR * Math.Sin(endRad));

                var figure = new PathFigure { StartPoint = new Point(cx, cy), IsClosed = true };
                figure.Segments.Add(new LineSegment(startPt, true));
                figure.Segments.Add(new ArcSegment(
                    endPt,
                    new Size(outerR, outerR),
                    0,
                    sweep > 180.0,
                    SweepDirection.Clockwise,
                    true));

                var geometry = new PathGeometry();
                geometry.Figures.Add(figure);

                CategoryPieCanvas.Children.Add(new System.Windows.Shapes.Path
                {
                    Data = geometry,
                    Fill = GetCategoryBrush(slice.Name),
                    Stroke = Brushes.White,
                    StrokeThickness = 1.5,
                });

                startAngle = endAngle;
            }
        }

        // White donut cutout in the center
        var hole = new Ellipse
        {
            Width = innerR * 2,
            Height = innerR * 2,
            Fill = Brushes.White,
        };
        Canvas.SetLeft(hole, cx - innerR);
        Canvas.SetTop(hole, cy - innerR);
        CategoryPieCanvas.Children.Add(hole);
    }

    private static string GetCategory(string processName)
    {
        var lower = (processName ?? string.Empty).ToLowerInvariant();
        foreach (var (category, keywords) in CategoryRules)
        {
            if (keywords.Any(k => lower.Contains(k)))
                return category;
        }
        return "Other";
    }

    private static Brush GetCategoryBrush(string category) =>
        CategoryBrushes.TryGetValue(category, out var brush) ? brush : CategoryBrushes["Other"];

    private void RenderDailyChart(IReadOnlyList<SproutShield.ChildWindows.Core.Models.AppUsageDaily> dailyItems)
    {
        DailyBarCanvas.Children.Clear();

        // Build a complete day sequence so empty days still appear as zero-height bars.
        var endDate = DateTime.Now.Date;
        var startDate = endDate.AddDays(-(_rangeDays - 1));
        var dayMap = dailyItems
            .Select(d =>
            {
                var parsed = DateTime.TryParseExact(d.Date, "yyyy-MM-dd", null, System.Globalization.DateTimeStyles.None, out var dt) ? dt : DateTime.MinValue;
                return new { Date = parsed, Item = d };
            })
            .Where(x => x.Date >= startDate && x.Date <= endDate)
            .ToDictionary(x => x.Date.Date, x => x.Item);

        var days = new List<DailyBarModel>();
        for (var day = startDate; day <= endDate; day = day.AddDays(1))
        {
            var key = day.Date;
            if (!dayMap.TryGetValue(key, out var item))
                item = new SproutShield.ChildWindows.Core.Models.AppUsageDaily { Date = day.ToString("yyyy-MM-dd"), TotalSeconds = 0, Apps = new List<SproutShield.ChildWindows.Core.Models.AppUsageDailyApp>() };

            days.Add(new DailyBarModel
            {
                Date = day,
                TotalSeconds = item.TotalSeconds,
                Apps = item.Apps.Select(a => new DailyAppSegmentModel
                {
                    ProcessName = a.ProcessName,
                    TotalSeconds = a.TotalSeconds,
                }).ToList(),
            });
        }

        var maxSeconds = Math.Max(1, days.Max(d => d.TotalSeconds));

        // Assign stable colors to the top apps by total time across the range.
        var topApps = days
            .SelectMany(d => d.Apps)
            .GroupBy(a => a.ProcessName, StringComparer.OrdinalIgnoreCase)
            .Select(g => new { ProcessName = g.Key, TotalSeconds = g.Sum(a => a.TotalSeconds) })
            .Where(g => g.TotalSeconds > 0)
            .OrderByDescending(g => g.TotalSeconds)
            .Take(AppSegmentBrushes.Length)
            .ToList();

        var appBrushIndex = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
        var legendRows = new List<DailyLegendRow>();
        for (var i = 0; i < topApps.Count; i++)
        {
            appBrushIndex[topApps[i].ProcessName] = i;
            legendRows.Add(new DailyLegendRow
            {
                DisplayName = FormatAppName(topApps[i].ProcessName),
                ColorBrush = AppSegmentBrushes[i % AppSegmentBrushes.Length],
            });
        }
        DailyLegendItems.ItemsSource = legendRows;

        const double leftPad = 10.0;
        const double rightPad = 10.0;
        const double topPad = 10.0;
        const double bottomPad = 32.0;
        const double barGapRatio = 0.35;

        var canvasWidth = DailyBarCanvas.ActualWidth > 0 ? DailyBarCanvas.ActualWidth : DailyBarCanvas.Width;
        if (double.IsNaN(canvasWidth) || canvasWidth <= 0)
            canvasWidth = 600;

        var chartWidth = Math.Max(1, canvasWidth - leftPad - rightPad);
        var chartHeight = Math.Max(1, DailyBarCanvas.Height - topPad - bottomPad);
        var barWidth = chartWidth / (days.Count + (days.Count - 1) * barGapRatio);
        var gap = barWidth * barGapRatio;

        for (var i = 0; i < days.Count; i++)
        {
            var day = days[i];
            var x = leftPad + i * (barWidth + gap);
            var barHeight = day.TotalSeconds > 0 ? chartHeight * day.TotalSeconds / maxSeconds : 0;
            var yBase = topPad + chartHeight - barHeight;

            // Draw stacked segments from bottom up.
            var yCurrent = yBase + barHeight;
            foreach (var segment in day.Apps.OrderByDescending(a => a.TotalSeconds))
            {
                if (segment.TotalSeconds <= 0)
                    continue;

                var segmentHeight = chartHeight * segment.TotalSeconds / maxSeconds;
                yCurrent -= segmentHeight;

                var rect = new Rectangle
                {
                    Width = Math.Max(1, barWidth),
                    Height = Math.Max(0, segmentHeight),
                    Fill = GetAppBrush(segment.ProcessName, appBrushIndex),
                    RadiusX = 2,
                    RadiusY = 2,
                };
                Canvas.SetLeft(rect, x);
                Canvas.SetTop(rect, yCurrent);
                DailyBarCanvas.Children.Add(rect);
            }

            // Draw a subtle baseline tick even for zero days.
            if (barHeight <= 0)
            {
                var tick = new Line
                {
                    X1 = x,
                    Y1 = topPad + chartHeight,
                    X2 = x + barWidth,
                    Y2 = topPad + chartHeight,
                    Stroke = new SolidColorBrush(Color.FromRgb(0xE5, 0xE7, 0xEB)),
                    StrokeThickness = 2,
                };
                DailyBarCanvas.Children.Add(tick);
            }

            // Day label
            var label = new TextBlock
            {
                Text = day.Date.ToString("ddd"),
                FontSize = 11,
                Foreground = new SolidColorBrush(Color.FromRgb(0x6B, 0x72, 0x80)),
                TextAlignment = TextAlignment.Center,
                Width = Math.Max(1, barWidth),
            };
            Canvas.SetLeft(label, x);
            Canvas.SetTop(label, topPad + chartHeight + 6);
            DailyBarCanvas.Children.Add(label);

            // Show day-of-month for 14/30 day views or when bars are narrow.
            if (_rangeDays > 7 || days.Count <= 7)
            {
                var subLabel = new TextBlock
                {
                    Text = day.Date.ToString("d"),
                    FontSize = 9.5,
                    Foreground = new SolidColorBrush(Color.FromRgb(0x9C, 0xA3, 0xAF)),
                    TextAlignment = TextAlignment.Center,
                    Width = Math.Max(1, barWidth),
                };
                Canvas.SetLeft(subLabel, x);
                Canvas.SetTop(subLabel, topPad + chartHeight + 20);
                DailyBarCanvas.Children.Add(subLabel);
            }
        }
    }

    private static Brush GetAppBrush(string processName, Dictionary<string, int> appBrushIndex)
    {
        if (appBrushIndex.TryGetValue(processName, out var idx))
            return AppSegmentBrushes[idx % AppSegmentBrushes.Length];
        return AppSegmentBrushes[0];
    }

    private sealed class DailyBarModel
    {
        public DateTime Date { get; init; }
        public int TotalSeconds { get; init; }
        public List<DailyAppSegmentModel> Apps { get; init; } = new();
    }

    private sealed class DailyAppSegmentModel
    {
        public string ProcessName { get; init; } = string.Empty;
        public int TotalSeconds { get; init; }
    }

    private sealed class DailyLegendRow
    {
        public string DisplayName { get; init; } = string.Empty;
        public Brush ColorBrush { get; init; } = AppSegmentBrushes[0];
    }

    private sealed class UsageDisplayRow
    {
        public string DisplayName { get; init; } = string.Empty;
        public string Category { get; init; } = "Other";
        public string FormattedDuration { get; init; } = string.Empty;
        public double Percentage { get; init; }
        public Brush BarBrush { get; init; } = CategoryBrushes["Other"];
    }

    private sealed class CategoryLegendRow
    {
        public string Name { get; init; } = string.Empty;
        public string FormattedDuration { get; init; } = string.Empty;
        public string FormattedPercent { get; init; } = string.Empty;
        public Brush ColorBrush { get; init; } = CategoryBrushes["Other"];
    }

    private sealed class BlockedSiteDisplayRow
    {
        public string DisplayDomain { get; init; } = string.Empty;
        public string DetailLine { get; init; } = string.Empty;
        public string BadgeText { get; init; } = "Blocked";
    }
}
