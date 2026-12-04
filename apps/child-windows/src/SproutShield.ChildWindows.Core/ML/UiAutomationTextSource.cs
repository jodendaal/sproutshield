using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Automation;

namespace SproutShield.ChildWindows.Core.ML;

/// <summary>
/// UI Automation-based screen text capture for Windows.
/// Walks the active foreground window (with bounded depth/node limits) so visible
/// chat transcripts and page text are captured, not just the focused input control.
/// </summary>
public sealed class UiAutomationTextSource : IScreenTextSource
{
    private const int MaxTreeDepth = 15;
    private const int MaxVisitedElements = 500;
    private const int MaxBackgroundWindows = 3;
    private const int MinWindowWidth = 150;
    private const int MinWindowHeight = 100;

    private static readonly HashSet<string> BrowserProcesses = new(StringComparer.OrdinalIgnoreCase)
    {
        "chrome",
        "msedge",
        "firefox",
        "brave",
        "opera",
        "arc",
    };

    private static readonly HashSet<string> DefaultBackgroundProcesses = new(StringComparer.OrdinalIgnoreCase)
    {
        "discord",
        "whatsapp",
        "teams",
        "ms-teams",
        "slack",
        "telegram",
        "signal",
        "messenger",
        "chrome",
        "msedge",
        "firefox",
        "brave",
        "opera",
        "arc",
    };

    private static readonly HashSet<ControlType> IgnoredControlTypes = new()
    {
        ControlType.MenuBar,
        ControlType.Menu,
        ControlType.MenuItem,
        ControlType.ScrollBar,
        ControlType.TitleBar,
        ControlType.Thumb,
        ControlType.ToolBar,
        ControlType.StatusBar,
    };

    private int _maxTextLength = 2000;
    private volatile IReadOnlyCollection<string> _extraBackgroundSources = Array.Empty<string>();

    public int MaxTextLength
    {
        get => _maxTextLength;
        set => _maxTextLength = Math.Clamp(value, 100, 16000);
    }

    public IReadOnlyCollection<string> ExtraBackgroundSources
    {
        get => _extraBackgroundSources;
        set => _extraBackgroundSources = value ?? Array.Empty<string>();
    }

    public Task<TextSnapshot?> CaptureAsync(CancellationToken cancellationToken = default)
    {
        if (!OperatingSystem.IsWindows())
            return Task.FromResult<TextSnapshot?>(null);

        var maxLength = _maxTextLength;

        return Task.Run(() => CaptureForegroundInternal(maxLength, cancellationToken), cancellationToken);
    }

    public Task<IReadOnlyList<TextSnapshot>> CaptureVisibleAsync(CancellationToken cancellationToken = default)
    {
        if (!OperatingSystem.IsWindows())
            return Task.FromResult<IReadOnlyList<TextSnapshot>>(Array.Empty<TextSnapshot>());

        var maxLength = _maxTextLength;
        var extraSources = _extraBackgroundSources;

        return Task.Run<IReadOnlyList<TextSnapshot>>(() =>
        {
            var results = new List<TextSnapshot>();
            var foregroundHwnd = GetForegroundWindow();

            var fgSnapshot = CaptureForegroundInternal(maxLength, cancellationToken);
            if (fgSnapshot is not null)
                results.Add(fgSnapshot);

            var backgroundWindows = EnumerateVisibleBackgroundWindows(foregroundHwnd, extraSources, MaxBackgroundWindows);
            foreach (var (hwnd, processName) in backgroundWindows)
            {
                if (cancellationToken.IsCancellationRequested)
                    break;

                var snapshot = CaptureWindowByHandle(hwnd, processName, maxLength, cancellationToken);
                if (snapshot is not null)
                    results.Add(snapshot);
            }

            return results;
        }, cancellationToken);
    }

    internal static bool ShouldScanBackgroundProcess(string processName, IReadOnlyCollection<string>? extraSources = null)
    {
        if (string.IsNullOrWhiteSpace(processName))
            return false;

        if (string.Equals(processName, "SproutShield.ChildWindows.Tray", StringComparison.OrdinalIgnoreCase))
            return false;

        if (DefaultBackgroundProcesses.Contains(processName))
            return true;

        if (extraSources is not null && extraSources.Contains(processName, StringComparer.OrdinalIgnoreCase))
            return true;

        return false;
    }

