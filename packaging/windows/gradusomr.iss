; gradusomr's Windows setup (Inno Setup 6). build.ps1 stages the app and passes
; the version, the stage and where the setup goes:
;
;   ISCC /DAppVersion=0.1.0 /DStage=...\installer\stage\gradusomr /DOutDir=...\installer gradusomr.iss
;
; Installs for the current user (no administrator; the dialog offers all users),
; with a Start menu entry that opens gradusomr in the browser. The prints and
; what is read from them stay in %USERPROFILE%\gradusomr\prints, uninstalled or not.

#ifndef AppVersion
  #error Build with build.ps1: it passes AppVersion, Stage and OutDir
#endif

[Setup]
; one id for every version, so a new one installs over the old
AppId={{0443AB26-3848-4B38-A679-DCB23DB70F93}
AppName=gradusomr
AppVersion={#AppVersion}
AppVerName=gradusomr {#AppVersion}
AppPublisher=gradusomr
AppPublisherURL=https://github.com/d3ithwen/gradusomr
AppSupportURL=https://github.com/d3ithwen/gradusomr/issues
DefaultDirName={autopf}\gradusomr
DefaultGroupName=gradusomr
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
InfoBeforeFile={#Stage}\NOTICE.txt
OutputDir={#OutDir}
OutputBaseFilename=gradusomr-{#AppVersion}-setup
SetupIconFile=gradusomr.ico
UninstallDisplayIcon={app}\gradusomr.ico
UninstallDisplayName=gradusomr
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=6
WizardStyle=modern

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; a new version replaces the old app whole: nothing left over from it
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\gradusomr"
Type: filesandordirs; Name: "{app}\text2music"
Type: filesandordirs; Name: "{app}\models"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Dirs]
Name: "{%USERPROFILE}\gradusomr\prints"; Flags: uninsneveruninstall

[Icons]
Name: "{group}\gradusomr"; Filename: "{app}\gradusomr.cmd"; WorkingDir: "{app}"; IconFilename: "{app}\gradusomr.ico"; Comment: "Read printed music into text2music and MEI"
Name: "{group}\gradusomr prints"; Filename: "{%USERPROFILE}\gradusomr\prints"; Comment: "Your prints and what gradusomr read from them"
Name: "{autodesktop}\gradusomr"; Filename: "{app}\gradusomr.cmd"; WorkingDir: "{app}"; IconFilename: "{app}\gradusomr.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\gradusomr.cmd"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,gradusomr}"; Flags: postinstall nowait skipifsilent shellexec runasoriginaluser

[UninstallDelete]
; what running it adds (compiled files): the folders are the app's own
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\gradusomr"
Type: filesandordirs; Name: "{app}\text2music"
Type: filesandordirs; Name: "{app}\models"
