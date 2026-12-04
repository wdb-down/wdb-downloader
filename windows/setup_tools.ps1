#requires -Version 5.1
<#
  Mengunduh tool pendukung WDB untuk Windows: yt-dlp.exe, aria2c.exe, ffmpeg.exe, ffprobe.exe.
  Tidak butuh Administrator; default ke %LOCALAPPDATA%\WDB Downloader\bin.
#>
[CmdletBinding()]
param(
    [string]$Dest = (Join-Path $env:LOCALAPPDATA 'WDB Downloader\bin'),
    [switch]$Force,
    [switch]$SkipFFmpeg
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
New-Item -ItemType Directory -Force -Path $Dest | Out-Null

function Get-WdbFile {
    param([string]$Url, [string]$Out)
    Write-Host ("  mengunduh: {0}" -f $Url)
    Invoke-WebRequest -Uri $Url -OutFile $Out -UseBasicParsing
}

Write-Host "WDB: menyiapkan tool di $Dest"

# 1. yt-dlp.exe + verifikasi checksum SHA-256 resmi
$yt = Join-Path $Dest 'yt-dlp.exe'
if ($Force -or -not (Test-Path $yt)) {
    $tmp = "$yt.tmp"
    Get-WdbFile 'https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe' $tmp
    $sumFile = Join-Path $env:TEMP 'wdb-yt-dlp-SHA2-256SUMS'
    try {
        Get-WdbFile 'https://github.com/yt-dlp/yt-dlp/releases/latest/download/SHA2-256SUMS' $sumFile
        $line = Select-String -Path $sumFile -Pattern 'yt-dlp\.exe$' | Select-Object -First 1
        if ($line) {
            $expected = ($line.Line -split '\s+')[0].ToLowerInvariant()
            $actual = (Get-FileHash -Path $tmp -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($expected -ne $actual) {
                Remove-Item $tmp -Force -ErrorAction SilentlyContinue
                throw 'Checksum yt-dlp.exe tidak cocok; unduhan dibatalkan.'
            }
            Write-Host '  checksum yt-dlp: OK'
        } else {
            Write-Warning 'Baris checksum yt-dlp.exe tidak ditemukan; lanjut tanpa verifikasi.'
        }
    } catch {
        if ($_.Exception.Message -like '*Checksum*') { throw }
        Write-Warning ("Verifikasi checksum gagal: {0}" -f $_.Exception.Message)
    } finally {
        Remove-Item $sumFile -Force -ErrorAction SilentlyContinue
    }
    Move-Item -Force $tmp $yt
} else {
    Write-Host '  yt-dlp.exe sudah ada.'
}

# 2. aria2c.exe
$aria = Join-Path $Dest 'aria2c.exe'
if ($Force -or -not (Test-Path $aria)) {
    $zip = Join-Path $env:TEMP 'wdb-aria2-win64.zip'
    $tmpDir = Join-Path $env:TEMP ("wdb-aria2-" + [guid]::NewGuid().ToString('N'))
    try {
        Get-WdbFile 'https://github.com/aria2/aria2/releases/download/release-1.37.0/aria2-1.37.0-win-64bit-build1.zip' $zip
        Expand-Archive -Path $zip -DestinationPath $tmpDir -Force
        $found = Get-ChildItem -Path $tmpDir -Recurse -Filter 'aria2c.exe' | Select-Object -First 1
        if (-not $found) { throw 'aria2c.exe tidak ditemukan di dalam arsip.' }
        Copy-Item -Force $found.FullName $aria
        Write-Host '  aria2c: OK'
    } catch {
        Write-Warning ("Gagal menyiapkan aria2c: {0}" -f $_.Exception.Message)
    } finally {
        Remove-Item $zip -Force -ErrorAction SilentlyContinue
        Remove-Item $tmpDir -Recurse -Force -ErrorAction SilentlyContinue
    }
} else {
    Write-Host '  aria2c.exe sudah ada.'
}

# 3. ffmpeg + ffprobe (untuk merge video/audio)
$ffmpeg = Join-Path $Dest 'ffmpeg.exe'
$ffprobe = Join-Path $Dest 'ffprobe.exe'
if ($SkipFFmpeg) {
    Write-Host '  ffmpeg: dilewati (--SkipFFmpeg).'
} elseif ($Force -or -not (Test-Path $ffmpeg) -or -not (Test-Path $ffprobe)) {
    $zip = Join-Path $env:TEMP 'wdb-ffmpeg-win64.zip'
    $tmpDir = Join-Path $env:TEMP ("wdb-ffmpeg-" + [guid]::NewGuid().ToString('N'))
    try {
        Get-WdbFile 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip' $zip
        Expand-Archive -Path $zip -DestinationPath $tmpDir -Force
        $f1 = Get-ChildItem -Path $tmpDir -Recurse -Filter 'ffmpeg.exe' | Select-Object -First 1
        $f2 = Get-ChildItem -Path $tmpDir -Recurse -Filter 'ffprobe.exe' | Select-Object -First 1
        if (-not $f1 -or -not $f2) { throw 'ffmpeg.exe/ffprobe.exe tidak ditemukan di dalam arsip.' }
        Copy-Item -Force $f1.FullName $ffmpeg
        Copy-Item -Force $f2.FullName $ffprobe
        Write-Host '  ffmpeg + ffprobe: OK'
    } catch {
        Write-Warning ("Gagal menyiapkan ffmpeg: {0}" -f $_.Exception.Message)
        Write-Warning 'Video tanpa merge tetap bisa diunduh; video yang butuh gabung audio akan gagal.'
    } finally {
        Remove-Item $zip -Force -ErrorAction SilentlyContinue
        Remove-Item $tmpDir -Recurse -Force -ErrorAction SilentlyContinue
    }
} else {
    Write-Host '  ffmpeg.exe + ffprobe.exe sudah ada.'
}

Write-Host ''
Write-Host 'Verifikasi tool:'
foreach ($pair in @(@($yt, '--version'), @($aria, '--version'), @($ffmpeg, '-version'))) {
    $exe = $pair[0]; $arg = $pair[1]
    if (Test-Path $exe) {
        try {
            $line = (& $exe $arg 2>&1 | Select-Object -First 1)
            Write-Host ("  {0}: {1}" -f (Split-Path $exe -Leaf), $line)
        } catch {
            Write-Warning ("  {0}: gagal dijalankan - {1}" -f (Split-Path $exe -Leaf), $_.Exception.Message)
        }
    } else {
        Write-Warning ("  {0}: TIDAK ADA" -f (Split-Path $exe -Leaf))
    }
}
Write-Host ''
Write-Host "Selesai. Folder tool: $Dest"
