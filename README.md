# WDB Download Manager Pro

WDB Download Manager Pro is a desktop download manager for Linux and Windows,
built with Python, Tkinter/CustomTkinter, yt-dlp, and aria2. It combines a
Nemo-style file browser with a multi-connection download engine, a browser
extension bridge, and native Linux theme integration.

## Screenshots

| Light theme | Dark theme |
| --- | --- |
| ![WDB main window in light theme](docs/screenshots/wdb-main-light.png) | ![WDB main window in dark theme](docs/screenshots/wdb-main-dark.png) |

### Theme Integration

WDB follows the active GTK theme and the desktop's system accent colour. When
the desktop switches between light and dark mode, or changes its accent colour,
WDB updates its interface live without a restart. The theme picker below also
shows the custom themes available on the host system.

| Theme picker - light | Theme picker - dark |
| --- | --- |
| ![WDB theme picker in light theme](docs/screenshots/wdb-themes-light.png) | ![WDB theme picker in dark theme](docs/screenshots/wdb-themes-dark.png) |

![WDB download progress and connection details](docs/screenshots/wdb-download-progress.png)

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

### Linux Build Dependencies

The helper scripts auto-detect `apt-get`, `dnf`, `pacman`, and `zypper`.
You can either let them install missing packages or install the equivalents
manually:

**Debian / Ubuntu / Linux Mint**

```bash
sudo apt update
sudo apt install -y build-essential patchelf ccache python3-dev python3-venv \
  python3-tk python3-gi gir1.2-gtk-3.0
```

**Fedora / RHEL-compatible**

```bash
sudo dnf install -y gcc gcc-c++ patchelf ccache python3-devel python3-pip \
  python3-tkinter python3-gobject gtk3
```

**Arch Linux / Manjaro**

```bash
sudo pacman -S --needed base-devel patchelf ccache python tk python-gobject gtk3
```

**openSUSE**

```bash
sudo zypper install -y gcc gcc-c++ patchelf ccache python3-devel python3-pip \
  python3-tk python3-gobject gtk3
```

Runtime packages (the installer normally handles these) are `ffmpeg`,
`aria2`, `curl`, `nodejs`, `zenity`, `libnotify`, `desktop-file-utils`, and
`hicolor-icon-theme`. Package names differ slightly by distribution; see the
notes below.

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

`install.sh` detects the package manager, installs runtime tools, copies the
application to `/opt/wdb-downloader`, creates `/usr/local/bin/wdb-downloader`,
and adds a desktop-menu entry. It also installs the standalone yt-dlp binary
when it is not already present.

### Distribution Notes

- **Debian / Ubuntu / Linux Mint:** ffmpeg, aria2, and the GTK packages are in
  the standard repositories.
- **Fedora / RHEL-compatible:** ffmpeg and `libappindicator-gtk3` may require
  RPM Fusion. The installer tries `ffmpeg`, then `ffmpeg-free`, and skips the
  optional tray package if it is unavailable. Enable RPM Fusion for full codec
  and tray support.
- **Arch Linux / Manjaro:** ffmpeg is in the official repositories. The optional
  tray packages are `libappindicator-gtk3` and `python-pyqt6`.
- **openSUSE:** ffmpeg is normally provided by the Packman repository. Enable
  Packman for full codec support; tray packages remain optional.
- **Portable AppImage:** build it on the oldest glibc distribution you intend to
  support. An AppImage built on a newer release may not start on older systems.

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

Copyright (C) 2026 wdb-down.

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
