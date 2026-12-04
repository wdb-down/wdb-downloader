#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ "$EUID" -ne 0 ]; then
    echo "⚠️ Harap jalankan script ini menggunakan sudo:"
    echo "   sudo ./install.sh            (untuk memasang)"
    echo "   sudo ./install.sh --uninstall (untuk mencopot)"
    exit 1
fi

if [ "${1:-}" = "--uninstall" ]; then
    echo "🗑️ Mencopot WDB Download Manager Pro dari sistem..."
    rm -rf /opt/wdb-downloader
    rm -f /usr/local/bin/wdb-downloader
    rm -f /usr/share/applications/wdb-downloader.desktop
    rm -f /usr/share/pixmaps/wdb-downloader.png
    rm -f /usr/share/icons/hicolor/256x256/apps/wdb-downloader.png
    update-desktop-database 2>/dev/null || true
    gtk-update-icon-cache -f /usr/share/icons/hicolor 2>/dev/null || true
    echo "✅ WDB berhasil dicopot. Konfigurasi & riwayat di ~/.config/wdb-downloader tetap disimpan."
    exit 0
fi

REAL_USER="${SUDO_USER:-$USER}"
USER_HOME="$(getent passwd "$REAL_USER" | cut -d: -f6)"
NEEDS_BUILD=0
[ ! -x "dist/wdb-downloader/wdb-downloader" ] && NEEDS_BUILD=1

echo "🚀 Memulai instalasi WDB Download Manager Pro..."
echo "🔍 Mendeteksi sistem operasi dan package manager..."

if command -v pacman >/dev/null; then
    echo "📦 OS berbasis Arch Linux / Manjaro terdeteksi."
    PKGS=(ffmpeg aria2 curl tk nodejs zenity libnotify gtk3 python-gobject desktop-file-utils hicolor-icon-theme)
    [ "$NEEDS_BUILD" -eq 1 ] && PKGS+=(base-devel patchelf ccache)
    pacman -S --needed --noconfirm "${PKGS[@]}"
    # Tray AppIndicator/PyQt bersifat opsional; jangan gagalkan instalasi inti.
    pacman -S --needed --noconfirm libappindicator-gtk3 python-pyqt6 2>/dev/null || true

elif command -v apt-get >/dev/null; then
    echo "📦 OS berbasis Debian / Ubuntu / Linux Mint terdeteksi."
    apt-get update
    PKGS=(ffmpeg aria2 curl python3-tk nodejs zenity libnotify-bin python3-gi gir1.2-gtk-3.0 desktop-file-utils hicolor-icon-theme)
    [ "$NEEDS_BUILD" -eq 1 ] && PKGS+=(build-essential patchelf ccache python3-dev python3-venv)
    apt-get install -y "${PKGS[@]}"
    # Paket tray opsional (dipasang terpisah agar kompatibel lintas versi Debian/Ubuntu)
    apt-get install -y python3-pyqt6 2>/dev/null || apt-get install -y python3-pyqt5 2>/dev/null || true
    apt-get install -y gir1.2-ayatanaappindicator3-0.1 2>/dev/null || apt-get install -y gir1.2-appindicator3-0.1 2>/dev/null || true

elif command -v dnf >/dev/null; then
    echo "📦 OS berbasis Fedora / RHEL terdeteksi."
    PKGS=(aria2 curl python3-tkinter nodejs zenity libnotify gtk3 python3-gobject desktop-file-utils hicolor-icon-theme)
    [ "$NEEDS_BUILD" -eq 1 ] && PKGS+=(gcc gcc-c++ patchelf ccache python3-devel python3-pip)
    dnf install -y "${PKGS[@]}"
    # ffmpeg dan AppIndicator bisa berasal dari RPM Fusion; core app tetap jalan tanpa tray.
    if ! dnf install -y ffmpeg; then
        echo "⚠️ ffmpeg tidak tersedia dari repo aktif."
        dnf install -y ffmpeg-free 2>/dev/null || echo "   Aktifkan RPM Fusion lalu pasang ffmpeg untuk merge audio/video."
    fi
    dnf install -y libappindicator-gtk3 2>/dev/null || true
    dnf install -y python3-pyqt6 2>/dev/null || true

