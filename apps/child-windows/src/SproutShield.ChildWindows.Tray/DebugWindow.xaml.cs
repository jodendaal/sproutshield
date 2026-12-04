using System;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Windows;

namespace SproutShield.ChildWindows.Tray;

public partial class DebugWindow : Window
{
    private readonly DebugLogService _debugLog;

    public DebugWindow(DebugLogService debugLog)
    {
        _debugLog = debugLog;
        InitializeComponent();
        LogDataGrid.ItemsSource = _debugLog.Entries;
        _debugLog.EntryAdded += _ => Dispatcher.Invoke(() =>
        {
            if (_debugLog.Entries.Count > 0)
                LogDataGrid.ScrollIntoView(_debugLog.Entries[0]);
        });
        Closing += (_, e) =>
        {
            e.Cancel = true;
            Hide();
        };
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
