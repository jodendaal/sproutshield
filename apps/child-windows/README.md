# SproutShield Child Agent for Windows

A C# / .NET 8 Windows child agent for [SproutShield](https://github.com/sproutshield/sproutshield).

It runs as a Windows Service that periodically syncs parental-control policy, reports approximate location, and checks in with the backend. A small WPF tray/settings app is included for initial pairing and on-demand configuration.

## Projects

| Project | Description | Target |
|---|---|---|
| `SproutShield.ChildWindows.Core` | Shared library: API client, credential store, policy enforcement, alert reporter, worker | `net8.0` |
| `SproutShield.ChildWindows.Service` | Background Windows Service host | `net8.0-windows` |
| `SproutShield.ChildWindows.Tray` | WPF pairing / settings UI | `net8.0-windows` |
| `SproutShield.ChildWindows.Core.Tests` | Unit tests for the Core library | `net8.0` |

## Backend API contract

The agent consumes the SproutShield device API:

- `POST /api/v1/devices/pair` with `{ pairing_code, device_name }`
- `GET /api/v1/devices/{device_id}/policy`
- `POST /api/v1/devices/{device_id}/location` with `{ latitude, longitude }`
- `POST /api/v1/devices/{device_id}/check-in`
- `POST /api/v1/devices/{device_id}/alerts` with `{ category, severity, summary, details? }`

The base URL is configurable in `appsettings.json`.

## Features

- **Pairing**: WPF UI accepts the 6-character parent-generated pairing code, calls `/devices/pair`, and persists `device_id`, `access_token`, and `family_id` using DPAPI-encrypted local storage.
- **Policy sync**: Downloads policy on a configurable interval.
- **On-device ML**: Loads Lighthouse Keeper (`keeper.onnx`) and analyses on-screen text via UI Automation. Raw text stays on the device; alerts include only category, severity, confidence, and a fingerprint.
- **App blocking**: Terminates processes whose executable name matches a blocked `app_rule` (MVP, Windows only).
- **Web blocking**: Redirects blocked `web_rule` hosts to `127.0.0.1` via the system `hosts` file (MVP, requires Administrator rights).
- **Location**: Uses the Windows Geolocation API when available; falls back to IP-based geolocation.
- **Check-in**: Heartbeat to the backend.
- **Alerts**: `AlertReporter` posts alerts to `/devices/{device_id}/alerts` and queues them locally when offline.
- **Offline queue**: Failed alerts are stored in SQLite and retried when the network returns.
- **Mock backend**: Set `UseMockBackend: true` to run without a real server.

### Rate live alerts during a test session

If a parent PIN is configured, manually turning interactive feedback on or off requires it. Reviewing individual alerts does not. Locking Windows or disconnecting the desktop automatically ends the review session and closes its windows. Parent Settings and the full Debug Log retain their usual access checks.

Right-click the SproutShield tray icon and enable **Interactive debug: rate alerts** (parent PIN if configured). This is off by default, resets when the tray app exits, and does not enable the full debug log. A small prompt appears for reported screen-text alerts, including LLM-created alerts, but not for suppressed detections. **Review alert** opens that alert's debug rating form; **Skip** discards it. While one is open, up to 200 alerts are held in memory. Closing the prompt or turning the mode off discards pending prompts.

**Correct alert** saves the predicted category as a true positive; **Actually safe** saves a false positive. Closing without rating does not label the text. The same captured text (ignoring case and whitespace differences) prompts only once per tray session; saved ratings suppress repeat prompts after restart. This does not suppress safety alerts.

Saving a rating writes the captured text and label to the current user's local feedback file. Open **Open Debug Log > Export Training JSONL** to export saved ratings, including after a restart. Treat the export as private. No training feedback is uploaded automatically.

## Prerequisites

