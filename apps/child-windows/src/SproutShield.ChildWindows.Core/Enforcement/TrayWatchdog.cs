using System.Diagnostics;
using Microsoft.Extensions.Logging;

namespace SproutShield.ChildWindows.Core.Enforcement;

/// <summary>
/// Service-side watchdog (runs as LocalSystem) that keeps the scheduled task
/// enabled and restarts SproutShield.ChildWindows.Tray.exe in the active user
/// session if it was closed, killed, or had its scheduled task disabled/deleted.
/// </summary>
public static class TrayWatchdog
{
    public const string TaskName = "SproutShieldChildTrayWatchdog";
    public const string TrayProcessName = "SproutShield.ChildWindows.Tray";
    private static DateTime _lastTaskVerifyUtc = DateTime.MinValue;

    public static void EnsureTrayRunning(ILogger? logger = null)
    {
        if (!OperatingSystem.IsWindows())
            return;

        try
        {
            var trayRunning = IsProcessRunning(TrayProcessName);
            var now = DateTime.UtcNow;

            // 1. Ensure the scheduled task exists and is enabled (every 15 min when healthy, or immediately if tray is down).
            if (!trayRunning || (now - _lastTaskVerifyUtc) >= TimeSpan.FromMinutes(15))
            {
                _lastTaskVerifyUtc = now;
                var enableExit = RunHidden("schtasks.exe", $"/Change /TN \"{TaskName}\" /ENABLE");
                if (enableExit != 0)
                {
                    var trayExe = Path.Combine(AppContext.BaseDirectory, $"{TrayProcessName}.exe");
                    if (File.Exists(trayExe))
                    {
                        logger?.LogWarning("Scheduled task {TaskName} missing or disabled (exit {ExitCode}); re-registering.", TaskName, enableExit);
                        RegisterWatchdogTask(trayExe);
                    }
                }
            }

            // 2. If a user desktop session is active (explorer.exe running) and the tray app
            //    is not running, trigger the scheduled task immediately.
            if (!trayRunning && IsProcessRunning("explorer"))
            {
                logger?.LogWarning("Tray process {Process} is not running; triggering {TaskName}.", TrayProcessName, TaskName);
                RunHidden("schtasks.exe", $"/Run /TN \"{TaskName}\"");
            }
        }
        catch (Exception ex)
        {
            logger?.LogWarning(ex, "Tray watchdog check failed.");
        }
    }

    private static bool IsProcessRunning(string processName)
    {
        var processes = Process.GetProcessesByName(processName);
        try
        {
            return processes.Length > 0;
        }
        finally
        {
            foreach (var p in processes)
                p.Dispose();
        }
    }

    private static void RegisterWatchdogTask(string trayExePath)
    {
        var escapedExe = trayExePath.Replace("'", "''");
        var ps =
            $"$action = New-ScheduledTaskAction -Execute '{escapedExe}'; " +
            "$t1 = New-ScheduledTaskTrigger -AtLogOn; " +
            "$t2 = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1); " +
            "$principal = New-ScheduledTaskPrincipal -GroupId 'BUILTIN\\Users' -RunLevel Limited; " +
            "$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -StartWhenAvailable; " +
            $"Register-ScheduledTask -TaskName '{TaskName}' -Action $action -Trigger @($t1, $t2) -Principal $principal -Settings $settings -Force";

        RunHidden("powershell.exe", $"-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command \"{ps}\"");
    }

    private static int RunHidden(string fileName, string arguments)
    {
        using var process = new Process
        {
            StartInfo = new ProcessStartInfo
            {
                FileName = fileName,
                Arguments = arguments,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
            },
        };
        process.Start();
        if (!process.WaitForExit(10_000))
        {
            try { process.Kill(entireProcessTree: true); } catch { }
            return -1;
        }
        return process.ExitCode;
    }
}
