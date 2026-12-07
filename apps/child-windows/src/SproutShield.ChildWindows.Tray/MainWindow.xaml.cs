using System.Windows;
using SproutShield.ChildWindows.Tray.ViewModels;
using MessageBox = System.Windows.MessageBox;

namespace SproutShield.ChildWindows.Tray;

public partial class MainWindow : Window
{
    private readonly PairingViewModel _viewModel;

    public MainWindow(PairingViewModel viewModel)
    {
        _viewModel = viewModel;
        InitializeComponent();
        DataContext = viewModel;
    }

    private void BackToActivity_Click(object sender, RoutedEventArgs e)
    {
        App.ShowUsageWindow();
        Hide();
    }

    private void TopLockButton_Click(object sender, RoutedEventArgs e)
    {
        if (_viewModel.HasParentPin)
        {
            Hide();
            return;
        }

        if (_viewModel.SetParentPinCommand.CanExecute(null))
        {
            _viewModel.SetParentPinCommand.Execute(null);
        }
    }

    private void UnpairRow_Click(object sender, RoutedEventArgs e)
    {
        var answer = MessageBox.Show(
            "SproutShield will stop filtering web traffic and enforcing rules until this PC is paired with a family account again.",
            "Unpair this device?",
            MessageBoxButton.YesNo,
            MessageBoxImage.Warning);

        if (answer == MessageBoxResult.Yes && _viewModel.UnpairCommand.CanExecute(null))
        {
            _viewModel.UnpairCommand.Execute(null);
        }
    }
}
