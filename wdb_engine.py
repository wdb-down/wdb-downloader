import os
import sys
import re
import json
import time
import shlex
import shutil
import signal
import hashlib
import logging
import tempfile
import subprocess
import threading
import urllib.parse
import urllib.request
import ssl
from logging.handlers import RotatingFileHandler

IS_WINDOWS = os.name == "nt"
IS_APPIMAGE = bool(os.environ.get("APPIMAGE"))
APP_VERSION = "1.0.5"

def _folder_data_wdb():
    if IS_WINDOWS:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(base, "WDB Downloader")
    return os.path.expanduser("~/.config/wdb-downloader")

def _folder_log_wdb():
    if IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(base, "WDB Downloader", "logs")
    return os.path.expanduser("~/.local/state/wdb-downloader")

CONFIG_DIR = _folder_data_wdb()
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
HISTORY_FILE = os.path.join(CONFIG_DIR, "history.json")
BUILD_FINGERPRINT_FILE = os.path.join(CONFIG_DIR, "build_fingerprint.json")
LOG_DIR = _folder_log_wdb()
LOG_FILE = os.path.join(LOG_DIR, "wdb.log")
PARTS_SUBDIR_NAME = ".wdb_parts"

_BIN_DIR_CACHE = [None]

def get_bin_dir(create=True):
    """Folder biner pendamping (%LOCALAPPDATA%\\WDB Downloader\\bin di Windows, ~/.config/wdb-downloader/bin di Linux)."""
    if IS_WINDOWS:
        folder = _BIN_DIR_CACHE[0]
        if not folder:
            base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
            folder = os.path.join(base, "WDB Downloader", "bin")
            _BIN_DIR_CACHE[0] = folder
    else:
        folder = os.path.join(CONFIG_DIR, "bin")
    if create:
        try:
            os.makedirs(folder, exist_ok=True)
        except Exception:
            pass
    return folder

def flag_proses_tersembunyi():
    """Flag CreateProcess agar yt-dlp/aria2c tidak membuka jendela konsol di Windows."""
    if not IS_WINDOWS:
        return 0
    return getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

def kwargs_popen_latar():
    """Opsi Popen untuk proses unduhan: sembunyikan konsol (Windows) / sesi baru (POSIX)."""
    if IS_WINDOWS:
        return {"creationflags": flag_proses_tersembunyi()}
    return {"start_new_session": True}


def _inisialisasi_logger_wdb():
    logger = logging.getLogger("wdb")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        handler = RotatingFileHandler(
            LOG_FILE, maxBytes=1024 * 1024, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        ))
        logger.addHandler(handler)
    except Exception:
        logger.addHandler(logging.NullHandler())
    return logger


wdb_log = _inisialisasi_logger_wdb()


def dapatkan_folder_part(target_dir):
    """Mengembalikan path folder tersembunyi .wdb_parts di dalam folder simpan"""
    return os.path.join(target_dir, PARTS_SUBDIR_NAME)


def _hapus_folder_part_jika_kosong(target_dir):
    """Menghapus folder .wdb_parts otomatis apabila sudah tidak ada file part tersisa"""
    if not target_dir:
        return
    p_dir = dapatkan_folder_part(target_dir)
    try:
        if os.path.isdir(p_dir) and not os.listdir(p_dir):
            os.rmdir(p_dir)
    except Exception:
        pass


def hapus_file_dan_part_di_disk(target_dir, nama_file, extra_names=None):
    """
    Menghapus berkas fisik hasil unduhan beserta seluruh file .part, .part-Frag*,
    .ytdl, .aria2, dan .frag.urls terkait dari target_dir maupun .wdb_parts secara bersih.
    """
    if not target_dir or not os.path.exists(target_dir):
        return 0

    kandidat = []
    semua_nama = [nama_file] + (list(extra_names) if extra_names else [])
    seen_low = set()
    for raw_nm in semua_nama:
        if not raw_nm:
            continue
        bersih = os.path.basename(bersihkan_ikon_nama(raw_nm).strip())
        if not bersih or bersih.lower().startswith(("http:", "https:")):
            continue
        if "%(" in bersih:
            continue
        if bersih.lower().endswith(".part"):
            bersih = bersih[:-5]
        low = bersih.lower()
        if low and low not in seen_low:
            seen_low.add(low)
            stem = os.path.splitext(bersih)[0].lower()
            kandidat.append((low, stem))

    if not kandidat:
        return 0

    def _cocok_hapus(nm_low, is_parts_dir):
        for c_low, s_low in kandidat:
            if nm_low == c_low or nm_low.startswith(c_low + "."):
                return True
            if len(s_low) >= 4 and nm_low.startswith(s_low + "."):
                if is_parts_dir:
                    return True
                if (
                    ".part" in nm_low
                    or ".temp." in nm_low
                    or nm_low.endswith((".ytdl", ".aria2", ".frag", ".frag.urls"))
                    or re.search(r'\.f\d+\.', nm_low)
                ):
                    return True
        return False

    terhapus = 0
    parts_dir = dapatkan_folder_part(target_dir)
    for scan_dir, is_pdir in ((parts_dir, True), (target_dir, False)):
        if not os.path.isdir(scan_dir):
            continue
        try:
            for entry in os.scandir(scan_dir):
                if not entry.is_file():
                    continue
                if _cocok_hapus(entry.name.lower(), is_pdir):
                    try:
                        os.remove(entry.path)
                        terhapus += 1
                    except OSError as e:
                        wdb_log.warning("Gagal menghapus berkas %s: %s", entry.path, e)
        except OSError as e:
            wdb_log.warning("Gagal memindai folder %s saat hapus: %s", scan_dir, e)

    _hapus_folder_part_jika_kosong(target_dir)
    return terhapus

FORMAT_VALS_EN = [
    "Best Quality (4K/8K)", "MP4 Video (Max 1080p)", "MP4 Video (Max 720p)",
    "MP4 Video (Max 480p)", "MP4 Video (Max 360p)", "Audio Only (MP3)",
    "Audio Only (M4A)", "Audio Only (FLAC)", "Audio Only (WAV)",
    "Audio Only (Opus)", "📁 General File (Fast / aria2)",
    "🛡️ Protected File (Cloudflare / yt-dlp)"
]
FORMAT_VALS_ID = [
    "Kualitas Terbaik (4K/8K)", "Video MP4 (Maks 1080p)", "Video MP4 (Maks 720p)",
    "Video MP4 (Maks 480p)", "Video MP4 (Maks 360p)", "Hanya Audio (MP3)",
    "Hanya Audio (M4A)", "Hanya Audio (FLAC)", "Hanya Audio (WAV)",
    "Hanya Audio (Opus)", "📁 File Umum (Cepat / aria2)",
    "🛡️ File Terproteksi (Cloudflare / yt-dlp)"
]

CODEC_VALS_EN = ["H.264 (Smooth Editing)", "HEVC/H.265 (High Quality)", "VP9 (YouTube Standard)", "AV1 (Small Size)"]
CODEC_VALS_ID = ["H.264 (Lancar di-edit)", "HEVC/H.265 (Kualitas Tinggi)", "VP9 (Standar YouTube)", "AV1 (Ukuran Kecil)"]

COOKIES_VALS_EN = ["None", "Firefox", "Chrome", "Brave", "Edge", "📁 File (cookies.txt)"]
COOKIES_VALS_ID = ["Tidak Pakai", "Firefox", "Chrome", "Brave", "Edge", "📁 File (cookies.txt)"]

BITRATE_VALS = ["320K", "256K", "192K", "128K"]
FPS_VALS = ["Default", "24", "25", "30", "50", "60"]
CONN_VALS = ["1", "4", "8", "16", "32"]

browser_ua_asli = ""
browser_ch_ua_asli = ""


def get_asset_path(filename):
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        return os.path.join(sys._MEIPASS, filename)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)
def _folder_biner_portabel():
    """Folder bin di samping aplikasi (portable) maupun di dalam bundle PyInstaller."""
    hasil = []
    if getattr(sys, "frozen", False):
        hasil.append(os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "bin"))
    else:
        hasil.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin"))
    if hasattr(sys, "_MEIPASS"):
        hasil.append(os.path.join(sys._MEIPASS, "bin"))
    return hasil


def env_subprocess_bersih():
    """Membersihkan LD_LIBRARY_PATH/PYTHONPATH bawaan PyInstaller sambil mempertahankan PATH AppImage"""
    env = os.environ.copy()
    if "LD_LIBRARY_PATH_ORIG" in env:
        env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
    else:
        env.pop("LD_LIBRARY_PATH", None)
    for k in ("PYTHONPATH", "PYTHONHOME", "TCL_LIBRARY", "TK_LIBRARY"):
        env.pop(k, None)
    if IS_WINDOWS:
        folder_bin = get_bin_dir(create=False)
        kandidat_path = ([folder_bin] if folder_bin else []) + _folder_biner_portabel()
        bagian = [p for p in env.get("PATH", "").split(os.pathsep) if p]
        for folder in reversed(kandidat_path):
            if os.path.isdir(folder) and folder not in bagian:
                bagian.insert(0, folder)
        env["PATH"] = os.pathsep.join(bagian)
    else:
        folder_bin = get_bin_dir(create=False)
        if folder_bin and os.path.isdir(folder_bin):
            bagian = [p for p in env.get("PATH", "").split(os.pathsep) if p and p != folder_bin]
            bagian.insert(0, folder_bin)
            env["PATH"] = os.pathsep.join(bagian)
    return env


def cari_biner(nama_biner, fallback_paths=()):
    """Mencari biner lewat PATH (prioritas AppImage usr/bin) lalu fallback jika perlu"""
    if IS_WINDOWS:
        exe = nama_biner if nama_biner.lower().endswith((".exe", ".cmd", ".bat")) else nama_biner + ".exe"
        kandidat = []
        folder_bin = get_bin_dir(create=False)
        if folder_bin:
            kandidat.append(os.path.join(folder_bin, exe))
        kandidat.extend(os.path.join(d, exe) for d in _folder_biner_portabel())
        kandidat.extend(fallback_paths)
        for p in kandidat:
            if os.path.isfile(p):
                return p
        found = shutil.which(nama_biner) or shutil.which(exe)
        if found:
            return found
        return exe
    found = shutil.which(nama_biner)
    if found:
        return nama_biner  # Simpan nama biner (bukan /tmp/.mount_...) agar aman di history.json
    for p in fallback_paths:
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return nama_biner

def set_identitas_browser(ua, ch_ua):
    global browser_ua_asli, browser_ch_ua_asli
    if ua and 'Mozilla' in ua:
        browser_ua_asli = ua
    if ch_ua:
        browser_ch_ua_asli = ch_ua


def _versi_browser_dari_folder(bin_path):
    """Membaca versi Chrome/Edge/Brave dari subfolder versi di folder Application (Windows)."""
    app_dir = os.path.dirname(os.path.abspath(bin_path))
    versi = []
    try:
        with os.scandir(app_dir) as it:
            for ent in it:
                if not ent.is_dir():
                    continue
                m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)\.(\d+)", ent.name)
                if m:
                    versi.append(tuple(int(x) for x in m.groups()))
    except OSError:
        return ""
    if not versi:
        return ""
    return ".".join(str(x) for x in max(versi))


