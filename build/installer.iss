; Hey IK Windows installer — Windows 10 1809+ and Windows 11, per-user, no admin required.

#define MyAppName "Hey IK"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Hey IK"
#define MyAppExeName "HeyIKAssistant.exe"

[Setup]
AppId={{8F3C2A71-6B14-4E9A-9C2D-7A1E5B8F0D44}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\HeyIKAssistant
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=HeyIK-Setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
MinVersion=10.0.17763
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
UninstallDisplayIcon={app}\{#MyAppExeName}
SetupIconFile=..\assistant\assets\tray.ico
CloseApplications=yes
RestartIfNeededByRun=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked
Name: "autostart"; Description: "Start Hey IK when Windows starts"; GroupDescription: "Startup:"; Flags: checkedonce

[Files]
Source: "..\dist\HeyIKAssistant\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\settings.example.yaml"; DestDir: "{userappdata}\HeyIKAssistant"; DestName: "settings.yaml"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\.env.example"; DestDir: "{userappdata}\HeyIKAssistant"; DestName: ".env"; Flags: onlyifdoesntexist uninsneveruninstall

[Dirs]
Name: "{userappdata}\HeyIKAssistant"
Name: "{userappdata}\HeyIKAssistant\logs"
Name: "{userappdata}\HeyIKAssistant\models"

[Icons]
Name: "{group}\Hey IK"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Hey IK settings folder"; Filename: "{userappdata}\HeyIKAssistant"
Name: "{autodesktop}\Hey IK"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{userstartup}\Hey IK"; Filename: "{app}\{#MyAppExeName}"; Tasks: autostart

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "HeyIKAssistant"; ValueData: """{app}\{#MyAppExeName}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Start Hey IK now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
