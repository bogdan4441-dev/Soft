#define MyAppName "B-LumaForge"
#define MyAppDisplayName "B·LumaForge"
#define MyAppVersion "0.1.0"
#define MyAppPublisher "LightBohdan Ukraine"
#define MyAppExeName "B-LumaForge.exe"

[Setup]
AppId={{6BC0C66B-6F76-47E3-A8D1-F33E67920B4A}
AppName={#MyAppDisplayName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppCopyright=© 2026 LightBohdan Ukraine
VersionInfoVersion={#MyAppVersion}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=B-LumaForge Fixture Engineering Platform
DefaultDirName={autopf}\B-LumaForge
DefaultGroupName=B-LumaForge
DisableProgramGroupPage=yes
OutputDir=..\..\..\dist\installer
OutputBaseFilename=B-LumaForge-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
UninstallDisplayName={#MyAppDisplayName}
SetupLogging=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "ukrainian"; MessagesFile: "compiler:Languages\Ukrainian.isl"

[Files]
Source: "..\..\..\dist\B-LumaForge\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\B-LumaForge"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\B-LumaForge"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch B-LumaForge"; Flags: nowait postinstall skipifsilent
