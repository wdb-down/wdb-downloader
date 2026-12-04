#requires -Version 5.1
<#
  Install WDB Download Manager Pro untuk pengguna saat ini (tanpa Administrator).
  Jalankan dari folder proyek setelah windows\build_windows.bat selesai.
#>
[CmdletBinding()]
param(
    [string]$Source = '',
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\WDB Downloader'),
    [switch]$NoTools,
    [switch]$NoAutostart,
    [switch]$NoLaunch,
    [switch]$RefreshTools
)

$ErrorActionPreference = 'Stop'
if (-not $Source) {
    $Source = Join-Path (Split-Path $PSScriptRoot -Parent) 'dist\WDB-Downloader'
}
$exeSumber = Join-Path $Source 'WDB-Downloader.exe'
if (-not (Test-Path $exeSumber)) {
    throw "Build belum ada: $exeSumber. Jalankan windows\build_windows.bat dulu."
}

Write-Host 'Menghentikan WDB yang sedang berjalan (jika ada)...'
Get-Process -Name 'WDB-Downloader' -ErrorAction SilentlyContinue | ForEach-Object {
    try { $_.CloseMainWindow() | Out-Null } catch {}
    Start-Sleep -Milliseconds 900
    try { if (-not $_.HasExited) { Stop-Process -Id $_.Id -Force } } catch {}
}

Write-Host "Menyalin aplikasi ke: $InstallDir"
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Get-ChildItem -Path $Source | Copy-Item -Destination $InstallDir -Recurse -Force

$exe = Join-Path $InstallDir 'WDB-Downloader.exe'
$binDir = Join-Path $InstallDir 'bin'
New-Item -ItemType Directory -Force -Path $binDir | Out-Null

if (-not $NoTools) {
    $toolWajib = @('yt-dlp.exe', 'aria2c.exe', 'ffmpeg.exe', 'ffprobe.exe')
    $toolKurang = @($toolWajib | Where-Object { -not (Test-Path (Join-Path $binDir $_)) })
    if ($RefreshTools -or $toolKurang.Count -gt 0) {
        if ($toolKurang.Count -gt 0) {
            Write-Host ("Tool belum lengkap ({0}); menyiapkan..." -f ($toolKurang -join ', '))
        } else {
            Write-Host 'Memperbarui tool (-RefreshTools)...'
        }
        & (Join-Path $PSScriptRoot 'setup_tools.ps1') -Dest $binDir
    } else {
        Write-Host 'Tool sudah lengkap; lewati unduhan (pakai -RefreshTools untuk memperbarui).'
    }
}

$ws = New-Object -ComObject WScript.Shell
function New-WdbShortcut {
    param([string]$Path, [string]$Target)
    $sc = $ws.CreateShortcut($Path)
    $sc.TargetPath = $Target
    $sc.WorkingDirectory = Split-Path $Target -Parent
    $sc.IconLocation = "$Target,0"
    $sc.Description = 'WDB Download Manager Pro'
    $sc.Save()
}

$desktop = [Environment]::GetFolderPath('Desktop')
New-WdbShortcut (Join-Path $desktop 'WDB Download Manager Pro.lnk') $exe

$startMenu = Join-Path ([Environment]::GetFolderPath('Programs')) 'WDB Download Manager Pro'
New-Item -ItemType Directory -Force -Path $startMenu | Out-Null
New-WdbShortcut (Join-Path $startMenu 'WDB Download Manager Pro.lnk') $exe

if (-not $NoAutostart) {
    $runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
    Set-ItemProperty -Path $runKey -Name 'WDB Download Manager Pro' -Value ('"{0}" --tray' -f $exe)
    Write-Host 'Autostart tray diaktifkan (bisa dimatikan di Pengaturan WDB).'
}

Write-Host ''
Write-Host "Instalasi selesai: $exe"
Write-Host 'Shortcut dibuat di Desktop dan Start Menu.'
if (-not $NoLaunch) {
    Start-Process -FilePath $exe -WorkingDirectory $InstallDir
}
