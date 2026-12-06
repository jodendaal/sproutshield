using System.Windows;

namespace SproutShield.ChildWindows.Tray;

public partial class FeedbackPromptWindow : Window
{
    private readonly Queue<DebugLogEntry> _pending = new();
    private readonly DebugLogService _log;
    private int _expired;

    public FeedbackPromptWindow(DebugLogService log)
    {
        InitializeComponent();
        _log = log;
        Loaded += (_, _) =>
        {
            var area = SystemParameters.WorkArea;
            Left = Math.Max(area.Left, area.Right - ActualWidth - 12);
            Top = Math.Max(area.Top, area.Bottom - ActualHeight - 12);
        };
    }

    public void Enqueue(DebugLogEntry entry)
    {
        if (_pending.Count == 200)
        {
            // Keep the alert under review stable while bounding retained screen text.
            _expired++;
            UpdateCount();
            return;
        }
        _pending.Enqueue(entry);
        UpdateCount();
    }

    private void UpdateCount() => PendingText.Text =
        $"{_pending.Count} awaiting review. Screen text is hidden until you open an alert." +
        (_expired == 0 ? "" : $" {_expired} additional alerts exceeded the review limit.");

    private void Skip_Click(object sender, RoutedEventArgs e) => Advance();

    private void Review_Click(object sender, RoutedEventArgs e)
    {
        if (!App.VerifyParentPinIfSet("rate this alert") || !IsVisible)
            return;
        var detail = new DebugEntryDetailWindow(_log, _pending.Peek()) { Owner = this };
        detail.ShowDialog();
        if (IsVisible)
            Advance();
    }

    private void Advance()
    {
        _pending.Dequeue();
        if (_pending.Count == 0)
            Close();
        else
            UpdateCount();
    }
}
