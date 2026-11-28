; Avenfold installer — per-user, no admin required
#define AppVersion "0.4.0"

[Setup]
AppId={{82E4979C-17B9-5544-85AD-2A88CE777DDC}
AppName=Avenfold
AppVersion={#AppVersion}
AppVerName=Avenfold {#AppVersion}
AppPublisher=Avenfold
AppPublisherURL=https://github.com/MaysamTashakori/avenfold
AppSupportURL=https://github.com/MaysamTashakori/avenfold/issues
DefaultDirName={localappdata}\Programs\Avenfold
DefaultGroupName=Avenfold
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=output
OutputBaseFilename=Avenfold-Setup-{#AppVersion}
SetupIconFile=..\frontend\public\Avenfold.ico
UninstallDisplayIcon={app}\Avenfold.exe
WizardImageFile=wizard.bmp
WizardSmallImageFile=wizard_small.bmp
WizardStyle=modern
CloseApplications=yes
Compression=lzma2/ultra64
SolidCompression=yes
MinVersion=10.0
DisableProgramGroupPage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\Avenfold.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Avenfold"; Filename: "{app}\Avenfold.exe"; IconFilename: "{app}\Avenfold.exe"
Name: "{group}\Uninstall Avenfold"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Avenfold"; Filename: "{app}\Avenfold.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Avenfold.exe"; Description: "Launch Avenfold"; Flags: nowait postinstall skipifsilent unchecked
