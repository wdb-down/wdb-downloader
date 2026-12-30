#!/usr/bin/env bash
set -euo pipefail

APP_NAME="WDB-Downloader"
BIN_NAME="wdb-downloader"
ICON_FILE="icon.png"
ARCH="x86_64"
REFRESH_CACHE=0

if [ "${1:-}" = "--refresh" ]; then
    REFRESH_CACHE=1
fi

HOST_ARCH="$(uname -m)"
if [ "$HOST_ARCH" != "$ARCH" ]; then
    echo "ERROR: Skrip ini membundel biner ${ARCH}, sedangkan host adalah ${HOST_ARCH}."
    exit 1
fi

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_VERSION="$(python3 -c 'import re, sys; m = re.search(r"^APP_VERSION\s*=\s*[\x27\"]([^\x27\"]+)[\x27\"]", open(sys.argv[1], encoding="utf-8").read(), re.M); assert m, "APP_VERSION tidak ditemukan"; print(m.group(1))' "$PROJECT_DIR/wdb_engine.py")"
CACHE_DIR="$PROJECT_DIR/.appimage_cache"
BUILD_DIR="$PROJECT_DIR/.appimage_build"
APPDIR="$BUILD_DIR/${APP_NAME}.AppDir"
OUT_APPIMAGE="$PROJECT_DIR/${APP_NAME}-v${APP_VERSION}-${ARCH}.AppImage"

cleanup() {
    rm -rf "$BUILD_DIR"
}
trap cleanup EXIT

download_atomic() {
    local url="$1"
    local dest="$2"
    local tmp="${dest}.tmp.$$"
    rm -f "$tmp"
    curl -fL --progress-bar "$url" -o "$tmp"
    mv -f "$tmp" "$dest"
}

is_elf_binary() {
    python3 -c 'import sys; sys.exit(0 if open(sys.argv[1], "rb").read(4) == b"\x7fELF" else 1)' "$1" 2>/dev/null
}

echo "==> [1/5] Cek dependensi & jalankan build.sh (Nuitka)..."
for cmd in curl tar xz aria2c python3; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "ERROR: '$cmd' belum terinstal di sistem."
        exit 1
    fi
done

if [ ! -f "$PROJECT_DIR/$ICON_FILE" ]; then
    echo "ERROR: File ikon '$ICON_FILE' tidak ditemukan."
    exit 1
fi

chmod +x "$PROJECT_DIR/build.sh"
"$PROJECT_DIR/build.sh"

if [ ! -x "$PROJECT_DIR/dist/$BIN_NAME/$BIN_NAME" ]; then
    echo "ERROR: Biner dist/$BIN_NAME/$BIN_NAME tidak ditemukan setelah build.sh."
    exit 1
fi

mkdir -p "$CACHE_DIR"
rm -rf "$BUILD_DIR"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/lib/aria2" "$APPDIR/usr/opt" \
         "$APPDIR/usr/share/icons/hicolor/256x256/apps"

echo "==> [2/5] Menyalin hasil kompilasi Nuitka ke AppDir..."
cp -a "$PROJECT_DIR/dist/$BIN_NAME" "$APPDIR/usr/opt/$BIN_NAME"
chmod +x "$APPDIR/usr/opt/$BIN_NAME/$BIN_NAME"

echo "==> [3/5] Membundel biner All-in-One (yt-dlp, ffmpeg, ffprobe, aria2c)..."

# 3a. yt-dlp standalone ELF Linux (selalu pastikan ELF murni; pakai --refresh untuk paksa update)
YTDLP_CACHE="$CACHE_DIR/yt-dlp_linux"
if [ "$REFRESH_CACHE" -eq 1 ] || [ ! -f "$YTDLP_CACHE" ] || ! is_elf_binary "$YTDLP_CACHE"; then
    if [ "$REFRESH_CACHE" -eq 0 ] && [ -f "/usr/local/bin/yt-dlp" ] && is_elf_binary "/usr/local/bin/yt-dlp"; then
        echo "    -> Menyalin yt-dlp ELF dari /usr/local/bin/yt-dlp..."
        cp -f "/usr/local/bin/yt-dlp" "$YTDLP_CACHE"
    else
        echo "    -> Mengunduh yt-dlp_linux terbaru..."
        download_atomic "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux" "$YTDLP_CACHE"
    fi
    chmod +x "$YTDLP_CACHE"
fi
cp "$YTDLP_CACHE" "$APPDIR/usr/bin/yt-dlp"
chmod +x "$APPDIR/usr/bin/yt-dlp"

