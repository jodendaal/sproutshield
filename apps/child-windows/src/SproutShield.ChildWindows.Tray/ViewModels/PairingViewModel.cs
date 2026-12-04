using System.ComponentModel;
using System.Runtime.CompilerServices;
using System.Windows.Input;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.ML;
using SproutShield.ChildWindows.Core.Reporting;
using SproutShield.ChildWindows.Core.Security;

namespace SproutShield.ChildWindows.Tray.ViewModels;

/// <summary>
/// View model for the pairing / settings UI.
/// </summary>
public sealed class PairingViewModel : INotifyPropertyChanged
{
    private readonly ISproutShieldApiClient _apiClient;
    private readonly ICredentialStore _credentialStore;
    private readonly IAlertReporter _alertReporter;
    private readonly ITextRiskAnalyzer? _textRiskAnalyzer;
    private readonly TraySettingsStore _settingsStore;
    private readonly ServiceSettingsWriter _serviceSettingsWriter;
    private readonly ModelLoadInfo _modelLoadInfo;

    private string _pairingCode = string.Empty;
    private string _deviceName = Environment.MachineName;
    private string _serverUrl = "http://localhost:8000";
    private string _statusMessage = string.Empty;
    private string _testText = string.Empty;
    private string _analysisResult = string.Empty;
    private string _pairedDeviceId = string.Empty;
    private bool _isPaired;
    private bool _isBusy;

    public PairingViewModel(
        ISproutShieldApiClient apiClient,
        ICredentialStore credentialStore,
        IAlertReporter alertReporter,
        ITextRiskAnalyzer? textRiskAnalyzer = null,
        TraySettingsStore? settingsStore = null,
        ModelLoadInfo? modelLoadInfo = null)
    {
        _apiClient = apiClient ?? throw new ArgumentNullException(nameof(apiClient));
        _credentialStore = credentialStore ?? throw new ArgumentNullException(nameof(credentialStore));
        _alertReporter = alertReporter ?? throw new ArgumentNullException(nameof(alertReporter));
        _textRiskAnalyzer = textRiskAnalyzer;
        _settingsStore = settingsStore ?? TraySettingsStore.Default();
        _serviceSettingsWriter = new ServiceSettingsWriter();
        _modelLoadInfo = modelLoadInfo ?? new ModelLoadInfo();

        PairCommand = new RelayCommand(async _ => await PairAsync(), _ => !IsBusy);
        UnpairCommand = new RelayCommand(async _ => await UnpairAsync(), _ => !IsBusy && IsPaired);
        TestAlertCommand = new RelayCommand(async _ => await SendTestAlertAsync(), _ => !IsBusy && IsPaired);
        AnalyseCommand = new RelayCommand(async _ => await AnalyseAsync(), _ => !IsBusy);
        ApplyServerUrlCommand = new RelayCommand(async _ => await ApplyServerUrlAsync(), _ => !IsBusy);
        OpenDebugLogCommand = new RelayCommand(_ =>
        {
            App.ShowDebugWindow(requirePin: false);
            return Task.CompletedTask;
        });
        SetParentPinCommand = new RelayCommand(_ =>
        {
            var isChanging = HasParentPin;
            var newPin = PinPromptWindow.PromptSetPin(isChanging);
            if (!string.IsNullOrEmpty(newPin))
            {
                _settingsStore.SetParentPin(newPin);
                NotifyPinChanged();
                StatusMessage = isChanging ? "Parent PIN updated." : "Parent PIN set. System tray access now requires this PIN.";
            }
            return Task.CompletedTask;
        });
        ClearParentPinCommand = new RelayCommand(_ =>
        {
            if (HasParentPin && !PinPromptWindow.PromptVerify("remove the Parent PIN", _settingsStore.VerifyParentPin))
                return Task.CompletedTask;
            _settingsStore.ClearParentPin();
            NotifyPinChanged();
            StatusMessage = "Parent PIN removed.";
            return Task.CompletedTask;
        }, _ => HasParentPin);
        LoadSettings();
        LoadCredentialsAsync().ConfigureAwait(false);
    }

    public bool HasParentPin => _settingsStore.HasParentPin();
    public string ParentPinButtonText => HasParentPin ? "Change parent PIN" : "Set parent PIN";
    public string ParentPinStatusText => HasParentPin
        ? "PIN lock enabled — required to open settings, debug logs, or exit from the tray."
        : "No PIN set — anyone on this PC can open settings from the system tray.";

