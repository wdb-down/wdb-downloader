#requires -Version 5.1
<#
  Menghapus WDB Download Manager Pro milik pengguna saat ini.
  Data konfigurasi/riwayat dihapus kecuali memakai -KeepData.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\WDB Downloader'),
    [switch]$KeepData
)

$ErrorActionPreference = 'Stop'
Write-Host 'Menghentikan WDB...'
Get-Process -Name 'WDB-Downloader' -ErrorAction SilentlyContinue | ForEach-Object {
    try { $_.CloseMainWindow() | Out-Null } catch {}
    Start-Sleep -Milliseconds 800
    try { if (-not $_.HasExited) { Stop-Process -Id $_.Id -Force } } catch {}
}

$desktopLnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'WDB Download Manager Pro.lnk'
Remove-Item $desktopLnk -Force -ErrorAction SilentlyContinue
$startMenu = Join-Path ([Environment]::GetFolderPath('Programs')) 'WDB Download Manager Pro'
Remove-Item $startMenu -Recurse -Force -ErrorAction SilentlyContinue

Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'WDB Download Manager Pro' -ErrorAction SilentlyContinue

Remove-Item $InstallDir -Recurse -Force -ErrorAction SilentlyContinue

if (-not $KeepData) {
    Remove-Item (Join-Path $env:APPDATA 'WDB Downloader') -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item (Join-Path $env:LOCALAPPDATA 'WDB Downloader') -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host 'Konfigurasi, riwayat, log, dan tool dihapus.'
} else {
    Write-Host 'Data konfigurasi/riwayat dipertahankan (-KeepData).'
}

Write-Host 'WDB Download Manager Pro telah dihapus.'
