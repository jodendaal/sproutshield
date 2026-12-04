using System.Windows;
using System.Windows.Input;

namespace SproutShield.ChildWindows.Tray;

public partial class PinPromptWindow : Window
{
    private readonly Func<string, bool>? _validator;
    private readonly bool _isSetMode;

    public string? EnteredPin { get; private set; }

    private PinPromptWindow(string title, string subtitle, string submitText, bool isSetMode, Func<string, bool>? validator)
    {
        InitializeComponent();
        _isSetMode = isSetMode;
        _validator = validator;
        Title = title;
        TitleText.Text = title;
        SubtitleText.Text = subtitle;
        SubmitButton.Content = submitText;
        ConfirmPanel.Visibility = isSetMode ? Visibility.Visible : Visibility.Collapsed;
        PrimaryLabel.Text = isSetMode ? "New PIN (at least 4 digits)" : "Parent PIN";
        Loaded += (_, _) => PinBox.Focus();
    }

    public static bool PromptVerify(string actionDescription, Func<string, bool> verify)
    {
        var dialog = new PinPromptWindow(
            title: "Parent PIN Required",
            subtitle: $"Enter your parent PIN to {actionDescription}.",
            submitText: "Unlock",
            isSetMode: false,
            validator: verify);
        return dialog.ShowDialog() == true;
    }

    public static string? PromptSetPin(bool isChanging)
    {
        var dialog = new PinPromptWindow(
            title: isChanging ? "Change Parent PIN" : "Set Parent PIN",
            subtitle: "Choose a PIN (at least 4 digits) to protect SproutShield settings and debug controls in the system tray.",
            submitText: "Save PIN",
            isSetMode: true,
            validator: null);
        return dialog.ShowDialog() == true ? dialog.EnteredPin : null;
    }

    private void PinBox_KeyDown(object sender, System.Windows.Input.KeyEventArgs e)
    {
        if (e.Key == Key.Enter)
        {
            Submit();
            e.Handled = true;
        }
        else if (e.Key == Key.Escape)
        {
            DialogResult = false;
            Close();
            e.Handled = true;
        }
    }

    private void SubmitButton_Click(object sender, RoutedEventArgs e) => Submit();

    private void CancelButton_Click(object sender, RoutedEventArgs e)
    {
        DialogResult = false;
        Close();
    }

    private void Submit()
    {
        var pin = PinBox.Password.Trim();
        if (_isSetMode)
        {
            if (pin.Length < 4 || !pin.All(char.IsDigit))
            {
                ShowError("PIN must be at least 4 digits.");
                return;
            }
            if (!string.Equals(pin, ConfirmPinBox.Password.Trim(), StringComparison.Ordinal))
            {
                ShowError("PINs do not match.");
                ConfirmPinBox.Clear();
                ConfirmPinBox.Focus();
                return;
            }

            EnteredPin = pin;
            DialogResult = true;
            Close();
            return;
        }

        if (string.IsNullOrEmpty(pin))
        {
            ShowError("Please enter your PIN.");
            return;
        }

        if (_validator is not null && !_validator(pin))
        {
            ShowError("Incorrect PIN. Please try again.");
            PinBox.Clear();
            PinBox.Focus();
            return;
        }

        EnteredPin = pin;
        DialogResult = true;
        Close();
    }

    private void ShowError(string message)
    {
        ErrorText.Text = message;
        ErrorText.Visibility = Visibility.Visible;
    }
}
