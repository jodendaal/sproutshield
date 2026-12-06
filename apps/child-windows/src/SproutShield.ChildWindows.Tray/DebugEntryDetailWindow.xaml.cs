using System;
using System.Collections.Generic;
using System.Windows;
using SproutShield.ChildWindows.Core.ML;

namespace SproutShield.ChildWindows.Tray;

public partial class DebugEntryDetailWindow : Window
{
    private sealed record TagOption(string Value, string Label);
    private static readonly TagOption[] TagOptions =
    {
        new(string.Empty, "(none)"),
        new("false_positive", "false_positive — Benign text wrongly flagged"),
        new("ui_noise", "ui_noise — UI chrome / menus sanitizer should strip"),
        new("true_positive", "true_positive — Confirmed real safety risk"),
        new("missed_threat", "missed_threat — Real risk missed / scored too low"),
        new("wrong_category", "wrong_category — Real risk, wrong category"),
    };

    private readonly DebugLogService _debugLog;
    private readonly DebugLogEntry _entry;

    public DebugEntryDetailWindow(DebugLogService debugLog, DebugLogEntry entry, string? preselectTag = null)
    {
        _debugLog = debugLog;
        _entry = entry;
        InitializeComponent();
        CorrectAlertButton.Visibility = ActuallySafeButton.Visibility =
            entry.AlertSent ? Visibility.Visible : Visibility.Collapsed;

        HeaderTitleText.Text = $"{entry.Source}  •  {entry.Timestamp:yyyy-MM-dd HH:mm:ss.fff}";
        var conf = entry.Confidence.HasValue ? $"{entry.Confidence.Value:P1}" : "n/a";
        var ms = entry.InferenceMs.HasValue ? $"{entry.InferenceMs.Value} ms" : "n/a";
        var model = string.IsNullOrWhiteSpace(entry.ModelProfile) ? "unknown" : entry.ModelProfile;
        MetaText.Text = $"Model: {model}  |  Category: {entry.Category ?? "none"}  |  Severity: {entry.Severity ?? "none"}  |  Confidence: {conf}  |  Latency: {ms}  |  Alert: {(entry.AlertSent ? "Yes" : "No")}";
        DetailsText.Text = string.IsNullOrWhiteSpace(entry.Details)
            ? $"Length: {entry.TextLength} chars"
            : $"Details: {entry.Details} ({entry.TextLength} chars)";

        FullTextBox.Text = string.IsNullOrEmpty(entry.FullText) ? entry.TextPreview : entry.FullText;

        TagComboBox.ItemsSource = TagOptions;
        TagComboBox.DisplayMemberPath = nameof(TagOption.Label);
        TagComboBox.SelectedValuePath = nameof(TagOption.Value);
        TagComboBox.SelectedValue = preselectTag ?? entry.FeedbackTag ?? string.Empty;

        var categories = new List<string> { "(unspecified)", "none" };
        categories.AddRange(LighthouseConfig.Categories);
        ExpectedCategoryComboBox.ItemsSource = categories;
        ExpectedCategoryComboBox.SelectedItem = string.IsNullOrWhiteSpace(entry.ExpectedCategory)
            ? "(unspecified)"
            : entry.ExpectedCategory;

        NoteTextBox.Text = entry.FeedbackNote ?? string.Empty;
    }

    private void CopyTextButton_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            System.Windows.Clipboard.SetText(FullTextBox.Text);
        }
        catch (Exception ex)
        {
            System.Windows.MessageBox.Show($"Failed to copy text: {ex.Message}", "Copy Text", MessageBoxButton.OK, MessageBoxImage.Error);
        }
    }

    private void SaveTagButton_Click(object sender, RoutedEventArgs e)
    {
        var tag = TagComboBox.SelectedValue as string;
        if (string.IsNullOrWhiteSpace(tag) && string.IsNullOrWhiteSpace(_entry.FeedbackTag))
        {
            System.Windows.MessageBox.Show(this, "Select a feedback tag or close without rating.", "Training feedback");
            return;
        }
        var expected = ExpectedCategoryComboBox.SelectedItem as string;
        if (string.Equals(expected, "(unspecified)", StringComparison.Ordinal))
            expected = null;
        if (string.Equals(tag, "false_positive", StringComparison.Ordinal) ||
            string.Equals(tag, "ui_noise", StringComparison.Ordinal))
        {
            expected ??= "none";
        }

        if (tag is "wrong_category" or "missed_threat" && (expected is null or "none"))
        {
            System.Windows.MessageBox.Show(this, "Select the expected risk category for this rating.", "Training feedback");
            return;
        }
        if (_debugLog.TrySetFeedback(_entry, tag, expected, NoteTextBox.Text))
            Close();
    }

    private void CloseButton_Click(object sender, RoutedEventArgs e) => Close();

    private void CorrectAlert_Click(object sender, RoutedEventArgs e)
    {
        if (_debugLog.TrySetFeedback(_entry, "true_positive", _entry.Category, NoteTextBox.Text))
            Close();
    }

    private void ActuallySafe_Click(object sender, RoutedEventArgs e)
    {
        if (_debugLog.TrySetFeedback(_entry, "false_positive", "none", NoteTextBox.Text))
            Close();
    }
}