elif command -v zypper >/dev/null; then
    echo "📦 OS berbasis openSUSE terdeteksi."
    PKGS=(aria2 curl python3-tk nodejs zenity libnotify-tools gtk3 python3-gobject desktop-file-utils hicolor-icon-theme)
    [ "$NEEDS_BUILD" -eq 1 ] && PKGS+=(gcc gcc-c++ patchelf ccache python3-devel python3-pip)
    zypper install -y "${PKGS[@]}"
    # ffmpeg biasanya disediakan oleh repo Packman; jangan gagalkan instalasi inti.
    if ! zypper install -y ffmpeg; then
        echo "⚠️ ffmpeg tidak tersedia dari repo aktif."
        echo "   Aktifkan repo Packman untuk openSUSE lalu pasang ffmpeg."
    fi
    zypper install -y libappindicator-gtk3 2>/dev/null || true
    zypper install -y python3-qt6 2>/dev/null || zypper install -y python3-qt5 2>/dev/null || true
else
    echo "⚠️ Package manager tidak dikenali. Pasang manual: ffmpeg, aria2, curl, zenity, python3-tk, python3-gi, desktop-file-utils, dan hicolor-icon-theme."
fi

# 1. Jika hasil build belum ada, jalankan build.sh sebagai user biasa (kompilator sudah siap di atas)
if [ "$NEEDS_BUILD" -eq 1 ]; then
    echo "⚙️ Folder dist/wdb-downloader belum ada. Menjalankan ./build.sh sebagai $REAL_USER..."
    chmod +x build.sh
    sudo -u "$REAL_USER" ./build.sh
fi

if [ ! -x "dist/wdb-downloader/wdb-downloader" ]; then
    echo "❌ Biner dist/wdb-downloader/wdb-downloader tidak ditemukan. Instalasi dibatalkan."
    exit 1
fi

# 2. Pasang biner yt-dlp standalone sesuai arsitektur CPU (sudah termasuk curl-cffi)
if [ ! -x "/usr/local/bin/yt-dlp" ]; then
    ARCH="$(uname -m)"
    case "$ARCH" in
        aarch64|arm64) YTDLP_ASSET="yt-dlp_linux_aarch64" ;;
        *)             YTDLP_ASSET="yt-dlp_linux" ;;
    esac
    echo "🌐 Mengunduh mesin yt-dlp standalone ($YTDLP_ASSET)..."
    TMP_YTDLP="$(mktemp /tmp/wdb-ytdlp.XXXXXX)"
    trap 'rm -f "$TMP_YTDLP"' EXIT
    curl -fL --progress-bar "https://github.com/yt-dlp/yt-dlp/releases/latest/download/${YTDLP_ASSET}" -o "$TMP_YTDLP"
    install -m 755 "$TMP_YTDLP" /usr/local/bin/yt-dlp
    rm -f "$TMP_YTDLP"
    trap - EXIT
else
    echo "✅ Mesin yt-dlp sudah terpasang di /usr/local/bin/yt-dlp."
fi

# 3. Pasang aplikasi ke /opt/wdb-downloader
echo "🚀 Memasang WDB Download Manager Pro ke /opt/wdb-downloader..."
rm -rf /opt/wdb-downloader
rm -f /usr/local/bin/wdb-downloader
cp -r dist/wdb-downloader /opt/wdb-downloader
chmod -R 755 /opt/wdb-downloader
chmod +x /opt/wdb-downloader/wdb-downloader
ln -s /opt/wdb-downloader/wdb-downloader /usr/local/bin/wdb-downloader

# 4. Pasang ikon ke pixmaps dan hicolor (agar terbaca di XFCE, Cinnamon, GNOME, & KDE Wayland)
if [ -f "icon.png" ]; then
    install -Dm644 icon.png /usr/share/pixmaps/wdb-downloader.png
    install -Dm644 icon.png /usr/share/icons/hicolor/256x256/apps/wdb-downloader.png
    gtk-update-icon-cache -f /usr/share/icons/hicolor 2>/dev/null || true
fi

if [ -n "$USER_HOME" ] && [ -d "$USER_HOME" ]; then
    mkdir -p "${USER_HOME}/.config/wdb-downloader"
    chown -R "${REAL_USER}:${REAL_USER}" "${USER_HOME}/.config/wdb-downloader"
fi

# 5. Buat shortcut menu aplikasi
echo "🖥️ Membuat entri Menu Aplikasi..."
cat <<'EOF' > /usr/share/applications/wdb-downloader.desktop
[Desktop Entry]
Name=WDB Download Manager Pro
GenericName=Download Manager
Comment=Fast Linux Download Manager for Video, Audio, and Files
Exec=/opt/wdb-downloader/wdb-downloader
Icon=wdb-downloader
Terminal=false
Type=Application
Categories=Network;FileTransfer;AudioVideo;
StartupNotify=true
StartupWMClass=wdb-downloader
EOF

update-desktop-database 2>/dev/null || true

echo "==========================================================="
echo "🎉 Instalasi selesai! Jalankan lewat Menu Aplikasi atau:"
echo "   wdb-downloader"
echo "==========================================================="