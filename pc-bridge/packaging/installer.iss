; Inno Setup script for Android Brake Shaker (ABS)
; Compile after PyInstaller: ISCC packaging\installer.iss
;
; Firewall note (also in the root README): the first Wi-Fi or USB-tether run may
; prompt Windows Firewall. Allow private networks so discovery UDP and cue
; packets can reach the phone. USB cable (adb forward) does not need a rule.

#define MyAppName "Android Brake Shaker"
#define MyAppShort "ABS"
#define MyAppVersion "0.3.0"
#define MyAppPublisher "Robert Leclercq"
#define MyAppExeName "AndroidBrakeShaker.exe"

[Setup]
AppId={{A3B8C5D1-0A9C-4E2F-9B71-ABSBRIDGE0001}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=..\..\LICENSE
OutputDir=..\dist\installer
OutputBaseFilename=AndroidBrakeShaker-Setup-{#MyAppVersion}
; Placeholder icon path — drop brand\abs.ico in the repo root brand folder.
SetupIconFile=..\..\brand\abs.ico
Compression=lzma
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Built by packaging\build_windows.ps1 via PyInstaller onefile.
Source: "..\dist\AndroidBrakeShaker.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent
