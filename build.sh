#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

for req_file in wdb-downloader.py wdb_engine.py wdb_server.py icon.png; do
    if [ ! -f "$req_file" ]; then
        echo "❌ Berkas wajib '$req_file' tidak ditemukan di $SCRIPT_DIR!"
        exit 1
    fi
done

# 1. Pasang kompilator C, Tkinter, dan venv hanya jika belum lengkap
if ! command -v gcc >/dev/null || ! command -v patchelf >/dev/null || ! command -v ccache >/dev/null \
   || ! python3 -c "import tkinter, ensurepip" &>/dev/null; then
    echo "🔍 Memasang paket kompilator yang belum lengkap (GCC, patchelf, ccache, Tkinter, venv)..."
    SUDO_CMD=""
    [ "$EUID" -ne 0 ] && SUDO_CMD="sudo"

    if command -v pacman >/dev/null; then
        $SUDO_CMD pacman -S --needed --noconfirm base-devel patchelf ccache tk python
    elif command -v apt-get >/dev/null; then
        $SUDO_CMD apt-get update
        $SUDO_CMD apt-get install -y build-essential patchelf ccache python3-dev python3-tk python3-venv
    elif command -v dnf >/dev/null; then
        $SUDO_CMD dnf install -y gcc gcc-c++ patchelf ccache python3-devel python3-pip python3-tkinter
    elif command -v zypper >/dev/null; then
        $SUDO_CMD zypper install -y gcc gcc-c++ patchelf ccache python3-devel python3-pip python3-tk
    else
        echo "⚠️ Package manager tidak dikenali. Pastikan gcc, patchelf, ccache, python3-tk, dan python3-venv terpasang."
    fi
fi

# Bersihkan hanya hasil build lama, biarkan venv_build tetap utuh
rm -rf build/ dist/ wdb-downloader.spec

# 2. Siapkan venv_build (otomatis dibuat ulang jika belum ada atau rusak)
if [ ! -x "./venv_build/bin/python3" ] || ! ./venv_build/bin/python3 -c "import nuitka, customtkinter, PIL" &>/dev/null; then
    echo "⚙️ Mempersiapkan venv_build & menginstal Nuitka (hanya sekali saja)..."
    rm -rf venv_build/
    python3 -m venv venv_build
    ./venv_build/bin/pip install --upgrade pip
    ./venv_build/bin/pip install nuitka ordered-set zstandard customtkinter pillow
else
    echo "⚡ Menggunakan venv_build & Nuitka yang sudah terpasang..."
fi

echo "🚀 Mengompilasi WDB (UI + Engine + Server) ke biner C/C++ (Mode Cepat + Ccache)..."
./venv_build/bin/python3 -m nuitka \
    --standalone \
    --enable-plugin=tk-inter \
    --include-module=wdb_engine \
    --include-module=wdb_server \
    --include-data-files="icon.png=icon.png" \
    --lto=no \
    --jobs="$(nproc)" \
    --output-dir=dist \
    --output-filename=wdb-downloader \
    wdb-downloader.py

# Samakan nama folder output Nuitka agar cocok dengan install.sh
if [ -d "dist/wdb-downloader.dist" ]; then
    mv dist/wdb-downloader.dist dist/wdb-downloader
fi

if [ ! -x "dist/wdb-downloader/wdb-downloader" ]; then
    echo "❌ Proses kompilasi Nuitka gagal."
    exit 1
fi

rm -rf build/ dist/wdb-downloader.build
echo "✅ Kompilasi Nuitka selesai: dist/wdb-downloader/wdb-downloader"