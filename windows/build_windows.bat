@echo off
setlocal EnableExtensions
cd /d "%~dp0.."

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo [ERROR] Python 3.12 64-bit tidak ditemukan. Install dari https://www.python.org/downloads/windows/
    pause
    exit /b 1
)

if not exist "venv_win\Scripts\python.exe" (
    echo [1/5] Membuat virtual environment...
    %PY% -m venv venv_win || goto :gagal
)
call "venv_win\Scripts\activate.bat"

echo [2/5] Memasang dependensi build...
python -m pip install --upgrade pip || goto :gagal
python -m pip install -r windows\requirements-windows.txt || goto :gagal

if not exist "icon.ico" (
    echo [3/5] Membuat icon.ico...
    python windows\buat_icon_ico.py || goto :gagal
) else (
    echo [3/5] icon.ico sudah ada.
)

echo [4/5] Membangun aplikasi dengan PyInstaller...
python -m PyInstaller --noconfirm --clean windows\wdb-downloader-win.spec || goto :gagal

if not exist "dist\WDB-Downloader\bin" mkdir "dist\WDB-Downloader\bin"

if not "%WDB_SKIP_TOOLS%"=="1" (
    echo [5/5] Mengunduh yt-dlp, aria2c, dan ffmpeg ke folder bin...
    powershell -NoProfile -ExecutionPolicy Bypass -File "windows\setup_tools.ps1" -Dest "dist\WDB-Downloader\bin"
    if errorlevel 1 echo [PERINGATAN] Sebagian tool gagal diunduh; jalankan windows\setup_tools.ps1 secara manual.
) else (
    echo [5/5] WDB_SKIP_TOOLS=1 - lewati unduhan tool.
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Compress-Archive -Path 'dist\WDB-Downloader\*' -DestinationPath 'dist\WDB-Downloader-Windows-x64.zip' -Force"

echo.
echo ============================================================
echo  Build selesai: dist\WDB-Downloader\WDB-Downloader.exe
echo  Portable ZIP : dist\WDB-Downloader-Windows-x64.zip
echo  Install      : powershell -ExecutionPolicy Bypass -File windows\install_windows.ps1
echo ============================================================
pause
exit /b 0

:gagal
echo.
echo [GAGAL] Build berhenti. Periksa pesan di atas.
pause
exit /b 1
