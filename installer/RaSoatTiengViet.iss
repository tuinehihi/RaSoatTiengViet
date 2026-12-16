; T?n ?ng d?ng, t?p ch?y v? g?i WebView2 d?ng trong b? c?i.
#define AppTitle "Rà soát tiếng Việt"
#define AppExeName "RaSoatTiengViet.exe"
#define WebViewInstaller "WebView2Setup.exe"
#ifndef PackageVersion
  #define PackageVersion "1.1.8"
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
OutputBaseFilename=RaSoatTiengViet_setup_v0.6
OutputDir=Output
Compression=lzma2/fast
LZMANumBlockThreads=4
LZMAUseSeparateProcess=yes
; Vượt 4,2 GB nên tách thành setup.exe + các tệp .bin / Over 4.2 GB: split into setup.exe + .bin slices
DiskSpanning=yes
DiskSliceSize=max
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

; ??a ?ng d?ng, Python nh?ng, m? h?nh v? g?i WebView2 v?o b? c?i.
[Files]
Source: "{#AppBinary}"; DestDir: "{app}"; DestName: "{#AppExeName}"; Flags: ignoreversion
Source: "..\docs\HuongDan.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#RuntimeDir}\*"; DestDir: "{app}\runtime"; Flags: ignoreversion recursesubdirs createallsubdirs
; Chỉ các mô hình đang dùng / Only the models in use: ProtonX, NRL, Nôm, Tesseract, Qwen GGUF.
Source: "..\models\protonx-tc-v1.4\*"; DestDir: "{app}\models\protonx-tc-v1.4"; Excludes: ".cache\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\models\nrl-spell-onnx\*"; DestDir: "{app}\models\nrl-spell-onnx"; Excludes: ".cache\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\models\nom-onnx\*"; DestDir: "{app}\models\nom-onnx"; Excludes: ".cache\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\models\tesseract\*"; DestDir: "{app}\models\tesseract"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\models\gguf\qwen3.5-4b-Q4_K_M.gguf"; DestDir: "{app}\models\gguf"; Flags: ignoreversion nocompression
; llama.cpp: CPU + CUDA 12 (tự chọn GPU/CPU khi chạy) / CPU + CUDA 12, GPU or CPU picked at run time.
Source: "..\tools\llama.cpp\*"; DestDir: "{app}\tools\llama.cpp"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#WebViewBinary}"; DestName: "{#WebViewInstaller}"; Flags: dontcopy nocompression

; Gỡ mô hình cũ không còn dùng khi cài đè / Remove retired models when upgrading.
[InstallDelete]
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

// Ch?y b? c?i WebView2 ngo?i tuy?n n?u Windows ch?a c? th?nh ph?n n?y.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExitCode: Integer;
begin
  Result := '';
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
