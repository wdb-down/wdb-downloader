# WDB Download Manager Pro

WDB Download Manager Pro is a desktop download manager for Linux and Windows,
built with Python, Tkinter/CustomTkinter, yt-dlp, and aria2. It combines a
Nemo-style file browser with a multi-connection download engine, a browser
extension bridge, and native Linux theme integration.

## Features

- Multi-connection HTTP/HTTPS downloads through aria2, with pause, resume,
  cancel, and per-task progress.
- yt-dlp support for web pages, media streams, playlists, and protected/generic
  file downloads.
- Smart fallback between yt-dlp and aria2 when an extractor or direct URL needs
  different handling.
- Icon, list, and compact views inspired by Nemo.
- Adaptive light/dark UI that follows the active GTK theme, including icon
  contrast and system accent colours.
- Download queue, speed limiter, automatic folders, history, and session
  persistence.
- Browser integration through the bundled Chromium and Firefox extensions.
- Optional system-tray mode and single-instance protection on port 6868.
- Linux AppImage and Windows onedir packaging support.

## System Requirements

### Linux

- A GTK3-based desktop (Linux Mint, Ubuntu, Debian, Fedora, Arch, and similar).
- Python 3.10 or newer, Tkinter, and Python virtual-environment support.
- GTK3/PyGObject for native theme, icon, and font detection.
- build-essential/gcc, patchelf, and ccache for the Nuitka build.
- Optional runtime tools: yt-dlp, aria2c, ffmpeg, and ffprobe.
  Release builds download and bundle these tools automatically.

Typical Debian/Ubuntu/Mint packages:

```bash
sudo apt install python3 python3-venv python3-tk python3-gi \
  gir1.2-gtk-3.0 build-essential patchelf ccache
```

### Windows

- Windows 10/11 64-bit.
- Python 3.12 64-bit for building only.
- See [windows/README.md](windows/README.md) for the Windows build and
  installer workflow.

## Build and Install on Linux

The helper scripts expect to be run from the repository root.

```bash
chmod +x build.sh install.sh build_appimage.sh

# Compile with Nuitka into dist/wdb-downloader/
./build.sh

# Install the compiled application and desktop entry (requires sudo)
sudo ./install.sh
```

To create a portable AppImage instead:

```bash
./build_appimage.sh
```

The AppImage is written to the repository root as
WDB-Downloader-x86_64.AppImage. AppImages and build output are intentionally
ignored by Git and should be distributed through GitHub Releases rather than
committed to the repository.

### Run From Source

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 wdb-downloader.py
```

On Linux, install the system PyGObject/GTK packages listed above before running
from source. The application still works without optional tray backends, but
GTK integration is recommended for accurate theme detection.

## Tests

```bash
python3 -m py_compile wdb-downloader.py wdb_engine.py wdb_server.py
bash -n build.sh install.sh build_appimage.sh
python3 -m unittest discover -s tests -v
```

## Browser Extensions

- Chromium/Chrome/Edge: load the unpacked extension from
  wdb-ekstensi-chromium-brave/.
- Firefox: load the temporary or packaged extension from
  wdb-ekstensi-firefox/.

The extension connects to the local WDB bridge on port 6868. It does not
upload browsing data to a remote service.

## Windows Build

Run:

```bat
windows\build_windows.bat
```

Then install with windows\install_windows.bat or the PowerShell installer
described in [windows/README.md](windows/README.md). Windows build output and
installers are ignored by Git.

## Privacy

WDB runs locally. It does not include telemetry or a remote account service.
Download history, configuration, session tokens, cookies, and lock files are
stored in the user's profile outside this repository and are excluded from
version control.

## License

WDB Download Manager Pro is licensed under the GNU General Public License
version 3 or later (GPLv3+). See [LICENSE](LICENSE) for the full text.

Bundled or optional third-party components have their own licenses:

- yt-dlp - The Unlicense
- aria2 - GPLv2 or later
- FFmpeg static build - GPLv3

See [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt) for attribution and
source links. When redistributing an AppImage that bundles these programs,
keep their license notices and comply with the applicable source-offer
requirements.
