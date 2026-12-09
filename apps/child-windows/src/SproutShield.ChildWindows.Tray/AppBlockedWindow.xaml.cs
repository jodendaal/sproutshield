using System.Windows;
using System.Windows.Media;
using MediaColor = System.Windows.Media.Color;

namespace SproutShield.ChildWindows.Tray;

/// <summary>
/// Branded, single-instance dialog displayed when SproutShield closes a blocked or
/// time-limited application so the user clearly understands why it ended.
/// </summary>
public partial class AppBlockedWindow : Window
{
    private static readonly object InstanceLock = new();
    private static AppBlockedWindow? _activeInstance;

    private static readonly SolidColorBrush PolicyBadgeBg = new(MediaColor.FromRgb(0xFE, 0xE2, 0xE2));
    private static readonly SolidColorBrush PolicyBadgeBorder = new(MediaColor.FromRgb(0xFE, 0xCA, 0xCA));
    private static readonly SolidColorBrush PolicyBadgeFg = new(MediaColor.FromRgb(0x99, 0x1B, 0x1B));

    private static readonly SolidColorBrush TimeBadgeBg = new(MediaColor.FromRgb(0xFE, 0xF3, 0xC7));
    private static readonly SolidColorBrush TimeBadgeBorder = new(MediaColor.FromRgb(0xFD, 0xE6, 0x8A));
    private static readonly SolidColorBrush TimeBadgeFg = new(MediaColor.FromRgb(0x92, 0x40, 0x0E));

    public readonly record struct NoticeCopy(
        string HeaderTitle,
        string BadgeLabel,
        bool IsTimeLimitOrSchedule,
        string Headline,
        string Message);

    private AppBlockedWindow()
    {
        InitializeComponent();

        Closed += (_, _) =>
        {
            lock (InstanceLock)
            {
                if (ReferenceEquals(_activeInstance, this))
                    _activeInstance = null;
            }
        };
    }

    /// <summary>
    /// Shows or refreshes the branded App Blocked window on the WPF UI thread.
    /// Single-instance so repeated launch attempts never stack multiple windows.
    /// </summary>
    public static void ShowNotice(string appName, string? reason)
    {
        var app = System.Windows.Application.Current;
        if (app is null || string.IsNullOrWhiteSpace(appName))
            return;

        app.Dispatcher.InvokeAsync(() =>
        {
            AppBlockedWindow? instance;
            var created = false;
            lock (InstanceLock)
            {
                instance = _activeInstance;
                if (instance is null)
                {
                    instance = new AppBlockedWindow();
                    _activeInstance = instance;
                    created = true;
                }
            }

            instance.UpdateContent(appName, reason);
            if (created)
                instance.Show();
            if (instance.WindowState == WindowState.Minimized)
                instance.WindowState = WindowState.Normal;
            instance.Activate();
        });
    }

    internal static NoticeCopy BuildCopy(string appName, string? reason)
    {
        var cleanApp = string.IsNullOrWhiteSpace(appName) ? "This app" : appName.Trim();

        if (!string.IsNullOrWhiteSpace(reason))
        {
            if (reason.StartsWith("schedule:", StringComparison.OrdinalIgnoreCase))
            {
                var scheduleName = reason["schedule:".Length..].Trim();
                var message = string.IsNullOrWhiteSpace(scheduleName)
                    ? $"{cleanApp} is paused right now during an active family schedule."
                    : $"{cleanApp} is paused right now during your \"{scheduleName}\" schedule.";
                return new NoticeCopy(
                    HeaderTitle: "SproutShield · App Paused",
                    BadgeLabel: "Active Schedule",
                    IsTimeLimitOrSchedule: true,
                    Headline: $"{cleanApp} was closed",
                    Message: message);
            }

            if (reason.StartsWith("daily_app_limit:", StringComparison.OrdinalIgnoreCase))
            {
                return new NoticeCopy(
                    HeaderTitle: "SproutShield · Time Limit Reached",
                    BadgeLabel: "Daily App Limit",
                    IsTimeLimitOrSchedule: true,
                    Headline: $"Time's up for {cleanApp}",
                    Message: $"You've reached today's daily screen-time limit for {cleanApp}.");
            }

            if (string.Equals(reason, "daily_device_limit", StringComparison.OrdinalIgnoreCase))
            {
                return new NoticeCopy(
                    HeaderTitle: "SproutShield · Screen Time Limit",
                    BadgeLabel: "Daily Limit Reached",
                    IsTimeLimitOrSchedule: true,
                    Headline: $"{cleanApp} was closed",
                    Message: "You've reached today's daily screen-time limit on this device.");
            }
        }

        return new NoticeCopy(
            HeaderTitle: "SproutShield · App Blocked",
            BadgeLabel: "Family Policy",
            IsTimeLimitOrSchedule: false,
            Headline: $"{cleanApp} was closed",
            Message: $"{cleanApp} is blocked by your family's SproutShield policy.");
    }

    private void UpdateContent(string appName, string? reason)
    {
        var copy = BuildCopy(appName, reason);
        Title = copy.HeaderTitle.Replace(" · ", " — ");
        HeaderTitleText.Text = copy.HeaderTitle;
        ReasonBadgeText.Text = copy.BadgeLabel;
        HeadlineText.Text = copy.Headline;
        ReasonMessageText.Text = copy.Message;

        if (copy.IsTimeLimitOrSchedule)
        {
            ReasonBadge.Background = TimeBadgeBg;
            ReasonBadge.BorderBrush = TimeBadgeBorder;
            ReasonBadgeText.Foreground = TimeBadgeFg;
        }
        else
        {
            ReasonBadge.Background = PolicyBadgeBg;
            ReasonBadge.BorderBrush = PolicyBadgeBorder;
            ReasonBadgeText.Foreground = PolicyBadgeFg;
        }
    }

    private void DismissButton_Click(object sender, RoutedEventArgs e) => Close();
}
