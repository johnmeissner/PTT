; Inno Setup script for Radiomesh PTT. Built by CI:  iscc /DAppVersion=1.0.21 packaging\installer.iss
; Silent install (Intune / GPO / SCCM):  RadiomeshPTT-Setup-x.y.z.exe /VERYSILENT /ALLUSERS
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F1E4C2A-9B4D-4E7A-8C1F-52A3D7B9E0C4}
AppName=Radiomesh PTT
AppVersion={#AppVersion}
AppVerName=Radiomesh PTT {#AppVersion}
AppPublisher=Radiomesh
AppPublisherURL=https://github.com/johnmeissner/PTT
DefaultDirName={autopf}\Radiomesh PTT
DefaultGroupName=Radiomesh PTT
DisableProgramGroupPage=yes
OutputDir=..\out
OutputBaseFilename=RadiomeshPTT-Setup-{#AppVersion}
SetupIconFile=..\build\app.ico
UninstallDisplayIcon={app}\Radiomesh PTT.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Per-user install without admin rights by default; admins / MDM can install for all users.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "startup"; Description: "Start Radiomesh PTT when I sign in"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\dist\Radiomesh PTT\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Radiomesh PTT"; Filename: "{app}\Radiomesh PTT.exe"
Name: "{autodesktop}\Radiomesh PTT"; Filename: "{app}\Radiomesh PTT.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; \
  ValueName: "Radiomesh PTT"; ValueData: """{app}\Radiomesh PTT.exe"" --minimized"; \
  Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\Radiomesh PTT.exe"; Description: "Start Radiomesh PTT"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM ""Radiomesh PTT.exe"""; Flags: runhidden; RunOnceId: "KillApp"