    private static TextSnapshot? CaptureForegroundInternal(int maxLength, CancellationToken cancellationToken)
    {
        try
        {
            cancellationToken.ThrowIfCancellationRequested();

            var (root, processId) = GetCaptureRoot();
            if (root is null)
                return null;

            var processName = ResolveProcessName(processId);
            var sb = new StringBuilder();
            var seenLines = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var visited = 0;

            CollectText(root, sb, seenLines, maxLength, depth: 0, ref visited, cancellationToken);

            // Ensure the focused element (e.g., an active chat compose box) is also captured
            // even if the foreground window hit the depth or element cap before reaching it.
            if (sb.Length < maxLength && !cancellationToken.IsCancellationRequested)
            {
                try
                {
                    var focused = AutomationElement.FocusedElement;
                    if (focused is not null && focused.Current.ProcessId == processId)
                        ExtractElementText(focused, sb, seenLines, maxLength);
                }
                catch
                {
                    // Ignore transient UI Automation focus errors.
                }
            }

            var text = sb.ToString().Trim();
            if (string.IsNullOrWhiteSpace(text))
                return null;

            var domain = BrowserProcesses.Contains(processName) ? ExtractBrowserDomain(root) : null;

            return new TextSnapshot
            {
                Source = processName,
                Text = text,
                Domain = domain,
            };
        }
        catch (OperationCanceledException)
        {
            return null;
        }
        catch
        {
            return null;
        }
    }

    private static TextSnapshot? CaptureWindowByHandle(
        IntPtr hwnd,
        string processName,
        int maxLength,
        CancellationToken cancellationToken)
    {
        try
        {
            cancellationToken.ThrowIfCancellationRequested();
            var root = AutomationElement.FromHandle(hwnd);
            if (root is null)
                return null;

            var sb = new StringBuilder();
            var seenLines = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var visited = 0;

            CollectText(root, sb, seenLines, maxLength, depth: 0, ref visited, cancellationToken);

            var text = sb.ToString().Trim();
            if (string.IsNullOrWhiteSpace(text))
                return null;

            var domain = BrowserProcesses.Contains(processName) ? ExtractBrowserDomain(root) : null;

            return new TextSnapshot
            {
                Source = processName,
                Text = text,
                Domain = domain,
            };
        }
        catch
        {
            return null;
        }
    }

    private static string? ExtractBrowserDomain(AutomationElement root)
    {
        try
        {
            var edits = root.FindAll(
                TreeScope.Descendants,
                new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Edit));

            foreach (AutomationElement edit in edits)
            {
                try
                {
                    if (edit.TryGetCurrentPattern(ValuePattern.Pattern, out var obj) && obj is ValuePattern vp)
                    {
                        var domain = ParseDomainOnly(vp.Current.Value);
                        if (domain is not null)
                            return domain;
                    }
                }
                catch
                {
                    // Ignore inaccessible edit controls.
                }
            }
        }
        catch
        {
            // Ignore UIA traversal errors.
        }

