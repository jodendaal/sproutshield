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
    private const int MaxTreeDepth = 35;
    private const int MaxVisitedElements = 600;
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
        ControlType.Button,
        ControlType.SplitButton,
        ControlType.Image,
        ControlType.Tab,
        ControlType.TabItem,
        ControlType.CheckBox,
        ControlType.RadioButton,
        ControlType.Slider,
    };

    // Container controls whose accessible Name in Chromium/Electron/WPF often concatenates
    // descendant button/chrome labels. When they have children, skip reading container Name
    // and let CollectText read only non-ignored leaf descendants instead.
    private static readonly HashSet<ControlType> ContainerControlTypes = new()
    {
        ControlType.Window,
        ControlType.Pane,
        ControlType.Document,
        ControlType.Group,
        ControlType.List,
        ControlType.ListItem,
        ControlType.Custom,
        ControlType.Table,
        ControlType.DataGrid,
        ControlType.DataItem,
    };

    // ARIA landmark roles exposed by Chromium/Electron apps (Discord, Slack, Teams, browsers)
    // for sidebars, navigation rails, and member lists that otherwise drown out chat messages.
    private static readonly HashSet<string> IgnoredLocalizedControlTypes = new(StringComparer.OrdinalIgnoreCase)
    {
        "navigation",
        "complementary",
        "banner",
        "contentinfo",
    };

    private int _maxTextLength = 2000;
    private volatile IReadOnlyCollection<string> _extraBackgroundSources = Array.Empty<string>();
    private volatile Func<string, bool>? _sourceFilter;
    private volatile string? _excludedHost;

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

    public Func<string, bool>? SourceFilter
    {
        get => _sourceFilter;
        set => _sourceFilter = value;
    }

    /// <summary>
    /// Optional host name (e.g. the paired SproutShield server host) whose browser tabs
    /// should never be scanned to avoid recursive alerts when viewing the parent portal.
    /// </summary>
    public string? ExcludedHost
    {
        get => _excludedHost;
        set => _excludedHost = string.IsNullOrWhiteSpace(value) ? null : value.Trim();
    }

    public Task<TextSnapshot?> CaptureAsync(CancellationToken cancellationToken = default)
    {
        if (!OperatingSystem.IsWindows())
            return Task.FromResult<TextSnapshot?>(null);

        var maxLength = _maxTextLength;
        var sourceFilter = _sourceFilter;
        var excludedHost = _excludedHost;

        return Task.Run(() => CaptureForegroundInternal(maxLength, sourceFilter, excludedHost, cancellationToken), cancellationToken);
    }

    public Task<IReadOnlyList<TextSnapshot>> CaptureVisibleAsync(CancellationToken cancellationToken = default)
    {
        if (!OperatingSystem.IsWindows())
            return Task.FromResult<IReadOnlyList<TextSnapshot>>(Array.Empty<TextSnapshot>());

        var maxLength = _maxTextLength;
        var extraSources = _extraBackgroundSources;
        var sourceFilter = _sourceFilter;
        var excludedHost = _excludedHost;

        return Task.Run<IReadOnlyList<TextSnapshot>>(() =>
        {
            var results = new List<TextSnapshot>();
            var foregroundHwnd = GetForegroundWindow();

            var fgSnapshot = CaptureForegroundInternal(maxLength, sourceFilter, excludedHost, cancellationToken);
            if (fgSnapshot is not null)
                results.Add(fgSnapshot);

            var backgroundWindows = EnumerateVisibleBackgroundWindows(foregroundHwnd, extraSources, sourceFilter, MaxBackgroundWindows);
            foreach (var (hwnd, processName) in backgroundWindows)
            {
                if (cancellationToken.IsCancellationRequested)
                    break;

                var snapshot = CaptureWindowByHandle(hwnd, processName, maxLength, excludedHost, cancellationToken);
                if (snapshot is not null)
                    results.Add(snapshot);
            }

            return results;
        }, cancellationToken);
    }

    internal static bool IsSproutShieldPortalWindow(
        string processName,
        string? windowTitle,
        string? domain = null,
        string? excludedHost = null)
    {
        if (!BrowserProcesses.Contains(processName))
            return false;

        if (!string.IsNullOrWhiteSpace(domain) &&
            !string.IsNullOrWhiteSpace(excludedHost) &&
            string.Equals(domain.Trim(), excludedHost.Trim(), StringComparison.OrdinalIgnoreCase))
        {
            return true;
        }

        if (string.IsNullOrWhiteSpace(windowTitle))
            return false;

        var title = windowTitle.Trim();
        return string.Equals(title, "SproutShield", StringComparison.OrdinalIgnoreCase) ||
               title.StartsWith("SproutShield - ", StringComparison.OrdinalIgnoreCase) ||
               title.StartsWith("SproutShield — ", StringComparison.OrdinalIgnoreCase) ||
               title.StartsWith("SproutShield | ", StringComparison.OrdinalIgnoreCase) ||
               title.StartsWith("SproutShield · ", StringComparison.OrdinalIgnoreCase);
    }

    private static string? TryGetWindowTitle(AutomationElement root)
    {
        try
        {
            return root.Current.Name;
        }
        catch
        {
            return null;
        }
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

    private static TextSnapshot? CaptureForegroundInternal(
        int maxLength,
        Func<string, bool>? sourceFilter,
        string? excludedHost,
        CancellationToken cancellationToken)
    {
        try
        {
            cancellationToken.ThrowIfCancellationRequested();

            var foregroundHwnd = GetForegroundWindow();
            if (foregroundHwnd != IntPtr.Zero)
            {
                _ = GetWindowThreadProcessId(foregroundHwnd, out var fgPid);
                if (fgPid != 0)
                {
                    var fgName = ResolveProcessName((int)fgPid);
                    if (string.Equals(fgName, "SproutShield.ChildWindows.Tray", StringComparison.OrdinalIgnoreCase) ||
                        (sourceFilter is not null && !sourceFilter(fgName)))
                    {
                        return null;
                    }
                }
            }

            var (root, processId) = GetCaptureRoot();
            if (root is null)
                return null;

            var processName = ResolveProcessName(processId);
            if (string.Equals(processName, "SproutShield.ChildWindows.Tray", StringComparison.OrdinalIgnoreCase) ||
                (sourceFilter is not null && !sourceFilter(processName)))
            {
                return null;
            }

            var windowTitle = TryGetWindowTitle(root);
            if (IsSproutShieldPortalWindow(processName, windowTitle, excludedHost: excludedHost))
                return null;

            var domain = BrowserProcesses.Contains(processName) ? ExtractBrowserDomain(root) : null;
            if (IsSproutShieldPortalWindow(processName, windowTitle, domain, excludedHost))
                return null;

            var sb = new StringBuilder();
            var seenLines = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var visited = 0;

            CollectWindowText(root, sb, seenLines, maxLength, ref visited, cancellationToken);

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
        string? excludedHost,
        CancellationToken cancellationToken)
    {
        try
        {
            cancellationToken.ThrowIfCancellationRequested();
            var root = AutomationElement.FromHandle(hwnd);
            if (root is null)
                return null;

            var windowTitle = TryGetWindowTitle(root);
            if (IsSproutShieldPortalWindow(processName, windowTitle, excludedHost: excludedHost))
                return null;

            var domain = BrowserProcesses.Contains(processName) ? ExtractBrowserDomain(root) : null;
            if (IsSproutShieldPortalWindow(processName, windowTitle, domain, excludedHost))
                return null;

            var sb = new StringBuilder();
            var seenLines = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var visited = 0;

            CollectWindowText(root, sb, seenLines, maxLength, ref visited, cancellationToken);

            var text = sb.ToString().Trim();
            if (string.IsNullOrWhiteSpace(text))
                return null;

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
            var visited = 0;
            return FindAddressBarDomain(root, depth: 0, ref visited);
        }
        catch
        {
            // Ignore UIA traversal errors.
        }

        return null;
    }

    private static string? FindAddressBarDomain(AutomationElement element, int depth, ref int visited)
    {
        if (depth > 6 || visited >= 80)
            return null;

        visited++;
        ControlType? controlType;
        try
        {
            controlType = element.Current.ControlType;
            if (controlType == ControlType.Document)
                return null;
        }
        catch
        {
            return null;
        }

        if (controlType == ControlType.Edit)
        {
            try
            {
                if (element.TryGetCurrentPattern(ValuePattern.Pattern, out var obj) && obj is ValuePattern vp)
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

        var walker = TreeWalker.ControlViewWalker;
        AutomationElement? child;
        try
        {
            child = walker.GetFirstChild(element);
        }
        catch
        {
            return null;
        }

        while (child is not null && visited < 80)
        {
            var domain = FindAddressBarDomain(child, depth + 1, ref visited);
            if (domain is not null)
                return domain;
            try
            {
                child = walker.GetNextSibling(child);
            }
            catch
            {
                break;
            }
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
        Func<string, bool>? sourceFilter,
        int maxCount)
    {
        var candidates = new List<(IntPtr Hwnd, string ProcessName)>();
        var seenProcesses = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var occluders = new List<WindowRect>();

        _ = EnumWindows((hwnd, lParam) =>
        {
            if (candidates.Count >= maxCount)
                return false;

            if (hwnd == IntPtr.Zero || !IsWindowVisible(hwnd) || IsIconic(hwnd) || IsWindowCloaked(hwnd))
                return true;

            if (!TryGetVisibleWindowRect(hwnd, out var rect))
                return true;

            bool isOpaqueOccluder = IsOpaqueOccluderWindow(hwnd);

            if (hwnd == foregroundHwnd)
            {
                if (isOpaqueOccluder)
                    occluders.Add(rect);
                return true;
            }

            if (rect.Width >= MinWindowWidth && rect.Height >= MinWindowHeight)
            {
                _ = GetWindowThreadProcessId(hwnd, out var pid);
                if (pid != 0)
                {
                    var processName = ResolveProcessName((int)pid);
                    if (ShouldScanBackgroundProcess(processName, extraSources) &&
                        (sourceFilter is null || sourceFilter(processName)) &&
                        HasVisibleArea(rect, occluders) &&
                        seenProcesses.Add(processName))
                    {
                        candidates.Add((hwnd, processName));
                    }
                }
            }

            if (isOpaqueOccluder)
                occluders.Add(rect);

            return true;
        }, IntPtr.Zero);

        return candidates;
    }

    internal readonly record struct WindowRect(int Left, int Top, int Right, int Bottom)
    {
        public int Width => Math.Max(0, Right - Left);
        public int Height => Math.Max(0, Bottom - Top);
        public long Area => (long)Width * Height;
    }

    /// <summary>
    /// Returns true if a meaningful portion of <paramref name="target"/> is not covered
    /// by any combination of higher-Z-order <paramref name="occluders"/>.
    /// </summary>
    internal static bool HasVisibleArea(
        WindowRect target,
        IReadOnlyList<WindowRect> occluders,
        double minVisibleFraction = 0.10,
        long minVisiblePixels = 15_000)
    {
        if (target.Width <= 0 || target.Height <= 0)
            return false;

        var visiblePieces = new List<WindowRect> { target };

        foreach (var occ in occluders)
        {
            if (occ.Width <= 0 || occ.Height <= 0)
                continue;

            var next = new List<WindowRect>(visiblePieces.Count);
            foreach (var piece in visiblePieces)
            {
                int ix1 = Math.Max(piece.Left, occ.Left);
                int iy1 = Math.Max(piece.Top, occ.Top);
                int ix2 = Math.Min(piece.Right, occ.Right);
                int iy2 = Math.Min(piece.Bottom, occ.Bottom);

                if (ix1 >= ix2 || iy1 >= iy2)
                {
                    next.Add(piece);
                    continue;
                }

                // Top strip
                if (piece.Top < iy1)
                    next.Add(new WindowRect(piece.Left, piece.Top, piece.Right, iy1));
                // Bottom strip
                if (iy2 < piece.Bottom)
                    next.Add(new WindowRect(piece.Left, iy2, piece.Right, piece.Bottom));
                // Left strip
                if (piece.Left < ix1)
                    next.Add(new WindowRect(piece.Left, iy1, ix1, iy2));
                // Right strip
                if (ix2 < piece.Right)
                    next.Add(new WindowRect(ix2, iy1, piece.Right, iy2));
            }

            visiblePieces = next;
            if (visiblePieces.Count == 0)
                return false;
        }

        long visibleArea = 0;
        foreach (var piece in visiblePieces)
            visibleArea += piece.Area;

        long minRequired = Math.Max(minVisiblePixels, (long)(target.Area * minVisibleFraction));
        return visibleArea >= minRequired;
    }

    private static bool TryGetVisibleWindowRect(IntPtr hwnd, out WindowRect rect)
    {
        if (DwmGetWindowAttribute(hwnd, DwmwaExtendedFrameBounds, out RECT dwmRect, Marshal.SizeOf<RECT>()) == 0 &&
            dwmRect.Right > dwmRect.Left && dwmRect.Bottom > dwmRect.Top)
        {
            rect = new WindowRect(dwmRect.Left, dwmRect.Top, dwmRect.Right, dwmRect.Bottom);
            return true;
        }

        if (GetWindowRect(hwnd, out var rawRect) &&
            rawRect.Right > rawRect.Left && rawRect.Bottom > rawRect.Top)
        {
            rect = new WindowRect(rawRect.Left, rawRect.Top, rawRect.Right, rawRect.Bottom);
            return true;
        }

        rect = default;
        return false;
    }

    private static bool IsWindowCloaked(IntPtr hwnd)
    {
        return DwmGetWindowAttribute(hwnd, DwmwaCloaked, out int cloaked, sizeof(int)) == 0 && cloaked != 0;
    }

    private static bool IsOpaqueOccluderWindow(IntPtr hwnd)
    {
        var exStyle = GetWindowLong(hwnd, GwlExStyle);
        // Click-through overlays (e.g. game overlays, screen dimmers) should not occlude real windows beneath them.
        if ((exStyle & WsExTransparent) != 0)
            return false;
        if ((exStyle & WsExToolWindow) != 0 && (exStyle & WsExNoActivate) != 0)
            return false;
        return true;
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

    private static void CollectWindowText(
        AutomationElement root,
        StringBuilder sb,
        HashSet<string> seenLines,
        int maxLength,
        ref int visited,
        CancellationToken cancellationToken)
    {
        // In Electron/Chromium apps (Discord, Slack, Teams, browsers), jump directly to the
        // <main> landmark when present so navigation/DM sidebars don't exhaust the node or char budget.
        var mainRegion = FindPrimaryContentRoot(root);
        if (mainRegion is not null)
        {
            CollectText(mainRegion, sb, seenLines, maxLength, depth: 0, ref visited, cancellationToken);
            if (sb.Length > 0)
                return;
        }

        CollectText(root, sb, seenLines, maxLength, depth: 0, ref visited, cancellationToken);
    }

    private static AutomationElement? FindPrimaryContentRoot(AutomationElement root)
    {
        try
        {
            var main = root.FindFirst(
                TreeScope.Descendants,
                new PropertyCondition(AutomationElement.LocalizedControlTypeProperty, "main"));
            if (main is not null && !main.Current.IsOffscreen)
                return main;
        }
        catch
        {
            // Fall back to full window traversal.
        }

        return null;
    }

    internal static bool ShouldIgnoreLocalizedControlType(string? localizedControlType)
    {
        return !string.IsNullOrWhiteSpace(localizedControlType) &&
               IgnoredLocalizedControlTypes.Contains(localizedControlType.Trim());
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

            if (ShouldIgnoreLocalizedControlType(element.Current.LocalizedControlType))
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

        ControlType? controlType;
        try
        {
            if (element.Current.IsPassword)
                return;
            controlType = element.Current.ControlType;
        }
        catch
        {
            return;
        }

        bool hasChildren = false;
        try
        {
            hasChildren = TreeWalker.ContentViewWalker.GetFirstChild(element) is not null;
        }
        catch
        {
            // Ignore transient UIA errors.
        }

        // 1. Prefer TextPattern for leaf rich-text controls (e.g. Notepad, Word, editors).
        //    For Chromium/Electron Document containers that have child elements, skip Document-level
        //    TextPattern so tree traversal can skip <nav> sidebars instead of dumping top-of-page chrome.
        bool isContainerDocument = controlType == ControlType.Document && hasChildren;
        if (!isContainerDocument)
        {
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
        }

        // 2. Read ValuePattern for editable controls (skip Hyperlink href URLs that add sidebar noise).
        if (controlType != ControlType.Hyperlink)
        {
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
        }

        // 3. Fall back to element Name for leaf controls (skip container Names when children exist,
        //    since Chromium/Electron concatenate descendant button/reaction chrome into container Names).
        bool skipContainerName = hasChildren && controlType is not null && ContainerControlTypes.Contains(controlType);
        if (!skipContainerName)
        {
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

    private const int GwlExStyle = -20;
    private const int WsExTransparent = 0x00000020;
    private const int WsExToolWindow = 0x00000080;
    private const int WsExNoActivate = 0x08000000;
    private const int DwmwaExtendedFrameBounds = 9;
    private const int DwmwaCloaked = 14;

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
    private static extern int GetWindowLong(IntPtr hWnd, int nIndex);

    [DllImport("user32.dll", SetLastError = true)]
    private static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);

    [DllImport("dwmapi.dll")]
    private static extern int DwmGetWindowAttribute(IntPtr hwnd, int dwAttribute, out RECT pvAttribute, int cbAttribute);

    [DllImport("dwmapi.dll")]
    private static extern int DwmGetWindowAttribute(IntPtr hwnd, int dwAttribute, out int pvAttribute, int cbAttribute);
}
