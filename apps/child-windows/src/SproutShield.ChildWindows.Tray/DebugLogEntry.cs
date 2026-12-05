using System;
using System.ComponentModel;
using System.Runtime.CompilerServices;
using System.Text.Json.Serialization;

namespace SproutShield.ChildWindows.Tray;

public sealed class DebugLogEntry : INotifyPropertyChanged
{
    private string? _feedbackTag;
    private string? _expectedCategory;
    private string? _feedbackNote;

    public string Id { get; set; } = Guid.NewGuid().ToString("N")[..12];
    public DateTime Timestamp { get; set; } = DateTime.Now;
    public string Source { get; set; } = string.Empty;
    public string? ModelProfile { get; set; }
    public string TextPreview { get; set; } = string.Empty;
    public string FullText { get; set; } = string.Empty;
    public int TextLength { get; set; }
    public string? Category { get; set; }
    public string? Severity { get; set; }
    public float? Confidence { get; set; }
    public long? InferenceMs { get; set; }
    public bool AlertSent { get; set; }
    public string? Details { get; set; }

    public string? FeedbackTag
    {
        get => _feedbackTag;
        set
        {
            if (_feedbackTag != value)
            {
                _feedbackTag = value;
                OnPropertyChanged();
                OnPropertyChanged(nameof(FeedbackSummary));
            }
        }
    }

    public string? ExpectedCategory
    {
        get => _expectedCategory;
        set
        {
            if (_expectedCategory != value)
            {
                _expectedCategory = value;
                OnPropertyChanged();
                OnPropertyChanged(nameof(FeedbackSummary));
            }
        }
    }

    public string? FeedbackNote
    {
        get => _feedbackNote;
        set
        {
            if (_feedbackNote != value)
            {
                _feedbackNote = value;
                OnPropertyChanged();
            }
        }
    }

    [JsonIgnore]
    public string FeedbackSummary
    {
        get
        {
            if (string.IsNullOrWhiteSpace(FeedbackTag))
                return string.Empty;
            return string.IsNullOrWhiteSpace(ExpectedCategory)
                ? FeedbackTag
                : $"{FeedbackTag} ({ExpectedCategory})";
        }
    }

    public event PropertyChangedEventHandler? PropertyChanged;

    private void OnPropertyChanged([CallerMemberName] string? propertyName = null)
        => PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(propertyName));
}
