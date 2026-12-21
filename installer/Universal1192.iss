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
OutputBaseFilename=RaSoatTiengViet_patch_all_to_{#Version}
Compression=none
CloseApplications=no
RestartApplications=no
WizardStyle=modern

[Messages]
SelectDirLabel=Chọn thư mục chứa bản cũ của Rà soát tiếng Việt.
SelectDirDesc=Đóng ứng dụng trước khi cập nhật.
SelectDirBrowseLabel=Máy thiếu mô hình hoặc llama.cpp có thể cần tải thêm tới 4,9 GB. Có thể đặt các gói ZIP chính thức của 1.1.8 cạnh bản vá.

[Files]
Source: "prepare_patch1192.ps1"; Flags: dontcopy
Source: "..\build\patch-inventory.json"; Flags: dontcopy
Source: "{tmp}\payload\*"; DestDir: "{app}"; Flags: external ignoreversion recursesubdirs
Source: "..\dist\release\v{#Version}\{#ExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Run]
Filename: "{app}\{#ExeName}"; WorkingDir: "{app}"; Description: "Mở Rà soát tiếng Việt"; Flags: nowait postinstall skipifsilent

[Code]
var
  Page: TDownloadWizardPage;
  Attempt: Integer;

procedure InitializeWizard;
begin
  Page := CreateDownloadPage('Đang bổ sung thành phần còn thiếu', 'Đang tải từ GitHub…', nil);
  Page.ShowBaseNameInsteadOfUrl := True;
end;

function RunHelper(const Args: String): String;
var
  ExitCode: Integer;
  Errors: TArrayOfString;
begin
  Result := '';
  if Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
      ExpandConstant('{tmp}\prepare_patch1192.ps1') + '" -AppDir "' + ExpandConstant('{app}') +
      '" -SourceDir "' + ExpandConstant('{src}') + '" ' + Args,
      ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, ExitCode) and (ExitCode = 0) then Exit;
  Result := 'Không chuẩn bị được bản vá. Hãy kiểm tra dung lượng và quyền ghi.';
  if LoadStringsFromFile(ExpandConstant('{tmp}\patch-error.txt'), Errors) then
    if GetArrayLength(Errors) > 0 then Result := Errors[0];
  Log(Result);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Files: TArrayOfString;
  I: Integer;
begin
  Attempt := Attempt + 1;
  if Attempt = 1 then begin
    ExtractTemporaryFile('prepare_patch1192.ps1');
    ExtractTemporaryFile('patch-inventory.json');
  end;
  Result := RunHelper('');
  if Result <> '' then Exit;
  if not LoadStringsFromFile(ExpandConstant('{tmp}\downloads.txt'), Files) then begin
    Result := 'Không đọc được danh sách thành phần.';
    Exit;
  end;
  Page.Clear;
  I := 0;
  while I < GetArrayLength(Files) do begin
    Page.Add(Files[I], Files[I+1], Files[I+2]);
    I := I + 3;
  end;
  if I > 0 then begin
    Page.Show;
    try
      try
        Page.Download;
      except
        Result := GetExceptionMessage;
        Exit;
      end;
    finally
      Page.Hide;
    end;
  end;
  WizardForm.StatusLabel.Caption := 'Đang kiểm tra và giải nén thành phần…';
  Result := RunHelper('-Stage');
end;
