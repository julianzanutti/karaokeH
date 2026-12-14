; El instalador de KaraokeH. Lo compila armar.py, que le pasa la versión y la carpeta con todo listo:
;   ISCC /DVersion=3.1.0 /DSrc=...\armado /DOut=...\salida KaraokeH.iss
; Se instala en la carpeta del usuario: así no pide permisos de administrador y se actualiza sin preguntar nada.
#ifndef Version
  #error Usar armar.py
#endif

[Setup]
AppId={{B1C0B0B4-6E0B-4B43-9D7E-4B6172616F48}
AppName=KaraokeH
AppVersion={#Version}
AppVerName=KaraokeH {#Version}
AppPublisher=KaraokeH
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\KaraokeH
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#Out}
; siempre el mismo nombre: así el enlace de descarga no cambia nunca
OutputBaseFilename=KaraokeH-Instalador
SetupIconFile={#Src}\karaoke\app\bin\karaokeh.ico
UninstallDisplayIcon={app}\KaraokeH.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=no
ShowLanguageDialog=no

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Messages]
es.WelcomeLabel2=Se va a instalar [name/ver].%n%nAl terminar, KaraokeH baja lo que le toca a esta PC (entre 3 y 6 GB, según la placa de video). Se hace una sola vez y conviene tener buena conexión.
es.FinishedLabel=KaraokeH quedó copiado. La primera vez que se abre baja lo que falta y después arranca solo.

[Tasks]
Name: "escritorio"; Description: "Ícono en el escritorio"
Name: "celulares"; Description: "Permitir que los celulares de la misma red entren al karaoke (agrega una regla al firewall; Windows pide permiso)"

[InstallDelete]
; Lo que la versión nueva ya no trae no tiene que quedar dando vueltas.
Type: filesandordirs; Name: "{app}\karaoke"
Type: filesandordirs; Name: "{app}\web"

[Files]
Source: "{#Src}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\KaraokeH\KaraokeH"; Filename: "{app}\KaraokeH.exe"; AppUserModelID: "KaraokeH.App"
Name: "{autoprograms}\KaraokeH\Reparar KaraokeH"; Filename: "{app}\KaraokeH.exe"; Parameters: "--reparar"
Name: "{autodesktop}\KaraokeH"; Filename: "{app}\KaraokeH.exe"; AppUserModelID: "KaraokeH.App"; Tasks: escritorio

[Run]
Filename: "{app}\KaraokeH.exe"; Description: "Abrir KaraokeH"; Flags: postinstall nowait

[UninstallDelete]
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\karaoke"
Type: filesandordirs; Name: "{app}\web"
Type: dirifempty; Name: "{app}"

[Code]
const
  Abiertas = 'KaraokeH.App,KaraokeH.Preparar';

function EsperarCierre(Segundos: Integer): Boolean;
var
  I: Integer;
begin
  for I := 1 to Segundos * 4 do begin
    if not CheckForMutexes(Abiertas) then break;
    Sleep(250);
  end;
  Result := not CheckForMutexes(Abiertas);
  if Result then Sleep(1500); { que Windows termine de soltar los archivos }
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if CheckForMutexes(Abiertas) and not EsperarCierre(25) then
    Result := 'KaraokeH está abierto. Cerralo y volvé a intentar.';
end;

function HayRegla(): Boolean;
var
  R: Integer;
begin
  Result := Exec(ExpandConstant('{sys}\netsh.exe'), 'advfirewall firewall show rule name=KaraokeH', '', SW_HIDE, ewWaitUntilTerminated, R) and (R = 0);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  R: Integer;
begin
  { Solo la red de la casa, y solo el programa del karaoke. Si no dan permiso, todo anda igual menos los celulares. }
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('celulares') and not HayRegla() then
    ShellExec('runas', ExpandConstant('{sys}\netsh.exe'),
      'advfirewall firewall add rule name=KaraokeH dir=in action=allow protocol=TCP remoteip=localsubnet profile=any program="' + ExpandConstant('{app}\runtime\python.exe') + '"',
      '', SW_HIDE, ewWaitUntilTerminated, R);
end;

function InitializeUninstall(): Boolean;
begin
  Result := not CheckForMutexes(Abiertas);
  if not Result then
    SuppressibleMsgBox('KaraokeH está abierto. Cerralo y volvé a intentar.', mbError, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  R: Integer;
  Datos: String;
begin
  if CurUninstallStep <> usPostUninstall then exit;
  if HayRegla() then
    ShellExec('runas', ExpandConstant('{sys}\netsh.exe'), 'advfirewall firewall delete rule name=KaraokeH', '', SW_HIDE, ewWaitUntilTerminated, R);
  Datos := ExpandConstant('{localappdata}\KaraokeH');
  if DirExists(Datos) then
    if SuppressibleMsgBox('¿Borrar también los temas, los puntajes y los modelos de IA?' + #13#10#13#10 + 'Si pensás volver a instalarlo, elegí No.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(Datos, True, True, True);
end;