    private void NotifyPinChanged()
    {
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(HasParentPin)));
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(ParentPinButtonText)));
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(ParentPinStatusText)));
        ((RelayCommand)ClearParentPinCommand).RaiseCanExecuteChanged();
    }

    public bool IsPaired
    {
        get => _isPaired;
        private set
        {
            if (SetProperty(ref _isPaired, value))
            {
                PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(PairedBadgeText)));
                ((RelayCommand)UnpairCommand).RaiseCanExecuteChanged();
                ((RelayCommand)TestAlertCommand).RaiseCanExecuteChanged();
            }
        }
    }

    public string PairedBadgeText => IsPaired ? "Paired" : "Not paired";

    public string VersionText => $"v{SproutShieldApiClient.ClientVersion}";

    public string PairedDeviceId
    {
        get => _pairedDeviceId;
        private set => SetProperty(ref _pairedDeviceId, value);
    }

    public string ModelStatusText =>
        _modelLoadInfo.Loaded
            ? $"On-device risk models ready ({_modelLoadInfo.ActiveAnalyzers})"
            : $"Risk model not loaded ({_modelLoadInfo.ErrorMessage ?? "missing files"})";

    public string PairingCode
    {
        get => _pairingCode;
        set => SetProperty(ref _pairingCode, value);
    }

    public string DeviceName
    {
        get => _deviceName;
        set => SetProperty(ref _deviceName, value);
    }

    public string ServerUrl
    {
        get => _serverUrl;
        set
        {
            if (SetProperty(ref _serverUrl, value))
            {
                _apiClient.SetBaseUrl(value);
                SaveSettings();
            }
        }
    }

    public string StatusMessage
    {
        get => _statusMessage;
        set => SetProperty(ref _statusMessage, value);
    }

    public string TestText
    {
        get => _testText;
        set => SetProperty(ref _testText, value);
    }

    public string AnalysisResult
    {
        get => _analysisResult;
        set => SetProperty(ref _analysisResult, value);
    }

    public bool IsBusy
    {
        get => _isBusy;
        set
        {
            if (SetProperty(ref _isBusy, value))
            {
                ((RelayCommand)PairCommand).RaiseCanExecuteChanged();
                ((RelayCommand)UnpairCommand).RaiseCanExecuteChanged();
                ((RelayCommand)TestAlertCommand).RaiseCanExecuteChanged();
                ((RelayCommand)AnalyseCommand).RaiseCanExecuteChanged();
                ((RelayCommand)ApplyServerUrlCommand).RaiseCanExecuteChanged();
            }
        }
    }

    public ICommand PairCommand { get; }
    public ICommand UnpairCommand { get; }
    public ICommand TestAlertCommand { get; }
    public ICommand AnalyseCommand { get; }
    public ICommand ApplyServerUrlCommand { get; }
    public ICommand OpenDebugLogCommand { get; }
    public ICommand SetParentPinCommand { get; }
    public ICommand ClearParentPinCommand { get; }

    public async Task LoadCredentialsAsync()
    {
        var credentials = await _credentialStore.LoadAsync();
        if (credentials is not null)
        {
            _apiClient.SetAccessToken(credentials.AccessToken);
            IsPaired = true;
            PairedDeviceId = credentials.DeviceId;
            StatusMessage = $"Paired as {credentials.DeviceId}";
        }
        else
        {
            IsPaired = false;
            PairedDeviceId = string.Empty;
            StatusMessage = "Not paired. Enter a pairing code from the parent dashboard.";
        }
    }

    private void LoadSettings()
    {
        var settings = _settingsStore.Load();
        _serverUrl = settings.ServerUrl;
        _apiClient.SetBaseUrl(_serverUrl);
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(ServerUrl)));
    }

    private string UpdateServiceUrlAndRestart(string baseUrl)
    {
        if (_serviceSettingsWriter.TryUpdateBaseUrl(baseUrl, out var updateMessage))
        {
            if (_serviceSettingsWriter.TryRestartService(out var restartMessage))
            {
                return $"Server URL saved and service restarted. {restartMessage}";
            }

            return $"Server URL saved. {updateMessage} Restart the SproutShieldChild service to apply the new URL. ({restartMessage})";
        }

        return $"Tray URL saved. {updateMessage}";
    }

    private async Task ApplyServerUrlAsync()
    {
        IsBusy = true;
        StatusMessage = "Saving server URL and restarting service…";
        try
        {
            var url = ServerUrl;
            StatusMessage = await Task.Run(() => UpdateServiceUrlAndRestart(url));
        }
        finally
        {
            IsBusy = false;
        }
    }

    private void SaveSettings()
    {
        _settingsStore.Save(new TraySettings { ServerUrl = _serverUrl });
    }

    private async Task PairAsync()
    {
        if (string.IsNullOrWhiteSpace(PairingCode))
        {
            StatusMessage = "Pairing code is required.";
            return;
        }

        IsBusy = true;
        StatusMessage = $"Pairing with {ServerUrl} ...";
        try
        {
            var result = await _apiClient.PairAsync(PairingCode, DeviceName);
            await _credentialStore.SaveAsync(new CredentialSet
            {
                DeviceId = result.DeviceId,
                AccessToken = result.AccessToken,
                FamilyId = result.FamilyId,
            });

            _apiClient.SetAccessToken(result.AccessToken);
            IsPaired = true;
            PairedDeviceId = result.DeviceId;

            var url = ServerUrl;
            var serviceMessage = await Task.Run(() => UpdateServiceUrlAndRestart(url));
            StatusMessage = $"Paired successfully. Device ID: {result.DeviceId}. {serviceMessage}";
        }
        catch (Exception ex)
        {
            StatusMessage = $"Pairing failed: {ex.Message}";
        }
        finally
        {
            IsBusy = false;
        }
    }

    private async Task UnpairAsync()
    {
        IsBusy = true;
        try
        {
            await _credentialStore.ClearAsync();
            IsPaired = false;
            PairedDeviceId = string.Empty;
            StatusMessage = "Unpaired. Local credentials removed.";
        }
        catch (Exception ex)
        {
            StatusMessage = $"Unpair failed: {ex.Message}";
        }
        finally
        {
            IsBusy = false;
        }
    }

    private async Task SendTestAlertAsync()
    {
        try
        {
            var response = await _alertReporter.ReportAsync(new()
            {
                Category = "test",
                Severity = "low",
                Summary = "Test alert from SproutShield child agent.",
            });

            StatusMessage = response is { Received: true }
                ? "Test alert sent successfully."
                : "Failed to send test alert (server rejected or offline).";
        }
        catch (Exception ex)
        {
            StatusMessage = $"Failed to send test alert: {ex.Message}";
        }
    }

    private Task AnalyseAsync()
    {
        if (_textRiskAnalyzer is null)
        {
            var diag = $"Model not loaded. Path: {_modelLoadInfo.ModelPath}, files exist: {_modelLoadInfo.FilesExist}, error: {_modelLoadInfo.ErrorMessage ?? "none"}";
            AnalysisResult = diag;
            return Task.CompletedTask;
        }

        var result = _textRiskAnalyzer.Analyze(TestText);
        if (result is null)
        {
            AnalysisResult = "No risk detected.";
            return Task.CompletedTask;
        }

        AnalysisResult = $"{result.Severity.ToUpperInvariant()} {result.Category} ({result.Confidence * 100:F1}% confidence, {result.Ms}ms)";
        if (result.Severity is "high" or "review")
        {
            _ = _alertReporter.ReportAsync(new()
            {
                Category = "risk_detected",
                Severity = result.Severity,
                Summary = $"{result.Category} detected via manual analysis",
                Details = $"Confidence: {result.Confidence * 100:F1}%, inference: {result.Ms}ms"
            });
        }

        return Task.CompletedTask;
    }

    public event PropertyChangedEventHandler? PropertyChanged;

    private bool SetProperty<T>(ref T field, T value, [CallerMemberName] string propertyName = "")
    {
        if (EqualityComparer<T>.Default.Equals(field, value))
            return false;

        field = value;
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(propertyName));
        return true;
    }
}

public sealed class RelayCommand : ICommand
{
    private readonly Func<object?, Task> _executeAsync;
    private readonly Predicate<object?>? _canExecute;

    public RelayCommand(Func<object?, Task> executeAsync, Predicate<object?>? canExecute = null)
    {
        _executeAsync = executeAsync ?? throw new ArgumentNullException(nameof(executeAsync));
        _canExecute = canExecute;
    }

    public bool CanExecute(object? parameter) => _canExecute?.Invoke(parameter) ?? true;

    public async void Execute(object? parameter) => await _executeAsync(parameter);

    public event EventHandler? CanExecuteChanged;

    public void RaiseCanExecuteChanged() => CanExecuteChanged?.Invoke(this, EventArgs.Empty);
}
