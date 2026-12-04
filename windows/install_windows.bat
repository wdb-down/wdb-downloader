@echo off
setlocal
cd /d "%~dp0.."
powershell -NoProfile -ExecutionPolicy Bypass -File "windows\install_windows.ps1" %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" echo.
if not "%RC%"=="0" echo [GAGAL] Instalasi tidak selesai. Periksa pesan di atas.
pause
exit /b %RC%
