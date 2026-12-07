using System.Windows;
using System.Windows.Threading;

namespace SproutShield.ChildWindows.Tray;

/// <summary>
/// Non-focus-stealing bottom-right toast banner displayed when SproutShield blocks a website.
/// Replaces reliance on legacy WinForms balloon tips, which Windows 11 routinely suppresses.
/// </summary>
public partial class WebBlockToastWindow : Window
{
    private static readonly TimeSpan DisplayDuration = TimeSpan.FromSeconds(5);
    private static readonly object InstanceLock = new();
    private static WebBlockToastWindow? _activeInstance;

    private readonly DispatcherTimer _dismissTimer;

    private WebBlockToastWindow()
    {
        InitializeComponent();

        _dismissTimer = new DispatcherTimer
        {
            Interval = DisplayDuration,
        };
        _dismissTimer.Tick += (_, _) => Close();

        Loaded += (_, _) => RepositionBottomRight();
        SizeChanged += (_, _) => RepositionBottomRight();
        Closed += (_, _) =>
        {
            _dismissTimer.Stop();
            lock (InstanceLock)
            {
                if (ReferenceEquals(_activeInstance, this))
                    _activeInstance = null;
            }
        };
    }

    /// <summary>
    /// Shows or refreshes the non-intrusive toast popup on the WPF UI thread.
    /// </summary>
    public static void ShowToast(string domain, string? reason)
    {
        var app = System.Windows.Application.Current;
        if (app is null || string.IsNullOrWhiteSpace(domain))
            return;

        app.Dispatcher.InvokeAsync(() =>
        {
            WebBlockToastWindow? instance;
            var created = false;
            lock (InstanceLock)
            {
                instance = _activeInstance;
                if (instance is null)
                {
                    instance = new WebBlockToastWindow();
                    _activeInstance = instance;
                    created = true;
                }
            }

            instance.UpdateContent(domain, reason);
            if (created)
                instance.Show();
            instance.RepositionBottomRight();
            instance.ResetTimer();
        });
    }

    internal static string? FormatReasonLabel(string? reason)
    {
        if (string.IsNullOrWhiteSpace(reason))
            return null;

        if (reason.StartsWith("blocked_domain:", StringComparison.OrdinalIgnoreCase))
            return "Blocked by your family domain list";
        if (reason.StartsWith("category:", StringComparison.OrdinalIgnoreCase))
            return "Blocked by category filtering";
        if (string.Equals(reason, "cloudflare_family", StringComparison.OrdinalIgnoreCase) ||
            string.Equals(reason, "cloudflare_malware", StringComparison.OrdinalIgnoreCase))
            return "Blocked by protective DNS";

        return null;
    }

    private void UpdateContent(string domain, string? reason)
    {
        MessageText.Text = $"{domain.Trim()} is blocked by your family policy.";
        var detail = FormatReasonLabel(reason);
        if (detail is not null)
        {
            DetailText.Text = detail;
            DetailText.Visibility = Visibility.Visible;
        }
        else
        {
            DetailText.Visibility = Visibility.Collapsed;
        }
    }

    private void ResetTimer()
    {
        _dismissTimer.Stop();
        _dismissTimer.Start();
    }

    private void RepositionBottomRight()
    {
        var workArea = SystemParameters.WorkArea;
        var height = ActualHeight > 0 ? ActualHeight : 110;
        Left = Math.Max(workArea.Left + 8, workArea.Right - Width - 16);
        Top = Math.Max(workArea.Top + 8, workArea.Bottom - height - 16);
    }

    private void DismissButton_Click(object sender, RoutedEventArgs e) => Close();
}
