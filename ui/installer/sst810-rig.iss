; SST810 Rig -- the screen of the SST810 inclinometer test rig, on port 8096. A web app and a
; Modbus client of the rig's PLC (:502) only. Built by build-installer.sh, which stages payload\.
; Per-user install, no admin rights.
#define MyAppName "SST810 Rig"
#ifndef MyAppVersion
#define MyAppVersion "1.0.0"
#endif
#define MyAppPublisher "Robotek"

[Setup]
AppId={{5E2B7C41-9A3D-4F6E-B8C2-7D1A0F3E9B54}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\SST810 Rig
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=Output
OutputBaseFilename=SST810-Rig-Setup-{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName={#MyAppName}
InfoBeforeFile=payload\COMPONENTS.txt

[Files]
Source: "payload\python\*"; DestDir: "{app}\python"; Flags: recursesubdirs createallsubdirs
Source: "payload\COMPONENTS.txt"; DestDir: "{app}"; Flags: ignoreversion
; The shortcut runs the .vbs: no console, the page in its own window (AppWindow.ps1).
Source: "payload\ui\*"; DestDir: "{app}\ui"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\SST810 Rig"; Filename: "{sys}\wscript.exe"; Parameters: """{app}\ui\SST810Rig.vbs"""; WorkingDir: "{app}\ui"; Comment: "Start the SST810 test rig screen"
Name: "{userdesktop}\SST810 Rig"; Filename: "{sys}\wscript.exe"; Parameters: """{app}\ui\SST810Rig.vbs"""; WorkingDir: "{app}\ui"; Comment: "Start the SST810 test rig screen"

[Run]
Filename: "{sys}\wscript.exe"; Parameters: """{app}\ui\SST810Rig.vbs"""; Description: "Start SST810 Rig now"; Flags: nowait postinstall skipifsilent

[InstallDelete]
Type: filesandordirs; Name: "{app}\ui"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\ui\rigui\__pycache__"
