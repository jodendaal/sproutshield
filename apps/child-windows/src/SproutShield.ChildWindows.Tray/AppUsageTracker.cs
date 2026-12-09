using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Threading;
using Microsoft.Extensions.Logging;
using Microsoft.Win32;
using SproutShield.ChildWindows.Core.Api;
using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Reporting;
using SproutShield.ChildWindows.Core.Security;

namespace SproutShield.ChildWindows.Tray;

/// <summary>
/// Tracks the active foreground application and reports usage sessions to the backend.
/// Runs on the WPF dispatcher thread.
/// </summary>
public sealed class AppUsageTracker : IDisposable
{
    private readonly ISproutShieldApiClient _apiClient;
    private readonly ICredentialStore _credentialStore;
    private readonly ILogger<AppUsageTracker>? _logger;
    private readonly DispatcherTimer _sampleTimer;
    private readonly DispatcherTimer _flushTimer;
    private readonly List<AppUsageEntry> _pending = new();

    private static readonly TimeSpan DefaultIdleTimeout = TimeSpan.FromMinutes(5);

    private string _currentProcessName = string.Empty;
    private string? _currentDisplayName;
    private string? _currentWindowTitle;
    private readonly Dictionary<string, string?> _displayNameCache = new(StringComparer.OrdinalIgnoreCase);
    private DateTime _currentSessionStart;
    private double _currentSessionDurationSeconds;
    private DateTime _lastSample;
    private double _unpersistedDailySeconds;
    private string _unpersistedDailyProcess = string.Empty;
    private DateTime _lastDailySnapshotWriteUtc = DateTime.MinValue;
    private volatile bool _isPaused;
    private bool _isIdle;

    public AppUsageTracker(
        ISproutShieldApiClient apiClient,
        ICredentialStore credentialStore,
        ILogger<AppUsageTracker>? logger = null)
    {
        _apiClient = apiClient;
        _credentialStore = credentialStore;
        _logger = logger;

        _sampleTimer = new DispatcherTimer(
            TimeSpan.FromSeconds(5),
            DispatcherPriority.Background,
            (_, _) => OnSample(),
            Dispatcher.CurrentDispatcher);

        _flushTimer = new DispatcherTimer(
            TimeSpan.FromSeconds(60),
            DispatcherPriority.Background,
            async (_, _) => await FlushAsync(),
            Dispatcher.CurrentDispatcher);

        SystemEvents.SessionSwitch += OnSessionSwitch;
        SystemEvents.PowerModeChanged += OnPowerModeChanged;
    }

    public void Start()
    {
        _sampleTimer.Start();
        _flushTimer.Start();
        _lastSample = DateTime.UtcNow;
        _currentSessionStart = _lastSample;
        _currentSessionDurationSeconds = 0;
    }

    private void OnSessionSwitch(object sender, SessionSwitchEventArgs e)
    {
        switch (e.Reason)
        {
            case SessionSwitchReason.SessionLock:
            case SessionSwitchReason.ConsoleDisconnect:
            case SessionSwitchReason.RemoteDisconnect:
                PauseTracking();
                break;
            case SessionSwitchReason.SessionUnlock:
            case SessionSwitchReason.ConsoleConnect:
            case SessionSwitchReason.RemoteConnect:
                ResumeTracking();
                break;
        }
    }

    private void OnPowerModeChanged(object sender, PowerModeChangedEventArgs e)
    {
        if (e.Mode == PowerModes.Suspend)
            PauseTracking();
        else if (e.Mode == PowerModes.Resume)
            ResumeTracking();
    }

    private void PauseTracking()
    {
        _isPaused = true;
        FinalizeCurrentSession();
    }

    private void ResumeTracking()
    {
        _lastSample = DateTime.UtcNow;
        _currentSessionStart = _lastSample;
        _currentSessionDurationSeconds = 0;
        _isPaused = false;
    }