def dapatkan_identitas_browser():
    global browser_ua_asli, browser_ch_ua_asli
    if browser_ua_asli:
        m = re.search(r'Chrome/(\d+)', browser_ua_asli)
        ver = m.group(1) if m else "131"
        ch_ua = browser_ch_ua_asli if browser_ch_ua_asli else f'"Brave";v="{ver}", "Chromium";v="{ver}", "Not_A Brand";v="24"'
        return browser_ua_asli, ch_ua

    platform_ua = "Windows NT 10.0; Win64; x64" if IS_WINDOWS else "X11; Linux x86_64"
    if IS_WINDOWS:
        pf = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        local = os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))
        kandidat_bin = [
            os.path.join(pf, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
            os.path.join(local, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
            os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(local, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(local, "Chromium", "Application", "chrome.exe"),
        ]
    else:
        kandidat_bin = ["brave-browser", "brave", "google-chrome", "chromium", "chromium-browser"]

    for bin_name in kandidat_bin:
        tersedia = os.path.isfile(bin_name) if os.path.isabs(bin_name) else bool(shutil.which(bin_name))
        if not tersedia:
            continue
        try:
            if IS_WINDOWS:
                ver = _versi_browser_dari_folder(bin_name)
            else:
                out = subprocess.check_output(
                    [bin_name, "--version"], text=True, env=env_subprocess_bersih(), timeout=3,
                    creationflags=flag_proses_tersembunyi()
                )
                m = re.search(r'(\d+)\.\d+\.\d+\.\d+', out)
                ver = m.group(0) if m else ""
            if ver:
                major = ver.split(".", 1)[0]
                ua = f"Mozilla/5.0 ({platform_ua}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36"
                ch_ua = f'"Brave";v="{major}", "Chromium";v="{major}", "Not_A Brand";v="24"'
                browser_ua_asli = ua
                browser_ch_ua_asli = ch_ua
                return ua, ch_ua
        except Exception:
            pass

    return (
        f"Mozilla/5.0 ({platform_ua}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        '"Brave";v="131", "Chromium";v="131", "Not_A Brand";v="24"'
    )


def fmt_ukuran_bytes(b):
    if b < 1024:
        return f"{b} B"
    elif b < 1024**2:
        return f"{b/1024:.1f} KiB"
    elif b < 1024**3:
        return f"{b/(1024**2):.1f} MiB"
    return f"{b/(1024**3):.2f} GiB"


def fmt_mb_idm(b):
    if b <= 0:
        return "0.000 MB"
    return f"{b / (1024 * 1024):.3f} MB"


def beri_ikon_nama(nama):
    bersih = re.sub(r'^[🎬🎵📄📦🖼️🌐]\s+', '', str(nama))
    n_low = bersih.lower()
    if any(n_low.endswith(x) for x in ('.mp4', '.mkv', '.webm', '.ts', '.avi', '.mov', '.flv')):
        return f"🎬 {bersih}"
    elif any(n_low.endswith(x) for x in ('.mp3', '.m4a', '.flac', '.wav', '.opus', '.ogg', '.aac')):
        return f"🎵 {bersih}"
    elif any(n_low.endswith(x) for x in ('.zip', '.rar', '.7z', '.tar', '.gz', '.iso', '.apk', '.exe', '.deb', '.appimage')):
        return f"📦 {bersih}"
    elif any(n_low.endswith(x) for x in ('.pdf', '.doc', '.docx', '.txt', '.epub', '.rtf', '.xls', '.xlsx', '.ppt', '.csv')):
        return f"📄 {bersih}"
    elif any(n_low.endswith(x) for x in ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.svg')):
        return f"🖼️ {bersih}"
    return f"🌐 {bersih}"


def bersihkan_ikon_nama(nama):
    return re.sub(r'^[🎬🎵📄📦🖼️🌐]\s+', '', str(nama))


def sanitasi_nama_file(nama, max_bytes=180):
    """Membersihkan karakter ilegal, titik awal, ekstensi ganda, dan membatasi panjang byte ext4"""
    if not nama:
        return ""
    bersih = bersihkan_ikon_nama(str(nama)).strip()
    bersih = os.path.basename(bersih)
    bersih = re.sub(r'[\x00-\x1f\x7f]+', '', bersih)
    bersih = re.sub(r'[\\/:*?"<>|]+', '_', bersih)
    bersih = re.sub(r'\s+', ' ', bersih).lstrip('.').rstrip('. ').strip()
    bersih = re.sub(
        r'(\.(?:mp4|mkv|webm|ts|avi|mov|flv|mp3|m4a|flac|wav|opus|ogg|aac|zip|rar|7z|tar|gz|iso|pdf|epub|apk|exe|deb|jpg|jpeg|png|webp))\1+$',
        r'\1',
        bersih,
        flags=re.IGNORECASE
    )
    if not bersih:
        return ""
    if IS_WINDOWS:
        nama_khusus = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
        if bersih.split(".")[0].strip().upper() in nama_khusus:
            bersih = "_" + bersih
    stem, ext = os.path.splitext(bersih)
    if len(ext.encode('utf-8')) > 20:
        stem, ext = bersih, ""
    limit_stem = max(32, max_bytes - len(ext.encode('utf-8')))
    if len(stem.encode('utf-8')) > limit_stem:
        encoded = stem.encode('utf-8')[:limit_stem]
        stem = encoded.decode('utf-8', errors='ignore').rstrip('. ')
    return f"{stem}{ext}".strip()


def bersihkan_url_cloudflare(url):
    if "__cf_chl_tk=" in url:
        url = re.sub(r'[?&]__cf_chl_tk=[^&]*', '', url)
        if '?' not in url and '&' in url:
            url = url.replace('&', '?', 1)
        url = url.rstrip('?&')
    return url


def baca_ukuran_induk_part(t_dir, title_hint=""):
    if not t_dir or not os.path.exists(t_dir):
        return 0
    prefix = os.path.splitext(title_hint.strip())[0][:15].lower() if title_hint else ""
    best_size = 0
    for scan_dir in (dapatkan_folder_part(t_dir), t_dir):
        if not os.path.isdir(scan_dir):
            continue
        try:
            for entry in os.scandir(scan_dir):
                if not entry.is_file():
                    continue
                nm_low = entry.name.lower()
                if nm_low.endswith((".ytdl", ".aria2", ".urls")):
                    continue
                if "frag" in nm_low:
                    continue
                if ".part" in nm_low:
                    if prefix and not nm_low.startswith(prefix):
                        continue
                    try:
                        sz = entry.stat().st_size
                        if sz > best_size:
                            best_size = sz
                    except Exception:
                        pass
        except Exception:
            pass
    return best_size


def pindai_part_direktori(t_dir, cur_title, seen_frags, ref_frag_bytes):
    """Memindai file .part induk dan pecahan Frag di .wdb_parts maupun direktori utama"""
    prefix = os.path.splitext(cur_title.strip())[0][:15].lower() if cur_title else ""
    induk_bytes = 0
    active_frag_map = {}
    completed_frag_sizes = []

    if t_dir and os.path.exists(t_dir):
        for scan_dir in (dapatkan_folder_part(t_dir), t_dir):
            if not os.path.isdir(scan_dir):
                continue
            try:
                for entry in os.scandir(scan_dir):
                    if not entry.is_file():
                        continue
                    nm = entry.name
                    nm_low = nm.lower()
                    if nm_low.endswith((".ytdl", ".aria2", ".urls")):
                        continue
                    if ".part" not in nm_low and "frag" not in nm_low:
                        continue
                    if prefix and not nm_low.startswith(prefix):
                        continue

                    try:
                        sz = entry.stat().st_size
                    except Exception:
                        sz = 0

                    m_frag = re.search(r'Frag(\d+)', nm, re.IGNORECASE)
                    if m_frag:
                        f_num = int(m_frag.group(1))
                        is_downloading = nm_low.endswith(".part")
                        if f_num not in active_frag_map or sz >= active_frag_map[f_num][0]:
                            active_frag_map[f_num] = (sz, is_downloading)
                        if sz > 0:
                            seen_frags[f_num] = max(seen_frags.get(f_num, 0), sz)
                        if not is_downloading and sz > 102400:
                            completed_frag_sizes.append(sz)
                    elif nm_low.endswith(".part"):
                        if sz > induk_bytes:
                            induk_bytes = sz
            except Exception:
                pass

    if completed_frag_sizes:
        ref_frag_bytes[0] = max(sum(completed_frag_sizes) / len(completed_frag_sizes), 512 * 1024)
    elif active_frag_map:
        max_act = max((v[0] for v in active_frag_map.values()), default=0)
        if max_act > ref_frag_bytes[0]:
            ref_frag_bytes[0] = max_act * 1.1

    return induk_bytes, active_frag_map

def ringkas_pesan_error(err_text, is_id=False):
    """Meringkas log error aria2c/yt-dlp menjadi penyebab singkat untuk UI"""
    txt = (err_text or "").strip()
    if not txt:
        return ""
    low = txt.lower()

    m_http = re.search(r'(?:http error\s+|status=)(\d{3})\b', low)
    if m_http:
        code = m_http.group(1)
        if code == "403":
            return "HTTP 403 (Ditolak)" if is_id else "HTTP 403 (Forbidden)"
        elif code in ("404", "410"):
            return f"HTTP {code} (Link Mati)" if is_id else f"HTTP {code} (Not Found)"
        elif code == "401":
            return "HTTP 401 (Butuh Login)" if is_id else "HTTP 401 (Auth Required)"
        elif code == "429":
            return "HTTP 429 (Limit Server)" if is_id else "HTTP 429 (Rate Limit)"
        elif code.startswith("5"):
            return f"HTTP {code} (Server Error)"
        return f"HTTP {code}"

    if "errorcode=3" in low or "resource not found" in low:
        return "HTTP 404 (Link Mati)" if is_id else "HTTP 404 (Not Found)"
    if "unsupported url" in low:
        return "URL Tidak Didukung" if is_id else "Unsupported URL"
    if "timed out" in low or "timeout" in low:
        return "Timeout"
    if "no space left on device" in low:
        return "Disk Penuh" if is_id else "Disk Full"
    if any(k in low for k in ("sign in to confirm", "not a bot", "confirm you’re not a bot", "confirm you're not a bot")):
        return "Bot Check (Pakai Cookies)" if is_id else "Bot Check (Use Cookies)"
    if any(k in low for k in ("could not resolve", "nameresolutionerror", "getaddrinfo failed", "failed to resolve")):
        return "DNS / Offline"
    if any(k in low for k in ("ssl", "certificate", "handshake")):
        return "SSL Error"
    return ""
def _rakit_args_aria2_handoff(
    conn_count, piece_selector="default", timeout_s=8,
    allow_insecure_tls=False, global_speed_limit=""
):
    """Merakit string --downloader-args aria2c untuk mode handoff yt-dlp."""
    args = (
        f"aria2c:-x {conn_count} -s {conn_count} -j {conn_count} -k 1M "
        f"--min-split-size=1M --disk-cache=64M --file-allocation=none "
        f"--stream-piece-selector={piece_selector} --summary-interval=1 "
        f"--show-console-readout=false --timeout={timeout_s} --max-tries=0 --retry-wait=1"
    )
    if allow_insecure_tls:
        args += " --check-certificate=false"
    if global_speed_limit:
        args += f" --max-overall-download-limit={global_speed_limit}"
    return args


def rakit_perintah_unduh(
    url, target_dir, custom_filename, fmt_idx, cdc_idx, brw_idx,
    conn_val, bitrate_val, fps_val, ref_val, start_time, end_time,
    sponsor_flag, thumb_flag, subs_flag, global_speed_limit,
    extra_headers=None, allow_insecure_tls=False
):
    """Merakit daftar perintah (command list) untuk aria2c atau yt-dlp"""
    if ".m4s" in url.lower() and ("/init-stream" in url.lower() or "/chunk-stream" in url.lower()):
        url = re.sub(r'/(init|chunk)-stream[^/?#]+(\?.*)?$', r'/manifest.mpd\2', url, flags=re.IGNORECASE)

    hdr_map = {}
    if isinstance(extra_headers, dict):
        for hk, hv in extra_headers.items():
            k_c = str(hk).replace('\r', '').replace('\n', '').strip()
            v_c = str(hv).replace('\r', '').replace('\n', '').strip()
            if k_c and v_c:
                hdr_map[k_c.lower()] = (k_c, v_c)

    if not ref_val and 'referer' in hdr_map:
        ref_val = hdr_map['referer'][1]
    origin_hdr = hdr_map['origin'][1] if 'origin' in hdr_map else ""
    extra_pass_hdrs = [
        (ok, ov)
        for lk, (ok, ov) in hdr_map.items()
        if lk in ('cookie', 'authorization') or lk.startswith('x-')
    ]

    url_low = url.lower()
    is_tiktok_cdn = any(k in url_low for k in ('tiktok.com/video/tos', 'tiktokcdn', 'byteoversea', 'ibytedtos', 'mime_type=video_'))
    is_m3u8 = any(c in url_low for c in ['.m3u8', '.mpd', '.ts', '.m4s'])
    if is_m3u8 and not is_tiktok_cdn:
        brw_idx = 0
        try:
            u_host = urllib.parse.urlparse(url)
            r_host = urllib.parse.urlparse(ref_val) if ref_val else None
            if not r_host or (r_host.netloc != u_host.netloc and ("embed." in u_host.netloc or "vidrift" in u_host.netloc)):
                ref_val = f"{u_host.scheme}://{u_host.netloc}/"
        except Exception:
            pass

    if is_tiktok_cdn:
        if not ref_val:
            ref_val = "https://www.tiktok.com/"
        if fmt_idx == 10:
            fmt_idx = 11

    if custom_filename:
        custom_filename = sanitasi_nama_file(custom_filename)

    is_audio_extract = (5 <= fmt_idx <= 9)
    has_trim = bool(start_time or end_time)
    is_raw_mp4_mkv = any(c in url_low for c in ['.mp4', '.mkv', '.avi', '.webm']) and not is_m3u8 and not is_tiktok_cdn
    if is_raw_mp4_mkv and fmt_idx != 11 and not is_audio_extract and not has_trim:
        fmt_idx = 10

    conn_val = conn_val if conn_val else "16"
    aria2_safe_conn = str(min(int(conn_val), 16))

    ua_asli, ch_ua_asli = dapatkan_identitas_browser()
    ch_platform = '"Windows"' if IS_WINDOWS else '"Linux"'
    is_youtube = ('youtube.com' in url.lower() or 'youtu.be' in url.lower())
    if not is_youtube and 'user-agent' in hdr_map:
        ua_asli = hdr_map['user-agent'][1]
    parts_dir = dapatkan_folder_part(target_dir)
    os.makedirs(parts_dir, exist_ok=True)
    cmd = []

    if fmt_idx == 10:
        cmd = [cari_biner('aria2c'), '-x', aria2_safe_conn, '-s', aria2_safe_conn, '-k', '1M']
        cmd.extend([
            '-j', aria2_safe_conn,
            '--min-split-size=1M',
            '--split', aria2_safe_conn,
            '--disk-cache=64M',
            '--file-allocation=none',
            '--stream-piece-selector=default',
            '--timeout=10',
            '--max-tries=0',
            '--retry-wait=1'
        ])
        if allow_insecure_tls:
            cmd.append('--check-certificate=false')
        cmd.extend([
            '-U', ua_asli, '--continue=true',
            f'--max-connection-per-server={aria2_safe_conn}',
            '--content-disposition', '--show-console-readout=false', '--summary-interval=1', '--enable-color=false'
        ])
        cmd.extend(['--header=Accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8'])
        cmd.extend(['--header=Accept-Language: en-US,en;q=0.9'])
        cmd.extend([f'--header=sec-ch-ua: {ch_ua_asli}'])
        cmd.extend(['--header=sec-ch-ua-mobile: ?0'])
        cmd.extend([f'--header=sec-ch-ua-platform: {ch_platform}'])
        cmd.extend(['--header=Sec-Fetch-Dest: document'])
        cmd.extend(['--header=Sec-Fetch-Mode: navigate'])
        cmd.extend(['--header=Upgrade-Insecure-Requests: 1'])

        cookie_path = os.path.join(CONFIG_DIR, 'cookies.txt')
        if os.path.exists(cookie_path) and brw_idx == 5:
            cmd.extend([f'--load-cookies={cookie_path}'])

        if ref_val:
            cmd.extend([f'--referer={ref_val}'])
        elif 'romsforever' in url.lower():
            cmd.extend(['--referer=https://romsforever.co/'])
        else:
            try:
                parsed_host = urllib.parse.urlparse(url)
                cmd.extend([f'--referer={parsed_host.scheme}://{parsed_host.netloc}/'])
            except Exception:
                pass

        if origin_hdr:
            cmd.extend([f'--header=Origin: {origin_hdr}'])
        elif ref_val:
            try:
                parsed_ref = urllib.parse.urlparse(ref_val)
                if parsed_ref.scheme and parsed_ref.netloc:
                    cmd.extend([f'--header=Origin: {parsed_ref.scheme}://{parsed_ref.netloc}'])
            except Exception:
                pass

        has_aria2_cookie_file = (os.path.exists(cookie_path) and brw_idx == 5)
        for hk, hv in extra_pass_hdrs:
            if has_aria2_cookie_file and hk.lower() == 'cookie':
                continue
            cmd.append(f'--header={hk}: {hv}')

        if global_speed_limit:
            cmd.extend([f'--max-overall-download-limit={global_speed_limit}'])
        if custom_filename:
            cmd.extend(['-o', os.path.basename(custom_filename)])
        cmd.extend(['-d', parts_dir, url])

    elif fmt_idx == 11:
        ytdlp_bin = cari_biner("yt-dlp", ("/usr/local/bin/yt-dlp",))
        cmd = [ytdlp_bin, '--no-overwrites', '--continue', '--newline', '--impersonate', 'chrome']
        if allow_insecure_tls:
            cmd.append('--no-check-certificates')
        if is_youtube:
            for js_rt in ("node", "deno", "bun"):
                if shutil.which(js_rt):
                    cmd.extend(['--js-runtimes', js_rt])
                    break
            aria2_yt_args = _rakit_args_aria2_handoff(
                aria2_safe_conn, piece_selector="default", timeout_s=10,
                allow_insecure_tls=allow_insecure_tls, global_speed_limit=global_speed_limit
            )
            cmd.extend(['--downloader', 'aria2c', '--downloader-args', aria2_yt_args])
        else:
            aria2_handoff_args = _rakit_args_aria2_handoff(
                aria2_safe_conn, piece_selector="geom", timeout_s=8,
                allow_insecure_tls=allow_insecure_tls, global_speed_limit=global_speed_limit
            )
            cmd.extend(['--downloader', 'http,https,m3u8:aria2c', '--downloader-args', aria2_handoff_args])

        if not is_youtube:
            cmd.extend([
                '--user-agent', ua_asli,
                '--add-header', f'sec-ch-ua: {ch_ua_asli}',
                '--add-header', 'sec-ch-ua-mobile: ?0',
                '--add-header', f'sec-ch-ua-platform: {ch_platform}',
                '--add-header', 'Accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8',
                '--add-header', 'Accept-Language: en-US,en;q=0.9',
                '--add-header', 'Sec-Fetch-Dest: document',
                '--add-header', 'Sec-Fetch-Mode: navigate',
                '--add-header', 'Sec-Fetch-User: ?1',
                '--add-header', 'Upgrade-Insecure-Requests: 1'
            ])
            if ref_val:
                cmd.extend(['--referer', ref_val])
            elif 'romsforever' in url.lower():
                cmd.extend(['--referer', 'https://romsforever.co/'])
            else:
                try:
                    parsed_host = urllib.parse.urlparse(url)
                    cmd.extend(['--referer', f'{parsed_host.scheme}://{parsed_host.netloc}/'])
                except Exception:
                    pass
            if origin_hdr:
                cmd.extend(['--add-header', f'Origin: {origin_hdr}'])
            for hk, hv in extra_pass_hdrs:
                if brw_idx > 0 and hk.lower() == 'cookie':
                    continue
                cmd.extend(['--add-header', f'{hk}: {hv}'])

        eff_conc = "1" if global_speed_limit else conn_val
        cmd.extend(['--concurrent-fragments', eff_conc, '--socket-timeout', '8', '--retries', 'infinite', '--fragment-retries', 'infinite'])
        if global_speed_limit:
            cmd.extend(['--limit-rate', global_speed_limit])

        if 0 < brw_idx <= 4:
            cmd.extend(['--cookies-from-browser', ["", "firefox", "chrome", "brave", "edge"][brw_idx]])
        elif brw_idx == 5:
            cmd.extend(['--cookies', os.path.join(CONFIG_DIR, 'cookies.txt')])

        cmd.extend(['-P', f"home:{target_dir}", '-P', f"temp:{parts_dir}"])
        if custom_filename:
            cmd.extend(['-o', os.path.basename(custom_filename)])
        else:
            cmd.extend(['-o', '%(title)s_%(id)s.%(ext)s'])
        cmd.append(url)

    else:
        ytdlp_bin = cari_biner("yt-dlp", ("/usr/local/bin/yt-dlp",))
        cmd = [ytdlp_bin, '--no-overwrites', '--continue', '--newline']
        eff_conc = "1" if global_speed_limit else conn_val
        cmd.extend(['--concurrent-fragments', eff_conc, '--retries', 'infinite', '--fragment-retries', 'infinite'])
        if global_speed_limit:
            cmd.extend(['--limit-rate', global_speed_limit])

        if not is_youtube:
            cmd.extend(['--user-agent', ua_asli])
            if ref_val:
                cmd.extend(['--referer', ref_val])
            if origin_hdr:
                cmd.extend(['--add-header', f'Origin: {origin_hdr}'])
            elif ref_val:
                try:
                    parsed_ref = urllib.parse.urlparse(ref_val)
                    if parsed_ref.scheme and parsed_ref.netloc:
                        cmd.extend(['--add-header', f'Origin: {parsed_ref.scheme}://{parsed_ref.netloc}'])
                except Exception:
                    pass
            for hk, hv in extra_pass_hdrs:
                if brw_idx > 0 and hk.lower() == 'cookie':
                    continue
                cmd.extend(['--add-header', f'{hk}: {hv}'])
            cmd.extend(['--add-header', 'Accept: */*'])
            cmd.extend(['--add-header', 'Accept-Language: en-US,en;q=0.9'])
            cmd.extend(['--add-header', 'Sec-Fetch-Dest: empty'])
            cmd.extend(['--add-header', 'Sec-Fetch-Mode: cors'])

        # Biarkan yt-dlp memilih strategi player_client tercepat bawaannya (tanpa memaksa default)
        for js_rt in ("node", "deno", "bun"):
            if shutil.which(js_rt):
                cmd.extend(['--js-runtimes', js_rt])
                break
        cmd.extend(['--fixup', 'detect_or_warn', '--socket-timeout', '8'])
        if allow_insecure_tls:
            cmd.append('--no-check-certificate')

        cmd.extend(['-P', f"home:{target_dir}", '-P', f"temp:{parts_dir}"])
        if custom_filename:
            out_fn = os.path.basename(custom_filename)
            if is_audio_extract:
                stem_a, ext_a = os.path.splitext(out_fn)
                if ext_a.lower() in ('.mp4', '.mkv', '.webm', '.ts', '.avi', '.mov', '.flv'):
                    out_fn = f"{stem_a}.%(ext)s"
            cmd.extend(['-o', out_fn])
        else:
            cmd.extend(['-o', '%(title)s_%(id)s.%(ext)s'])

        c = ["avc", "hev", "vp9", "av01"][cdc_idx] if 0 <= cdc_idx <= 3 else "avc"

        if fmt_idx == 0:
            cmd.extend(['-f', f'bestvideo[vcodec^={c}]+bestaudio/bestvideo+bestaudio/best', '--merge-output-format', 'mp4'])
        elif fmt_idx == 1:
            cmd.extend(['-f', f'bestvideo[height<=1080][vcodec^={c}]+bestaudio/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best', '--merge-output-format', 'mp4'])
        elif fmt_idx == 2:
            cmd.extend(['-f', f'bestvideo[height<=720][vcodec^={c}]+bestaudio/bestvideo[height<=720]+bestaudio/best[height<=720]/best', '--merge-output-format', 'mp4'])
        elif fmt_idx == 3:
            cmd.extend(['-f', f'bestvideo[height<=480][vcodec^={c}]+bestaudio/bestvideo[height<=480]+bestaudio/best[height<=480]/best', '--merge-output-format', 'mp4'])
        elif fmt_idx == 4:
            cmd.extend(['-f', f'bestvideo[height<=360][vcodec^={c}]+bestaudio/bestvideo[height<=360]+bestaudio/best[height<=360]/best', '--merge-output-format', 'mp4'])
        elif fmt_idx == 5:
            cmd.extend(['-x', '--audio-format', 'mp3', '--audio-quality', bitrate_val])
        elif fmt_idx == 6:
            cmd.extend(['-x', '--audio-format', 'm4a', '--audio-quality', bitrate_val])
        elif fmt_idx == 7:
            cmd.extend(['-x', '--audio-format', 'flac'])
        elif fmt_idx == 8:
            cmd.extend(['-x', '--audio-format', 'wav'])
        elif fmt_idx == 9:
            cmd.extend(['-x', '--audio-format', 'opus', '--audio-quality', bitrate_val])

        if fps_val != "Default" and 0 <= fmt_idx <= 4:
            cmd.extend(['--postprocessor-args', f"Video:-r {fps_val}"])

        if start_time or end_time:
            cmd.extend(['--download-sections', f"*{start_time if start_time else '00:00:00'}-{end_time if end_time else 'inf'}"])
        elif is_youtube:
            aria2_yt_args = _rakit_args_aria2_handoff(
                aria2_safe_conn, piece_selector="default", timeout_s=10,
                allow_insecure_tls=allow_insecure_tls, global_speed_limit=global_speed_limit
            )
            cmd.extend(['--downloader', 'aria2c', '--downloader-args', aria2_yt_args])
        else:
            aria2_handoff_args = _rakit_args_aria2_handoff(
                aria2_safe_conn, piece_selector="default", timeout_s=8,
                allow_insecure_tls=allow_insecure_tls, global_speed_limit=global_speed_limit
            )
            cmd.extend(['--downloader', 'aria2c', '--downloader-args', aria2_handoff_args])

        if 0 < brw_idx <= 4:
            cmd.extend(['--cookies-from-browser', ["", "firefox", "chrome", "brave", "edge"][brw_idx]])
        elif brw_idx == 5:
            cmd.extend(['--cookies', os.path.join(CONFIG_DIR, 'cookies.txt')])

        if sponsor_flag and is_youtube:
            cmd.extend(['--sponsorblock-remove', 'sponsor,intro,outro,interaction'])
        if thumb_flag and not is_m3u8:
            cmd.extend(['--embed-thumbnail', '--embed-metadata'])
        if subs_flag and not is_m3u8:
            cmd.extend(['--write-auto-sub', '--sub-lang', 'id,en', '--embed-subs'])
        cmd.append(url)

    return cmd, url


def _pohon_proses_psutil(pid):
    import psutil
    akar = psutil.Process(pid)
    return akar.children(recursive=True), akar


def jeda_pohon_proses(pid):
    """Menghentikan sementara proses induk + seluruh anaknya (aria2c/ffmpeg)."""
    if not IS_WINDOWS:
        os.killpg(os.getpgid(pid), signal.SIGSTOP)
        return
    try:
        import psutil
    except ImportError as e:
        raise OSError("psutil belum terpasang; tidak bisa menjeda unduhan di Windows.") from e
    try:
        anak, akar = _pohon_proses_psutil(pid)
        for pr in anak + [akar]:
            try:
                pr.suspend()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    except psutil.NoSuchProcess:
        pass
    except Exception as e:
        raise OSError(f"Gagal menjeda proses: {e}") from e


def lanjutkan_pohon_proses(pid):
    """Melanjutkan proses induk + seluruh anaknya yang dijeda."""
    if not IS_WINDOWS:
        os.killpg(os.getpgid(pid), signal.SIGCONT)
        return
    try:
        import psutil
    except ImportError as e:
        raise OSError("psutil belum terpasang; tidak bisa melanjutkan unduhan di Windows.") from e
    try:
        anak, akar = _pohon_proses_psutil(pid)
        for pr in [akar] + anak:
            try:
                pr.resume()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    except psutil.NoSuchProcess:
        pass
    except Exception as e:
        raise OSError(f"Gagal melanjutkan proses: {e}") from e


def bunuh_pohon_proses(pid, tunggu=0.2):
    """Mematikan proses beserta seluruh pohon anaknya."""
    if IS_WINDOWS:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=flag_proses_tersembunyi(), timeout=10
            )
        except Exception:
            pass
        return
    try:
        os.killpg(os.getpgid(pid), signal.SIGTERM)
    except Exception:
        pass
    time.sleep(max(0.05, tunggu))
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except Exception:
        pass


def bunuh_proses_unduhan(item_id, active_tasks, task_data, bersihkan_frag=True):
    """Mematikan paksa seluruh grup proses yt-dlp + aria2c tanpa sisa"""
    if item_id in active_tasks:
        task = active_tasks[item_id]
        task['canceled'] = True
        p = task.get('process')
        if p and p.poll() is None:
            if IS_WINDOWS:
                bunuh_pohon_proses(p.pid)
            else:
                try:
                    pgid = os.getpgid(p.pid)
                    if task.get('paused'):
                        os.killpg(pgid, signal.SIGCONT)
                    os.killpg(pgid, signal.SIGTERM)

                    def paksa_kill(target_pgid=pgid, proc=p):
                        time.sleep(0.15)
                        try:
                            if proc.poll() is None:
                                os.killpg(target_pgid, signal.SIGKILL)
                        except Exception:
                            pass
                    threading.Thread(target=paksa_kill, daemon=True).start()
                except Exception:
                    try:
                        p.kill()
                    except Exception:
                        pass

    if bersihkan_frag:
        def hapus_sampah_frag():
            time.sleep(0.3)
            t_dir = task_data.get(item_id, {}).get('dir', '')
            if t_dir and os.path.exists(t_dir):
                for scan_dir in (dapatkan_folder_part(t_dir), t_dir):
                    if not os.path.isdir(scan_dir):
                        continue
                    try:
                        for entry in os.scandir(scan_dir):
                            nm = entry.name.lower()
                            if ".part-frag" in nm or nm.endswith((".frag.urls", ".frag", ".ytdl")):
                                try:
                                    os.remove(entry.path)
                                except Exception:
                                    pass
                    except Exception:
                        pass
                _hapus_folder_part_jika_kosong(t_dir)
        threading.Thread(target=hapus_sampah_frag, daemon=True).start()


def _ekstrak_stream_tiktok_shortdrama(page_url, cmd_asli):
    """
    Resolver cadangan jika user menempel langsung URL tiktok.com/shortdrama/episode/... ke WDB:
    Mengunduh HTML halaman menggunakan yt-dlp --write-pages (dengan impersonate & cookie browser),
    lalu menggali URL aliran video (playAddr / UrlList) dari JSON __UNIVERSAL_DATA_FOR_REHYDRATION__.
    """
    m_ep = re.search(r'/shortdrama/episode/(\d+)/(\d+)', page_url, re.IGNORECASE)
    target_ep_num = int(m_ep.group(2)) if m_ep else None

    ytdlp_bin = cari_biner("yt-dlp", ("/usr/local/bin/yt-dlp",))
    probe_cmd = [ytdlp_bin, "--skip-download", "--write-pages", "--impersonate", "chrome"]
    if any(a in ("--no-check-certificate", "--no-check-certificates", "--check-certificate=false") for a in cmd_asli):
        probe_cmd.append("--no-check-certificates")
    for idx, arg in enumerate(cmd_asli):
        if arg in ("--cookies-from-browser", "--cookies") and idx + 1 < len(cmd_asli):
            probe_cmd.extend([arg, cmd_asli[idx + 1]])
    probe_cmd.append(page_url)

    def _valid_tt_stream(s):
        if not isinstance(s, str) or not s.startswith("http"):
            return False
        sl = s.lower()
        return any(k in sl for k in ("/video/tos/", "mime_type=video_", ".m3u8", ".mp4")) and "mime_type=audio_" not in sl

    def _cari_di_objek(obj, found_urls, matched_ep_urls):
        if isinstance(obj, dict):
            ep_match = False
            if target_ep_num is not None:
                for ek in ("episode", "episodeNumber", "episodeNo", "episode_num", "ep", "index"):
                    val_e = obj.get(ek)
                    if str(val_e).isdigit() and int(val_e) == target_ep_num:
                        ep_match = True
                        break
            target_bucket = matched_ep_urls if ep_match else found_urls
            for k, v in obj.items():
                kl = str(k).lower()
                if kl in ("playaddr", "downloadaddr", "play_addr", "download_addr"):
                    if _valid_tt_stream(v):
                        target_bucket.append(v)
                    elif isinstance(v, dict):
                        for uk in ("UrlList", "url_list", "urlList", "src"):
                            uv = v.get(uk)
                            if isinstance(uv, list):
                                for u_item in uv:
                                    if _valid_tt_stream(u_item):
                                        target_bucket.append(u_item)
                            elif _valid_tt_stream(uv):
                                target_bucket.append(uv)
                else:
                    _cari_di_objek(v, target_bucket if ep_match else found_urls, matched_ep_urls)
        elif isinstance(obj, list):
            for it in obj:
                _cari_di_objek(it, found_urls, matched_ep_urls)

    try:
        with tempfile.TemporaryDirectory(prefix="wdb_ttsd_") as tmp_d:
            subprocess.run(
                probe_cmd, cwd=tmp_d, env=env_subprocess_bersih(),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=18,
                creationflags=flag_proses_tersembunyi()
            )
            html_content = ""
            for fn in os.listdir(tmp_d):
                if fn.endswith(".dump"):
                    with open(os.path.join(tmp_d, fn), "r", errors="ignore") as f:
                        html_content = f.read()
                    if html_content:
                        break

            if not html_content:
                return ""

            found_urls = []
            matched_ep_urls = []
            for script_id in ("__UNIVERSAL_DATA_FOR_REHYDRATION__", "SIGI_STATE"):
                m_sc = re.search(
                    r'<script[^>]+id=["\']' + script_id + r'["\'][^>]*>(.*?)</script>',
                    html_content, re.DOTALL | re.IGNORECASE
                )
                if m_sc:
                    try:
                        parsed = json.loads(m_sc.group(1))
                        _cari_di_objek(parsed, found_urls, matched_ep_urls)
                    except Exception:
                        pass

            if matched_ep_urls:
                return matched_ep_urls[0]
            if found_urls:
                return found_urls[0]

            # Fallback regex langsung pada teks HTML yang telah di-unescape
            html_unesc = html_content.replace("\\u002F", "/").replace("\\u0026", "&").replace("\\/", "/")
            m_raw = re.search(r'(https://[^"\'\\s<>]+?(?:/video/tos/|mime_type=video_)[^"\'\\s<>]+)', html_unesc)
            if m_raw:
                return m_raw.group(1)
    except Exception:
        pass
    return ""


def _deteksi_tahap_persiapan(b_clean, is_id=False):
    """Mendeteksi tahap persiapan yt-dlp (cookies, webpage, API player, JS challenge, format)"""
    low = (b_clean or "").lower()
    if not low or "[download]" in low or low.startswith("[#"):
        return None

    if "extracting cookies from" in low:
        return (
            ("Membaca cookies...", "Membaca cookies browser...")
            if is_id else
            ("Reading cookies...", "Reading browser cookies...")
        )
    if "extracted" in low and "cookies from" in low:
        return (
            ("Cookies siap...", "Cookies dimuat, menghubungi server...")
            if is_id else
            ("Cookies loaded...", "Cookies loaded, contacting server...")
        )
    if any(k in low for k in ("solving js", "js challenge", "nsig", "downloading player ")):
        return (
            ("Verifikasi JS...", "Memecahkan signature JS YouTube...")
            if is_id else
            ("Solving JS...", "Solving YouTube JS challenge...")
        )
    if "downloading webpage" in low:
        if "[generic]" in low:
            return (
                ("Cek halaman...", "Mengambil info berkas dari halaman...")
                if is_id else
                ("Fetching page...", "Fetching file info from webpage...")
            )
        return (
            ("Ambil halaman...", "Mengambil halaman & metadata...")
            if is_id else
            ("Fetching page...", "Fetching webpage & metadata...")
        )
    if "downloading" in low and any(k in low for k in (
        "api json", "client config", "m3u8 information", "mpd",
        "initial data", "tv ", "android ", "ios ", "web ", "visionos"
    )):
        return (
            ("Ambil info stream...", "Mengambil info API & daftar stream...")
            if is_id else
            ("Fetching stream...", "Fetching player API & stream info...")
        )
    if "[info]" in low and "format" in low:
        return (
            ("Memilih format...", "Memilih kualitas terbaik & menyiapkan stream...")
            if is_id else
            ("Selecting format...", "Selecting best quality & preparing stream...")
        )
    if "extracting url:" in low:
        return (
            ("Analisis URL...", "Menganalisis tautan target...")
            if is_id else
            ("Analyzing URL...", "Analyzing target URL...")
        )
    return None


def jalankan_tugas_unduhan(item_id, cmd, target_dir, target_url, is_auto_folder, active_tasks, task_data, cb, cookie_retry_done=False):
    """Mesin utama penjalan subprocess unduhan & pembaca log"""
    t_entry = task_data.setdefault(item_id, {'error': ''})
    is_id = cb['get_is_id']()
    nama_file_final = bersihkan_ikon_nama(cb['get_initial_name'](item_id))
    t_entry['error'] = ""
    is_m3u8_task = any(c in target_url.lower() for c in ['.m3u8', '.mpd', '.ts', '.m4s', 'master.txt'])
    total_frags = 0
    done_frags = 0
    sedang_menyatukan = [False]
    max_pct_reached = [0.0]
    max_induk_disk = [0]
    last_disk_scan_t = [0.0]
    dest_count = [0]
    is_fallback_handoff = [False]
    last_prep_label = [""]

    parts_dir = dapatkan_folder_part(target_dir)
    is_aria2_pure = bool(cmd and os.path.basename(cmd[0]).lower().startswith("aria2"))
    aria2_completed_path = ""

    is_audio_only_cmd = (not is_aria2_pure) and ('-x' in cmd or '--extract-audio' in cmd)
    is_video_merge_cmd = (not is_aria2_pure) and ('--merge-output-format' in cmd or is_m3u8_task)
    if is_audio_only_cmd:
        stream_stage = ["Audio"]
    elif is_video_merge_cmd or any(nama_file_final.lower().endswith(x) for x in ('.mp4', '.mkv', '.webm', '.avi', '.ts')):
        stream_stage = ["Video"]
    elif any(nama_file_final.lower().endswith(x) for x in ('.mp3', '.m4a', '.flac', '.wav', '.opus')):
        stream_stage = ["Audio"]
    else:
        stream_stage = [""]

    def _teks_tahap_unduh():
        id_now = cb['get_is_id']()
        st = stream_stage[0]
        if st == "Video":
            return ("Mengunduh (Video)" if id_now else "Downloading (Video)"), ("Mengunduh Video..." if id_now else "Downloading Video...")
        elif st == "Audio":
            return ("Mengunduh (Audio)" if id_now else "Downloading (Audio)"), ("Mengunduh Audio..." if id_now else "Downloading Audio...")
        return ("Mengunduh" if id_now else "Downloading"), ("Mengunduh..." if id_now else "Downloading...")

    try:
        os.makedirs(target_dir, exist_ok=True)
        os.makedirs(parts_dir, exist_ok=True)

        # Jika URL yang masuk masih berupa halaman tiktok.com/shortdrama/, ekstrak stream video aslinya dulu
        if "tiktok.com/shortdrama/" in target_url.lower():
            if 'set_prep_stage' in cb:
                id_tt = cb['get_is_id']()
                cb['ui_call'](lambda: cb['set_prep_stage'](
                    item_id,
                    "Ekstrak episode..." if id_tt else "Extracting episode...",
                    "Mengekstrak aliran video TikTok ShortDrama..." if id_tt else "Extracting TikTok ShortDrama stream..."
                ))
            cb['ui_call'](lambda: cb['append_log']("\n🔍 [WDB TikTok ShortDrama] Mengekstrak aliran video dari halaman episode...\n"))
            resolved_tt = _ekstrak_stream_tiktok_shortdrama(target_url, cmd)
            if resolved_tt:
                cmd_baru = []
                skip_n = False
                for a in cmd:
                    if skip_n:
                        skip_n = False
                        continue
                    if a in ('--downloader', '--downloader-args'):
                        skip_n = True
                        continue
                    cmd_baru.append(a)
                if '--impersonate' not in cmd_baru:
                    cmd_baru[1:1] = ['--impersonate', 'chrome']
                if '--referer' not in cmd_baru:
                    cmd_baru[1:1] = ['--referer', 'https://www.tiktok.com/']
                cmd_baru[-1] = resolved_tt
                cmd = cmd_baru
                target_url = resolved_tt
                t_entry['cmd'] = cmd
                cb['ui_call'](lambda: cb['append_log']("✅ [WDB TikTok ShortDrama] Aliran video ditemukan! Memulai unduhan...\n"))
            else:
                cb['ui_call'](lambda: cb['append_log'](
                    "💡 [Tips TikTok ShortDrama] Halaman ini memuat video lewat JavaScript dinamis.\n"
                    "   Putar episodenya di browser lalu klik tombol mengambang WDB agar stream videonya tertangkap langsung.\n"
                ))

        # Perbaiki otomatis cmd[0] dari riwayat lama jika menunjuk ke path mesin lama/mount AppImage lama
        if cmd and os.path.sep in cmd[0] and not os.path.isfile(cmd[0]):
            bn_cmd = os.path.basename(cmd[0]).lower()
            if "yt-dlp" in bn_cmd:
                cmd = [cari_biner("yt-dlp", ("/usr/local/bin/yt-dlp",))] + list(cmd[1:])
                t_entry['cmd'] = cmd
            elif "aria2" in bn_cmd:
                cmd = [cari_biner("aria2c")] + list(cmd[1:])
                t_entry['cmd'] = cmd

        p = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, universal_newlines=True,
            env=env_subprocess_bersih(), **kwargs_popen_latar()
        )
        active_tasks[item_id] = {
            "process": p, "paused": False, "canceled": False,
            "assembling": False, "stream_type": stream_stage[0]
        }
        if 'set_prep_stage' in cb:
            id_init = cb['get_is_id']()
            if is_aria2_pure:
                p_short = "Menghubungkan..." if id_init else "Connecting..."
                p_long = "Menghubungkan ke server..." if id_init else "Connecting to server..."
            elif is_video_merge_cmd or is_audio_only_cmd:
                p_short = "Menyiapkan..." if id_init else "Preparing..."
                p_long = "Menyiapkan ekstraksi media..." if id_init else "Preparing media extraction..."
            else:
                p_short = "Menyiapkan..." if id_init else "Preparing..."
                p_long = "Menyiapkan koneksi unduhan..." if id_init else "Preparing download connection..."
            last_prep_label[0] = p_short
            cb['ui_call'](lambda s1=p_short, s2=p_long: cb['set_prep_stage'](item_id, s1, s2))
        else:
            cb['ui_call'](lambda: cb['set_tree_col'](item_id, 4, _teks_tahap_unduh()[0]))

        def _kunci_mode_menyatukan():
            sedang_menyatukan[0] = True
            max_pct_reached[0] = 100.0
            if item_id in active_tasks:
                active_tasks[item_id]['assembling'] = True
            cb['kunci_mode_menyatukan'](item_id)

        for baris in p.stdout:
            b_clean = baris.strip()
            if any(k in b_clean for k in (
                "ERROR:", "[ERROR]", "Exception:", "(ERR)",
                "HTTP Error", "The response status is not successful",
                "errorCode=", "No space left on device"
            )):
                t_entry['error'] += b_clean + "\n"

            if dest_count[0] == 0 and not sedang_menyatukan[0] and 'set_prep_stage' in cb:
                prep_info = _deteksi_tahap_persiapan(b_clean, is_id=cb['get_is_id']())
                if prep_info and prep_info[0] != last_prep_label[0]:
                    last_prep_label[0] = prep_info[0]
                    ps_short, ps_long = prep_info
                    cb['ui_call'](lambda s1=ps_short, s2=ps_long: cb['set_prep_stage'](item_id, s1, s2))

            if any(k in b_clean for k in ("[hlsnative]", "[dashsegments]", ".part-Frag", "(frag ")):
                is_m3u8_task = True
                if not is_audio_only_cmd:
                    stream_stage[0] = "Video"
                m_tf = re.search(r'Total fragments:\s*(\d+)', b_clean)
                if m_tf:
                    total_frags = int(m_tf.group(1))

            if "[download] Destination:" in b_clean:
                dest_count[0] += 1
                max_pct_reached[0] = 0.0
                try:
                    full_path = b_clean.split("Destination:")[1].strip()
                    nama_file_final = os.path.basename(full_path)
                    ext_now = os.path.splitext(nama_file_final)[1].lower()
                    if is_audio_only_cmd or ext_now in ('.m4a', '.mp3', '.opus', '.flac', '.wav', '.aac', '.ogg') or (dest_count[0] >= 2 and is_video_merge_cmd):
                        stream_stage[0] = "Audio"
                    elif ext_now in ('.mp4', '.mkv', '.webm', '.ts', '.avi', '.mov') or is_video_merge_cmd:
                        stream_stage[0] = "Video"
                    if item_id in active_tasks:
                        active_tasks[item_id]['stream_type'] = stream_stage[0]
                    lbl_s, lbl_p = _teks_tahap_unduh()
                    cb['ui_call'](lambda fn=nama_file_final, ls=lbl_s, lp=lbl_p: cb['reset_stream_ui'](item_id, fn, ls, lp))
                except Exception:
                    pass

            elif "[Merger] Merging formats into" in b_clean:
                sedang_menyatukan[0] = True
                if item_id in active_tasks:
                    active_tasks[item_id]['assembling'] = True
                try:
                    if 'into "' in b_clean.lower():
                        full_path = re.split(r'into "', b_clean, flags=re.IGNORECASE)[1].split('"')[0]
                    else:
                        full_path = re.split(r'into ', b_clean, flags=re.IGNORECASE)[1].strip()
                    nama_file_final = os.path.basename(full_path)
                    cb['ui_call'](lambda fn=nama_file_final: [
                        cb['set_tree_col'](item_id, 0, beri_ikon_nama(fn)),
                        cb['update_judul_popup'](item_id, fn),
                        _kunci_mode_menyatukan()
                    ])
                except Exception:
                    cb['ui_call'](_kunci_mode_menyatukan)

            elif "[Fixup" in b_clean and "Fixing" in b_clean:
                sedang_menyatukan[0] = True
                if item_id in active_tasks:
                    active_tasks[item_id]['assembling'] = True
                try:
                    if '"' in b_clean:
                        full_path = b_clean.split('Fixing')[1].split('"')[1]
                    else:
                        full_path = b_clean.split('Fixing')[1].strip()
                    nama_file_final = os.path.basename(full_path)
                    cb['ui_call'](lambda fn=nama_file_final: [
                        cb['set_tree_col'](item_id, 0, beri_ikon_nama(fn)),
                        cb['update_judul_popup'](item_id, fn),
                        _kunci_mode_menyatukan()
                    ])
                except Exception:
                    cb['ui_call'](_kunci_mode_menyatukan)

            elif "[MoveFiles] Moving file" in b_clean:
                sedang_menyatukan[0] = True
                if item_id in active_tasks:
                    active_tasks[item_id]['assembling'] = True
                try:
                    m_mv = re.search(r'\bto\s+"([^"]+)"', b_clean)
                    if m_mv:
                        nama_file_final = os.path.basename(m_mv.group(1))
                        cb['ui_call'](lambda fn=nama_file_final: [
                            cb['set_tree_col'](item_id, 0, beri_ikon_nama(fn)),
                            cb['update_judul_popup'](item_id, fn),
                            _kunci_mode_menyatukan()
                        ])
                    else:
                        cb['ui_call'](_kunci_mode_menyatukan)
                except Exception:
                    cb['ui_call'](_kunci_mode_menyatukan)

            elif any(tag in b_clean for tag in ("[ExtractAudio]", "[ModifyChapters]", "[EmbedThumbnail]", "[Metadata]", "Deleting original file")):
                sedang_menyatukan[0] = True
                if item_id in active_tasks:
                    active_tasks[item_id]['assembling'] = True
                cb['ui_call'](_kunci_mode_menyatukan)

            speed_str = ""
            size_str = ""
            prog_str = ""

            if "Download complete:" in b_clean and ".part-Frag" not in b_clean:
                cand_done = b_clean.split("Download complete:", 1)[1].strip()
                if cand_done:
                    aria2_completed_path = cand_done
                    nama_file_final = os.path.basename(cand_done)
                    cb['ui_call'](lambda fn=nama_file_final: [
                        cb['set_tree_col'](item_id, 0, beri_ikon_nama(fn)),
                        cb['update_judul_popup'](item_id, fn)
                    ])

            if "Download complete:" in b_clean and ".part-Frag" in b_clean:
                done_frags += 1
                if total_frags == 0:
                    try:
                        for scan_d in (parts_dir, target_dir):
                            if not os.path.isdir(scan_d):
                                continue
                            for fname in os.listdir(scan_d):
                                if fname.endswith(".frag.urls"):
                                    with open(os.path.join(scan_d, fname), "r", errors="ignore") as uf:
                                        total_frags = sum(1 for line in uf if line.startswith("http"))
                                    break
                            if total_frags > 0:
                                break
                    except Exception:
                        pass
                if total_frags > 0:
                    pct_f = min(100.0, (done_frags / total_frags) * 100.0)
                    prog_str = f"{pct_f:.1f}%"
                    size_str = f"Frag {done_frags}/{total_frags}"
                    if done_frags >= total_frags:
                        sedang_menyatukan[0] = True
                        if item_id in active_tasks:
                            active_tasks[item_id]['assembling'] = True
                        cb['ui_call'](_kunci_mode_menyatukan)

            elif "[download]" in b_clean and "%" in b_clean:
                match_yt_spd = re.search(r'at\s+([0-9.]+[A-Za-z]+/s)', b_clean)
                if match_yt_spd:
                    speed_str = match_yt_spd.group(1)

                now_scan_t = time.monotonic()
                if (now_scan_t - last_disk_scan_t[0]) >= 0.5:
                    last_disk_scan_t[0] = now_scan_t
                    real_induk_sz = baca_ukuran_induk_part(target_dir, nama_file_final)
                    if real_induk_sz > max_induk_disk[0]:
                        max_induk_disk[0] = real_induk_sz
                is_approx_size = ("of ~" in b_clean)

                if max_induk_disk[0] > 0 and (is_approx_size or is_m3u8_task or "frag " in b_clean.lower()):
                    size_str = fmt_ukuran_bytes(max_induk_disk[0])
                else:
                    match_yt_size = re.search(r'of\s+([0-9.]+[A-Za-z]+)', b_clean)
                    if match_yt_size:
                        total_size = match_yt_size.group(1)
                        if max_induk_disk[0] > 0:
                            size_str = f"{fmt_ukuran_bytes(max_induk_disk[0])} / {total_size}"
                        else:
                            size_str = total_size

                prog_str = b_clean.split("of")[0].replace("[download]", "").strip()
                m_fr = re.search(r'\(frag\s+(\d+)/(\d+)\)', b_clean)
                if m_fr and int(m_fr.group(1)) >= int(m_fr.group(2)) and "100" in prog_str:
                    sedang_menyatukan[0] = True
                    if item_id in active_tasks:
                        active_tasks[item_id]['assembling'] = True
                    cb['ui_call'](_kunci_mode_menyatukan)

            elif b_clean.startswith("[#"):
                match_ar_spd = re.search(r'DL:([0-9.]+[A-Za-z]+)', b_clean)
                if match_ar_spd:
                    speed_str = match_ar_spd.group(1) + "/s"

                if not is_m3u8_task:
                    match_ar_size = re.search(r'\s([0-9.]+[A-Za-z]+)/([0-9.]+[A-Za-z]+)\(', b_clean)
                    if match_ar_size:
                        size_str = f"{match_ar_size.group(1)} / {match_ar_size.group(2)}"

                    match_ar_pct = re.search(r'\((\d+)%\)', b_clean)
                    if match_ar_pct:
                        prog_str = match_ar_pct.group(1) + "%"

            if size_str:
                cb['ui_call'](lambda sz=size_str: cb['set_tree_col'](item_id, 2, sz))

            if sedang_menyatukan[0]:
                cb['ui_call'](_kunci_mode_menyatukan)
            else:
                if speed_str:
                    cb['ui_call'](lambda s=speed_str: cb['set_tree_col'](item_id, 3, s))
                pct_num_only = None
                val_f = max_pct_reached[0] / 100.0
                if prog_str and "%" in prog_str:
                    pct_match = re.search(r'([0-9.]+)\s*%', prog_str)
                    if pct_match:
                        try:
                            parsed_pct = float(pct_match.group(1))
                            if parsed_pct > max_pct_reached[0]:
                                max_pct_reached[0] = parsed_pct
                            val_f = max_pct_reached[0] / 100.0
                            pct_num_only = str(int(max_pct_reached[0])) if max_pct_reached[0].is_integer() else str(max_pct_reached[0])
                            cb['ui_call'](lambda p=f"{pct_num_only}%": cb['set_tree_col'](item_id, 1, p))
                        except Exception:
                            pass

                if not sedang_menyatukan[0] and (speed_str or size_str or pct_num_only is not None):
                    lbl_s, lbl_p = _teks_tahap_unduh()
                    cb['ui_call'](lambda pn=pct_num_only, vf=val_f, sp=speed_str, sz=size_str, ls=lbl_s, lp=lbl_p: (
                        cb['update_ui_unduh'](item_id, pn, vf, sp, sz, ls, lp, sedang_menyatukan[0])
                    ))

            if not ("[download]" in b_clean and "%" in b_clean) and not b_clean.startswith("[#"):
                cb['ui_call'](lambda b=baris: cb['append_log'](b))

        p.wait()

        # SMART AUTO-FALLBACK (dukung baik handoff yt-dlp maupun aria2c murni,
        # tetapi lewati jika error permanen seperti 404/410, URL tidak didukung, atau disk penuh)
        err_now = t_entry.get('error', '')
        err_low = err_now.lower()
        is_bot_check_err = any(k in err_low for k in (
            "sign in to confirm", "not a bot", "confirm you’re not a bot", "confirm you're not a bot"
        ))
        is_ssl_verify_err = any(k in err_low for k in (
            "certificate verify failed", "self-signed certificate",
            "unable to get local issuer certificate", "ssl/tls handshake failure"
        ))
        is_permanent_err = (
            is_bot_check_err
            or is_ssl_verify_err
            or "unsupported url:" in err_low
            or "expecting value:" in err_low
            or "status=404" in err_low
            or "status=410" in err_low
            or "http error 404" in err_low
            or "http error 410" in err_low
            or "errorcode=3" in err_low
            or "no space left on device" in err_low
        )
        if is_bot_check_err:
            cb['ui_call'](lambda: cb['append_log'](
                "\n💡 [WDB YouTube] IP saat ini ditandai anti-bot oleh YouTube.\n"
                "   Pilih Cookies -> Brave (atau cookies.txt), atau ganti jalur jaringan (nyalakan/matikan WARP/VPN).\n"
            ))
        elif is_ssl_verify_err:
            cb['ui_call'](lambda: cb['append_log'](
                "\n💡 [WDB TLS] Verifikasi sertifikat SSL/TLS gagal.\n"
                "   Jika situs ini benar-benar tepercaya, aktifkan sementara 'Allow Insecure TLS' di menu Downloads.\n"
            ))
        # AUTO-RETRY 1x DENGAN COOKIES saat gagal karena autentikasi/bot-check dan belum memakai cookies
        _cmd_has_cookies = any(
            (str(a).lower().startswith('--cookies') or str(a).lower().startswith('--load-cookies')
             or str(a) == '--cookies-from-browser')
            for a in (cmd or [])
        )
        _is_auth_or_bot = bool(is_auth_or_bot_error(err_now) or is_bot_check_err)
        if (p.returncode != 0 and _is_auth_or_bot and not cookie_retry_done
                and not _cmd_has_cookies
                and not active_tasks.get(item_id, {}).get('canceled', False)):
            try:
                _src_retry = pilih_sumber_cookies_otomatis(
                    preferensi_terakhir="",
                    browser_hint="",
                    cookies_file=os.path.join(CONFIG_DIR, "cookies.txt"),
                )
            except Exception:
                _src_retry = "None"
            _cmd_retry = _sisipkan_cookies_ke_cmd(cmd, _src_retry) if (_src_retry and _src_retry != "None") else None
            if _cmd_retry:
                t_entry['cmd'] = _cmd_retry
                cb['ui_call'](lambda s=_src_retry: cb['append_log'](
                    "\n🔄 [WDB Auto-Retry Cookies] Unduhan gagal karena autentikasi/bot-check. "
                    "Mencoba ulang 1x dengan cookies: " + str(s) + "\n"
                ))
                return jalankan_tugas_unduhan(
                    item_id, _cmd_retry, target_dir, target_url, is_auto_folder,
                    active_tasks, task_data, cb, cookie_retry_done=True
                )
            else:
                cb['ui_call'](lambda: cb['append_log'](
                    "\n⚠️ [WDB Auto-Retry Cookies] Butuh cookies tapi tidak ada sumber cookies valid. "
                    "Pilih browser atau cookies.txt secara manual.\n"
                ))

        if p.returncode != 0 and not is_permanent_err and not active_tasks.get(item_id, {}).get('canceled', False):
            cmd_fallback = None
            if '--downloader' in cmd:
                cmd_fallback = []
                skip_next = False
                for arg in cmd:
                    if skip_next:
                        skip_next = False
                        continue
                    if arg in ('--downloader', '--downloader-args'):
                        skip_next = True
                        continue
                    cmd_fallback.append(arg)
                if '--impersonate' not in cmd_fallback:
                    cmd_fallback[1:1] = ['--impersonate', 'chrome']
                is_yt_target = ('youtube.com' in target_url.lower() or 'youtu.be' in target_url.lower())
                if is_yt_target and '--http-chunk-size' not in cmd_fallback:
                    cmd_fallback[1:1] = ['--http-chunk-size', '10M']
            elif is_aria2_pure:
                ytdlp_bin = cari_biner("yt-dlp", ("/usr/local/bin/yt-dlp",))
                cmd_fallback = [
                    ytdlp_bin, '--no-overwrites', '--continue', '--newline',
                    '--impersonate', 'chrome',
                    '--socket-timeout', '15', '--retries', 'infinite',
                    '-P', f"home:{target_dir}", '-P', f"temp:{parts_dir}"
                ]
                if '--check-certificate=false' in cmd:
                    cmd_fallback.insert(5, '--no-check-certificates')
                out_name = ""
                for idx_a, a in enumerate(cmd):
                    if a.startswith('--referer='):
                        cmd_fallback.extend(['--referer', a.split('=', 1)[1]])
                    elif a == '-U' and idx_a + 1 < len(cmd):
                        cmd_fallback.extend(['--user-agent', cmd[idx_a + 1]])
                    elif a.startswith('--header='):
                        h_line = a.split('=', 1)[1]
                        h_name = h_line.split(':', 1)[0].strip().lower()
                        if h_name in ('cookie', 'origin', 'authorization') or h_name.startswith('x-'):
                            cmd_fallback.extend(['--add-header', h_line])
                    elif a.startswith('--max-overall-download-limit='):
                        cmd_fallback.extend(['--limit-rate', a.split('=', 1)[1]])
                    elif a.startswith('--load-cookies='):
                        cmd_fallback.extend(['--cookies', a.split('=', 1)[1]])
                    elif a == '-o' and idx_a + 1 < len(cmd):
                        out_name = cmd[idx_a + 1]
                # Hapus stub/sparse file sisa aria2c agar yt-dlp tidak menganggap file sudah selesai atau korup
                if out_name:
                    p_stub = os.path.join(parts_dir, out_name)
                    p_ctrl = p_stub + ".aria2"
                    if os.path.isfile(p_ctrl) or (os.path.isfile(p_stub) and os.path.getsize(p_stub) == 0):
                        for fp in (p_stub, p_ctrl):
                            try:
                                if os.path.isfile(fp):
                                    os.remove(fp)
                            except Exception:
                                pass
                    cmd_fallback.extend(['-o', out_name])
                else:
                    cmd_fallback.extend(['-o', '%(title)s.%(ext)s'])
                cmd_fallback.append(target_url)

            if cmd_fallback:
                t_entry['cmd'] = cmd_fallback
                pesan_fb = "\n⚡ [WDB Smart Fallback] Server menolak multi-koneksi aria2c. Beralih otomatis ke mesin penyamar yt-dlp murni...\n"
                cb['ui_call'](lambda: cb['append_log'](pesan_fb))
                is_fallback_handoff[0] = True
                return jalankan_tugas_unduhan(item_id, cmd_fallback, target_dir, target_url, is_auto_folder, active_tasks, task_data, cb)

        if active_tasks.get(item_id, {}).get('canceled', False):
            cb['ui_call'](lambda: cb['on_canceled'](item_id))
        elif p.returncode == 0:
            # Pindahkan hasil akhir aria2c murni dari .wdb_parts ke folder tujuan tanpa menimpa file lama
            if is_aria2_pure:
                src_move = aria2_completed_path if (aria2_completed_path and os.path.isfile(aria2_completed_path)) else ""
                if not src_move and nama_file_final:
                    cand_p = os.path.join(parts_dir, nama_file_final)
                    if os.path.isfile(cand_p):
                        src_move = cand_p
                if src_move and os.path.abspath(os.path.dirname(src_move)) == os.path.abspath(parts_dir):
                    final_bn = sanitasi_nama_file(os.path.basename(src_move)) or os.path.basename(src_move)
                    dest_move = os.path.join(target_dir, final_bn)
                    if os.path.exists(dest_move):
                        stem_d, ext_d = os.path.splitext(final_bn)
                        idx_dup = 1
                        while os.path.exists(os.path.join(target_dir, f"{stem_d} ({idx_dup}){ext_d}")):
                            idx_dup += 1
                        final_bn = f"{stem_d} ({idx_dup}){ext_d}"
                        dest_move = os.path.join(target_dir, final_bn)
                    try:
                        shutil.move(src_move, dest_move)
                        ctrl_aria2 = src_move + ".aria2"
                        if os.path.isfile(ctrl_aria2):
                            try:
                                os.remove(ctrl_aria2)
                            except OSError as e_ctrl:
                                wdb_log.warning("Gagal menghapus file kontrol %s: %s", ctrl_aria2, e_ctrl)
                        nama_file_final = final_bn
                        cb['ui_call'](lambda fn=final_bn: [
                            cb['set_tree_col'](item_id, 0, beri_ikon_nama(fn)),
                            cb['update_judul_popup'](item_id, fn)
                        ])
                    except Exception as e_mv:
                        wdb_log.exception("Gagal memindahkan hasil aria2c dari %s ke %s", src_move, dest_move)
                        cb['ui_call'](lambda err_m=e_mv: cb['append_log'](
                            f"\n⚠️ [WDB] Gagal memindahkan file dari .wdb_parts: {err_m}\n"
                        ))
            _hapus_folder_part_jika_kosong(target_dir)
            sedang_menyatukan[0] = False
            if item_id in active_tasks:
                active_tasks[item_id]['assembling'] = False
            cb['ui_call'](lambda: cb['on_done'](item_id))
        else:
            t_entry['reloading_limit'] = False
            if not t_entry.get('error'):
                t_entry['error'] = "Unknown Error / Connection Dropped."
            wdb_log.warning("Unduhan gagal (rc=%s, url=%s): %s", p.returncode, target_url, t_entry['error'].strip()[:300])
            # Bersihkan stub 0-byte milik aria2c agar .wdb_parts tidak tertinggal kosong/sampah
            if is_aria2_pure and os.path.isdir(parts_dir):
                out_nm = ""
                for idx_a, a in enumerate(cmd):
                    if a == '-o' and idx_a + 1 < len(cmd):
                        out_nm = cmd[idx_a + 1]
                        break
                if out_nm:
                    p_stub = os.path.join(parts_dir, out_nm)
                    if os.path.isfile(p_stub) and os.path.getsize(p_stub) == 0:
                        for fp in (p_stub, p_stub + ".aria2"):
                            try:
                                if os.path.isfile(fp):
                                    os.remove(fp)
                            except OSError as e_st:
                                wdb_log.warning("Gagal membersihkan stub aria2c %s: %s", fp, e_st)
            _hapus_folder_part_jika_kosong(target_dir)
            if is_auto_folder and os.path.exists(target_dir) and not os.listdir(target_dir):
                shutil.rmtree(target_dir, ignore_errors=True)
            cb['ui_call'](lambda: cb['on_failed'](item_id))
    except Exception as e:
        wdb_log.exception("Kesalahan tak terduga pada tugas unduhan %s (url=%s)", item_id, target_url)
        t_entry['reloading_limit'] = False
        t_entry['error'] = str(e)
        cb['ui_call'](lambda err=e: [cb['on_failed'](item_id), cb['append_log'](f"\nError: {err}\n")])
    finally:
        active_tasks.pop(item_id, None)
        if not is_fallback_handoff[0]:
            cb['ui_call'](cb['on_finally'])


DEFAULT_SOURCE_DIR = ""
TRACKED_SOURCE_FILES = ("wdb-downloader.py", "wdb_engine.py", "wdb_server.py", "icon.png")


def deteksi_folder_sumber_wdb(saved_dir=""):
    """Mencari folder kode sumber WDB yang berisi wdb-downloader.py, wdb_engine.py, dan wdb_server.py"""
    kandidat = []
    if saved_dir:
        kandidat.append(saved_dir.strip())
    if not getattr(sys, "frozen", False) and "__compiled__" not in globals():
        kandidat.append(os.path.dirname(os.path.abspath(__file__)))
    kandidat.extend([
        DEFAULT_SOURCE_DIR,
        os.path.expanduser("~/wdbdownloader"),
        os.path.expanduser("~/Documents/wdbdownloader"),
    ])
    for d in kandidat:
        if not d or not os.path.isdir(d):
            continue
        if (
            os.path.isfile(os.path.join(d, "wdb-downloader.py"))
            and os.path.isfile(os.path.join(d, "wdb_engine.py"))
            and os.path.isfile(os.path.join(d, "wdb_server.py"))
        ):
            return os.path.abspath(d)
    return saved_dir.strip() if saved_dir else ""


def deteksi_target_instalasi_wdb():
    """Menentukan path binary WDB Nuitka terpasang (/opt/wdb-downloader/wdb-downloader)"""
    if IS_WINDOWS:
        if getattr(sys, "frozen", False) or ("__compiled__" in globals()):
            return os.path.realpath(sys.executable)
        return os.path.abspath(__file__)
    is_compiled = getattr(sys, "frozen", False) or ("__compiled__" in globals())
    if is_compiled:
        try:
            real_exe = os.path.realpath("/proc/self/exe")
            if os.path.isfile(real_exe) and not os.path.basename(real_exe).lower().startswith("python"):
                return real_exe
        except Exception:
            pass
        if sys.argv and sys.argv[0]:
            real_arg0 = os.path.realpath(sys.argv[0])
            if os.path.isfile(real_arg0) and not real_arg0.lower().endswith(".py"):
                return real_arg0

    for cand in (
        "/opt/wdb-downloader/wdb-downloader",
        "/usr/local/bin/wdb-downloader",
        os.path.expanduser("~/.local/bin/wdb-downloader"),
    ):
        if os.path.exists(cand):
            return os.path.realpath(cand)
    return "/opt/wdb-downloader/wdb-downloader"


def _sha256_file(path_f):
    h = hashlib.sha256()
    with open(path_f, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def hitung_sidik_jari_sumber_wdb(source_dir):
    """Menghitung hash SHA-256 & mtime seluruh berkas sumber WDB yang dikompilasi"""
    src = deteksi_folder_sumber_wdb(source_dir)
    if not src or not os.path.isdir(src):
        return None
    files_hash = {}
    files_mtime = {}
    for fn in TRACKED_SOURCE_FILES:
        fp = os.path.join(src, fn)
        if os.path.isfile(fp):
            try:
                files_hash[fn] = _sha256_file(fp)
                files_mtime[fn] = os.path.getmtime(fp)
            except Exception:
                pass
    if not files_hash:
        return None
    return {
        "source_dir": src,
        "files": files_hash,
        "mtimes": files_mtime,
    }


def simpan_sidik_jari_terpasang(source_dir, target_exe, snap=None):
    """Menyimpan sidik jari SHA-256 kode sumber yang cocok dengan biner terpasang saat ini"""
    try:
        if snap is None:
            snap = hitung_sidik_jari_sumber_wdb(source_dir)
        if not snap or not target_exe or not os.path.isfile(target_exe):
            return
        st_bin = os.stat(target_exe)
        payload = {
            "source_dir": snap["source_dir"],
            "target_exe": os.path.realpath(target_exe),
            "bin_mtime": st_bin.st_mtime,
            "bin_size": st_bin.st_size,
            "files": snap["files"],
        }
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp_p = BUILD_FINGERPRINT_FILE + ".tmp"
        with open(tmp_p, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        os.replace(tmp_p, BUILD_FINGERPRINT_FILE)
    except Exception:
        pass


def cek_perubahan_kode_wdb(source_dir):
    """
    Mendeteksi apakah ada perubahan pada berkas kode sumber WDB dibandingkan biner terpasang.
    - Jika biner baru dipasang manual lewat ./build.sh && sudo ./install.sh dan lebih baru dari kode sumber,
      otomatis mencatat baseline SHA-256 agar tombol Update tetap nonaktif.
    - Jika ada satu baris pun berubah pada file sumber (SHA-256 berbeda), has_changes=True.
    """
    target_exe = deteksi_target_instalasi_wdb()
    if IS_WINDOWS:
        return {
            "has_changes": False,
            "changed_files": [],
            "reason": "windows_manual",
            "source_dir": "",
            "target_exe": target_exe,
        }
    if IS_APPIMAGE:
        return {
            "has_changes": False,
            "changed_files": [],
            "reason": "appimage",
            "source_dir": "",
            "target_exe": target_exe,
        }
    src = deteksi_folder_sumber_wdb(source_dir)
    if not src:
        return {
            "has_changes": False,
            "changed_files": [],
            "reason": "no_source",
            "source_dir": "",
            "target_exe": target_exe,
        }

    snap = hitung_sidik_jari_sumber_wdb(src)
    if not snap:
        return {
            "has_changes": False,
            "changed_files": [],
            "reason": "no_source",
            "source_dir": src,
            "target_exe": target_exe,
        }

    if not target_exe or not os.path.isfile(target_exe):
        return {
            "has_changes": True,
            "changed_files": ["(Belum terpasang)"],
            "reason": "not_installed",
            "source_dir": src,
            "target_exe": target_exe,
        }

    real_target = os.path.realpath(target_exe)
    try:
        st_bin = os.stat(real_target)
        bin_mtime = st_bin.st_mtime
        bin_size = st_bin.st_size
    except Exception:
        return {
            "has_changes": False,
            "changed_files": [],
            "reason": "error",
            "source_dir": src,
            "target_exe": real_target,
        }

    saved = None
    if os.path.isfile(BUILD_FINGERPRINT_FILE):
        try:
            with open(BUILD_FINGERPRINT_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
        except Exception:
            saved = None

    baseline_cocok = (
        isinstance(saved, dict)
        and saved.get("source_dir") == src
        and saved.get("target_exe") == real_target
        and saved.get("bin_size") == bin_size
        and abs(float(saved.get("bin_mtime", 0)) - bin_mtime) < 1.5
        and isinstance(saved.get("files"), dict)
    )

    if baseline_cocok:
        saved_files = saved["files"]
        changed = [
            fn for fn, digest in snap["files"].items()
            if saved_files.get(fn) != digest
        ]
        if changed:
            return {
                "has_changes": True,
                "changed_files": changed,
                "reason": "modified",
                "source_dir": src,
                "target_exe": real_target,
            }
        return {
            "has_changes": False,
            "changed_files": [],
            "reason": "up_to_date",
            "source_dir": src,
            "target_exe": real_target,
        }

    # Baseline belum ada atau biner baru saja diperbarui manual lewat install.sh:
    # Cek apakah ada file sumber yang lebih baru daripada biner terpasang
    newer_files = [
        fn for fn, mt in snap["mtimes"].items()
        if mt > (bin_mtime + 2.0)
    ]
    if newer_files:
        return {
            "has_changes": True,
            "changed_files": newer_files,
            "reason": "modified",
            "source_dir": src,
            "target_exe": real_target,
        }

    simpan_sidik_jari_terpasang(src, real_target, snap)
    return {
        "has_changes": False,
        "changed_files": [],
        "reason": "up_to_date",
        "source_dir": src,
        "target_exe": real_target,
    }


def _cari_python_nuitka(source_dir):
    """Mencari interpreter Python di venv_build (prioritas utama) atau venv lain yang memiliki Nuitka"""
    for venv_name in ("venv_build", ".venv", "venv", "env"):
        py_v = os.path.join(source_dir, venv_name, "bin", "python3")
        if os.path.isfile(py_v) and os.access(py_v, os.X_OK):
            chk = subprocess.run(
                [py_v, "-c", "import nuitka, customtkinter, PIL"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            if chk.returncode == 0:
                return py_v

    sys_py = shutil.which("python3")
    if sys_py:
        chk = subprocess.run(
            [sys_py, "-c", "import nuitka, customtkinter, PIL"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        if chk.returncode == 0:
            return sys_py
    return ""


def jalankan_build_install_restart(source_dir, log_fn, on_restart_ready, on_done_err, is_id=True):
    """
    Mengompilasi ulang WDB menggunakan Nuitka (venv_build / build.sh),
    memasang hasil dist/wdb-downloader ke /opt/wdb-downloader (persis install.sh),
    lalu merestart aplikasi secara otomatis.
    """
    if IS_WINDOWS:
        on_done_err(
            False,
            "Build & install otomatis hanya tersedia di Linux. Di Windows, jalankan windows\\build_windows.bat lalu installer-nya."
            if is_id else
            "Automatic build & install is Linux-only. On Windows, run windows\\build_windows.bat and then its installer."
        )
        return
    try:
        src = deteksi_folder_sumber_wdb(source_dir)
        if not src:
            on_done_err(
                False,
                "Folder kode sumber WDB tidak ditemukan. Silakan atur lewat menu Tugas -> Atur Folder Kode Sumber."
                if is_id else
                "WDB source code folder not found. Please set it via Tasks -> Set Source Code Folder."
            )
            return

        snap_sebelum_build = hitung_sidik_jari_sumber_wdb(src)
        env_clean = env_subprocess_bersih()
        target_exe = deteksi_target_instalasi_wdb()
        target_dir = os.path.dirname(target_exe)

        missing_tools = [t for t in ("gcc", "patchelf", "ccache") if not shutil.which(t)]
        if missing_tools:
            on_done_err(
                False,
                f"Paket kompilator belum lengkap ({', '.join(missing_tools)}). Jalankan sudo ./install.sh sekali untuk memasangnya."
                if is_id else
                f"Missing compiler tools ({', '.join(missing_tools)}). Run sudo ./install.sh once to install them."
            )
            return

        log_fn(f"\n🔨 [1/3] Mengompilasi ulang WDB (Nuitka + Ccache) dari:\n    {src}\n")

        build_sh = os.path.join(src, "build.sh")
        py_nuitka = _cari_python_nuitka(src)

        if py_nuitka:
            for old_p in (
                os.path.join(src, "build"),
                os.path.join(src, "dist"),
                os.path.join(src, "wdb-downloader.spec"),
            ):
                if os.path.isdir(old_p):
                    shutil.rmtree(old_p, ignore_errors=True)
                elif os.path.isfile(old_p):
                    try:
                        os.remove(old_p)
                    except Exception:
                        pass

            jobs = str(os.cpu_count() or 4)
            build_cmd = [
                py_nuitka, "-m", "nuitka",
                "--standalone",
                "--enable-plugin=tk-inter",
                "--include-module=wdb_engine",
                "--include-module=wdb_server",
                "--include-data-files=icon.png=icon.png",
                "--lto=no",
                f"--jobs={jobs}",
                "--output-dir=dist",
                "--output-filename=wdb-downloader",
                "wdb-downloader.py"
            ]
        elif os.path.isfile(build_sh):
            log_fn("⚙️ Menjalankan build.sh untuk menyiapkan venv_build otomatis...\n")
            build_cmd = ["bash", build_sh]
        else:
            on_done_err(
                False,
                "venv_build dengan Nuitka maupun build.sh tidak ditemukan di folder sumber."
                if is_id else
                "Neither venv_build with Nuitka nor build.sh was found in the source folder."
            )
            return

        proc = subprocess.Popen(
            build_cmd, cwd=src, env=env_clean,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, universal_newlines=True
        )
        for line in proc.stdout:
            log_fn(line)
        proc.wait()

        if proc.returncode != 0:
            on_done_err(
                False,
                "Proses kompilasi Nuitka gagal (lihat log terminal di atas). Aplikasi lama tetap berjalan aman."
                if is_id else
                "Nuitka compilation failed (see terminal log above). Existing application remains untouched."
            )
            return

        dist_nuitka_raw = os.path.join(src, "dist", "wdb-downloader.dist")
        dist_ready_dir = os.path.join(src, "dist", "wdb-downloader")
        if os.path.isdir(dist_nuitka_raw):
            if os.path.exists(dist_ready_dir):
                shutil.rmtree(dist_ready_dir, ignore_errors=True)
            os.rename(dist_nuitka_raw, dist_ready_dir)

        for tmp_clean in (os.path.join(src, "build"), os.path.join(src, "dist", "wdb-downloader.build")):
            if os.path.isdir(tmp_clean):
                shutil.rmtree(tmp_clean, ignore_errors=True)

        built_bin = os.path.join(dist_ready_dir, "wdb-downloader")
        if not os.path.isfile(built_bin):
            on_done_err(
                False,
                f"Hasil kompilasi tidak ditemukan di {built_bin}."
                if is_id else
                f"Compiled binary not found at {built_bin}."
            )
            return

        icon_src = os.path.join(src, "icon.png")
        log_fn(f"\n📦 [2/3] Memasang pembaruan Nuitka ke:\n    {target_dir}\n")

        needs_root = (
            not os.path.isdir(target_dir)
            or not os.access(target_dir, os.W_OK)
            or (os.path.exists(target_exe) and not os.access(target_exe, os.W_OK))
        )

        if not needs_root:
            if os.path.isdir(target_dir):
                shutil.rmtree(target_dir)
            shutil.copytree(dist_ready_dir, target_dir)
            os.chmod(target_exe, 0o755)
        else:
            fd, sh_path = tempfile.mkstemp(prefix="wdb_install_", suffix=".sh")
            try:
                q_target_dir = shlex.quote(target_dir)
                q_target_parent = shlex.quote(os.path.dirname(target_dir))
                q_dist_dir = shlex.quote(dist_ready_dir)
                q_target_exe = shlex.quote(target_exe)
                q_icon_src = shlex.quote(icon_src)
                with os.fdopen(fd, "w", encoding="utf-8") as sf:
                    sf.write("#!/usr/bin/env bash\nset -e\n")
                    sf.write(f"mkdir -p {q_target_parent}\n")
                    sf.write(f"rm -rf {q_target_dir}\n")
                    sf.write(f"cp -r {q_dist_dir} {q_target_dir}\n")
                    sf.write(f"chmod -R 755 {q_target_dir}\n")
                    sf.write(f"chmod +x {q_target_exe}\n")
                    if target_dir == "/opt/wdb-downloader":
                        sf.write("rm -f /usr/local/bin/wdb-downloader\n")
                        sf.write("ln -s /opt/wdb-downloader/wdb-downloader /usr/local/bin/wdb-downloader\n")
                    if os.path.isfile(icon_src) and os.path.isdir("/usr/share/pixmaps"):
                        sf.write(f"cp -f {q_icon_src} /usr/share/pixmaps/wdb-downloader.png\n")
                os.chmod(sh_path, 0o755)

                elev_bin = shutil.which("pkexec") or shutil.which("sudo")
                if not elev_bin:
                    on_done_err(False, "pkexec/sudo tidak ditemukan untuk menulis ke /opt/wdb-downloader.")
                    return

                res_inst = subprocess.run(
                    [elev_bin, "bash", sh_path],
                    env=env_clean, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
                )
                if res_inst.returncode != 0:
                    if res_inst.stdout:
                        log_fn(res_inst.stdout + "\n")
                    on_done_err(
                        False,
                        "Instalasi dibatalkan atau autentikasi gagal."
                        if is_id else
                        "Installation canceled or authentication failed."
                    )
                    return
            finally:
                try:
                    os.remove(sh_path)
                except Exception:
                    pass

        simpan_sidik_jari_terpasang(src, target_exe, snap_sebelum_build)
        log_fn("\n🚀 [3/3] Pembaruan terpasang di /opt/wdb-downloader! Merestart WDB...\n")
        on_restart_ready([target_exe])
    except Exception as e:
        wdb_log.exception("Gagal menjalankan build/install/restart WDB")
        on_done_err(False, str(e))


def _ambil_sha256_dari_sums(sums_text, asset_name):
    """Mengekstrak hash SHA-256 (64 karakter hex) untuk asset_name dari berkas SHA2-256SUMS"""
    target_bn = os.path.basename(str(asset_name or "")).strip()
    if not sums_text or not target_bn:
        return ""
    for line in str(sums_text).splitlines():
        parts = line.strip().split()
        if len(parts) >= 2:
            digest = parts[0].strip().lower()
            fname = parts[-1].lstrip("*").strip()
            if fname == target_bn and re.fullmatch(r"[0-9a-f]{64}", digest):
                return digest
    return ""


def _update_ytdlp_tanpa_api(real_yt, env_clean, log_fn, is_id=True, cur_ver_bin=None):
    """
    Fallback pembaruan yt-dlp saat api.github.com terkena 403 rate limit:
    Membaca versi terbaru dari redirect halaman web releases/latest lalu mengunduh biner langsung.
    """
    import urllib.request

    target_bin = os.path.realpath(real_yt)
    if not os.path.isfile(target_bin):
        nama_bin = os.path.basename(target_bin).lower()
        izin_target = (
            (IS_WINDOWS and nama_bin == "yt-dlp.exe")
            or (not IS_WINDOWS and nama_bin == "yt-dlp")
        )
        if not izin_target:
            return False, (
                f"Biner yt-dlp tidak ditemukan di {target_bin}."
                if is_id else f"yt-dlp binary not found at {target_bin}."
            )
        try:
            os.makedirs(os.path.dirname(target_bin) or ".", exist_ok=True)
        except Exception:
            pass
        head = b""
    else:
        # Deteksi jenis biner terpasang (ELF standalone vs zipapp Python) agar tidak merusak instalasi apt/pip
        try:
            with open(target_bin, "rb") as f:
                head = f.read(512)
        except Exception as e:
            return False, str(e)

    if IS_WINDOWS:
        asset_name = "yt-dlp.exe"
    elif head.startswith(b"\x7fELF") or not head:
        mach = os.uname().machine.lower()
        asset_name = "yt-dlp_linux_aarch64" if mach in ("aarch64", "arm64") else "yt-dlp_linux"
    elif head.startswith(b"#!") and b"PK\x03\x04" in head:
        asset_name = "yt-dlp"
    else:
        return False, (
            "yt-dlp terpasang lewat manajer paket (apt/pip). Perbarui lewat terminal (pip/apt) atau coba lagi saat IP tidak terkena limit GitHub."
            if is_id else
            "yt-dlp is managed by a package manager (apt/pip). Update via terminal or retry when GitHub API rate limit clears."
        )

    log_fn("⚡ [WDB Fallback] GitHub API terkena rate limit. Memeriksa versi langsung lewat halaman rilis...\n")

    cur_ver = ""
    cur_ver_path = ""
    if os.path.isfile(target_bin):
        cur_ver_path = target_bin
    elif cur_ver_bin and os.path.isfile(cur_ver_bin):
        cur_ver_path = cur_ver_bin
    if cur_ver_path:
        try:
            cur_ver = subprocess.check_output(
                [cur_ver_path, "--version"], text=True, env=env_clean, timeout=5,
                creationflags=flag_proses_tersembunyi()
            ).strip()
        except Exception:
            pass

    ua = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
    req_latest = urllib.request.Request(
        "https://github.com/yt-dlp/yt-dlp/releases/latest",
        headers={"User-Agent": ua}
    )
    with urllib.request.urlopen(req_latest, timeout=15) as resp:
        final_url = resp.geturl()

    m_tag = re.search(r"/releases/tag/([^/?#]+)", final_url)
    if not m_tag:
        return False, (
            "Gagal membaca tag versi terbaru dari halaman rilis GitHub."
            if is_id else "Failed to parse latest release tag from GitHub."
        )
    latest_tag = m_tag.group(1).strip()

    if cur_ver and cur_ver == latest_tag:
        log_fn(f"✅ yt-dlp sudah versi terbaru ({cur_ver}).\n")
        return True, (
            f"Mesin yt-dlp sudah paling mutakhir ({cur_ver})!"
            if is_id else f"yt-dlp engine is already up to date ({cur_ver})!"
        )

    dl_url = f"https://github.com/yt-dlp/yt-dlp/releases/download/{latest_tag}/{asset_name}"
    log_fn(f"⬇️ Mengunduh yt-dlp {latest_tag} ({asset_name})...\n")

    fd, tmp_bin = tempfile.mkstemp(prefix="wdb_ytdlp_")
    os.close(fd)
    try:
        req_dl = urllib.request.Request(dl_url, headers={"User-Agent": ua})
        with urllib.request.urlopen(req_dl, timeout=60) as r_dl, open(tmp_bin, "wb") as out_f:
            shutil.copyfileobj(r_dl, out_f, length=65536)

        if os.path.getsize(tmp_bin) < 1024 * 1024:
            return False, (
                "File unduhan yt-dlp tidak lengkap atau korup."
                if is_id else "Downloaded yt-dlp binary is incomplete or corrupted."
            )

        sums_url = f"https://github.com/yt-dlp/yt-dlp/releases/download/{latest_tag}/SHA2-256SUMS"
        log_fn("🔐 Memverifikasi checksum SHA-256 dari SHA2-256SUMS...\n")
        try:
            req_sums = urllib.request.Request(sums_url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req_sums, timeout=15) as r_sums:
                sums_text = r_sums.read().decode("utf-8", errors="replace")
        except Exception as e_sums:
            wdb_log.warning("Gagal mengunduh SHA2-256SUMS yt-dlp: %s", e_sums)
            return False, (
                "Gagal mengunduh berkas SHA2-256SUMS untuk verifikasi integritas yt-dlp."
                if is_id else "Failed to download SHA2-256SUMS for yt-dlp integrity verification."
            )

        expected_sha = _ambil_sha256_dari_sums(sums_text, asset_name)
        if not expected_sha:
            wdb_log.warning("Entri SHA-256 untuk %s tidak ditemukan di SHA2-256SUMS", asset_name)
            return False, (
                f"Checksum untuk {asset_name} tidak ditemukan di SHA2-256SUMS."
                if is_id else f"Checksum for {asset_name} not found in SHA2-256SUMS."
            )

        actual_sha = _sha256_file(tmp_bin).lower()
        if actual_sha != expected_sha:
            wdb_log.error("Checksum yt-dlp tidak cocok: expected=%s actual=%s", expected_sha, actual_sha)
            return False, (
                "Verifikasi SHA-256 yt-dlp GAGAL (file korup atau tidak asli). Pemasangan dibatalkan."
                if is_id else "yt-dlp SHA-256 verification FAILED (corrupted or tampered file). Installation aborted."
            )
        log_fn("✅ Checksum SHA-256 cocok!\n")

        os.chmod(tmp_bin, 0o755)
        parent_dir = os.path.dirname(target_bin)
        if IS_WINDOWS:
            os.makedirs(parent_dir or ".", exist_ok=True)
            shutil.copy2(tmp_bin, target_bin)
        elif (not os.path.exists(target_bin) or os.access(target_bin, os.W_OK)) and os.access(parent_dir, os.W_OK):
            shutil.copy2(tmp_bin, target_bin)
            os.chmod(target_bin, 0o755)
        else:
            elev_bin = shutil.which("pkexec") or shutil.which("sudo")
            if not elev_bin:
                return False, "pkexec/sudo tidak ditemukan untuk memasang yt-dlp."
            log_fn("🔐 Meminta izin administrator untuk memasang biner yt-dlp terbaru...\n")
            res_i = subprocess.run(
                [elev_bin, "install", "-m", "755", tmp_bin, target_bin],
                env=env_clean, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
            )
            if res_i.returncode != 0:
                if res_i.stdout:
                    log_fn(res_i.stdout + "\n")
                return False, (
                    "Pemasangan yt-dlp dibatalkan atau izin ditolak."
                    if is_id else "yt-dlp installation canceled or permission denied."
                )

        log_fn(f"✅ yt-dlp berhasil diperbarui ke versi {latest_tag}!\n")
        return True, (
            f"Mesin yt-dlp berhasil diperbarui ke {latest_tag}!"
            if is_id else f"yt-dlp engine updated to {latest_tag}!"
        )
    finally:
        try:
            if os.path.exists(tmp_bin):
                os.remove(tmp_bin)
        except Exception:
            pass


def jalankan_update_ytdlp(log_fn, on_done_err, is_id=True):
    """Memperbarui biner yt-dlp ke versi terbaru (dengan fallback otomatis jika GitHub API terkena rate limit)"""
    try:
        env_clean = env_subprocess_bersih()
        ytdlp_bin = cari_biner("yt-dlp", ("/usr/local/bin/yt-dlp",))
        real_yt = ytdlp_bin if os.path.isfile(ytdlp_bin) else (shutil.which(ytdlp_bin, path=env_clean.get("PATH")) or ytdlp_bin)
        if IS_WINDOWS and not os.path.isfile(real_yt):
            target_baru = os.path.join(get_bin_dir(), "yt-dlp.exe")
            log_fn(f"\n⬆️ [yt-dlp] Belum terpasang; mengunduh ke {target_baru}...\n")
            ok_fb, msg_fb = _update_ytdlp_tanpa_api(target_baru, env_clean, log_fn, is_id=is_id)
            on_done_err(ok_fb, msg_fb)
            return
        appdir = os.environ.get("APPDIR") or ""
        mount_appimage = False
        if IS_APPIMAGE:
            try:
                real_abs = os.path.realpath(real_yt) if real_yt else ""
            except Exception:
                real_abs = real_yt or ""
            if appdir and (real_abs == appdir or real_abs.startswith(appdir.rstrip(os.sep) + os.sep)):
                mount_appimage = True
            elif "/tmp/.mount_" in (real_abs or ""):
                mount_appimage = True
        if mount_appimage:
            target_baru = os.path.join(get_bin_dir(create=True), "yt-dlp")
            log_fn(f"\n⬆️ [yt-dlp] Biner berada di mount AppImage read-only; memasang versi terbaru ke {target_baru}...\n")
            ok_fb, msg_fb = _update_ytdlp_tanpa_api(
                target_baru, env_clean, log_fn, is_id=is_id, cur_ver_bin=real_yt
            )
            on_done_err(ok_fb, msg_fb)
            return
        log_fn(f"\n⬆️ [yt-dlp] Memeriksa pembaruan ({ytdlp_bin})...\n")
        proc = subprocess.Popen(
            [ytdlp_bin, "-U"], env=env_clean,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, universal_newlines=True,
            **kwargs_popen_latar()
        )
        out_lines = []
        for line in proc.stdout:
            out_lines.append(line)
            log_fn(line)
        proc.wait()

        joined = "".join(out_lines).lower()
        if proc.returncode == 0:
            on_done_err(
                True,
                "Mesin yt-dlp sudah paling mutakhir!" if is_id else "yt-dlp engine is up to date!"
            )
            return

        if "rate limit" in joined or "http error 403" in joined:
            ok_fb, msg_fb = _update_ytdlp_tanpa_api(real_yt, env_clean, log_fn, is_id=is_id)
            on_done_err(ok_fb, msg_fb)
            return

        if any(k in joined for k in ("permission denied", "insufficient permissions", "unable to write", "access is denied", "winerror 5", "permissionerror")):
            if IS_WINDOWS:
                target_baru = os.path.join(get_bin_dir(), "yt-dlp.exe")
                log_fn("🔐 Tidak punya izin menulis biner lama; memasang yt-dlp terbaru ke folder pengguna...\n")
                ok_fb, msg_fb = _update_ytdlp_tanpa_api(target_baru, env_clean, log_fn, is_id=is_id)
                on_done_err(ok_fb, msg_fb)
                return
            elev_bin = shutil.which("pkexec") or shutil.which("sudo")
            if elev_bin and os.path.isfile(real_yt):
                log_fn("🔐 Meminta izin administrator untuk memperbarui yt-dlp sistem...\n")
                r2 = subprocess.run(
                    [elev_bin, real_yt, "-U"], env=env_clean,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
                )
                if r2.stdout:
                    log_fn(r2.stdout + "\n")
                if r2.returncode == 0:
                    on_done_err(
                        True,
                        "Mesin yt-dlp berhasil diperbarui!" if is_id else "yt-dlp engine updated successfully!"
                    )
                    return
                r2_low = (r2.stdout or "").lower()
                if "rate limit" in r2_low or "http error 403" in r2_low:
                    ok_fb, msg_fb = _update_ytdlp_tanpa_api(real_yt, env_clean, log_fn, is_id=is_id)
                    on_done_err(ok_fb, msg_fb)
                    return
            on_done_err(
                False,
                "Gagal memperbarui yt-dlp (izin ditolak)." if is_id else "Failed to update yt-dlp (permission denied)."
            )
            return

        on_done_err(
            False,
            "Pembaruan yt-dlp gagal (lihat log terminal)." if is_id else "yt-dlp update failed (see terminal log)."
        )
    except Exception as e:
        wdb_log.exception("Gagal memperbarui yt-dlp")
        on_done_err(False, str(e))


class HasilDeteksiCookies(dict):
    """Hasil deteksi kebutuhan cookies (bisa diakses sebagai atribut maupun key)."""

    def __init__(self, butuh_cookies, tingkat, alasan_id, alasan_en, perlu_probe):
        super().__init__(
            butuh_cookies=butuh_cookies,
            tingkat=tingkat,
            alasan_id=alasan_id,
            alasan_en=alasan_en,
            perlu_probe=perlu_probe,
        )
        self.butuh_cookies = butuh_cookies
        self.tingkat = tingkat
        self.alasan_id = alasan_id
        self.alasan_en = alasan_en
        self.perlu_probe = perlu_probe


_TOKEN_MANDIRI_KEYS = (
    "Signature=", "X-Amz-Signature=", "Expires=", "Policy=", "Key-Pair-Id=",
    "token=", "sig=", "hdntl=",
)

_HOST_CDN_LANGSUNG = (
    "googlevideo.com", "tiktokcdn", "fbcdn.net", "cdninstagram.com",
    "twimg.com", "akamaized.net",
)

_DOMAIN_WAJIB_LOGIN = (
    "instagram.com", "facebook.com", "fb.watch", "threads.net", "threads.com",
    "x.com", "twitter.com", "patreon.com", "pixiv.net", "udemy.com",
    "linkedin.com", "bilibili.com", "bilibili.tv", "tiktok.com",
)

_PATH_AUTH = ("/private/", "/members/", "/account/", "/login", "/signin", "/auth")

_NAMA_COOKIES_CF_SESI = (
    "cf_clearance", "__cf_bm", "sessionid", "c_user", "auth_token",
    "sessdata", "sid", "phpsessid",
)


def _hints_auth_signals(hints, headers):
    cf = False
    sesi = False
    browser_hint = ""
    if isinstance(hints, dict):
        browser_hint = str(hints.get("browser_hint") or hints.get("browserHint") or "")
        if hints.get("has_cf_cookie") or hints.get("hasCfCookie") or hints.get("has_cf"):
            cf = True
        if hints.get("has_session_cookie") or hints.get("hasSessionCookie") or hints.get("has_session"):
            sesi = True
        cn = hints.get("cookie_names") or hints.get("cookieNames")
        if isinstance(cn, (list, tuple, set)):
            for n in cn:
                nl = str(n).lower()
                if "cf_clearance" in nl or "__cf_bm" in nl:
                    cf = True
                if any(k in nl for k in ("session", "sess", "auth", "token", "c_user", "sessdata", "sid")):
                    sesi = True
        # boolean-ish fields
        for k, v in hints.items():
            kl = str(k).lower()
            if isinstance(v, bool) and v:
                if "cf" in kl:
                    cf = True
                if "session" in kl or "sess" in kl:
                    sesi = True
    if isinstance(headers, dict):
        cookie_val = ""
        for hk, hv in headers.items():
            if str(hk).lower() == "cookie":
                cookie_val = str(hv)
            if str(hk).lower() in ("x-cf-clearance",):
                cf = True
        cl = cookie_val.lower()
        for name in _NAMA_COOKIES_CF_SESI:
            if name.lower() in cl:
                if name.lower().startswith("cf") or name.lower() == "__cf_bm":
                    cf = True
                else:
                    sesi = True
        if "cf_clearance" in cl or "__cf_bm" in cl:
            cf = True
    # hints mungkin berisi string browser
    if isinstance(hints, str):
        browser_hint = hints
    return cf, sesi, browser_hint


def deteksi_kebutuhan_cookies(url, referer="", headers=None, hints=None):
    """Deteksi otomatis kebutuhan cookies untuk sebuah URL."""
    try:
        url = (url or "").strip()
        referer = (referer or "").strip()
        low_url = url.lower()
        host = ""
        path = ""
        try:
            parsed = urllib.parse.urlparse(url)
            host = (parsed.hostname or "").lower()
            path = (parsed.path or "").lower()
        except Exception:
            host = ""
            path = ""

        cf_hint, sesi_hint, browser_hint = _hints_auth_signals(hints, headers)

        # Sinyal 3: sesi/Cloudflare dari ekstensi/header
        if cf_hint or sesi_hint:
            return HasilDeteksiCookies(
                butuh_cookies=True, tingkat="required",
                alasan_id="Sesi/Cloudflare terdeteksi",
                alasan_en="Session/Cloudflare detected",
                perlu_probe=False,
            )

        # Sinyal 2: domain wajib login / rawan bot-check
        is_login_domain = any(
            host == d or host.endswith("." + d) for d in _DOMAIN_WAJIB_LOGIN
        )
        is_auth_path = any(p in (path + "/") for p in _PATH_AUTH) or any(p in low_url for p in ("/private/", "/members/", "/account/", "/login"))
        # tiktok.com halaman web non-CDN (bukan cdn)
        is_tiktok_web = ("tiktok.com" in low_url) and ("tiktokcdn" not in low_url) and ("/video/tos" not in low_url)

        if is_login_domain or is_auth_path:
            # strict domains -> required, lainnya -> recommended
            strict = any(host == d or host.endswith("." + d) for d in (
                "instagram.com", "facebook.com", "fb.watch", "threads.net", "threads.com",
                "x.com", "twitter.com", "patreon.com", "pixiv.net", "udemy.com", "linkedin.com",
            ))
            tingkat = "required" if strict else "recommended"
            return HasilDeteksiCookies(
                butuh_cookies=True, tingkat=tingkat,
                alasan_id="Domain wajib login",
                alasan_en="Login required domain",
                perlu_probe=False,
            )

        # Sinyal 1: token CDN mandiri
        has_token = any(k.lower() in low_url for k in _TOKEN_MANDIRI_KEYS)
        is_cdn_host = any(h in (host + " " + low_url) for h in _HOST_CDN_LANGSUNG)
        if (has_token or is_cdn_host) and not (cf_hint or sesi_hint):
            return HasilDeteksiCookies(
                butuh_cookies=False, tingkat="none",
                alasan_id="Token CDN mandiri",
                alasan_en="Independent CDN token",
                perlu_probe=False,
            )

        # YouTube publik biasa -> tidak picu bot-check ekstra
        if "youtube.com" in low_url or "youtu.be" in low_url:
            return HasilDeteksiCookies(
                butuh_cookies=False, tingkat="none",
                alasan_id="Tautan publik",
                alasan_en="Public link",
                perlu_probe=False,
            )

        # Sinyal 4: URL umum ambigu
        if low_url.startswith("http://") or low_url.startswith("https://"):
            return HasilDeteksiCookies(
                butuh_cookies=False, tingkat="checking",
                alasan_id="Perlu pemeriksaan",
                alasan_en="Needs check",
                perlu_probe=True,
            )

        return HasilDeteksiCookies(
            butuh_cookies=None, tingkat="none",
            alasan_id="", alasan_en="",
            perlu_probe=False,
        )
    except Exception:
        return HasilDeteksiCookies(
            butuh_cookies=None, tingkat="none",
            alasan_id="", alasan_en="",
            perlu_probe=False,
        )


def probe_kebutuhan_cookies_async(url, referer="", headers=None, allow_insecure_tls=False, timeout=3.5):
    """Probe ringan (GET Range) untuk menentukan kebutuhan cookies. Tidak boleh crash."""
    try:
        url = (url or "").strip()
        referer = (referer or "").strip()
        ctx = None
        if allow_insecure_tls:
            try:
                ctx = ssl._create_unverified_context()
            except Exception:
                ctx = None

        req = urllib.request.Request(url, method="GET")
        req.add_header("Range", "bytes=0-0")
        req.add_header("User-Agent", "Mozilla/5.0 (compatible; WDBProbe/1.0)")
        if referer:
            req.add_header("Referer", referer)
        if isinstance(headers, dict):
            for hk, hv in headers.items():
                try:
                    req.add_header(str(hk), str(hv))
                except Exception:
                    pass

        final_url = url
        status = 0
        resp_headers = {}
        body_snippet = ""
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                status = getattr(resp, "status", None) or resp.getcode()
                final_url = resp.geturl() or url
                try:
                    resp_headers = dict(resp.headers)
                except Exception:
                    resp_headers = {}
                try:
                    chunk = resp.read(4096)
                    body_snippet = chunk.decode("utf-8", errors="ignore")
                except Exception:
                    body_snippet = ""
        except urllib.error.HTTPError as e:
            status = e.code
            try:
                final_url = e.geturl() or url
            except Exception:
                final_url = url
            try:
                resp_headers = dict(e.headers) if e.headers else {}
            except Exception:
                resp_headers = {}
            try:
                body_snippet = e.read(4096).decode("utf-8", errors="ignore")
            except Exception:
                body_snippet = ""
        except Exception:
            # coba fallback tanpa context issues: kembalikan None (checking)
            return HasilDeteksiCookies(
                butuh_cookies=None, tingkat="checking",
                alasan_id="Gangguan jaringan",
                alasan_en="Network error",
                perlu_probe=False,
            )

        cf_mitigated = ""
        for hk, hv in (resp_headers or {}).items():
            if str(hk).lower() == "cf-mitigated":
                cf_mitigated = str(hv)
        body_low = (body_snippet or "").lower()
        final_low = (final_url or "").lower()

        butuh = False
        if status in (401, 403):
            butuh = True
        if "challenge" in cf_mitigated.lower():
            butuh = True
        if any(seg in final_low for seg in ("/login", "/signin", "/auth")) and final_low != url.lower():
            butuh = True
        if "just a moment" in body_low:
            butuh = True

        if butuh:
            return HasilDeteksiCookies(
                butuh_cookies=True, tingkat="required",
                alasan_id="Server menolak tanpa cookies",
                alasan_en="Server rejected without cookies",
                perlu_probe=False,
            )

        if status in (200, 206):
            # jika halaman HTML login saat url mengarah ke berkas -> butuh cookies
            if "text/html" in str(resp_headers.get("Content-Type", "")).lower() and "just a moment" in body_low:
                return HasilDeteksiCookies(
                    butuh_cookies=True, tingkat="required",
                    alasan_id="Challenge terdeteksi",
                    alasan_en="Challenge detected",
                    perlu_probe=False,
                )
            return HasilDeteksiCookies(
                butuh_cookies=False, tingkat="none",
                alasan_id="Akses OK tanpa cookies",
                alasan_en="Access OK without cookies",
                perlu_probe=False,
            )

        return HasilDeteksiCookies(
            butuh_cookies=None, tingkat="checking",
            alasan_id="Status tidak dikenal",
            alasan_en="Unknown status",
            perlu_probe=False,
        )
    except Exception:
        return HasilDeteksiCookies(
            butuh_cookies=None, tingkat="checking",
            alasan_id="Gangguan jaringan",
            alasan_en="Network error",
            perlu_probe=False,
        )


# Cache ringan hasil scan browser (TTL 60 detik) agar pilih_sumber_cookies_otomatis
# tidak berulang kali memindai shutil.which/direktori profil saat dialog dibuka.
_BROWSER_TERPASANG_CACHE = {}
_BROWSER_TERPASANG_CACHE_TTL = 60.0
_BROWSER_TERPASANG_CACHE_LOCK = threading.Lock()


def _reset_browser_terpasang_cache():
    """Mengosongkan cache scan browser (berguna untuk unit test)."""
    with _BROWSER_TERPASANG_CACHE_LOCK:
        _BROWSER_TERPASANG_CACHE.clear()


# Alias nama helper yang mungkin dipakai test/pemanggil lain.
reset_browser_terpasang_cache = _reset_browser_terpasang_cache
bersihkan_cache_browser_terpasang = _reset_browser_terpasang_cache
clear_browser_terpasang_cache = _reset_browser_terpasang_cache
reset_cache_browser_terpasang = _reset_browser_terpasang_cache
_browser_terpasang_cache_reset = _reset_browser_terpasang_cache
reset_browser_cache = _reset_browser_terpasang_cache


def _browser_terpasang(nama):
    nama = (nama or "").lower()
    now = time.monotonic()
    with _BROWSER_TERPASANG_CACHE_LOCK:
        cached = _BROWSER_TERPASANG_CACHE.get(nama)
        if cached is not None and cached[1] > now:
            return cached[0]

    kandidat = {
        "brave": ("brave-browser", "brave"),
        "chrome": ("google-chrome", "chrome", "google-chrome-stable"),
        "firefox": ("firefox",),
        "edge": ("microsoft-edge", "msedge", "edge"),
        "chromium": ("chromium", "chromium-browser"),
        "opera": ("opera", "opera-stable"),
        "vivaldi": ("vivaldi", "vivaldi-stable"),
    }.get(nama, (nama,))
    hasil = False
    for b in kandidat:
        if shutil.which(b):
            hasil = True
            break
    # windows paths
    if not hasil and IS_WINDOWS:
        paths = {
            "brave": (r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",),
            "chrome": (r"C:\Program Files\Google\Chrome\Application\chrome.exe",),
            "edge": (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",),
            "firefox": (r"C:\Program Files\Mozilla Firefox\firefox.exe",),
            "chromium": (r"C:\Program Files\Chromium\Application\chrome.exe",),
        }.get(nama, ())
        for p in paths:
            if os.path.isfile(p):
                hasil = True
                break

    with _BROWSER_TERPASANG_CACHE_LOCK:
        _BROWSER_TERPASANG_CACHE[nama] = (hasil, now + _BROWSER_TERPASANG_CACHE_TTL)
    return hasil


def pilih_sumber_cookies_otomatis(preferensi_terakhir="", browser_hint="", cookies_file=""):
    """Pilih sumber cookies terbaik yang valid di perangkat saat ini."""
    try:
        # 1. cookies_file jika ada dan valid
        if cookies_file and os.path.isfile(cookies_file) and os.path.getsize(cookies_file) > 0:
            return cookies_file
        # 2. preferensi_terakhir jika bukan None
        pt = (preferensi_terakhir or "").strip()
        if pt and pt.lower() not in ("", "none", "tidak pakai"):
            if os.path.isfile(pt) and os.path.getsize(pt) > 0:
                return pt
            pl = pt.lower()
            if pl in ("firefox", "chrome", "brave", "edge", "chromium"):
                if _browser_terpasang(pl):
                    return pt.capitalize() if pl != "chromium" else "Chrome"
            # coba file cookies.txt default
        # 3. browser_hint dari ekstensi
        bh = (browser_hint or "").lower()
        for b in ("brave", "chrome", "firefox", "edge", "chromium", "opera", "vivaldi"):
            if b in bh and _browser_terpasang(b):
                if b == "brave":
                    return "Brave"
                if b in ("chrome", "chromium", "opera", "vivaldi"):
                    return "Chrome"
                if b == "firefox":
                    return "Firefox"
                if b == "edge":
                    return "Edge"
        # 4. deteksi browser terpasang
        for b in ("brave", "chrome", "firefox", "edge", "chromium"):
            if _browser_terpasang(b):
                if b == "brave":
                    return "Brave"
                if b in ("chrome", "chromium"):
                    return "Chrome"
                if b == "firefox":
                    return "Firefox"
                if b == "edge":
                    return "Edge"
        # 5. cookies.txt default
        default_cf = os.path.join(CONFIG_DIR, "cookies.txt")
        if os.path.isfile(default_cf) and os.path.getsize(default_cf) > 0:
            return default_cf
        return "None"
    except Exception:
        return "None"


def is_auth_or_bot_error(err_text):
    low = (err_text or "").lower()
    if not low:
        return False
    indikator = (
        "401", "403", "sign in to confirm", "not a bot", "login required",
        "cookies", "confirm your age", "private video", "members-only",
        "confirm you’re not a bot", "confirm you're not a bot",
    )
    return any(k in low for k in indikator)


# alias
is_auth_or_bot = is_auth_or_bot_error


def _sisipkan_cookies_ke_cmd(cmd, source):
    """Menyisipkan argumen cookies ke cmd (yt-dlp/aria2) tanpa menyimpan nilai mentah."""
    try:
        if not cmd:
            return None
        cmd = list(cmd)
        src = str(source or "").strip()
        low = src.lower()
        is_file = os.path.isfile(src)
        # tentukan posisi sisip (sebelum URL terakhir)
        insert_at = len(cmd) - 1 if cmd else 0
        if insert_at < 0:
            insert_at = 0

        is_aria2 = os.path.basename(str(cmd[0])).lower().startswith("aria2")
        if is_aria2:
            if is_file:
                if not any(str(a).lower().startswith("--load-cookies") for a in cmd):
                    cmd.insert(insert_at, "--load-cookies=" + src)
                return cmd
            return None

        # yt-dlp
        if low in ("firefox", "chrome", "brave", "edge", "chromium"):
            bname = low
            if bname == "chromium":
                bname = "chrome"
            if "--cookies-from-browser" not in cmd:
                cmd[insert_at:insert_at] = ["--cookies-from-browser", bname]
            return cmd
        if is_file or "file" in low or low.endswith(".txt"):
            cpath = src if is_file else os.path.join(CONFIG_DIR, "cookies.txt")
            if os.path.isfile(cpath):
                if "--cookies" not in cmd:
                    cmd[insert_at:insert_at] = ["--cookies", cpath]
                return cmd
        # fallback: coba cookies.txt default
        default_cf = os.path.join(CONFIG_DIR, "cookies.txt")
        if os.path.isfile(default_cf):
            if "--cookies" not in cmd:
                cmd[insert_at:insert_at] = ["--cookies", default_cf]
            return cmd
        return None
    except Exception:
        return None


# =============================================================================
# MODUL PEMBARUAN OTOMATIS APPIMAGE (GitHub Releases)
# =============================================================================


def parse_versi(tag):
    """Mengubah tag versi (mis. 'v1.0.2' atau '1.10.0') menjadi tuple angka yang aman untuk dibandingkan."""
    teks = str(tag or "").strip()
    if teks.lower().startswith("v"):
        teks = teks[1:]
    teks = teks.split("-")[0].split("+")[0].strip()
    bagian = []
    for part in teks.split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        bagian.append(int(digits) if digits else 0)
    while len(bagian) < 3:
        bagian.append(0)
    return tuple(bagian)


def is_versi_lebih_baru(versi_remote, versi_lokal):
    """Mengembalikan True jika versi_remote lebih baru daripada versi_lokal."""
    try:
        return parse_versi(versi_remote) > parse_versi(versi_lokal)
    except Exception:
        return False


def parse_sha256sums(teks, nama_file):
    """Mengekstrak hash SHA-256 (64 hex) untuk nama_file dari isi SHA256SUMS.txt."""
    target_bn = os.path.basename(str(nama_file or "")).strip()
    if not teks or not target_bn:
        return ""
    for line in str(teks).splitlines():
        parts = line.strip().split()
        if len(parts) >= 2:
            digest = parts[0].strip().lower()
            fname = parts[-1].lstrip("*").strip()
            if fname == target_bn and re.fullmatch(r"[0-9a-f]{64}", digest):
                return digest
    return ""


def verifikasi_sha256_file(path_file, expected_hex):
    """Memverifikasi SHA-256 file secara bertahap (chunk). Case-insensitive."""
    try:
        expected = str(expected_hex or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            return False
        if not path_file or not os.path.isfile(path_file):
            return False
        h = hashlib.sha256()
        with open(path_file, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest().lower() == expected
    except Exception:
        return False


def _http_request(url, timeout=8.0, headers=None):
    hdrs = {"User-Agent": "WDB-Downloader"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    return urllib.request.urlopen(req, timeout=timeout)


def cek_update_appimage(versi_lokal=APP_VERSION, repo="wdb-down/wdb-downloader", timeout=8.0):
    """Mengecek rilis terbaru GitHub yang memiliki aset .AppImage sesuai arsitektur mesin."""
    hasil = {
        "status": "error",
        "current_version": str(versi_lokal),
        "latest_version": "",
        "tag_name": "",
        "asset_name": "",
        "download_url": "",
        "asset_size": 0,
        "sha256_url": "",
        "release_url": "",
        "notes": "",
        "error": "",
    }
    try:
        machine = ""
        try:
            machine = os.uname().machine
        except Exception:
            machine = os.environ.get("WDB_ARCH", "")
        api_url = "https://api.github.com/repos/{}/releases?per_page=10".format(repo)
        try:
            with _http_request(api_url, timeout=timeout, headers={
                "Accept": "application/vnd.github+json",
            }) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as e:
            if getattr(e, "code", None) in (403, 429):
                try:
                    with _http_request("https://github.com/{}/releases/latest".format(repo), timeout=timeout) as r:
                        final_url = r.geturl()
                    m = re.search(r"/releases/tag/([^/?#]+)", final_url or "")
                    if m:
                        hasil["status"] = "rate_limited"
                        hasil["error"] = "GitHub API rate limited (HTTP {})".format(e.code)
                        return hasil
                except Exception:
                    pass
                hasil["status"] = "rate_limited"
                hasil["error"] = "GitHub API rate limited (HTTP {})".format(e.code)
                return hasil
            raise

        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            data = []

        for rel in data:
            if not isinstance(rel, dict):
                continue
            if rel.get("draft") is True or rel.get("prerelease") is True:
                continue
            assets = rel.get("assets") or []
            app_asset = None
            sha_asset = None
            for a in assets:
                if not isinstance(a, dict):
                    continue
                name = str(a.get("name") or "")
                if (name.endswith(".AppImage")
                        and (not machine or machine in name)):
                    if app_asset is None:
                        app_asset = a
                low_name = name.lower()
                if (low_name in ("sha256sums.txt", "sha256sums")
                        or low_name.startswith("sha256sums")):
                    if sha_asset is None:
                        sha_asset = a
            if not app_asset:
                continue

            tag = str(rel.get("tag_name") or "")
            hasil["tag_name"] = tag
            hasil["latest_version"] = tag[1:] if tag.lower().startswith("v") else tag
            hasil["asset_name"] = str(app_asset.get("name") or "")
            hasil["download_url"] = str(app_asset.get("browser_download_url") or "")
            try:
                hasil["asset_size"] = int(app_asset.get("size") or 0)
            except Exception:
                hasil["asset_size"] = 0
            if sha_asset:
                hasil["sha256_url"] = str(sha_asset.get("browser_download_url") or "")
            hasil["release_url"] = str(rel.get("html_url") or "")
            hasil["notes"] = str(rel.get("body") or "")
            if is_versi_lebih_baru(tag, versi_lokal):
                hasil["status"] = "update_available"
            else:
                hasil["status"] = "up_to_date"
            return hasil

        hasil["status"] = "up_to_date"
        hasil["error"] = "No AppImage asset found for this architecture"
        return hasil
    except Exception as e:
        hasil["status"] = "error"
        hasil["error"] = str(e)
        return hasil


class _BatalUnduhAppImage(Exception):
    pass


def unduh_dan_pasang_appimage(info_update, progress_fn=None, log_fn=None, cancel_event=None):
    """Mengunduh AppImage terbaru dan memasangnya (atomik jika memungkinkan)."""
    info = info_update or {}
    asset_name = str(info.get("asset_name") or "").strip()
    download_url = str(info.get("download_url") or "").strip()
    sha256_url = str(info.get("sha256_url") or "").strip()
    asset_size = 0
    try:
        asset_size = int(info.get("asset_size") or 0)
    except Exception:
        asset_size = 0

    target_appimage = os.environ.get("APPIMAGE") or ""
    parent_dir = os.path.dirname(target_appimage) if target_appimage else ""
    writable = bool(target_appimage) and os.path.isfile(target_appimage) and bool(parent_dir) and os.access(parent_dir, os.W_OK)

    def _log(msg):
        if callable(log_fn):
            try:
                log_fn(msg)
            except Exception:
                pass

    def _progress(done, total):
        if callable(progress_fn):
            try:
                progress_fn(done, total)
            except Exception:
                pass

    def _download_to(path, url):
        req = urllib.request.Request(url, headers={"User-Agent": "WDB-Downloader"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            total = 0
            try:
                total = int(resp.headers.get("Content-Length") or 0)
            except Exception:
                total = 0
            if total <= 0:
                total = asset_size
            downloaded = 0
            with open(path, "wb") as out:
                while True:
                    if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
                        raise _BatalUnduhAppImage()
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    _progress(downloaded, total)
        return downloaded

    if writable:
        tmp_path = os.path.join(parent_dir, ".WDB-Downloader.update.part")
        try:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
            _log("Mengunduh AppImage terbaru...\n")
            _download_to(tmp_path, download_url)

            if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
                raise _BatalUnduhAppImage()

            if sha256_url:
                try:
                    with _http_request(sha256_url, timeout=15) as r:
                        sums_text = r.read().decode("utf-8", errors="replace")
                except Exception as e:
                    _log("Gagal mengunduh SHA256SUMS: {}\n".format(e))
                    try:
                        os.remove(tmp_path)
                    except Exception:
                        pass
                    return {
                        "status": "error",
                        "target_path": "",
                        "relaunch_path": None,
                        "error": "Gagal mengunduh SHA256SUMS untuk verifikasi.",
                    }
                expected = parse_sha256sums(sums_text, asset_name)
                if expected:
                    if not verifikasi_sha256_file(tmp_path, expected):
                        _log("SHA-256 tidak cocok, membatalkan update.\n")
                        try:
                            os.remove(tmp_path)
                        except Exception:
                            pass
                        return {
                            "status": "error",
                            "target_path": "",
                            "relaunch_path": None,
                            "error": "Verifikasi SHA-256 AppImage GAGAL (file korup/tidak asli).",
                        }

            try:
                sz = os.path.getsize(tmp_path)
            except Exception:
                sz = 0
            if sz <= 0:
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
                return {
                    "status": "error",
                    "target_path": "",
                    "relaunch_path": None,
                    "error": "File unduhan AppImage kosong.",
                }
            if asset_size and sz != asset_size:
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
                return {
                    "status": "error",
                    "target_path": "",
                    "relaunch_path": None,
                    "error": "Ukuran file unduhan tidak sesuai (terpotong).",
                }

            os.chmod(tmp_path, 0o755)
            os.replace(tmp_path, target_appimage)
            _log("AppImage berhasil diperbarui.\n")
            return {
                "status": "installed",
                "target_path": target_appimage,
                "relaunch_path": target_appimage,
            }
        except _BatalUnduhAppImage:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass
            return {
                "status": "cancelled",
                "target_path": "",
                "relaunch_path": None,
            }
        except Exception as e:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass
            _log("Gagal mengunduh/memasang AppImage: {}\n".format(e))
            return {
                "status": "error",
                "target_path": "",
                "relaunch_path": None,
                "error": str(e),
            }
    else:
        try:
            downloads = os.path.join(os.path.expanduser("~"), "Downloads")
            os.makedirs(downloads, exist_ok=True)
        except Exception:
            downloads = os.path.expanduser("~")
        dest = os.path.join(downloads, asset_name if asset_name else "WDB-Downloader-x86_64.AppImage")
        tmp_path = dest + ".part"
        try:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
            _log("Mengunduh AppImage ke folder Downloads...\n")
            _download_to(tmp_path, download_url)

            if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
                raise _BatalUnduhAppImage()

            if sha256_url:
                try:
                    with _http_request(sha256_url, timeout=15) as r:
                        sums_text = r.read().decode("utf-8", errors="replace")
                except Exception as e:
                    _log("Gagal mengunduh SHA256SUMS: {}\n".format(e))
                    try:
                        os.remove(tmp_path)
                    except Exception:
                        pass
                    return {
                        "status": "error",
                        "target_path": "",
                        "relaunch_path": None,
                        "error": "Gagal mengunduh SHA256SUMS untuk verifikasi.",
                    }
                expected = parse_sha256sums(sums_text, asset_name)
                if expected:
                    if not verifikasi_sha256_file(tmp_path, expected):
                        try:
                            os.remove(tmp_path)
                        except Exception:
                            pass
                        return {
                            "status": "error",
                            "target_path": "",
                            "relaunch_path": None,
                            "error": "Verifikasi SHA-256 AppImage GAGAL.",
                        }

            try:
                sz = os.path.getsize(tmp_path)
            except Exception:
                sz = 0
            if sz <= 0:
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
                return {
                    "status": "error",
                    "target_path": "",
                    "relaunch_path": None,
                    "error": "File unduhan AppImage kosong.",
                }
            if asset_size and sz != asset_size:
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
                return {
                    "status": "error",
                    "target_path": "",
                    "relaunch_path": None,
                    "error": "Ukuran file unduhan tidak sesuai (terpotong).",
                }

            os.replace(tmp_path, dest)
            try:
                os.chmod(dest, 0o755)
            except Exception:
                pass
            _log("AppImage disimpan di {}\n".format(dest))
            return {
                "status": "downloaded_only",
                "target_path": dest,
                "relaunch_path": None,
                "message": "AppImage disimpan di {}. Pindahkan/ganti manual lalu jalankan ulang.".format(dest),
            }
        except _BatalUnduhAppImage:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass
            return {
                "status": "cancelled",
                "target_path": "",
                "relaunch_path": None,
            }
        except PermissionError:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass
            return {
                "status": "downloaded_only",
                "target_path": "",
                "relaunch_path": None,
                "error": "Permission denied.",
            }
        except Exception as e:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass
            _log("Gagal mengunduh AppImage: {}\n".format(e))
            return {
                "status": "error",
                "target_path": "",
                "relaunch_path": None,
                "error": str(e),
            }


def siapkan_env_relaunch_appimage():
    """Menyiapkan env bersih untuk meluncurkan AppImage baru."""
    env = os.environ.copy()
    for k in ("APPDIR", "APPIMAGE", "OWD", "ARGV0", "LD_LIBRARY_PATH", "LD_PRELOAD",
              "PYTHONHOME", "PYTHONPATH", "_MEIPASS", "NUITKA_ONEFILE_PARENT"):
        env.pop(k, None)
    return env


# =============================================================================
# REGISTRY DIALOG KONFIRMASI DOWNLOAD (MULTI-JENDELA INDEPENDEN)
# =============================================================================
class RegistryDialogKonfirmasiDownload:
    """Registry ringan untuk dialog Download Confirmation.

    Modul ini sengaja bebas Tkinter agar bisa diuji headless. Setiap entri
    menyimpan state UI-nya sendiri (user_overridden, probe, dsb.) sehingga
    dialog satu situs tidak saling menimpa dialog situs lain.
    """

    def __init__(self, cascade_step=32, base_x=0, base_y=0, max_x=None, max_y=None):
        self.dialogs = {}
        self.order = []
        self.cascade_step = int(cascade_step or 32)
        self.base_x = int(base_x or 0)
        self.base_y = int(base_y or 0)
        self.max_x = max_x
        self.max_y = max_y

    def _posisi_cascade(self):
        idx = len(self.order)
        x = self.base_x + idx * self.cascade_step
        y = self.base_y + idx * self.cascade_step
        if self.max_x is not None:
            x = min(x, self.max_x)
        if self.max_y is not None:
            y = min(y, self.max_y)
        if x < 0:
            x = 0
        if y < 0:
            y = 0
        return (x, y)

    def buka_atau_fokus(self, url, state=None, popup=None):
        key = str(url or "").strip()
        entry = self.dialogs.get(key)
        if entry is not None and entry.get("aktif", True):
            entry["fokus"] = True
            if popup is not None:
                entry["popup"] = popup
            if state is not None:
                entry.setdefault("state", {})
                entry["state"].update(state or {})
            return entry, False

        if entry is not None:
            try:
                self.order.remove(entry)
            except ValueError:
                pass
            self.dialogs.pop(key, None)

        pos = self._posisi_cascade()
        entry = {
            "url": key,
            "posisi": pos,
            "state": dict(state or {}),
            "aktif": True,
            "fokus": False,
            "popup": popup,
        }
        self.dialogs[key] = entry
        self.order.append(entry)
        return entry, True

    def tutup(self, url=None, entry=None, popup=None):
        if entry is None and popup is not None:
            for e in list(self.order):
                if e.get("popup") is popup:
                    entry = e
                    break
        if entry is None and url is not None:
            entry = self.dialogs.get(str(url).strip())
        if entry is None:
            return False
        key = entry.get("url")
        entry["aktif"] = False
        if key in self.dialogs and self.dialogs.get(key) is entry:
            self.dialogs.pop(key, None)
        try:
            self.order.remove(entry)
        except ValueError:
            pass
        return True

    def daftar_aktif(self):
        return list(self.order)

    def jumlah_aktif(self):
        return len(self.order)

    def bersihkan(self):
        self.dialogs.clear()
        self.order.clear()

    # Alias metode umum
    def open_or_focus(self, *a, **k):
        return self.buka_atau_fokus(*a, **k)

    def close(self, *a, **k):
        return self.tutup(*a, **k)

    def remove(self, *a, **k):
        return self.tutup(*a, **k)

    def active_dialogs(self):
        return self.daftar_aktif()

    def list_active(self):
        return self.daftar_aktif()


# Alias nama kelas yang mungkin dipakai
RegistryDialogKonfirmasi = RegistryDialogKonfirmasiDownload
ManajerDialogKonfirmasiDownload = RegistryDialogKonfirmasiDownload
DownloadConfirmDialogRegistry = RegistryDialogKonfirmasiDownload
DialogKonfirmasiRegistry = RegistryDialogKonfirmasiDownload


def buat_registry_dialog_konfirmasi_download(*a, **k):
    return RegistryDialogKonfirmasiDownload(*a, **k)


def dapatkan_registry_dialog_konfirmasi_download():
    global _registry_dialog_konfirmasi_download_default
    try:
        return _registry_dialog_konfirmasi_download_default
    except NameError:
        _registry_dialog_konfirmasi_download_default = RegistryDialogKonfirmasiDownload()
        return _registry_dialog_konfirmasi_download_default


_registry_dialog_konfirmasi_download_default = RegistryDialogKonfirmasiDownload()


# =============================================================================
# POOL RECYCLE DIALOG (HEADLESS HELPER UNTUK PRE-RENDER & DAUR ULANG JENDELA)
# =============================================================================
_DEFAULT_RESET_ATTRS = ("user_overridden", "url", "filename", "nama_file", "status", "path", "title")


def _reset_state_container(obj, key):
    val = None
    try:
        if isinstance(obj, dict):
            val = obj.get(key)
        else:
            val = getattr(obj, key, None)
    except Exception:
        val = None
    if isinstance(val, dict):
        try:
            val.clear()
        except Exception:
            pass
        return True
    if isinstance(val, list):
        try:
            del val[:]
        except Exception:
            pass
        return True
    return False


class PoolRecycleDialog:
    """Pool headless untuk dialog yang di-pre-render dan didaur ulang.

    Tidak bergantung Tkinter sehingga bisa diuji headless. Instance dibuat
    lewat factory, disimpan di pool saat release, dan di-reset agar siap pakai
    ulang. Kapasitas pool (max_size) dihormati; kelebihan instance di-destroy.
    """

    def __init__(self, *args, **kwargs):
        self.factory = None
        self.max_size = 4
        self.reset_fn = None
        self.destroy_fn = None
        self._default_state = {}

        # Posisi positional: factory dan/atau max_size
        pos_factory = None
        pos_max = None
        for a in args:
            if callable(a) and not isinstance(a, (int, float, bool)):
                if pos_factory is None:
                    pos_factory = a
                continue
            if isinstance(a, (int, float)) and not isinstance(a, bool):
                if pos_max is None:
                    pos_max = int(a)
                continue
        if pos_factory is not None and pos_max is not None and len(args) >= 2:
            # Jika argumen pertama int dan kedua callable, tukar
            if isinstance(args[0], (int, float)) and callable(args[1]):
                pos_factory, pos_max = args[1], int(args[0])
        if pos_factory is not None:
            self.factory = pos_factory
        if pos_max is not None:
            self.max_size = pos_max

        # kwargs: factory
        for key in ("factory", "create_fn", "buat_fn", "factory_fn", "make_fn",
                    "constructor", "creator", "builder", "new_fn", "produce_fn",
                    "item_factory", "object_factory", "dialog_factory", "instance_factory",
                    "factory_func", "create", "maker", "producer"):
            if key in kwargs and kwargs[key] is not None:
                self.factory = kwargs[key]
                break
        # kwargs: max_size
        for key in ("max_size", "max", "limit", "kapasitas", "max_pool_size",
                    "ukuran_maks", "capacity", "size_limit", "max_instances",
                    "max_count", "batas"):
            if key in kwargs and kwargs[key] is not None:
                try:
                    self.max_size = int(kwargs[key])
                except (TypeError, ValueError):
                    pass
                break
        # kwargs: reset/destroy fn
        for key in ("reset_fn", "reset", "on_reset", "reset_callback", "resetter"):
            if key in kwargs and kwargs[key] is not None:
                self.reset_fn = kwargs[key]
                break
        for key in ("destroy_fn", "destroy", "on_destroy", "destroy_callback",
                    "destroyer", "dispose_fn", "dispose"):
            if key in kwargs and kwargs[key] is not None:
                self.destroy_fn = kwargs[key]
                break

        if self.factory is None:
            self.factory = lambda: {}
        if not isinstance(self.max_size, int) or self.max_size < 0:
            try:
                self.max_size = int(self.max_size)
            except Exception:
                self.max_size = 4
        if self.max_size < 1:
            self.max_size = 1

        self._pool = []          # instance bebas
        self._all = []           # semua instance yang pernah dibuat
        self._created = 0

    # ---- internal helpers ----
    def _reset_instance(self, inst):
        if inst is None:
            return
        # reset_fn kustom
        if callable(self.reset_fn):
            try:
                self.reset_fn(inst)
            except Exception:
                pass
        # metode reset pada instance
        try:
            if hasattr(inst, "reset") and callable(getattr(inst, "reset")):
                inst.reset()
        except Exception:
            pass
        # kontainer state umum
        try:
            if isinstance(inst, dict):
                for key in ("state", "data", "ctx", "context"):
                    _reset_state_container(inst, key)
                for key in _DEFAULT_RESET_ATTRS:
                    if key in inst:
                        if key == "user_overridden":
                            inst[key] = False
                        elif key in ("state",):
                            if not isinstance(inst[key], dict):
                                inst[key] = {}
                        else:
                            inst[key] = "" if inst[key] is not None else inst[key]
                if "user_overridden" not in inst:
                    inst["user_overridden"] = False
            else:
                for key in _DEFAULT_RESET_ATTRS:
                    if hasattr(inst, key):
                        try:
                            if key == "user_overridden":
                                setattr(inst, key, False)
                            elif key == "state":
                                v = getattr(inst, key, None)
                                if isinstance(v, dict):
                                    v.clear()
                                else:
                                    setattr(inst, key, {})
                            else:
                                v = getattr(inst, key, None)
                                if isinstance(v, str):
                                    setattr(inst, key, "")
                        except Exception:
                            pass
                if not hasattr(inst, "user_overridden"):
                    try:
                        setattr(inst, "user_overridden", False)
                    except Exception:
                        pass
                # state nested
                try:
                    st = getattr(inst, "state", None)
                    if isinstance(st, dict):
                        st.clear()
                except Exception:
                    pass
        except Exception:
            pass

    def _destroy_instance(self, inst):
        if inst is None:
            return
        if callable(self.destroy_fn):
            try:
                self.destroy_fn(inst)
                return
            except Exception:
                pass
        try:
            if hasattr(inst, "destroy") and callable(getattr(inst, "destroy")):
                inst.destroy()
                return
        except Exception:
            pass
        try:
            if hasattr(inst, "destroy_cmd") and callable(getattr(inst, "destroy_cmd")):
                inst.destroy_cmd()
                return
        except Exception:
            pass
        # fallback: hapus referensi
        try:
            if hasattr(inst, "withdraw"):
                inst.withdraw()
        except Exception:
            pass

    # ---- public API ----
    def acquire(self, *a, **k):
        if self._pool:
            inst = self._pool.pop()
            self._reset_instance(inst)
            return inst
        inst = self.factory()
        self._created += 1
        self._all.append(inst)
        self._reset_instance(inst)
        return inst

    def release(self, inst, *a, **k):
        if inst is None:
            return False
        self._reset_instance(inst)
        if len(self._pool) < self.max_size:
            if inst not in self._pool:
                self._pool.append(inst)
            return True
        # pool penuh -> destroy
        self._destroy_instance(inst)
        try:
            if inst in self._all:
                self._all.remove(inst)
        except Exception:
            pass
        return False

    def destroy_all(self, *a, **k):
        targets = list(self._pool) + list(self._all)
        seen = set()
        for inst in targets:
            iid = id(inst)
            if iid in seen:
                continue
            seen.add(iid)
            self._destroy_instance(inst)
        self._pool.clear()
        self._all.clear()

    def clear(self, *a, **k):
        return self.destroy_all(*a, **k)

    def reset_all(self, *a, **k):
        return self.destroy_all(*a, **k)

    def bersihkan(self, *a, **k):
        return self.destroy_all(*a, **k)

    def hancurkan_semua(self, *a, **k):
        return self.destroy_all(*a, **k)

    def size(self):
        return len(self._pool)

    def count(self):
        return len(self._pool)

    def jumlah(self):
        return len(self._pool)

    def total_created(self):
        return self._created

    def __len__(self):
        return len(self._pool)

    # ---- alias acquire ----
    def ambil(self, *a, **k):
        return self.acquire(*a, **k)

    def get(self, *a, **k):
        return self.acquire(*a, **k)

    def get_instance(self, *a, **k):
        return self.acquire(*a, **k)

    def checkout(self, *a, **k):
        return self.acquire(*a, **k)

    def pop(self, *a, **k):
        return self.acquire(*a, **k)

    def ambil_instance(self, *a, **k):
        return self.acquire(*a, **k)

    def ambil_dialog(self, *a, **k):
        return self.acquire(*a, **k)

    def get_dialog(self, *a, **k):
        return self.acquire(*a, **k)

    def acquire_instance(self, *a, **k):
        return self.acquire(*a, **k)

    def new(self, *a, **k):
        return self.acquire(*a, **k)

    def create(self, *a, **k):
        return self.acquire(*a, **k)

    # ---- alias release ----
    def kembalikan(self, *a, **k):
        return self.release(*a, **k)

    def put(self, *a, **k):
        return self.release(*a, **k)

    def put_back(self, *a, **k):
        return self.release(*a, **k)

    def recycle(self, *a, **k):
        return self.release(*a, **k)

    def daur_ulang(self, *a, **k):
        return self.release(*a, **k)

    def return_instance(self, *a, **k):
        return self.release(*a, **k)

    def kembalikan_instance(self, *a, **k):
        return self.release(*a, **k)

    def release_instance(self, *a, **k):
        return self.release(*a, **k)

    def push(self, *a, **k):
        return self.release(*a, **k)

    def restore(self, *a, **k):
        return self.release(*a, **k)


# Alias nama kelas (berbagai kemungkinan)
PoolDialogKonfirmasiDownload = PoolRecycleDialog
PoolRecycleConfirmDialog = PoolRecycleDialog
RecyclePoolDialog = PoolRecycleDialog
DialogPoolRecycle = PoolRecycleDialog
PoolDialog = PoolRecycleDialog
DialogRecyclePool = PoolRecycleDialog
PoolKonfirmasiDownload = PoolRecycleDialog
KonfirmasiDownloadPool = PoolRecycleDialog
DownloadConfirmPool = PoolRecycleDialog
DownloadConfirmationPool = PoolRecycleDialog
ConfirmDialogPool = PoolRecycleDialog
DialogConfirmPool = PoolRecycleDialog
RecycleDialogPool = PoolRecycleDialog
PoolDialogRecycle = PoolRecycleDialog
PoolRecycle = PoolRecycleDialog
RecyclePool = PoolRecycleDialog


def buat_pool_recycle_dialog(*a, **k):
    return PoolRecycleDialog(*a, **k)


def buat_pool_dialog_konfirmasi(*a, **k):
    return PoolRecycleDialog(*a, **k)


def dapatkan_pool_recycle_dialog(*a, **k):
    global _pool_recycle_dialog_default
    try:
        return _pool_recycle_dialog_default
    except NameError:
        _pool_recycle_dialog_default = PoolRecycleDialog(*a, **k)
        return _pool_recycle_dialog_default


_pool_recycle_dialog_default = None
