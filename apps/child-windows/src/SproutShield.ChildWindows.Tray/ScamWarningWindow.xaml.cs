using System.Windows;

namespace SproutShield.ChildWindows.Tray;

/// <summary>
/// Branded, single-instance Scam Shield warning dialog.
/// Ensures only one warning window can be open at a time so popups never stack
/// when a device is left unattended.
/// </summary>
public partial class ScamWarningWindow : Window
{
    private static readonly object InstanceLock = new();
    private static ScamWarningWindow? _activeInstance;

    private ScamWarningWindow(string? sourceApp)
    {
        InitializeComponent();
        SourceText.Text = string.IsNullOrWhiteSpace(sourceApp)
            ? "SproutShield spotted a message or page that looks like a common scam."
            : $"SproutShield spotted something in {sourceApp} that looks like a common scam.";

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
    /// Shows the branded warning window on the WPF UI thread if one is not already open.
    /// Returns true if a new window was opened, or false if one was already visible.
    /// </summary>
    public static bool ShowIfNotOpen(string? sourceApp)
    {
        var app = System.Windows.Application.Current;
        if (app is null)
            return false;

        lock (InstanceLock)
        {
            if (_activeInstance is not null)
                return false;
        }

        app.Dispatcher.InvokeAsync(() =>
        {
            lock (InstanceLock)
            {
                if (_activeInstance is not null)
                    return;

                var win = new ScamWarningWindow(sourceApp);
                _activeInstance = win;
                win.Show();
                win.Activate();
            }
        });

        return true;
    }

    private void DismissButton_Click(object sender, RoutedEventArgs e) => Close();
}
