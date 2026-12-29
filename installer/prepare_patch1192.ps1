param([string]$AppDir, [string]$SourceDir, [switch]$Stage)
$ErrorActionPreference = 'Stop'
# A parent running PowerShell 7 can pass its incompatible module search path.
$env:PSModulePath = "$PSHOME\Modules"
$utf8 = New-Object System.Text.UTF8Encoding $false
$manifest = Get-Content -LiteralPath "$PSScriptRoot\patch-inventory.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$exe = Join-Path $AppDir 'RaSoatTiengViet.exe'

function Test-OldRelease {
    if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { return $false }
    $hash = (Get-FileHash -LiteralPath $exe).Hash
    if ($hash -in @(
        'eca850db71f850d9c7ce56c2cb6ddd49cf152bd0e3937a0dda7a1e90db0fe674',
        'a2cb0825c322bb0aa410215bd891680159b5ca5444ca9990d90d7756db64b74d',
        '20fd84b3b1458bd741e79371753f78a93380c74395566c0bedbdbf5655daf344',
        '6c8e20d5c4e64182dcd5f2ab7fe874c1416473b7047eeeae22fa4112a94131ed',
        '36baa58b00f6ffed3bdc595fb4e2ec877e8028e9be576c3dd259eba7bedb0dfc'
    )) { return $true }
    # Pre-updater packages have no published hashes. Inspect their PyInstaller
    # resource table without running the old executable.
    $stream = [IO.File]::OpenRead($exe)
    try {
        if ($stream.Length -lt 1MB -or $stream.ReadByte() -ne 77 -or $stream.ReadByte() -ne 90) { return $false }
        $null = $stream.Seek(-1MB, 'End')
        $buffer = New-Object byte[] 1MB
        $count = $stream.Read($buffer, 0, $buffer.Length)
        $table = [Text.Encoding]::ASCII.GetString($buffer, 0, $count)
        return ($table.Contains('assets\RaSoatTiengViet.ico') -and $table.Contains('ui\ui.js') -and
                $table.Contains('ai\spelling_worker.py') -and !$table.Contains('apply_update.ps1'))
    } finally { $stream.Dispose() }
}

function Test-Complete($item) {
    $root = Join-Path $AppDir $item.target
    foreach ($file in $item.files.PSObject.Properties) {
        $info = [IO.FileInfo]::new((Join-Path $root $file.Name))
        if (!$info.Exists -or $info.Length -ne $file.Value) { return $false }
    }
    return $true
}

function Expand-VerifiedComponent($item, $payload) {
    $archive = Join-Path $PSScriptRoot ([IO.Path]::GetRandomFileName())
    $out = [IO.File]::Open($archive, 'CreateNew', 'Write')
    try {
        $parts = if ($item.parts) { $item.parts } else { $item }
        foreach ($part in $parts) {
            $file = ($part.url -split '/')[-1]
            $src = Join-Path $SourceDir $file
            if (![IO.File]::Exists($src)) { $src = Join-Path $PSScriptRoot $file }
            $stream = [IO.File]::OpenRead($src)
            try { $stream.CopyTo($out, 4MB) } finally { $stream.Dispose() }
        }
    } finally { $out.Dispose() }
    if ((Get-FileHash -LiteralPath $archive).Hash -ne $item.sha256) {
        throw "Sai SHA-256 của $($item.target). Kiểm tra các tệp ZIP cạnh gói vá."
    }
    [IO.Compression.ZipFile]::ExtractToDirectory($archive, (Join-Path $payload $item.target))
    [IO.File]::Delete($archive)
}

try {
    if (!(Test-OldRelease)) { throw 'Chọn đúng thư mục của bản cũ. Không thể ghi đè bản hiện tại hoặc EXE không nhận diện được.' }
    if (!(Test-Path -LiteralPath "$AppDir\runtime\python.exe" -PathType Leaf)) {
        throw 'Không tìm thấy runtime\python.exe. Hãy chọn bản cài đầy đủ hoặc khôi phục runtime từ bộ cài.'
    }
    if (Get-Process -Name RaSoatTiengViet -ErrorAction SilentlyContinue | Where-Object Path -eq $exe) {
        throw 'Hãy đóng Rà soát tiếng Việt và thử lại.'
    }
    $record = @{}
    if ([IO.File]::Exists("$AppDir\components.json")) {
        $previous = [IO.File]::ReadAllText("$AppDir\components.json", $utf8) | ConvertFrom-Json
        foreach ($entry in $previous.PSObject.Properties) { $record[$entry.Name] = $entry.Value }
    }
    $payload = Join-Path $PSScriptRoot 'payload'
    $queue = @()
    if ($Stage) {
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $null = [IO.Directory]::CreateDirectory($payload)
    }
    foreach ($entry in $manifest.components.PSObject.Properties) {
        $item = $entry.Value
        $record[$entry.Name] = $item.since
        if ($item.kind -ne 'zip' -or (Test-Complete $item)) { continue }
        if ($Stage) {
            Expand-VerifiedComponent $item $payload
        } else {
            $parts = if ($item.parts) { $item.parts } else { $item }
            foreach ($part in $parts) {
                $file = ($part.url -split '/')[-1]
                if (![IO.File]::Exists((Join-Path $SourceDir $file))) {
                    $queue += @($part.url, $file, $part.sha256)
                }
            }
        }
    }
    if ($Stage) {
        $record['_base'] = $manifest.version
        [IO.File]::WriteAllText("$payload\components.json", ($record | ConvertTo-Json -Depth 10), $utf8)
    } else {
        [IO.File]::WriteAllLines("$PSScriptRoot\downloads.txt", [string[]]$queue, $utf8)
    }
} catch {
    [IO.File]::WriteAllText("$PSScriptRoot\patch-error.txt", $_.Exception.Message, [Text.Encoding]::UTF8)
    exit 1
}
