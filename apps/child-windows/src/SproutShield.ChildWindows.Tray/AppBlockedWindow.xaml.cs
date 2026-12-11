using System.Collections.Concurrent;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Microsoft.Extensions.DependencyInjection;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Security;
using Button = System.Windows.Controls.Button;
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
    private static readonly SolidColorBrush DefaultGuidanceFg = new(MediaColor.FromRgb(0x47, 0x55, 0x69));
    private static readonly SolidColorBrush ActiveGuidanceFg = new(MediaColor.FromRgb(0x0F, 0x76, 0x6E));
    private static readonly TimeSpan PendingTtl = TimeSpan.FromHours(6);
    private static readonly ConcurrentDictionary<string, (int Minutes, DateTimeOffset CreatedAt)> PendingRequests =
        new(StringComparer.OrdinalIgnoreCase);

    private string _currentAppName = string.Empty;
    private string? _currentReason;

    private static string PendingKey(string scope, string? target) =>
        $"{scope.Trim().ToLowerInvariant()}|{(target ?? string.Empty).Trim().ToLowerInvariant()}";

    internal static void RecordPendingRequest(string scope, string? target, int requestedMinutes) =>
        PendingRequests[PendingKey(scope, target)] = (requestedMinutes, DateTimeOffset.UtcNow);

    internal static void ClearPendingRequest(string scope, string? target) =>
        PendingRequests.TryRemove(PendingKey(scope, target), out _);

    private static int? FindPendingRequestMinutes(string scope, string? target)
    {
        var key = PendingKey(scope, target);
        if (!PendingRequests.TryGetValue(key, out var entry))
            return null;
        if (DateTimeOffset.UtcNow - entry.CreatedAt > PendingTtl)
        {
            PendingRequests.TryRemove(key, out _);
            return null;
        }
        return entry.Minutes;
    }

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
                    Headline: "Daily screen-time limit reached",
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
        _currentAppName = appName;
        _currentReason = reason;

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
            var (scope, target) = ResolveScopeAndTarget();
            var pendingMins = FindPendingRequestMinutes(scope, target);
            if (pendingMins is int mins)
            {
                var subject = scope == "app"
                    ? $"for {appName}"
                    : scope == "schedule" && !string.IsNullOrWhiteSpace(target)
                        ? $"for \"{target}\""
                        : "of screen time";
                RequestMoreTimeButton.Visibility = Visibility.Collapsed;
                CheckApprovalButton.Visibility = Visibility.Visible;
                GuidanceText.Text = $"Waiting for parent approval (+{mins}m {subject}). Click Check Status after they approve.";
                GuidanceText.Foreground = ActiveGuidanceFg;
            }
            else
            {
                RequestMoreTimeButton.Content = scope == "app"
                    ? $"Request More Time for {appName}"
                    : scope == "schedule"
                        ? "Request More Time"
                        : "Request More Screen Time";
                RequestMoreTimeButton.Visibility = Visibility.Visible;
                CheckApprovalButton.Visibility = Visibility.Collapsed;
                GuidanceText.Text = "Need a bit more time? Send a quick request to a parent right from here.";
                GuidanceText.Foreground = DefaultGuidanceFg;
            }
        }
        else
        {
            ReasonBadge.Background = PolicyBadgeBg;
            ReasonBadge.BorderBrush = PolicyBadgeBorder;
            ReasonBadgeText.Foreground = PolicyBadgeFg;
            RequestMoreTimeButton.Visibility = Visibility.Collapsed;
            CheckApprovalButton.Visibility = Visibility.Collapsed;
            GuidanceText.Text = "If you think this is a mistake or need more time, ask a parent or guardian to update your family policy.";
            GuidanceText.Foreground = DefaultGuidanceFg;
        }
    }

    private (string Scope, string? Target) ResolveScopeAndTarget()
    {
        if (!string.IsNullOrWhiteSpace(_currentReason))
        {
            if (_currentReason.StartsWith("daily_app_limit:", StringComparison.OrdinalIgnoreCase))
            {
                var target = _currentReason["daily_app_limit:".Length..].Trim();
                return ("app", string.IsNullOrWhiteSpace(target) ? _currentAppName : target);
            }
            if (_currentReason.StartsWith("schedule:", StringComparison.OrdinalIgnoreCase))
            {
                var sched = _currentReason["schedule:".Length..].Trim();
                return ("schedule", string.IsNullOrWhiteSpace(sched) ? null : sched);
            }
        }
        return ("device", null);
    }

    private async void RequestMoreTimeButton_Click(object sender, RoutedEventArgs e)
    {
        var services = App.Services;
        var credStore = services?.GetService<ICredentialStore>();
        var apiClient = services?.GetService<ISproutShieldApiClient>();
        if (credStore is null || apiClient is null)
            return;

        var credentials = await credStore.LoadAsync();
        if (credentials is null || string.IsNullOrWhiteSpace(credentials.DeviceId))
            return;

        apiClient.SetAccessToken(credentials.AccessToken);

        try
        {
            var policy = await apiClient.GetPolicyAsync(credentials.DeviceId);
            if (policy?.ScreenTime is not null && !policy.ScreenTime.AllowTimeRequests)
            {
                RequestMoreTimeButton.Visibility = Visibility.Collapsed;
                GuidanceText.Text = "Time requests are turned off by your family policy.";
                GuidanceText.Foreground = DefaultGuidanceFg;
                return;
            }
        }
        catch
        {
            // Fall through and let server validate on submit.
        }

        var (dialogScope, dialogTarget) = ResolveScopeAndTarget();
        var dialogTitle = dialogScope == "app"
            ? $"More time for {_currentAppName}"
            : dialogScope == "schedule" && !string.IsNullOrWhiteSpace(dialogTarget)
                ? $"Extend \"{dialogTarget}\""
                : "Request More Screen Time";
        var dialogPrompt = dialogScope == "app"
            ? $"Ask a parent for extra time for {_currentAppName}:"
            : dialogScope == "schedule"
                ? "Ask a parent to extend this schedule:"
                : "Ask a parent for extra daily screen time:";

        var dialog = new Window
        {
            Title = dialogTitle,
            Width = 360,
            Height = 250,
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
            Owner = this,
            Topmost = true,
            ResizeMode = ResizeMode.NoResize,
            Background = System.Windows.Media.Brushes.White,
            FontFamily = new System.Windows.Media.FontFamily("Segoe UI"),
        };

        var minsCombo = new System.Windows.Controls.ComboBox { Margin = new Thickness(0, 6, 0, 12), SelectedIndex = 0 };
        minsCombo.Items.Add(new ComboBoxItem { Content = "+15 minutes", Tag = 15 });
        minsCombo.Items.Add(new ComboBoxItem { Content = "+30 minutes", Tag = 30 });
        minsCombo.Items.Add(new ComboBoxItem { Content = "+1 hour", Tag = 60 });

        var reasonBox = new System.Windows.Controls.TextBox { Margin = new Thickness(0, 6, 0, 14), MaxLength = 120, Padding = new Thickness(6, 5, 6, 5) };

        var sendBtn = new Button
        {
            Content = "Send Request",
            Padding = new Thickness(14, 6, 14, 6),
            Background = new SolidColorBrush(MediaColor.FromRgb(0x0F, 0x76, 0x6E)),
            Foreground = System.Windows.Media.Brushes.White,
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
        stack.Children.Add(new TextBlock { Text = dialogPrompt, FontWeight = FontWeights.SemiBold, TextWrapping = TextWrapping.Wrap });
        stack.Children.Add(minsCombo);
        stack.Children.Add(new TextBlock { Text = "Reason (optional):", FontWeight = FontWeights.SemiBold });
        stack.Children.Add(reasonBox);
        stack.Children.Add(btnRow);
        dialog.Content = stack;
        dialog.ShowDialog();

        if (!submitted) return;

        RequestMoreTimeButton.IsEnabled = false;
        try
        {
            var requestedMinutes = (minsCombo.SelectedItem as ComboBoxItem)?.Tag is int m ? m : 15;
            var created = await apiClient.PostTimeRequestAsync(credentials.DeviceId, new TimeRequestCreate
            {
                Scope = dialogScope,
                Target = dialogTarget,
                RequestedMinutes = requestedMinutes,
                Reason = string.IsNullOrWhiteSpace(reasonBox.Text) ? null : reasonBox.Text.Trim(),
            });

            if (created is not null)
            {
                RecordPendingRequest(dialogScope, dialogTarget, created.RequestedMinutes);
                var subject = dialogScope == "app"
                    ? $"for {_currentAppName}"
                    : dialogScope == "schedule" && !string.IsNullOrWhiteSpace(dialogTarget)
                        ? $"for \"{dialogTarget}\""
                        : "of screen time";
                GuidanceText.Text = $"Asked parent for +{created.RequestedMinutes}m {subject} (pending). Click Check Status after they approve.";
                GuidanceText.Foreground = ActiveGuidanceFg;
                RequestMoreTimeButton.Visibility = Visibility.Collapsed;
                CheckApprovalButton.Visibility = Visibility.Visible;
            }
            else
            {
                GuidanceText.Text = "Could not send request right now. Time requests may be disabled or the server is unreachable.";
                GuidanceText.Foreground = DefaultGuidanceFg;
            }
        }
        finally
        {
            RequestMoreTimeButton.IsEnabled = true;
        }
    }

    private async void CheckApprovalButton_Click(object sender, RoutedEventArgs e)
    {
        var services = App.Services;
        var credStore = services?.GetService<ICredentialStore>();
        var apiClient = services?.GetService<ISproutShieldApiClient>();
        if (credStore is null || apiClient is null)
            return;

        CheckApprovalButton.IsEnabled = false;
        try
        {
            await App.SyncPolicyNowAsync();
            var credentials = await credStore.LoadAsync();
            if (credentials is null || string.IsNullOrWhiteSpace(credentials.DeviceId))
                return;

            apiClient.SetAccessToken(credentials.AccessToken);
            var (scope, target) = ResolveScopeAndTarget();
            var recent = await apiClient.GetRecentTimeRequestsAsync(credentials.DeviceId);
            var latest = recent.FirstOrDefault(r =>
                string.Equals(r.Scope, scope, StringComparison.OrdinalIgnoreCase) &&
                string.Equals((r.Target ?? string.Empty).Trim(), (target ?? string.Empty).Trim(), StringComparison.OrdinalIgnoreCase))
                ?? recent.FirstOrDefault();
            if (string.Equals(latest?.Status, "approved", StringComparison.OrdinalIgnoreCase))
            {
                ClearPendingRequest(scope, target);
                var mins = latest!.GrantedMinutes ?? latest.RequestedMinutes;
                GuidanceText.Text = $"Approved! +{mins}m added — you can reopen {_currentAppName} now.";
                GuidanceText.Foreground = ActiveGuidanceFg;
                CheckApprovalButton.Visibility = Visibility.Collapsed;
                RequestMoreTimeButton.Visibility = Visibility.Collapsed;
            }
            else if (string.Equals(latest?.Status, "denied", StringComparison.OrdinalIgnoreCase))
            {
                ClearPendingRequest(scope, target);
                GuidanceText.Text = !string.IsNullOrWhiteSpace(latest!.ParentNote)
                    ? $"Not this time: {latest.ParentNote}"
                    : "Parent declined this request.";
                GuidanceText.Foreground = DefaultGuidanceFg;
                CheckApprovalButton.Visibility = Visibility.Collapsed;
                RequestMoreTimeButton.Visibility = Visibility.Visible;
            }
            else if (string.Equals(latest?.Status, "pending", StringComparison.OrdinalIgnoreCase))
            {
                RecordPendingRequest(scope, target, latest!.RequestedMinutes);
                GuidanceText.Text = $"Still waiting for parent (+{latest.RequestedMinutes}m).";
                GuidanceText.Foreground = ActiveGuidanceFg;
            }
            else
            {
                ClearPendingRequest(scope, target);
                GuidanceText.Text = "No pending request found — you can send a new one.";
                GuidanceText.Foreground = DefaultGuidanceFg;
                CheckApprovalButton.Visibility = Visibility.Collapsed;
                RequestMoreTimeButton.Visibility = Visibility.Visible;
            }
        }
        finally
        {
            CheckApprovalButton.IsEnabled = true;
        }
    }

    private void DismissButton_Click(object sender, RoutedEventArgs e) => Close();
}
