#define Version "1.1.9.2"
#define ExeName "RaSoatTiengViet.exe"

[Setup]
AppId={{6898030F-E26A-4B98-8C31-81558AC54919}
AppName=Rà soát tiếng Việt
AppVersion={#Version}
AppVerName=Rà soát tiếng Việt {#Version} (bản vá)
DefaultDirName={localappdata}\Programs\RaSoatTiengViet
UsePreviousAppDir=yes
DisableDirPage=no
DirExistsWarning=no
AppendDefaultDirName=no
DisableProgramGroupPage=yes
Uninstallable=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
SetupIconFile=..\assets\RaSoatTiengViet.ico
OutputDir=..\dist\release\v{#Version}
OutputBaseFilename=RaSoatTiengViet_patch_1.1.9_to_{#Version}
Compression=none
CloseApplications=no
RestartApplications=no
WizardStyle=modern

[Messages]
SelectDirLabel=Chọn thư mục đang chứa Rà soát tiếng Việt 1.1.9 hoặc 1.1.9.1.
SelectDirDesc=Đóng ứng dụng trước khi cập nhật.
SelectDirBrowseLabel=Bản vá chỉ thay RaSoatTiengViet.exe. Mô hình, từ điển và cài đặt được giữ nguyên.

[Files]
Source: "..\dist\release\v{#Version}\{#ExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Run]
Filename: "{app}\{#ExeName}"; WorkingDir: "{app}"; Description: "Mở Rà soát tiếng Việt"; Flags: nowait postinstall skipifsilent

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Target, Digest: String;
begin
  Target := ExpandConstant('{app}\{#ExeName}');
  Result := 'Hãy chọn thư mục chứa RaSoatTiengViet.exe bản 1.1.9 hoặc 1.1.9.1.';
  if not FileExists(Target) then Exit;
  Digest := Lowercase(GetSHA256OfFile(Target));
  if (Digest = '20fd84b3b1458bd741e79371753f78a93380c74395566c0bedbdbf5655daf344') or
     (Digest = '6c8e20d5c4e64182dcd5f2ab7fe874c1416473b7047eeeae22fa4112a94131ed') then
    Result := '';
end;