# 3b. ffmpeg & ffprobe statis Linux x86_64
FFMPEG_CACHE_DIR="$CACHE_DIR/ffmpeg-static"
if [ ! -x "$FFMPEG_CACHE_DIR/ffmpeg" ] || [ ! -x "$FFMPEG_CACHE_DIR/ffprobe" ]; then
    echo "    -> Mengunduh ffmpeg statis (hanya sekali, tersimpan di cache)..."
    mkdir -p "$FFMPEG_CACHE_DIR"
    FF_TAR="$CACHE_DIR/ffmpeg.tar.xz"
    download_atomic "https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz" "$FF_TAR"
    rm -rf "$CACHE_DIR"/ffmpeg-*-amd64-static
    tar -xJf "$FF_TAR" -C "$CACHE_DIR"
    FF_EXTRACTED="$(find "$CACHE_DIR" -maxdepth 1 -type d -name 'ffmpeg-*-amd64-static' | head -n 1)"
    if [ -z "$FF_EXTRACTED" ] || [ ! -f "$FF_EXTRACTED/ffmpeg" ]; then
        echo "ERROR: Gagal mengekstrak arsip ffmpeg statis."
        exit 1
    fi
    cp "$FF_EXTRACTED/ffmpeg" "$FFMPEG_CACHE_DIR/ffmpeg"
    cp "$FF_EXTRACTED/ffprobe" "$FFMPEG_CACHE_DIR/ffprobe"
    chmod +x "$FFMPEG_CACHE_DIR/ffmpeg" "$FFMPEG_CACHE_DIR/ffprobe"
    rm -rf "$FF_EXTRACTED" "$FF_TAR"
fi
cp "$FFMPEG_CACHE_DIR/ffmpeg" "$APPDIR/usr/bin/ffmpeg"
cp "$FFMPEG_CACHE_DIR/ffprobe" "$APPDIR/usr/bin/ffprobe"
chmod +x "$APPDIR/usr/bin/ffmpeg" "$APPDIR/usr/bin/ffprobe"

# 3c. aria2c + library pendukung terisolasi + deteksi CA bundle lintas distro
ARIA2_HOST="$(command -v aria2c)"
cp "$ARIA2_HOST" "$APPDIR/usr/lib/aria2/aria2c.bin"
chmod +x "$APPDIR/usr/lib/aria2/aria2c.bin"

ldd "$ARIA2_HOST" | awk '/=> \// {print $3}' | while IFS= read -r libpath; do
    [ -n "$libpath" ] || continue
    base="$(basename "$libpath")"
    case "$base" in
        libc.so*|libm.so*|libdl.so*|librt.so*|libpthread.so*|libresolv.so*|ld-linux*|libgcc_s.so*|libstdc++.so*|libnss_*)
            continue
            ;;
    esac
    cp -L "$libpath" "$APPDIR/usr/lib/aria2/$base" 2>/dev/null || true
done

cat > "$APPDIR/usr/bin/aria2c" << 'EOF'
#!/bin/sh
SELF_DIR="$(dirname "$(readlink -f "$0")")"
export LD_LIBRARY_PATH="$SELF_DIR/../lib/aria2${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

CA_OPT=""
for ca in \
    /etc/ssl/certs/ca-certificates.crt \
    /etc/pki/tls/certs/ca-bundle.crt \
    /etc/ssl/ca-bundle.pem \
    /etc/ssl/cert.pem; do
    if [ -r "$ca" ]; then
        CA_OPT="--ca-certificate=$ca"
        break
    fi
done

if [ -n "$CA_OPT" ]; then
    exec "$SELF_DIR/../lib/aria2/aria2c.bin" "$CA_OPT" "$@"
else
    exec "$SELF_DIR/../lib/aria2/aria2c.bin" "$@"
fi
EOF
chmod +x "$APPDIR/usr/bin/aria2c"

echo "==> [4/5] Membuat AppRun, .desktop, & ikon AppDir..."
cp "$PROJECT_DIR/$ICON_FILE" "$APPDIR/${BIN_NAME}.png"
cp "$PROJECT_DIR/$ICON_FILE" "$APPDIR/usr/share/icons/hicolor/256x256/apps/${BIN_NAME}.png"
ln -sf "${BIN_NAME}.png" "$APPDIR/.DirIcon"

cat > "$APPDIR/${BIN_NAME}.desktop" << EOF
[Desktop Entry]
Type=Application
Name=WDB Download Manager Pro
GenericName=Download Manager
Comment=All-in-One Linux Media & File Download Manager
Exec=${BIN_NAME}
Icon=${BIN_NAME}
Categories=Network;FileTransfer;AudioVideo;
StartupNotify=true
StartupWMClass=${BIN_NAME}
Terminal=false
EOF

cat > "$APPDIR/AppRun" << 'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
export PATH="$HERE/usr/bin:$PATH"
if [ -n "${LD_LIBRARY_PATH:-}" ] && [ -z "${LD_LIBRARY_PATH_ORIG:-}" ]; then
    export LD_LIBRARY_PATH_ORIG="$LD_LIBRARY_PATH"
fi
exec "$HERE/usr/opt/wdb-downloader/wdb-downloader" "$@"
EOF
chmod +x "$APPDIR/AppRun"

echo "==> [5/5] Membungkus menjadi AppImage..."
APPIMAGETOOL="$CACHE_DIR/appimagetool-${ARCH}.AppImage"
if [ ! -x "$APPIMAGETOOL" ]; then
    echo "    -> Mengunduh appimagetool..."
    download_atomic "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-${ARCH}.AppImage" "$APPIMAGETOOL"
    chmod +x "$APPIMAGETOOL"
fi

rm -f "$OUT_APPIMAGE"
ARCH="$ARCH" "$APPIMAGETOOL" --appimage-extract-and-run "$APPDIR" "$OUT_APPIMAGE"
chmod +x "$OUT_APPIMAGE"

echo ""
echo "✅ Selesai! AppImage (Nuitka All-in-One) siap pakai:"
ls -lh "$OUT_APPIMAGE"