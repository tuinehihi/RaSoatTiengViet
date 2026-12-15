# Thay tệp sau khi ứng dụng thoát / Swap files after the app has exited.
# Được updater/service.py chép vào updates/<phiên bản>/ và chạy ẩn với -PlanPath plan.json.
# Copied by updater/service.py into updates/<version>/ and run hidden with -PlanPath plan.json.
param([Parameter(Mandatory = $true)][string]$PlanPath)

$ErrorActionPreference = 'Stop'
$Utf8 = New-Object System.Text.UTF8Encoding $false
$plan = [IO.File]::ReadAllText($PlanPath, $Utf8) | ConvertFrom-Json

# Ghi nhật ký UTF-8 không BOM / UTF-8 log without BOM.
function Write-UpdateLog([string]$Text) {
    $folder = Split-Path -Parent $plan.log
    if (-not (Test-Path -LiteralPath $folder)) { New-Item -ItemType Directory -Path $folder | Out-Null }
    [IO.File]::AppendAllText($plan.log, ("{0:yyyy-MM-dd HH:mm:ss} {1}`r`n" -f (Get-Date), $Text), $Utf8)
}

# Thử lại khi tệp còn bị khóa (worker, phần mềm diệt virus) / Retry while files are still locked.
function Invoke-Retry([scriptblock]$Action) {
    for ($try = 1; ; $try++) {
        try { & $Action; return } catch {
            if ($try -ge 30) { throw }
            Start-Sleep -Seconds 1
        }
    }
}

function Remove-Quietly([string]$Path) {
    if (Test-Path -LiteralPath $Path) { Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction SilentlyContinue }
}

# Lưu phiên bản từng thành phần, đọc được bằng Python / Save component versions, readable by Python.
function Save-Installed([string]$Name, [string]$Since) {
    $data = @{}
    if (Test-Path -LiteralPath $plan.installed) {
        $json = [IO.File]::ReadAllText($plan.installed, $Utf8) | ConvertFrom-Json
        foreach ($property in $json.PSObject.Properties) { $data[$property.Name] = $property.Value }
    }
    $data[$Name] = $Since
    [IO.File]::WriteAllText($plan.installed, ($data | ConvertTo-Json), $Utf8)
}

# Thay EXE, giữ bản .bak để khôi phục / Replace the EXE, keeping a .bak for rollback.
function Install-File($Step) {
    $backup = "$($Step.target).bak"
    if (Test-Path -LiteralPath $Step.target) { Invoke-Retry { Copy-Item -LiteralPath $Step.target -Destination $backup -Force } }
    try {
        Invoke-Retry { Move-Item -LiteralPath $Step.source -Destination $Step.target -Force }
    } catch {
        if (Test-Path -LiteralPath $backup) { Copy-Item -LiteralPath $backup -Destination $Step.target -Force }
        throw
    }
}

# Giải nén ra .new rồi đổi chỗ cả thư mục / Extract to .new, then swap the whole folder.
function Install-Zip($Step) {
    $new = "$($Step.target).new"
    $old = "$($Step.target).old"
    Remove-Quietly $new
    Remove-Quietly $old
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($Step.source, $new)
    $hadOld = Test-Path -LiteralPath $Step.target
    if ($hadOld) { Invoke-Retry { Move-Item -LiteralPath $Step.target -Destination $old } }
    try {
        Invoke-Retry { Move-Item -LiteralPath $new -Destination $Step.target }
    } catch {
        if ($hadOld) { Move-Item -LiteralPath $old -Destination $Step.target }
        throw
    }
    Remove-Quietly $old
}

$failed = $null
try {
    Write-UpdateLog "Bắt đầu cập nhật, chờ tiến trình $($plan.pid) thoát."
    try { Wait-Process -Id $plan.pid -Timeout 180 -ErrorAction Stop } catch { }
    foreach ($step in $plan.steps) {
        Write-UpdateLog "Cài $($step.name) ($($step.since)) -> $($step.target)"
        if ($step.kind -eq 'zip') { Install-Zip $step } else { Install-File $step }
        Save-Installed $step.name $step.since
    }
    Write-UpdateLog 'Cập nhật xong.'
    Remove-Quietly $plan.cleanup
} catch {
    $failed = $_.Exception.Message
    Write-UpdateLog "Lỗi: $failed"
}

# Luôn mở lại ứng dụng / Always relaunch the app.
$exe = Join-Path $plan.app_dir $plan.exe
if (Test-Path -LiteralPath $exe) { Start-Process -FilePath $exe -WorkingDirectory $plan.app_dir }
if ($failed) {
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show("Chưa cập nhật xong: $failed`nChi tiết trong $($plan.log)", 'Rà soát tiếng Việt') | Out-Null
    exit 1
}