    private void OnSample()
    {
        if (_isPaused)
            return;

        try
        {
            var now = DateTime.UtcNow;

            if (GetIdleDuration() >= DefaultIdleTimeout)
            {
                if (!_isIdle)
                {
                    FinalizeCurrentSession();
                    _isIdle = true;
                }
                _lastSample = now;
                return;
            }

            if (_isIdle)
            {
                // Activity resumed after idle period — start fresh so idle time is not counted.
                _isIdle = false;
                _lastSample = now;
                _currentSessionStart = now;
                _currentSessionDurationSeconds = 0;
            }

            var sampleDuration = (now - _lastSample).TotalSeconds;
            _lastSample = now;

            // Ignore negative or anomalously large gaps (e.g. system clock jump / sleep).
            if (sampleDuration < 0 || sampleDuration > 60)
                sampleDuration = 0;

            var (processName, displayName, windowTitle) = GetForegroundProcessInfo();
            if (string.IsNullOrWhiteSpace(processName))
                return;

            // Ignore the tray app itself.
            if (string.Equals(processName, "SproutShield.ChildWindows.Tray", StringComparison.OrdinalIgnoreCase))
            {
                processName = string.Empty;
            }

            // Accumulate exact double seconds so fractional intervals are never truncated away.
            if (!string.IsNullOrWhiteSpace(_currentProcessName) && sampleDuration > 0)
            {
                _currentSessionDurationSeconds += sampleDuration;
                _unpersistedDailyProcess = _currentProcessName;
                _unpersistedDailySeconds += sampleDuration;
                if (now - _lastDailySnapshotWriteUtc >= TimeSpan.FromSeconds(15))
                {
                    FlushDailySnapshot(now);
                }
            }

            if (processName == _currentProcessName)
                return;

            FinalizeCurrentSession();

            _currentProcessName = processName;
            _currentDisplayName = displayName;
            _currentWindowTitle = windowTitle;
            _currentSessionStart = now;
            _currentSessionDurationSeconds = 0;
        }
        catch (Exception ex)
        {
            _logger?.LogWarning(ex, "App usage sample failed");
        }
    }

    private void FlushDailySnapshot(DateTime utcNow)
    {
        var whole = (int)Math.Floor(_unpersistedDailySeconds);
        if (whole <= 0 || string.IsNullOrWhiteSpace(_unpersistedDailyProcess))
            return;

        _unpersistedDailySeconds -= whole;
        _lastDailySnapshotWriteUtc = utcNow;
        DailyUsageSnapshotStore.RecordDelta(DateTime.Now, _unpersistedDailyProcess, whole);
    }

    private void FinalizeCurrentSession()
    {
        FlushDailySnapshot(DateTime.UtcNow);
        _unpersistedDailySeconds = 0;
        _unpersistedDailyProcess = string.Empty;

        var roundedSeconds = (int)Math.Round(_currentSessionDurationSeconds);
        if (!string.IsNullOrWhiteSpace(_currentProcessName) && roundedSeconds > 0)
        {
            lock (_pending)
            {
                _pending.Add(new AppUsageEntry
                {
                    ProcessName = _currentProcessName,
                    DisplayName = _currentDisplayName,
                    WindowTitle = _currentWindowTitle,
                    StartedAt = _currentSessionStart,
                    DurationSeconds = roundedSeconds,
                });
            }
        }

        _currentProcessName = string.Empty;
        _currentDisplayName = null;
        _currentWindowTitle = null;
        _currentSessionDurationSeconds = 0;
    }

