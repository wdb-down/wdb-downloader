# WDB Download Manager Pro - Windows

Port Windows dari WDB yang semula Linux-only. Kode sumber yang sama tetap dipakai di Linux;
semua perilaku Windows dipilih lewat `IS_WINDOWS = os.name == "nt"`, jadi Linux tidak berubah.

## Prasyarat

- Windows 10/11 64-bit.
- Python 3.12 64-bit dari python.org (centang **Add python.exe to PATH**). Hanya untuk build;
  aplikasi hasil build tidak butuh Python.
- Koneksi internet untuk mengunduh dependensi dan tool.
- Tidak perlu Administrator: install per-user ke `%LOCALAPPDATA%\Programs\WDB Downloader`.

## Build cepat

```bat
windows\build_windows.bat
```

Skrip akan:

1. Membuat `venv_win` dan memasang customtkinter, Pillow, pystray, psutil, PyInstaller.
2. Membuat `icon.ico` dari `icon.png`.
3. Membangun `dist\WDB-Downloader\WDB-Downloader.exe` (PyInstaller onedir, tanpa console).
4. Mengunduh `yt-dlp.exe`, `aria2c.exe`, `ffmpeg.exe`, `ffprobe.exe` ke `dist\WDB-Downloader\bin`.
   Set `WDB_SKIP_TOOLS=1` sebelum menjalankan skrip kalau ingin melewati langkah ini.
5. Membuat `dist\WDB-Downloader-Windows-x64.zip`.

## Install

Cara termudah: klik dua kali `windows\install_windows.bat` (atau jalankan dari Command Prompt).
Wrapper itu memanggil PowerShell dengan ExecutionPolicy Bypass, jadi tidak perlu mengubah
kebijakan PowerShell secara permanen.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File windows\install_windows.ps1
```

Installer menyalin aplikasi, menyiapkan tool, membuat shortcut Desktop + Start Menu, dan
mengaktifkan autostart tray (bisa dimatikan di Pengaturan WDB). Opsi:

- `-NoTools` - jangan unduh tool.
- `-NoAutostart` - jangan daftarkan autostart.
- `-NoLaunch` - jangan langsung buka aplikasi setelah install.
- `-RefreshTools` - paksa unduh ulang tool.
- `-InstallDir "D:\WDB"` - lokasi install lain.

Menjalankan portable tanpa install:

```bat
dist\WDB-Downloader\WDB-Downloader.exe
```

## Tool manual

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File windows\setup_tools.ps1
```

Default ke `%LOCALAPPDATA%\WDB Downloader\bin`. Untuk portable:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File windows\setup_tools.ps1 -Dest ".\dist\WDB-Downloader\bin"
```

yt-dlp diverifikasi dengan SHA-256 resmi. aria2c memakai rilis 1.37.0, ffmpeg memakai build
BtbN. Kalau ffmpeg gagal diunduh, unduhan biasa tetap jalan, tetapi penggabungan video+audio
(YouTube kualitas tinggi) akan gagal sampai ffmpeg tersedia.

## Lokasi data

| Data | Lokasi |
|---|---|
| Konfigurasi, riwayat, cookie | `%APPDATA%\WDB Downloader` |
| Log | `%LOCALAPPDATA%\WDB Downloader\logs` |
| Tool | `%LOCALAPPDATA%\WDB Downloader\bin` (atau `bin` di samping exe) |
| Autostart | `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` |

## Yang berbeda di Windows

- Pause/Resume dan Stop bekerja pada seluruh pohon proses (yt-dlp + aria2c/ffmpeg), memakai
  psutil dan `taskkill /T`.
- Tidak ada `start_new_session`/sinyal POSIX; proses latar memakai `CREATE_NO_WINDOW`.
- Tray memakai pystray in-process, bukan subprocess PyQt/AppIndicator.
- Build-ulang-otomatis dan install ke `/opt` (Nuitka + pkexec) dinonaktifkan; tombol build
  menampilkan instruksi. Pembaru `yt-dlp.exe` tetap tersedia lewat tombol update mesin, dan
  build aplikasi dilakukan dengan `build_windows.bat`.
- Tema terang/gelap dan warna aksen dibaca dari registry Windows, bukan GTK/D-Bus.
- Autostart memakai registry Run, bukan file `.desktop`.
- Tidak ada `xdg-open`: file/folder/URL dibuka dengan `os.startfile`.

## Uninstall

Klik dua kali `windows\uninstall_windows.bat`, atau:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File windows\uninstall_windows.ps1
```

Tambahkan `-KeepData` untuk mempertahankan konfigurasi dan riwayat.

## Catatan pengembangan

Port ini divalidasi secara statis di Linux: kompilasi ketiga modul, 12 unit test engine,
smoke test helper Windows dengan `IS_WINDOWS` di-monkeypatch, dan spec PyInstaller diuji
sampai menghasilkan bundle (ikon `.ico` diabaikan saat build Linux). Skrip PowerShell belum
dieksekusi karena mesin ini tidak punya PowerShell/Windows; sintaksnya ditinjau manual.
Build `.exe` asli harus dijalankan di Windows karena PyInstaller tidak bisa cross-compile
dari Linux. Kalau ada error saat build/run di Windows, kirimkan output konsol
`build_windows.bat` dan traceback-nya.