        return null;
    }

    internal static string? ParseDomainOnly(string? rawUrl)
    {
        if (string.IsNullOrWhiteSpace(rawUrl))
            return null;

        var trimmed = rawUrl.Trim();
        if (trimmed.Contains(' ') || !trimmed.Contains('.'))
            return null;

        var withScheme = trimmed.StartsWith("http://", StringComparison.OrdinalIgnoreCase) ||
                         trimmed.StartsWith("https://", StringComparison.OrdinalIgnoreCase)
            ? trimmed
            : "https://" + trimmed;

        if (!Uri.TryCreate(withScheme, UriKind.Absolute, out var uri))
            return null;

        var host = uri.Host.ToLowerInvariant();
        if (host.StartsWith("www.", StringComparison.Ordinal))
            host = host[4..];

        return host.Contains('.') && host.Length is >= 3 and <= 253 ? host : null;
    }

    private static List<(IntPtr Hwnd, string ProcessName)> EnumerateVisibleBackgroundWindows(
        IntPtr foregroundHwnd,
        IReadOnlyCollection<string> extraSources,
        int maxCount)
    {
        var candidates = new List<(IntPtr Hwnd, string ProcessName)>();
        var seenProcesses = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        _ = EnumWindows((hwnd, lParam) =>
        {
            if (candidates.Count >= maxCount)
                return false;

            if (hwnd == IntPtr.Zero || hwnd == foregroundHwnd)
                return true;

            if (!IsWindowVisible(hwnd) || IsIconic(hwnd))
                return true;

            if (!GetWindowRect(hwnd, out var rect))
                return true;

            if ((rect.Right - rect.Left) < MinWindowWidth || (rect.Bottom - rect.Top) < MinWindowHeight)
                return true;

            _ = GetWindowThreadProcessId(hwnd, out var pid);
            if (pid == 0)
                return true;

            var processName = ResolveProcessName((int)pid);
            if (!ShouldScanBackgroundProcess(processName, extraSources))
                return true;

            // Limit to one visible window per background app per tick to stay lightweight.
            if (seenProcesses.Add(processName))
                candidates.Add((hwnd, processName));

            return true;
        }, IntPtr.Zero);

        return candidates;
    }

    private static (AutomationElement? Root, int ProcessId) GetCaptureRoot()
    {
        var hwnd = GetForegroundWindow();
        if (hwnd != IntPtr.Zero)
        {
            try
            {
                var window = AutomationElement.FromHandle(hwnd);
                if (window is not null)
                {
                    _ = GetWindowThreadProcessId(hwnd, out var pid);
                    var resolvedPid = pid != 0 ? (int)pid : window.Current.ProcessId;
                    return (window, resolvedPid);
                }
            }
            catch
            {
                // Fall back to FocusedElement below.
            }
        }

        try
        {
            var focused = AutomationElement.FocusedElement;
            if (focused is not null)
                return (focused, focused.Current.ProcessId);
        }
        catch
        {
            // No accessible element.
        }

        return (null, 0);
    }

    private static string ResolveProcessName(int processId)
    {
        if (processId <= 0)
            return "unknown";

        try
        {
            using var process = Process.GetProcessById(processId);
            return process.ProcessName;
        }
        catch
        {
            return processId.ToString(System.Globalization.CultureInfo.InvariantCulture);
        }
    }

    private static void CollectText(
        AutomationElement element,
        StringBuilder sb,
        HashSet<string> seenLines,
        int maxLength,
        int depth,
        ref int visited,
        CancellationToken cancellationToken)
    {
        if (sb.Length >= maxLength || depth > MaxTreeDepth || visited >= MaxVisitedElements || cancellationToken.IsCancellationRequested)
            return;

        visited++;

        try
        {
            if (element.Current.IsOffscreen || element.Current.IsPassword)
                return;

            var controlType = element.Current.ControlType;
            if (controlType is not null && IgnoredControlTypes.Contains(controlType))
                return;

            ExtractElementText(element, sb, seenLines, maxLength);

            if (sb.Length >= maxLength || depth == MaxTreeDepth || visited >= MaxVisitedElements)
                return;

            var walker = TreeWalker.ContentViewWalker;
            var child = walker.GetFirstChild(element);
            while (child is not null && sb.Length < maxLength && visited < MaxVisitedElements && !cancellationToken.IsCancellationRequested)
            {
                CollectText(child, sb, seenLines, maxLength, depth + 1, ref visited, cancellationToken);
                try
                {
                    child = walker.GetNextSibling(child);
                }
                catch
                {
                    break;
                }
            }
        }
        catch
        {
            // Ignore elements that disappear or deny UIA access mid-traversal.
        }
    }

    private static void ExtractElementText(
        AutomationElement element,
        StringBuilder sb,
        HashSet<string> seenLines,
        int maxLength)
    {
        if (sb.Length >= maxLength)
            return;

        try
        {
            if (element.Current.IsPassword)
                return;
        }
        catch
        {
            return;
        }

        // 1. Prefer TextPattern for rich-text / document / chat transcript containers.
        try
        {
            if (element.TryGetCurrentPattern(TextPattern.Pattern, out var textPatternObj) &&
                textPatternObj is TextPattern textPattern)
            {
                var remaining = maxLength - sb.Length;
                if (remaining > 0)
                {
                    var docText = textPattern.DocumentRange.GetText(remaining);
                    AppendLines(docText, sb, seenLines, maxLength);
                }
            }
        }
        catch
        {
            // Pattern not supported or element invalidated.
        }

        // 2. Read ValuePattern for editable controls (already guarded against IsPassword).
        try
        {
            if (sb.Length < maxLength &&
                element.TryGetCurrentPattern(ValuePattern.Pattern, out var valuePatternObj) &&
                valuePatternObj is ValuePattern valuePattern)
            {
                AppendLines(valuePattern.Current.Value, sb, seenLines, maxLength);
            }
        }
        catch
        {
            // Pattern not supported or element invalidated.
        }

        // 3. Fall back to element Name (labels, list items, chat messages).
        try
        {
            if (sb.Length < maxLength)
                AppendLines(element.Current.Name, sb, seenLines, maxLength);
        }
        catch
        {
            // Element invalidated.
        }
    }

    internal static void AppendLines(string? text, StringBuilder sb, HashSet<string> seenLines, int maxLength)
    {
        if (string.IsNullOrWhiteSpace(text) || sb.Length >= maxLength)
            return;

        foreach (var rawLine in text.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries))
        {
            var line = rawLine.Trim();
            if (line.Length == 0 || !seenLines.Add(line))
                continue;

            var remaining = maxLength - sb.Length;
            if (remaining <= 0)
                break;

            if (sb.Length > 0)
            {
                if (remaining <= 1)
                    break;
                sb.Append('\n');
                remaining--;
            }

            if (line.Length <= remaining)
                sb.Append(line);
            else
                sb.Append(line, 0, remaining);
        }
    }

    private delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

    [StructLayout(LayoutKind.Sequential)]
    private struct RECT
    {
        public int Left;
        public int Top;
        public int Right;
        public int Bottom;
    }

    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();

    [DllImport("user32.dll")]
    private static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);

    [DllImport("user32.dll")]
    private static extern bool IsWindowVisible(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern bool IsIconic(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);

    [DllImport("user32.dll", SetLastError = true)]
    private static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);
}
