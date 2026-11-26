; Installeur Windows de Peeko (Inno Setup 6, gratuit).
; Construit par installer\build.ps1, qui passe la version : ISCC /DAppVersion=0.1.0 installer\peeko.iss
;
; Installe pour tous les utilisateurs, à l'emplacement des plugins d'OBS 32+ :
;   C:\ProgramData\obs-studio\plugins\peeko\peeko.dll      (le plugin)
;   C:\ProgramData\obs-studio\plugins\peeko\data\          (effets, traductions)
;   C:\ProgramData\obs-studio\plugins\peeko\engine\        (le moteur : peeko-engine.exe + _internal\)
; Les réglages, clips et modèles d'IA de chaque streamer restent dans son profil : la désinstallation ne
; les supprime pas (voir la page « Data deletion » du site).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8B1E7F2C-5C3A-4E9B-9D7F-2A6B0C4E1D53}
AppName=Peeko
AppVersion={#AppVersion}
AppVerName=Peeko {#AppVersion}
AppPublisher=Peeko
AppComments=Plugin OBS : clips verticaux automatiques de tes lives
DefaultDirName={commonappdata}\obs-studio\plugins\peeko
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=no
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
LicenseFile=..\plugin\LICENSE
OutputDir=..\dist
OutputBaseFilename=Peeko-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=peeko.ico
UninstallDisplayIcon={app}\engine\peeko-engine.exe
UninstallDisplayName=Peeko (plugin OBS)
CloseApplications=no

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
fr.ObsRunning=OBS Studio est ouvert. Ferme OBS, puis clique sur OK pour continuer.
en.ObsRunning=OBS Studio is running. Close OBS, then click OK to continue.
fr.ObsMissing=OBS Studio n'a pas été trouvé sur ce PC. Peeko est un plugin pour OBS Studio 31 ou plus récent : installe OBS d'abord (obsproject.com). Continuer quand même ?
en.ObsMissing=OBS Studio was not found on this PC. Peeko is a plugin for OBS Studio 31 or later: install OBS first (obsproject.com). Continue anyway?
fr.Finished=Peeko est installé. Ouvre OBS, puis Docks › Peeko.
en.Finished=Peeko is installed. Open OBS, then Docks › Peeko.

[InstallDelete]
; anciennes versions : on repart d'un moteur propre (les modules changent d'une version à l'autre)
Type: filesandordirs; Name: "{app}\engine"
Type: filesandordirs; Name: "{app}\bin"

[Files]
Source: "..\plugin\release\peeko\bin\64bit\*"; DestDir: "{app}"; Excludes: "*.pdb"; Flags: ignoreversion
Source: "..\plugin\release\peeko\data\*"; DestDir: "{app}\data"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\engine\dist\peeko-engine\*"; DestDir: "{app}\engine"; Flags: ignoreversion recursesubdirs createallsubdirs

[UninstallDelete]
Type: filesandordirs; Name: "{app}\engine"

[Messages]
fr.FinishedLabel=Peeko est installé. Ouvre OBS Studio, puis le menu Docks › Peeko.
en.FinishedLabel=Peeko is installed. Open OBS Studio, then the Docks › Peeko menu.

[Code]
function ObsIsRunning(): Boolean;
var
  ResultCode: Integer;
begin
  { tasklist renvoie 0 dans tous les cas : on cherche obs64.exe dans sa sortie via findstr }
  Exec(ExpandConstant('{cmd}'), '/C tasklist /FI "IMAGENAME eq obs64.exe" | findstr /I obs64.exe',
       '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := (ResultCode = 0);
end;

function ObsInstalled(): Boolean;
begin
  Result := RegKeyExists(HKLM, 'SOFTWARE\OBS Studio') or
            FileExists(ExpandConstant('{commonpf64}\obs-studio\bin\64bit\obs64.exe'));
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
  if not ObsInstalled() then
    Result := MsgBox(CustomMessage('ObsMissing'), mbConfirmation, MB_YESNO) = IDYES;
  while Result and ObsIsRunning() do
  begin
    if MsgBox(CustomMessage('ObsRunning'), mbInformation, MB_OKCANCEL) = IDCANCEL then
      Result := False;
  end;
end;

function InitializeUninstall(): Boolean;
begin
  Result := True;
  while Result and ObsIsRunning() do
  begin
    if MsgBox(CustomMessage('ObsRunning'), mbInformation, MB_OKCANCEL) = IDCANCEL then
      Result := False;
  end;
end;
