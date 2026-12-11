; Inno Setup script for SproutShield Child Agent (Windows Service + Tray)
; Build with: iscc scripts\sproutshield-child-windows.iss
; Assumes Service + Tray have been published to:
;   apps\child-windows\src\SproutShield.ChildWindows.Installer\publish

#define MyAppName "SproutShield Agent"
#define MyAppShortName "SproutShieldChild"
#define MyAppVersion "0.2.31"
#define MyAppPublisher "SproutShield"
#define MyAppURL "https://github.com/sproutshield/sproutshield"
#define ServiceName "SproutShieldChild"
#define ServiceDisplayName "SproutShield Agent"

[Setup]
AppId={{B1C3F5E7-9A2D-4E6B-8C1F-7D3E9A5B2C4D}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\SproutShield\ChildAgent
DefaultGroupName=SproutShield
DisableProgramGroupPage=no
PrivilegesRequired=admin
OutputDir=.\Output
OutputBaseFilename=sproutshield-child-agent-{#MyAppVersion}-setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
MinVersion=10.0
UninstallDisplayIcon={app}\SproutShield.ChildWindows.Tray.exe
CloseApplications=yes
CloseApplicationsFilter=*SproutShield*.exe

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "launchtray"; Description: "Launch SproutShield tray app after installation"; GroupDescription: "Additional tasks:"; Flags: checkedonce
Name: "startuptray"; Description: "Start SproutShield tray app at Windows startup"; GroupDescription: "Additional tasks:"; Flags: checkedonce

[Files]
; Published Service + Tray binaries and dependencies (preserve existing appsettings.json on upgrade)
Source: ".\publish\*"; DestDir: "{app}"; Excludes: "appsettings.json"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: ".\publish\appsettings.json"; DestDir: "{app}"; Flags: onlyifdoesntexist
; Lighthouse Keeper model (fallback in case publish did not include it)
Source: "..\..\..\..\keeper\*"; DestDir: "{app}\keeper"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\SproutShield Setup"; Filename: "{app}\SproutShield.ChildWindows.Tray.exe"; Parameters: "--setup"
Name: "{group}\Uninstall SproutShield Agent"; Filename: "{uninstallexe}"

[Registry]
Root: HKLM; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "SproutShieldChildTray"; ValueData: """{app}\SproutShield.ChildWindows.Tray.exe"""; Flags: uninsdeletevalue; Tasks: startuptray
Root: HKLM; Subkey: "Software\Classes\sproutshield"; ValueType: string; ValueName: ""; ValueData: "URL:SproutShield Pairing Protocol"; Flags: uninsdeletekey
Root: HKLM; Subkey: "Software\Classes\sproutshield"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""; Flags: uninsdeletekey
Root: HKLM; Subkey: "Software\Classes\sproutshield\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\SproutShield.ChildWindows.Tray.exe"" ""%1"""; Flags: uninsdeletekey

[Run]
; Create the shared data directory and grant the logged-in user (and service) write access
Filename: "{sys}\cmd.exe"; Parameters: "/c mkdir ""{commonappdata}\SproutShield\child-windows"" 2>nul & icacls ""{commonappdata}\SproutShield\child-windows"" /grant *S-1-5-32-545:(OI)(CI)M /T"; Flags: runhidden; StatusMsg: "Creating shared data directory..."
; Install, update path if already installed elsewhere, and start the Windows service with automatic crash recovery
Filename: "{sys}\sc.exe"; Parameters: "create {#ServiceName} binPath= ""{app}\SproutShield.ChildWindows.Service.exe"" start= auto displayname= ""{#ServiceDisplayName}"""; Flags: runhidden; StatusMsg: "Installing Windows service..."
Filename: "{sys}\sc.exe"; Parameters: "config {#ServiceName} binPath= ""{app}\SproutShield.ChildWindows.Service.exe"" start= auto displayname= ""{#ServiceDisplayName}"""; Flags: runhidden; StatusMsg: "Updating Windows service path..."
Filename: "{sys}\sc.exe"; Parameters: "failure {#ServiceName} reset= 86400 actions= restart/5000/restart/10000/restart/30000"; Flags: runhidden; StatusMsg: "Configuring service recovery..."
Filename: "{sys}\sc.exe"; Parameters: "start {#ServiceName}"; Flags: runhidden; StatusMsg: "Starting Windows service..."
; Register a Scheduled Task watchdog that restarts the tray app if closed or killed
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command ""$a = New-ScheduledTaskAction -Execute '{app}\SproutShield.ChildWindows.Tray.exe'; $t1 = New-ScheduledTaskTrigger -AtLogOn; $t2 = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1); $p = New-ScheduledTaskPrincipal -GroupId 'BUILTIN\Users' -RunLevel Limited; $s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -StartWhenAvailable; Register-ScheduledTask -TaskName 'SproutShieldChildTrayWatchdog' -Action $a -Trigger @($t1, $t2) -Principal $p -Settings $s -Force"""; Flags: runhidden; Tasks: startuptray; StatusMsg: "Registering tray watchdog task..."
; Grant Users permission to edit appsettings.json from the tray app
Filename: "{sys}\cmd.exe"; Parameters: "/c icacls ""{app}\appsettings.json"" /grant *S-1-5-32-545:M"; Flags: runhidden; StatusMsg: "Configuring permissions..."
; Launch tray app as the logged-in user on interactive installs (silent auto-updates let the watchdog restart it)
Filename: "{app}\SproutShield.ChildWindows.Tray.exe"; Flags: nowait skipifsilent runasoriginaluser; Tasks: launchtray; StatusMsg: "Starting SproutShield tray app..."
; Optionally launch setup window as the logged-in user
Filename: "{app}\SproutShield.ChildWindows.Tray.exe"; Parameters: "--setup"; Description: "Open SproutShield setup"; Flags: nowait postinstall skipifsilent unchecked runasoriginaluser; StatusMsg: "Opening SproutShield setup..."

[UninstallRun]
; Belt-and-suspenders post-uninstall cleanup (64-bit registry view via /reg:64)
Filename: "{sys}\schtasks.exe"; Parameters: "/Delete /TN ""SproutShieldChildTrayWatchdog"" /F"; Flags: runhidden
Filename: "{sys}\sc.exe"; Parameters: "stop {#ServiceName}"; Flags: runhidden
Filename: "{sys}\sc.exe"; Parameters: "delete {#ServiceName}"; Flags: runhidden
Filename: "{sys}\reg.exe"; Parameters: "delete ""HKLM\SYSTEM\CurrentControlSet\Services\Dnscache\Parameters\DnsPolicyConfig\{{7E2E9E11-8B3B-4A7C-B4A2-5D4F0C1A9001}"" /f /reg:64"; Flags: runhidden
Filename: "{sys}\reg.exe"; Parameters: "delete ""HKLM\SOFTWARE\Policies\Google\Chrome"" /v DnsOverHttpsMode /f /reg:64"; Flags: runhidden
Filename: "{sys}\reg.exe"; Parameters: "delete ""HKLM\SOFTWARE\Policies\Microsoft\Edge"" /v DnsOverHttpsMode /f /reg:64"; Flags: runhidden
Filename: "{sys}\reg.exe"; Parameters: "delete ""HKLM\SOFTWARE\Policies\BraveSoftware\Brave"" /v DnsOverHttpsMode /f /reg:64"; Flags: runhidden
Filename: "{sys}\ipconfig.exe"; Parameters: "/flushdns"; Flags: runhidden

[Code]
procedure StopAgentAndRevertNrpt();
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\schtasks.exe'), '/Change /TN "SproutShieldChildTrayWatchdog" /DISABLE', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), '-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "Stop-Service -Name ''{#ServiceName}'' -Force -ErrorAction SilentlyContinue"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM SproutShield.ChildWindows.Service.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM SproutShield.ChildWindows.Tray.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\reg.exe'), 'delete "HKLM\SYSTEM\CurrentControlSet\Services\Dnscache\Parameters\DnsPolicyConfig\{7E2E9E11-8B3B-4A7C-B4A2-5D4F0C1A9001}" /f /reg:64', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\ipconfig.exe'), '/flushdns', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

function InitializeSetup(): Boolean;
begin
  // Stop service synchronously and clear NRPT before replacing files on upgrade/reinstall.
  // Note: Do NOT reference {app} inside InitializeSetup() as Inno Setup initializes {app} later.
  StopAgentAndRevertNrpt();
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ResultCode: Integer;
  ServiceExe: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    // Runs after the user confirms uninstall and before files in {app} are deleted.
    StopAgentAndRevertNrpt();
    Exec(ExpandConstant('{sys}\schtasks.exe'), '/Delete /TN "SproutShieldChildTrayWatchdog" /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    ServiceExe := ExpandConstant('{app}\SproutShield.ChildWindows.Service.exe');
    if FileExists(ServiceExe) then
    begin
      // Reverts NRPT, 64-bit Chrome/Edge/Brave DoH keys, and Firefox distribution\policies.json.
      Exec(ServiceExe, '--cleanup-dns', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    end;
    Exec(ExpandConstant('{sys}\sc.exe'), 'delete {#ServiceName}', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec(ExpandConstant('{sys}\reg.exe'), 'delete "HKLM\SYSTEM\CurrentControlSet\Services\Dnscache\Parameters\DnsPolicyConfig\{7E2E9E11-8B3B-4A7C-B4A2-5D4F0C1A9001}" /f /reg:64', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec(ExpandConstant('{sys}\reg.exe'), 'delete "HKLM\SOFTWARE\Policies\Google\Chrome" /v DnsOverHttpsMode /f /reg:64', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec(ExpandConstant('{sys}\reg.exe'), 'delete "HKLM\SOFTWARE\Policies\Microsoft\Edge" /v DnsOverHttpsMode /f /reg:64', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec(ExpandConstant('{sys}\reg.exe'), 'delete "HKLM\SOFTWARE\Policies\BraveSoftware\Brave" /v DnsOverHttpsMode /f /reg:64', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec(ExpandConstant('{sys}\ipconfig.exe'), '/flushdns', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;
end;