    private async Task FlushAsync()
    {
        List<AppUsageEntry> batch = new();
        try
        {
            var credentials = await _credentialStore.LoadAsync();
            if (credentials is null)
                return;

            lock (_pending)
            {
                if (_pending.Count == 0 && string.IsNullOrWhiteSpace(_currentProcessName))
                    return;

                batch = _pending.ToList();
                _pending.Clear();
            }

            // Flush whole seconds of the currently active session while preserving any fractional remainder.
            var wholeSeconds = (int)Math.Floor(_currentSessionDurationSeconds);
            if (!string.IsNullOrWhiteSpace(_currentProcessName) && wholeSeconds > 0)
            {
                batch.Add(new AppUsageEntry
                {
                    ProcessName = _currentProcessName,
                    DisplayName = _currentDisplayName,
                    WindowTitle = _currentWindowTitle,
                    StartedAt = _currentSessionStart,
                    DurationSeconds = wholeSeconds,
                });
                _currentSessionStart = DateTime.UtcNow;
                _currentSessionDurationSeconds -= wholeSeconds;
            }

            if (batch.Count == 0)
                return;

            _apiClient.SetAccessToken(credentials.AccessToken);
            var ok = await _apiClient.PostUsageAsync(credentials.DeviceId, batch);
            if (!ok)
            {
                _logger?.LogWarning("App usage flush rejected; re-queueing {Count} entries", batch.Count);
                lock (_pending)
                {
                    _pending.InsertRange(0, batch);
                }
            }
            else
            {
                _logger?.LogInformation("Flushed {Count} app usage entries", batch.Count);
            }
        }
        catch (Exception ex)
        {
            _logger?.LogWarning(ex, "App usage flush failed; re-queueing {Count} entries", batch.Count);
            lock (_pending)
            {
                _pending.InsertRange(0, batch);
            }
        }
    }

    private (string ProcessName, string? DisplayName, string? WindowTitle) GetForegroundProcessInfo()
    {
        var hwnd = GetForegroundWindow();
        if (hwnd == IntPtr.Zero)
            return (string.Empty, null, null);

        _ = GetWindowThreadProcessId(hwnd, out var processId);
        if (processId == 0)
            return (string.Empty, null, null);

        try
        {
            using var process = Process.GetProcessById((int)processId);
            var processName = process.ProcessName;
            var title = new StringBuilder(256);
            _ = GetWindowText(hwnd, title, title.Capacity);
            var displayName = GetCachedProcessDisplayName(process, processName);
            return (processName, displayName, title.ToString());
        }
        catch
        {
            return (string.Empty, null, null);
        }
    }

    private string? GetCachedProcessDisplayName(Process process, string processName)
    {
        if (_displayNameCache.TryGetValue(processName, out var cached))
            return cached;

        string? resolved = null;
        try
        {
            var fileInfo = process.MainModule?.FileVersionInfo;
            if (!string.IsNullOrWhiteSpace(fileInfo?.FileDescription))
                resolved = fileInfo.FileDescription.Trim();
            else if (!string.IsNullOrWhiteSpace(fileInfo?.ProductName))
                resolved = fileInfo.ProductName.Trim();
        }
        catch
        {
            // MainModule access can be restricted for elevated processes; leave null.
        }

        _displayNameCache[processName] = resolved;
        return resolved;
    }

    private static TimeSpan GetIdleDuration()
    {
        var info = new LASTINPUTINFO { cbSize = (uint)Marshal.SizeOf<LASTINPUTINFO>() };
        if (!GetLastInputInfo(ref info))
            return TimeSpan.Zero;

        var idleMilliseconds = unchecked((uint)Environment.TickCount - info.dwTime);
        return TimeSpan.FromMilliseconds(idleMilliseconds);
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct LASTINPUTINFO
    {
        public uint cbSize;
        public uint dwTime;
    }

    [DllImport("user32.dll")]
    private static extern bool GetLastInputInfo(ref LASTINPUTINFO plii);

    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();

    [DllImport("user32.dll", SetLastError = true)]
    private static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);

    [DllImport("user32.dll", CharSet = CharSet.Auto, SetLastError = true)]
    private static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

    public void Dispose()
    {
        _sampleTimer.Stop();
        _flushTimer.Stop();
        SystemEvents.SessionSwitch -= OnSessionSwitch;
        SystemEvents.PowerModeChanged -= OnPowerModeChanged;
    }
}
