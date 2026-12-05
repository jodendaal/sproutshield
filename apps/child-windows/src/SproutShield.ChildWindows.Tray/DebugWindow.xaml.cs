using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;

namespace SproutShield.ChildWindows.Tray;

public partial class DebugWindow : Window
{
    private readonly DebugLogService _debugLog;

    public DebugWindow(DebugLogService debugLog)
    {
        _debugLog = debugLog;
        InitializeComponent();
        UniqueOnlyCheckBox.IsChecked = _debugLog.UniqueTextOnly;
        LogDataGrid.ItemsSource = _debugLog.Entries;
        _debugLog.EntryAdded += _ => Dispatcher.Invoke(() =>
        {
            if (AutoScrollCheckBox.IsChecked == true && _debugLog.Entries.Count > 0)
                LogDataGrid.ScrollIntoView(_debugLog.Entries[0]);
        });
        Closing += (_, e) =>
        {
            e.Cancel = true;
            Hide();
        };
    }

    private void UniqueOnlyCheckBox_Changed(object sender, RoutedEventArgs e)
    {
        if (_debugLog is not null)
            _debugLog.UniqueTextOnly = UniqueOnlyCheckBox.IsChecked == true;
    }

    private void LogDataGrid_MouseDoubleClick(object sender, MouseButtonEventArgs e)
    {
        if (LogDataGrid.SelectedItem is DebugLogEntry entry)
            OpenDetailWindow(entry);
    }

    private void ViewDetailMenuItem_Click(object sender, RoutedEventArgs e)
    {
        if (LogDataGrid.SelectedItem is DebugLogEntry entry)
            OpenDetailWindow(entry);
    }

    private void WrongCategoryMenuItem_Click(object sender, RoutedEventArgs e)
    {
        if (LogDataGrid.SelectedItem is DebugLogEntry entry)
            OpenDetailWindow(entry, preselectTag: "wrong_category");
    }

    private void QuickTagMenuItem_Click(object sender, RoutedEventArgs e)
    {
        if (LogDataGrid.SelectedItem is not DebugLogEntry entry)
            return;

        if (sender is not MenuItem menuItem)
            return;

        var tag = menuItem.Tag as string;
        string? expectedCategory = tag switch
        {
            "false_positive" or "ui_noise" => "none",
            "true_positive" => entry.Category,
            _ => null,
        };
        _debugLog.SetFeedback(entry, tag, expectedCategory, entry.FeedbackNote);
    }

    private void OpenDetailWindow(DebugLogEntry entry, string? preselectTag = null)
    {
        var detail = new DebugEntryDetailWindow(_debugLog, entry, preselectTag)
        {
            Owner = this,
        };
        detail.ShowDialog();
    }

    private void ExportFeedbackButton_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var labeled = _debugLog.GetLabeledEntries();
            if (labeled.Count == 0)
            {
                System.Windows.MessageBox.Show(
                    "No tagged entries yet. Right-click or double-click a log row to tag false positives, UI noise, or missed threats.",
                    "Export Training JSONL",
                    MessageBoxButton.OK,
                    MessageBoxImage.Information);
                return;
            }

            var dialog = new Microsoft.Win32.SaveFileDialog
            {
                Filter = "JSONL files (*.jsonl)|*.jsonl|All files (*.*)|*.*",
                DefaultExt = "jsonl",
                FileName = $"sproutshield-feedback-{DateTime.Now:yyyyMMdd-HHmmss}.jsonl",
            };

            if (dialog.ShowDialog() != true)
                return;

            var sb = new StringBuilder();
            foreach (var item in labeled)
                sb.AppendLine(JsonSerializer.Serialize(item));

            File.WriteAllText(dialog.FileName, sb.ToString(), Encoding.UTF8);
            System.Windows.MessageBox.Show(
                $"Exported {labeled.Count} tagged entries to:\n{dialog.FileName}",
                "Export Training JSONL",
                MessageBoxButton.OK,
                MessageBoxImage.Information);
        }
        catch (Exception ex)
        {
            System.Windows.MessageBox.Show($"Failed to export training JSONL: {ex.Message}", "Export Training JSONL", MessageBoxButton.OK, MessageBoxImage.Error);
        }
    }

    private void ClearButton_Click(object sender, RoutedEventArgs e)
    {
        _debugLog.Clear();
    }

    private void CopyJsonButton_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var snapshot = _debugLog.Entries.ToList();
            var json = JsonSerializer.Serialize(snapshot, new JsonSerializerOptions { WriteIndented = true });
            System.Windows.Clipboard.SetText(json);
            System.Windows.MessageBox.Show($"Copied {snapshot.Count} log entries to clipboard as JSON.", "Copy JSON", MessageBoxButton.OK, MessageBoxImage.Information);
        }
        catch (Exception ex)
        {
            System.Windows.MessageBox.Show($"Failed to copy JSON: {ex.Message}", "Copy JSON", MessageBoxButton.OK, MessageBoxImage.Error);
        }
    }

    private void ExportJsonButton_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var dialog = new Microsoft.Win32.SaveFileDialog
            {
                Filter = "JSON files (*.json)|*.json|All files (*.*)|*.*",
                DefaultExt = "json",
                FileName = $"sproutshield-debug-{DateTime.Now:yyyyMMdd-HHmmss}.json",
            };

            if (dialog.ShowDialog() != true)
                return;

            var snapshot = _debugLog.Entries.ToList();
            var json = JsonSerializer.Serialize(snapshot, new JsonSerializerOptions { WriteIndented = true });
            File.WriteAllText(dialog.FileName, json);
            System.Windows.MessageBox.Show($"Exported {snapshot.Count} log entries to:\n{dialog.FileName}", "Export JSON", MessageBoxButton.OK, MessageBoxImage.Information);
        }
        catch (Exception ex)
        {
            System.Windows.MessageBox.Show($"Failed to export JSON: {ex.Message}", "Export JSON", MessageBoxButton.OK, MessageBoxImage.Error);
        }
    }
}
