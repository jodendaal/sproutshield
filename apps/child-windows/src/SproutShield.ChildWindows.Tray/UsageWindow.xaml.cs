using System.Windows;
using System.Windows.Media;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Security;
using Brush = System.Windows.Media.Brush;
using Brushes = System.Windows.Media.Brushes;
using Color = System.Windows.Media.Color;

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

    private static readonly Brush ActiveBg = new SolidColorBrush(Color.FromRgb(0x0F, 0x76, 0x6E));
    private static readonly Brush InactiveBg = Brushes.White;
    private static readonly Brush InactiveBorder = new SolidColorBrush(Color.FromRgb(0xD1, 0xD5, 0xDB));

    private readonly ISproutShieldApiClient _apiClient;
    private readonly ICredentialStore _credentialStore;
    private int _rangeDays = 1;

    public UsageWindow(ISproutShieldApiClient apiClient, ICredentialStore credentialStore)
    {
        _apiClient = apiClient;
        _credentialStore = credentialStore;
        InitializeComponent();
        UpdateRangeButtonStyles();
        Closing += (_, e) =>
        {
            e.Cancel = true;
            Hide();
        };
    }

    public async Task RefreshUsageAsync()
    {
        StatusText.Text = "Updating…";
        try
        {
            var credentials = await _credentialStore.LoadAsync();
            if (credentials is null)
            {
                TotalTimeText.Text = "—";
                AppsCountText.Text = "—";
                UsageScrollViewer.Visibility = Visibility.Collapsed;
                EmptyStateText.Visibility = Visibility.Visible;
                EmptyStateText.Text = "This PC is not paired yet. Open Parent Settings to pair it.";
                StatusText.Text = string.Empty;
                return;
            }

            _apiClient.SetAccessToken(credentials.AccessToken);
            var now = DateTime.Now;
            var fromDate = _rangeDays == 1
                ? new DateTime(now.Year, now.Month, now.Day, 0, 0, 0, DateTimeKind.Local)
                : new DateTime(now.Year, now.Month, now.Day, 0, 0, 0, DateTimeKind.Local).AddDays(-6);

            var items = await _apiClient.GetUsageAsync(credentials.DeviceId, fromDate, now);
            var ordered = items
                .Where(i => i.TotalSeconds > 0)
                .OrderByDescending(i => i.TotalSeconds)
                .ToList();

            var totalSeconds = ordered.Sum(i => i.TotalSeconds);
            TotalTimeText.Text = FormatDuration(totalSeconds);
            AppsCountText.Text = ordered.Count.ToString();

            if (ordered.Count == 0)
            {
                UsageScrollViewer.Visibility = Visibility.Collapsed;
                EmptyStateText.Visibility = Visibility.Visible;
                EmptyStateText.Text = _rangeDays == 1
                    ? "No screen time recorded yet today."
                    : "No screen time recorded in the last 7 days.";
            }
            else
            {
                var maxSeconds = Math.Max(1, ordered[0].TotalSeconds);
                UsageItemsControl.ItemsSource = ordered.Select(i => new UsageDisplayRow
                {
                    DisplayName = FormatAppName(i.ProcessName),
                    FormattedDuration = FormatDuration(i.TotalSeconds),
                    Percentage = Math.Max(4, (double)i.TotalSeconds / maxSeconds * 100.0),
                }).ToList();
                EmptyStateText.Visibility = Visibility.Collapsed;
                UsageScrollViewer.Visibility = Visibility.Visible;
            }

            StatusText.Text = $"Updated {DateTime.Now:HH:mm}";
        }
        catch
        {
            StatusText.Text = "Could not load usage right now.";
            if (UsageScrollViewer.Visibility != Visibility.Visible)
            {
                EmptyStateText.Visibility = Visibility.Visible;
                EmptyStateText.Text = "Unable to reach the SproutShield server right now.";
            }
        }
    }

    private void UpdateRangeButtonStyles()
    {
        var todayActive = _rangeDays == 1;
        TodayButton.Background = todayActive ? ActiveBg : InactiveBg;
        TodayButton.Foreground = todayActive ? Brushes.White : Brushes.Black;
        TodayButton.BorderBrush = todayActive ? ActiveBg : InactiveBorder;

        WeekButton.Background = !todayActive ? ActiveBg : InactiveBg;
        WeekButton.Foreground = !todayActive ? Brushes.White : Brushes.Black;
        WeekButton.BorderBrush = !todayActive ? ActiveBg : InactiveBorder;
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

    private async void RefreshButton_Click(object sender, RoutedEventArgs e) => await RefreshUsageAsync();

    private void ParentSettingsButton_Click(object sender, RoutedEventArgs e) => App.ShowSettings(requirePin: true);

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

    private sealed class UsageDisplayRow
    {
        public string DisplayName { get; init; } = string.Empty;
        public string FormattedDuration { get; init; } = string.Empty;
        public double Percentage { get; init; }
    }
}
