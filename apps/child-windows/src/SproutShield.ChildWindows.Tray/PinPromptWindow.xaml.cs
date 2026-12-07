using System.Windows;
using System.Windows.Input;

namespace SproutShield.ChildWindows.Tray;

public partial class PinPromptWindow : Window
{
    private readonly Func<string, bool>? _validator;
    private readonly bool _isSetMode;
    private readonly bool _required;

    public string? EnteredPin { get; private set; }

    private PinPromptWindow(
        string title,
        string subtitle,
        string submitText,
        bool isSetMode,
        Func<string, bool>? validator,
        bool required = false)
    {
        InitializeComponent();
        _isSetMode = isSetMode;
        _validator = validator;
        _required = required;
        Title = title;
        TitleText.Text = title;
        SubtitleText.Text = subtitle;
        SubmitButton.Content = submitText;
        ConfirmPanel.Visibility = isSetMode ? Visibility.Visible : Visibility.Collapsed;
        CancelButton.Visibility = required ? Visibility.Collapsed : Visibility.Visible;
        PrimaryLabel.Text = isSetMode ? "New PIN (at least 4 digits)" : "Parent PIN";
        if (required)
        {
            Closing += (_, args) =>
            {
                if (DialogResult != true)
                    args.Cancel = true;
            };
        }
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

    public static string? PromptSetPin(bool isChanging, bool required = false)
    {
        var dialog = new PinPromptWindow(
            title: isChanging ? "Change Parent PIN" : "Set Parent PIN",
            subtitle: required
                ? "Create a 4+ digit Parent PIN to finish setup and protect SproutShield settings and controls."
                : "Choose a PIN (at least 4 digits) to protect SproutShield settings and debug controls in the system tray.",
            submitText: "Save PIN",
            isSetMode: true,
            validator: null,
            required: required);
        return dialog.ShowDialog() == true ? dialog.EnteredPin : null;
    }

    private void PinBox_KeyDown(object sender, System.Windows.Input.KeyEventArgs e)
    {
        if (e.Key == Key.Enter)
        {
            if (_isSetMode && ReferenceEquals(sender, PinBox) && string.IsNullOrEmpty(ConfirmPinBox.Password) && PinBox.Password.Trim().Length >= 4)
            {
                ConfirmPinBox.Focus();
                e.Handled = true;
                return;
            }

            Submit();
            e.Handled = true;
        }
        else if (e.Key == Key.Escape && !_required)
        {
            DialogResult = false;
            Close();
            e.Handled = true;
        }
    }

    private void PinBox_PasswordChanged(object sender, RoutedEventArgs e)
    {
        if (ErrorText.Visibility == Visibility.Visible)
            ErrorText.Visibility = Visibility.Collapsed;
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
