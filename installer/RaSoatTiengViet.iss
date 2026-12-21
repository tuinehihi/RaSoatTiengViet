; T?n ?ng d?ng, t?p ch?y v? g?i WebView2 d?ng trong b? c?i.
#define AppTitle "Rà soát tiếng Việt"
#define AppExeName "RaSoatTiengViet.exe"
#define WebViewInstaller "WebView2Setup.exe"
#ifndef PackageVersion
  #define PackageVersion "1.1.9.1"
#endif

; Dùng đường dẫn mặc định khi biên dịch trong Inno Setup Compiler.
; Có thể thay các đường dẫn này bằng tham số /D khi dùng ISCC.
#ifndef AppBinary
  #define AppBinary AddBackslash(SourcePath) + "..\" + AppExeName
#endif
#ifndef RuntimeDir
  #define RuntimeDir AddBackslash(SourcePath) + "..\..\..\work\setup-runtime"
#endif
#ifndef WebViewBinary
  #define WebViewBinary AddBackslash(SourcePath) + "..\..\..\work\setup-input\webview-parallel.exe"
#endif

; C?u h?nh c?i ??t theo ng??i d?ng v? ??ng g?i th?nh m?t t?p EXE.
[Setup]
AppId={{6898030F-E26A-4B98-8C31-81558AC54919}
AppName={#AppTitle}
AppVersion={#PackageVersion}
DefaultDirName={localappdata}\Programs\RaSoatTiengViet
DefaultGroupName={#AppTitle}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.17763
SetupIconFile=..\assets\RaSoatTiengViet.ico
UninstallDisplayIcon={app}\{#AppExeName}
OutputBaseFilename=RaSoatTiengViet_setup_v{#PackageVersion}
OutputDir=Output
Compression=lzma2/fast
LZMANumBlockThreads=4
LZMAUseSeparateProcess=yes
; Model ở các tệp zip riêng cạnh setup.exe nên không cần chia .bin / Models ship as separate zips beside setup.exe.
DiskSpanning=no
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

; ??a ?ng d?ng, Python nh?ng, m? h?nh v? g?i WebView2 v?o b? c?i.
[Files]
Source: "{#AppBinary}"; DestDir: "{app}"; DestName: "{#AppExeName}"; Flags: ignoreversion
Source: "..\docs\HuongDan.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#RuntimeDir}\*"; DestDir: "{app}\runtime"; Flags: ignoreversion recursesubdirs createallsubdirs
; Model không nằm trong setup.exe: các tệp models-*.zip(.001…) và manifest-v2.json đặt cạnh setup.exe,
; được cài ở bước cuối bằng apply_update.ps1 (xem [Code]).
; Models are not inside setup.exe: models-*.zip(.001…) and manifest-v2.json sit beside setup.exe and are
; installed at the end by apply_update.ps1 (see [Code]).
Source: "..\updater\apply_update.ps1"; Flags: dontcopy
; llama.cpp: CPU + CUDA 12 (tự chọn GPU/CPU khi chạy) / CPU + CUDA 12, GPU or CPU picked at run time.
Source: "..\tools\llama.cpp\*"; DestDir: "{app}\tools\llama.cpp"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#WebViewBinary}"; DestName: "{#WebViewInstaller}"; Flags: dontcopy nocompression

; Gỡ mô hình cũ không còn dùng khi cài đè / Remove retired models when upgrading.
[InstallDelete]
; Ghi lại phiên bản thành phần theo bản cài này / Component versions restart from this install.
Type: files; Name: "{app}\components.json"
Type: filesandordirs; Name: "{app}\models\bartpho"
Type: filesandordirs; Name: "{app}\models\vit5-vi-correction-VLSP2026-UNETI"

; T?y ch?n t?o l?i t?t tr?n m?n h?nh n?n.
[Tasks]
Name: "desktopicon"; Description: "Tạo lối tắt trên màn hình"; Flags: unchecked

; T?o l?i t?t trong Start Menu v? tr?n m?n h?nh n?u ng??i d?ng ch?n.
[Icons]
Name: "{group}\{#AppTitle}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppTitle}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

; Cho ph?p m? ?ng d?ng sau khi c?i xong.
[Run]
Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Description: "Mở {#AppTitle}"; Flags: nowait postinstall skipifsilent

; Ki?m tra v? b? sung WebView2 tr??c khi c?i ?ng d?ng.
[Code]
const
  WebViewKey = 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

// ??c phi?n b?n WebView2 trong nh?nh Registry ???c ch? ??nh.
function HasWebViewVersion(RootKey: Integer): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(RootKey, WebViewKey, 'pv', Version) and
            (Version <> '') and (Version <> '0.0.0.0');
end;

// Cài model từ tệp zip cạnh setup.exe / Install the models from the zips beside setup.exe.
procedure CurStepChanged(CurStep: TSetupStep);
var
  ExitCode: Integer;
begin
  if CurStep <> ssPostInstall then
    exit;
  WizardForm.StatusLabel.Caption := 'Đang cài các mô hình (có thể mất vài phút)…';
  ExtractTemporaryFile('apply_update.ps1');
  if not Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' +
              ExpandConstant('{tmp}\apply_update.ps1') + '" -Source "' + ExpandConstant('{src}') +
              '" -AppDir "' + ExpandConstant('{app}') + '"', '', SW_HIDE, ewWaitUntilTerminated, ExitCode)
     or (ExitCode <> 0) then
    MsgBox('Chưa cài xong các mô hình. Xem chi tiết trong ' + ExpandConstant('{app}\logs\install.log') +
           '. Có thể chạy lại bộ cài, hoặc mở ứng dụng > Cài đặt > Cập nhật để tải.', mbError, MB_OK);
end;

// Ch?y b? c?i WebView2 ngo?i tuy?n n?u Windows ch?a c? th?nh ph?n n?y.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExitCode: Integer;
begin
  Result := '';
  // Cần manifest-v2.json và các tệp mô hình cạnh setup.exe / manifest-v2.json and model files must sit beside setup.exe.
  if not FileExists(ExpandConstant('{src}\manifest-v2.json')) then
  begin
    Result := 'Thiếu tệp manifest-v2.json và các tệp mô hình (models-*.zip) cạnh bộ cài. ' +
              'Hãy đặt chúng cùng thư mục với ' + ExtractFileName(ExpandConstant('{srcexe}')) + '.';
    exit;
  end;
  if HasWebViewVersion(HKLM32) or HasWebViewVersion(HKCU) then
    exit;

  ExtractTemporaryFile('{#WebViewInstaller}');
  if not Exec(ExpandConstant('{tmp}\{#WebViewInstaller}'), '/silent /install', '',
              SW_HIDE, ewWaitUntilTerminated, ExitCode) then
  begin
    Result := 'Không khởi chạy được bộ cài Microsoft Edge WebView2.';
    exit;
  end;

  if ExitCode = 3010 then
    NeedsRestart := True
  else if not (HasWebViewVersion(HKLM32) or HasWebViewVersion(HKCU)) then
    Result := Format('Chưa cài được Microsoft Edge WebView2. Mã trả về %d.', [ExitCode]);
end;
