; Inno Setup script for the AssetMgr Windows installer.
; build.py --installer runs it as:
;   ISCC.exe /DAppVersion=<version> /DSourceDir=<dist\AssetMgr> /DOutputDir=<dist>
;            /DOutputName=<file name without .exe> /DArch=<x64|arm64> AssetMgr.iss
; Needs Inno Setup 6.3 or later (https://jrsoftware.org/isinfo.php).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\..\dist\AssetMgr"
#endif
#ifndef OutputDir
  #define OutputDir "..\..\dist"
#endif
#ifndef OutputName
  #define OutputName "AssetMgr-" + AppVersion + "-setup"
#endif
#ifndef Arch
  #define Arch "x64"
#endif

[Setup]
; AppId identifies the app for upgrades and uninstall. Never change it.
AppId={{6B0F3A52-7C1E-4E8A-9A43-0D5E2B7A9C11}
AppName=AssetMgr
AppVersion={#AppVersion}
AppVerName=AssetMgr {#AppVersion}
AppPublisher=AssetMgr
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\AssetMgr
DefaultGroupName=AssetMgr
DisableProgramGroupPage=yes
; Install for the current user (no admin rights) or for everyone: the user chooses.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=commandline dialog
OutputDir={#OutputDir}
OutputBaseFilename={#OutputName}
SetupIconFile=..\AssetMgr.ico
UninstallDisplayIcon={app}\AssetMgr.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
#if Arch == "arm64"
ArchitecturesAllowed=arm64
ArchitecturesInstallIn64BitMode=arm64
#else
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "association"; Description: "Open .amdb database files with AssetMgr"; GroupDescription: "File types:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\AssetMgr"; Filename: "{app}\AssetMgr.exe"
Name: "{autodesktop}\AssetMgr"; Filename: "{app}\AssetMgr.exe"; Tasks: desktopicon

[Registry]
; HKA = HKLM for an all-users install, HKCU for a current-user install.
Root: HKA; Subkey: "Software\Classes\.amdb"; ValueType: string; ValueName: ""; ValueData: "AssetMgr.Database"; Flags: uninsdeletevalue; Tasks: association
Root: HKA; Subkey: "Software\Classes\.amdb\OpenWithProgids"; ValueType: string; ValueName: "AssetMgr.Database"; ValueData: ""; Flags: uninsdeletevalue; Tasks: association
Root: HKA; Subkey: "Software\Classes\AssetMgr.Database"; ValueType: string; ValueName: ""; ValueData: "AssetMgr Database"; Flags: uninsdeletekey; Tasks: association
Root: HKA; Subkey: "Software\Classes\AssetMgr.Database\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\AssetMgr.exe,0"; Tasks: association
Root: HKA; Subkey: "Software\Classes\AssetMgr.Database\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\AssetMgr.exe"" ""%1"""; Tasks: association
Root: HKA; Subkey: "Software\Classes\Applications\AssetMgr.exe\SupportedTypes"; ValueType: string; ValueName: ".amdb"; ValueData: ""; Flags: uninsdeletekey

[Run]
Filename: "{app}\AssetMgr.exe"; Description: "{cm:LaunchProgram,AssetMgr}"; Flags: nowait postinstall skipifsilent
