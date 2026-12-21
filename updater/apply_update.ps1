# Thay tệp sau khi ứng dụng thoát / Swap files after the app has exited.
# Cập nhật: updater/service.py chép vào updates/<phiên bản>/ và chạy ẩn với -PlanPath plan.json.
# Update: copied by updater/service.py into updates/<version>/ and run hidden with -PlanPath plan.json.
# Bộ cài: -Source <thư mục chứa setup> -AppDir <thư mục cài> cài các model từ tệp zip (có thể chia .001, .002) cạnh setup.
# Installer: -Source <setup folder> -AppDir <install folder> installs models from zips (maybe split .001, .002) beside setup.
param([string]$PlanPath, [string]$Source, [string]$AppDir)

$ErrorActionPreference = 'Stop'
$Utf8 = New-Object System.Text.UTF8Encoding $false

# Dựng kế hoạch cài model từ manifest-v2.json cạnh bộ cài / Build the model plan from manifest-v2.json beside setup.
function New-InstallerPlan {
    $manifest = [IO.File]::ReadAllText((Join-Path $Source 'manifest-v2.json'), $Utf8) | ConvertFrom-Json
    $steps = @(); $missing = @()
    foreach ($entry in $manifest.components.PSObject.Properties) {
        $item = $entry.Value
        if ($item.kind -ne 'zip' -or -not $item.target.StartsWith('models/')) { continue }
        $urls = if ($item.parts) { @($item.parts | ForEach-Object { $_.url }) } else { @($item.url) }
        $files = @($urls | ForEach-Object { Join-Path $Source ($_ -split '/')[-1] })
        $target = Join-Path $AppDir ($item.target -replace '/', '\')
        if (@($files | Where-Object { -not (Test-Path -LiteralPath $_) }).Count -eq 0) {
            $steps += [pscustomobject]@{ name = $entry.Name; kind = 'zip'; since = $item.since; sources = $files
                                         sha256 = $item.sha256; target = $target }
        } elseif (-not (Test-Path -LiteralPath $target)) {
            $missing += ($files | ForEach-Object { Split-Path -Leaf $_ })
        }
    }
    if ($missing.Count) { throw "Thiếu tệp mô hình cạnh bộ cài: $($missing -join ', ')" }
    $remove = @($manifest.remove | Where-Object { $_ } | ForEach-Object { Join-Path $AppDir ($_ -replace '/', '\') })
    return [pscustomobject]@{ pid = 0; app_dir = $AppDir; exe = 'RaSoatTiengViet.exe'; relaunch = $false
                              installed = (Join-Path $AppDir 'components.json'); cleanup = (Join-Path $AppDir 'updates\install')
                              log = (Join-Path $AppDir 'logs\install.log'); steps = $steps; remove = $remove }
}

if ($Source) {
    try { $plan = New-InstallerPlan } catch {
        # Ghi lỗi trước khi có kế hoạch / Log errors raised before a plan exists.
        $log = Join-Path $AppDir 'logs\install.log'
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $log) | Out-Null
        [IO.File]::AppendAllText($log, ("{0:yyyy-MM-dd HH:mm:ss} Lỗi: {1}`r`n" -f (Get-Date), $_.Exception.Message), $Utf8)
        exit 1
    }
} else { $plan = [IO.File]::ReadAllText($PlanPath, $Utf8) | ConvertFrom-Json }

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

# Nối các phần thành một zip và kiểm SHA-256 / Join the parts into one zip and verify SHA-256.
function Join-Parts($Step) {
    New-Item -ItemType Directory -Force -Path $plan.cleanup | Out-Null
    $joined = Join-Path $plan.cleanup "$($Step.name).zip"
    $output = [IO.File]::Create($joined)
    try {
        foreach ($part in $Step.sources) {
            $reader = [IO.File]::OpenRead($part)
            try { $reader.CopyTo($output, 4MB) } finally { $reader.Dispose() }
        }
    } finally { $output.Dispose() }
    if ((Get-FileHash -LiteralPath $joined -Algorithm SHA256).Hash.ToLower() -ne $Step.sha256) {
        throw "Tệp $($Step.name) bị hỏng (sai SHA-256)."
    }
    return $joined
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
    if ($plan.ready) {
        $parentProcess = Get-Process -Id $plan.pid -ErrorAction Stop
        [IO.File]::WriteAllText($plan.ready, 'ready', $Utf8)
        if (-not $parentProcess.WaitForExit(180000)) {
            Write-UpdateLog 'Ứng dụng vẫn đang chạy. Đã hủy cập nhật.'
            exit 1
        }
    } elseif ($plan.pid) { try { Wait-Process -Id $plan.pid -Timeout 180 -ErrorAction Stop } catch { } }
    foreach ($step in $plan.steps) {
        Write-UpdateLog "Cài $($step.name) ($($step.since)) -> $($step.target)"
        if ($step.sources) { $step | Add-Member -Force source (Join-Parts $step) }
        if ($step.kind -eq 'zip') { Install-Zip $step } else { Install-File $step }
        if ($step.sources) { Remove-Quietly $step.source }
        Save-Installed $step.name $step.since
    }
    # Xóa thành phần không còn dùng / Delete retired components.
    foreach ($path in @($plan.remove | Where-Object { $_ })) {
        if (Test-Path -LiteralPath $path) {
            Write-UpdateLog "Xóa $path"
            Invoke-Retry { Remove-Item -LiteralPath $path -Recurse -Force }
        }
    }
    Write-UpdateLog 'Cập nhật xong.'
    Remove-Quietly $plan.cleanup
    # Bỏ thư mục updates nếu đã trống / Drop the updates folder once empty.
    $parent = Split-Path -Parent $plan.cleanup
    if ((Test-Path -LiteralPath $parent) -and -not (Get-ChildItem -LiteralPath $parent -Force)) { Remove-Quietly $parent }
} catch {
    $failed = $_.Exception.Message
    Write-UpdateLog "Lỗi: $failed"
}

# Bộ cài: chỉ trả mã lỗi, Inno tự báo / Installer: just return the exit code, Inno reports it.
if ($plan.relaunch -eq $false) { if ($failed) { exit 1 } else { exit 0 } }
# Before signalling readiness the original app is still running.
if ($failed -and $plan.ready -and -not (Test-Path -LiteralPath $plan.ready)) { exit 1 }
# Cập nhật: luôn mở lại ứng dụng / Update: always relaunch the app.
$exe = Join-Path $plan.app_dir $plan.exe
if (Test-Path -LiteralPath $exe) { Start-Process -FilePath $exe -WorkingDirectory $plan.app_dir }
if ($failed) {
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show("Chưa cập nhật xong: $failed`nChi tiết trong $($plan.log)", 'Rà soát tiếng Việt') | Out-Null
    exit 1
}