- Windows 10/11 (for WPF and Windows Service)
- [.NET 8 SDK](https://dotnet.microsoft.com/download/dotnet/8.0)
- Visual Studio 2022 or `dotnet` CLI

> The Core library and its unit tests can be built and run on Linux/macOS. The Service and WPF projects require Windows because they target `net8.0-windows` and use Windows-only APIs.

## Build

```powershell
# Full solution (Windows only)
dotnet build SproutShield.ChildWindows.sln

# Core library (cross-platform)
dotnet build src/SproutShield.ChildWindows.Core/SproutShield.ChildWindows.Core.csproj

# Tests
dotnet test tests/SproutShield.ChildWindows.Core.Tests/SproutShield.ChildWindows.Core.Tests.csproj
```

Before running the agent, download the Lighthouse Keeper model:

```powershell
.\scripts\fetch-keeper.ps1
```

## Run

### Console / development mode

```powershell
cd src/SproutShield.ChildWindows.Service
dotnet run --SproutShield:BaseUrl "http://localhost:8000" --SproutShield:UseMockBackend false
```

Use `--SproutShield:UseMockBackend true` to run against the in-memory mock backend without a server.

### Install with the setup wizard (recommended)

1. Download `sproutshield-child-agent-X.Y.Z-setup.exe` from the [latest GitHub Release](https://github.com/sproutshield/sproutshield/releases/latest).
2. Run it **as Administrator**.
3. The installer will:
   - Copy the agent files to `C:\Program Files\SproutShield\ChildAgent`
   - Install `SproutShieldChild` as an auto-start Windows Service.
   - Start the service.
   - Create a Start Menu shortcut for the tray app.

To uninstall, use Windows **Add or remove programs** or run the installer again and choose **Remove**.

### Install as a Windows Service with PowerShell

If you prefer not to use the installer, open PowerShell **as Administrator** and run:

```powershell
.\scripts\install-windows-service.ps1
```

To remove it later:

```powershell
.\scripts\uninstall-windows-service.ps1
```

### Manual install as a Windows Service

If you prefer to do it by hand:

```powershell
# Publish a single-file executable
dotnet publish src/SproutShield.ChildWindows.Service -c Release -r win-x64 --self-contained false

# Install the service (run as Administrator)
New-LocalUser -Name "SproutShieldSvc" -Password (ConvertTo-SecureString "..." -AsPlainText -Force) -PasswordNeverExpires
sc.exe create SproutShieldChild binPath= "C:\full\path\to\SproutShield.ChildWindows.Service.exe" obj= ".\SproutShieldSvc" password= "..."
sc.exe start SproutShieldChild
```

The service must run with privileges sufficient to terminate protected processes and write the system `hosts` file if you enable app/web enforcement.

### Tray / settings app

```powershell
cd src/SproutShield.ChildWindows.Tray
dotnet run
```

Enter the pairing code shown in the parent dashboard and click **Pair**.

### Check for app updates

Open **My Activity > Parent Settings** (enter the Parent PIN if set), then use
**Setup & Pairing > App updates > Check for updates**. The app reports whether
it is up to date, a newer version is available, or the check failed.

When an update is available, **Download & install** verifies its SHA-256 checksum
and opens the installer with administrator approval. This manual action works
even when automatic updates are off and does not change the device's update
policy. The **Refresh** button in My Activity only refreshes usage data.

Checks use the configured server, which caches release metadata for up to
30 minutes; a newly published release may not appear immediately.

## Configuration

Edit `src/SproutShield.ChildWindows.Service/appsettings.json`:

```jsonc
{
  "SproutShield": {
    "BaseUrl": "http://localhost:8000",
    "PolicySyncInterval": "00:01:00",
    "LocationUpdateInterval": "00:05:00",
    "CheckInInterval": "00:01:00",
    "UseMockBackend": false,
    "Worker": {
      "DeviceName": "",
      "EnforcementEnabled": true
    }
  }
}
```

All intervals use .NET `TimeSpan` strings.

## Security notes

- Pairing credentials are encrypted with Windows DPAPI for the current user and stored in `%LOCALAPPDATA%\SproutShield\child-windows\credentials.bin`.
- The `hosts`-file blocker is a prototype. A production deployment should use Windows Filtering Platform or a kernel DNS driver.
- Process termination is a prototype. A production deployment should prevent process creation via a driver or WFP.

## Running tests

```powershell
dotnet test
```

Tests that depend on Windows-specific APIs are skipped on non-Windows platforms.

## License

This project is part of SproutShield and follows the repository's [Elastic License 2.0 (ELv2)](../../LICENSE).
