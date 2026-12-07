using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Shapes;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Enforcement.WebFiltering;
using SproutShield.ChildWindows.Core.Security;
using Brush = System.Windows.Media.Brush;
using Brushes = System.Windows.Media.Brushes;
using Color = System.Windows.Media.Color;
using Point = System.Windows.Point;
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

    private static readonly Brush ActiveBg = new SolidColorBrush(Color.FromRgb(0x0F, 0x76, 0x6E));
    private static readonly Brush InactiveBg = Brushes.White;
    private static readonly Brush InactiveBorder = new SolidColorBrush(Color.FromRgb(0xD1, 0xD5, 0xDB));

    private readonly ISproutShieldApiClient _apiClient;
    private readonly ICredentialStore _credentialStore;
    private int _rangeDays = 1;
    private bool _blockedExpanded;

    public UsageWindow(ISproutShieldApiClient apiClient, ICredentialStore credentialStore)
    {
        _apiClient = apiClient;
        _credentialStore = credentialStore;
        InitializeComponent();
        VersionRun.Text = SproutShieldApiClient.ClientVersion;
        UpdateRangeButtonStyles();
        Closing += (_, e) =>
        {
            e.Cancel = true;
            Hide();
        };
    }

    public async Task RefreshUsageAsync()
    {
        RefreshBlockedSites();
        SetStatus("Refreshing…");
        try
        {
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
                CategoryCard.Visibility = Visibility.Collapsed;
                UsageItemsControl.Visibility = Visibility.Collapsed;
                EmptyStateText.Visibility = Visibility.Visible;
                EmptyStateText.Text = _rangeDays == 1
                    ? "No screen time recorded yet today."
                    : "No screen time recorded in the last 7 days.";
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
                EmptyStateText.Visibility = Visibility.Collapsed;
                UsageItemsControl.Visibility = Visibility.Visible;
            }

            SetStatus($"Last refreshed at {DateTime.Now:HH:mm}");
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
