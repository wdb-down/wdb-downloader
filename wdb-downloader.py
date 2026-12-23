import os
import sys
import re
import time
import shutil
import queue
import threading
import subprocess
import urllib.parse
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import customtkinter as ctk

from wdb_engine import (
    CONFIG_DIR, LOG_DIR, IS_APPIMAGE, IS_WINDOWS, get_bin_dir, wdb_log,
    jeda_pohon_proses, lanjutkan_pohon_proses,
    FORMAT_VALS_EN, FORMAT_VALS_ID, CODEC_VALS_EN, CODEC_VALS_ID,
    COOKIES_VALS_EN, COOKIES_VALS_ID, BITRATE_VALS, FPS_VALS, CONN_VALS,
    get_asset_path, fmt_ukuran_bytes, fmt_mb_idm, beri_ikon_nama,
    bersihkan_ikon_nama, bersihkan_url_cloudflare, pindai_part_direktori,
    rakit_perintah_unduh, bunuh_proses_unduhan, jalankan_tugas_unduhan,
    hapus_file_dan_part_di_disk, ringkas_pesan_error, sanitasi_nama_file,
    deteksi_folder_sumber_wdb, jalankan_build_install_restart, jalankan_update_ytdlp,
    cek_perubahan_kode_wdb, APP_VERSION, cek_update_appimage, unduh_dan_pasang_appimage,
    siapkan_env_relaunch_appimage, parse_versi,
    RegistryDialogKonfirmasiDownload, PoolRecycleDialog
)
from wdb_server import (
    cek_instansi_tunggal, muat_config, simpan_config, muat_history,
    simpan_history, jalankan_agen_tray, matikan_agen_tray, mulai_server_ekstensi
)

# 1. Cek port 6868 agar tidak terjadi duplikasi proses
cek_instansi_tunggal()


# ==============================================================================
# MESIN INTEGRASI TEMA, WARNA, FONT, & IKON NATIVE LINUX (TEMBUS VENV & PYINSTALLER)
# ==============================================================================
import io
import json
import base64


def _clean_host_env():
    env = os.environ.copy()
    if "LD_LIBRARY_PATH_ORIG" in env:
        env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
    else:
        env.pop("LD_LIBRARY_PATH", None)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    if IS_WINDOWS:
        folder_bin = get_bin_dir(create=False)
        base_app = os.path.dirname(os.path.abspath(
            sys.executable if getattr(sys, "frozen", False) else __file__
        ))
        folder_app = os.path.join(base_app, "bin")
        bagian = [p for p in env.get("PATH", "").split(os.pathsep) if p]
        for folder in (folder_app, folder_bin):
            if folder and os.path.isdir(folder) and folder not in bagian:
                bagian.insert(0, folder)
        env["PATH"] = os.pathsep.join(bagian)
    return env


def _buka_dengan_os(target):
    """Membuka berkas/folder/URL dengan aplikasi default sistem."""
    if IS_WINDOWS:
        os.startfile(target)
        return
    subprocess.Popen(
        ["xdg-open", target], env=_clean_host_env(),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True
    )


def _aktifkan_dpi_windows():
    if not IS_WINDOWS:
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("WDB.Downloader.Pro")
        except Exception:
            pass
    except Exception:
        pass


def _blend_hex(hex1, hex2, alpha=0.5):
    try:
        h1 = hex1.lstrip("#")
        h2 = hex2.lstrip("#")
        r = int(int(h1[0:2], 16) * (1 - alpha) + int(h2[0:2], 16) * alpha)
        g = int(int(h1[2:4], 16) * (1 - alpha) + int(h2[2:4], 16) * alpha)
        b = int(int(h1[4:6], 16) * (1 - alpha) + int(h2[4:6], 16) * alpha)
        return f"#{r:02x}{g:02x}{b:02x}"
    except Exception:
        return hex1


def _luminositas_hex(hex_str):
    """Luminositas 0..1 dari #rrggbb; aman untuk input kosong/tidak valid."""
    try:
        h = str(hex_str).lstrip("#")
        return (0.299 * int(h[0:2], 16) + 0.587 * int(h[2:4], 16) + 0.114 * int(h[4:6], 16)) / 255.0
    except Exception:
        return 0.5


def _lum_relatif(hex_str):
    """Luminositas relatif WCAG 0..1 (lebih akurat untuk kontras teks)."""
    try:
        h = str(hex_str).lstrip("#")
        kanal = []
        for i in (0, 2, 4):
            c = int(h[i:i + 2], 16) / 255.0
            kanal.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
        return 0.2126 * kanal[0] + 0.7152 * kanal[1] + 0.0722 * kanal[2]
    except Exception:
        return 0.5


def _kontras_rasio(hex1, hex2):
    """Rasio kontras WCAG antara dua warna (1..21)."""
    l1, l2 = _lum_relatif(hex1), _lum_relatif(hex2)
    terang, gelap = max(l1, l2), min(l1, l2)
    return (terang + 0.05) / (gelap + 0.05)


def _warna_teks_terbaik(bg_hex):
    """Pilih putih atau gelap berdasarkan rasio kontras, bukan ambang kasar."""
    if _kontras_rasio("#ffffff", bg_hex) >= _kontras_rasio("#111111", bg_hex):
        return "#ffffff"
    return "#111111"


def _warna_kerangka(bagian):
    """Warna kerangka UI: sisi terang diturunkan dari warna GTK/Nemo agar tidak
    selalu biru-abu, sisi gelap mengikuti tema gelap yang sedang aktif."""
    fallback = ("#eef1f5", "#202020")
    if not isinstance(globals().get("SYS_THEME"), dict):
        return fallback
    try:
        bg = SYS_THEME["bg_window"]
        base = SYS_THEME["bg_base"]
        peta = {
            "app": (_blend_hex(bg, "#ffffff", 0.35), bg),
            "toolbar": (_blend_hex(bg, "#000000", 0.06), SYS_THEME["bg_header"]),
            "status": (_blend_hex(bg, "#000000", 0.10), SYS_THEME["bg_header"]),
            "sidebar": (_blend_hex(bg, "#000000", 0.03), SYS_THEME["bg_base"]),
            "cat_header": (_blend_hex(bg, "#000000", 0.10), SYS_THEME["bg_header"]),
            "main": (base, SYS_THEME["bg_base"]),
            "quick": (_blend_hex(base, "#000000", 0.04), SYS_THEME["bg_card"]),
            "viewbox": (_blend_hex(bg, "#000000", 0.10), SYS_THEME["bg_base"]),
            "border": (_blend_hex(bg, "#000000", 0.20), SYS_THEME["border"]),
            "tombol": (_blend_hex(bg, "#000000", 0.11), SYS_THEME["bg_card"]),
        }
        hasil = peta.get(bagian, ("#eef1f5", bg))
        if not hasil[0] or not hasil[1]:
            return fallback
        return hasil
    except Exception:
        return fallback


def _tingkatkan_kontras_ikon(pil_img, bg_hex, fg_hex, ambang=0.28):
    """Ikon tema "Day" di atas latar gelap (atau sebaliknya) sering tak terlihat.
    Campur ikon ke warna teks hanya bila kontrasnya memang rendah, sehingga ikon
    berwarna yang sudah jelas tidak ikut berubah."""
    try:
        px = list(pil_img.getdata())
        terlihat = [p for p in px if len(p) >= 4 and p[3] > 24]
        if not terlihat:
            return pil_img
        lum_ikon = sum(
            _luminositas_hex("#%02x%02x%02x" % (p[0], p[1], p[2])) for p in terlihat
        ) / len(terlihat)
        if abs(lum_ikon - _luminositas_hex(bg_hex)) >= ambang:
            return pil_img
        h = str(fg_hex).lstrip("#")
        fr, fg, fb = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        campur = 0.82
        baru = [
            (
                int(p[0] * (1 - campur) + fr * campur),
                int(p[1] * (1 - campur) + fg * campur),
                int(p[2] * (1 - campur) + fb * campur),
                p[3],
            )
            for p in px
        ]
        keluaran = pil_img.copy()
        keluaran.putdata(baru)
        return keluaran
    except Exception:
        return pil_img


IS_WAYLAND = (
    os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
    or bool(os.environ.get("WAYLAND_DISPLAY"))
)


def _deteksi_prefer_dark_sistem():
    """Mendeteksi dark mode standar XDG Desktop Portal (Wayland), GNOME color-scheme, & KDE Plasma"""
    env = _clean_host_env()
    if shutil.which("gdbus"):
        try:
            out = subprocess.check_output(
                [
                    "gdbus", "call", "--session",
                    "--dest", "org.freedesktop.portal.Desktop",
                    "--object-path", "/org/freedesktop/portal/desktop",
                    "--method", "org.freedesktop.portal.Settings.Read",
                    "org.freedesktop.appearance", "color-scheme"
                ],
                text=True, env=env, stderr=subprocess.DEVNULL, timeout=1
            ).strip()
            if "uint32 1" in out:
                return True
            if "uint32 2" in out:
                return False
        except Exception:
            pass
    try:
        cs = subprocess.check_output(
            ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
            text=True, env=env, stderr=subprocess.DEVNULL, timeout=1
        ).strip().strip("'").lower()
        if "dark" in cs:
            return True
    except Exception:
        pass
    try:
        kde_cfg = os.path.expanduser("~/.config/kdeglobals")
        if os.path.isfile(kde_cfg):
            txt = open(kde_cfg, "r", errors="ignore").read().lower()
            if "colorscheme=" in txt and "dark" in txt.split("colorscheme=", 1)[1].splitlines()[0]:
                return True
    except Exception:
        pass
    return False


def _baca_signature_tema_cepat():
    """Membaca nama tema, icon-theme, dan font aktif langsung dari DE (XFCE/Cinnamon/GNOME/MATE)"""
    if IS_WINDOWS:
        return "", "", ""
    de = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    env = _clean_host_env()

    if "xfce" in de and shutil.which("xfconf-query"):
        try:
            t = subprocess.check_output(["xfconf-query", "-c", "xsettings", "-p", "/Net/ThemeName"], text=True, env=env, stderr=subprocess.DEVNULL, timeout=1).strip()
            i = subprocess.check_output(["xfconf-query", "-c", "xsettings", "-p", "/Net/IconThemeName"], text=True, env=env, stderr=subprocess.DEVNULL, timeout=1).strip()
            f = subprocess.check_output(["xfconf-query", "-c", "xsettings", "-p", "/Gtk/FontName"], text=True, env=env, stderr=subprocess.DEVNULL, timeout=1).strip()
            if t or i:
                return t, i, f
        except Exception:
            pass

    schemas = ["org.cinnamon.desktop.interface", "org.gnome.desktop.interface", "org.mate.interface"]
    if "gnome" in de:
        schemas = ["org.gnome.desktop.interface", "org.cinnamon.desktop.interface"]
    elif "mate" in de:
        schemas = ["org.mate.interface", "org.cinnamon.desktop.interface"]

    for s in schemas:
        try:
            t = subprocess.check_output(["gsettings", "get", s, "gtk-theme"], text=True, env=env, stderr=subprocess.DEVNULL, timeout=1).strip().strip("'")
            i = subprocess.check_output(["gsettings", "get", s, "icon-theme"], text=True, env=env, stderr=subprocess.DEVNULL, timeout=1).strip().strip("'")
            f = subprocess.check_output(["gsettings", "get", s, "font-name"], text=True, env=env, stderr=subprocess.DEVNULL, timeout=1).strip().strip("'")
            if t or i:
                return t, i, f
        except Exception:
            pass
    return "", "", ""


def _baca_mode_warna_sistem():
    """Membaca preferensi terang/gelap (color-scheme) agar perubahan mode tetap
    terdeteksi walau nama tema GTK tidak berubah."""
    if IS_WINDOWS:
        return ""
    env = _clean_host_env()
    de = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    schemas = ["org.gnome.desktop.interface", "org.cinnamon.desktop.interface", "org.mate.interface"]
    if "cinnamon" in de or "x-cinnamon" in de:
        schemas = ["org.cinnamon.desktop.interface", "org.gnome.desktop.interface"]
    elif "mate" in de:
        schemas = ["org.mate.interface", "org.gnome.desktop.interface"]
    for s in schemas:
        hasil = []
        for key in ("color-scheme", "gtk-application-prefer-dark-theme"):
            try:
                v = subprocess.check_output(
                    ["gsettings", "get", s, key],
                    text=True, env=env, stderr=subprocess.DEVNULL, timeout=1
                ).strip().strip("'").lower()
                if v:
                    hasil.append(f"{key}={v}")
            except Exception:
                pass
        if hasil:
            return "|".join(hasil)
    return ""


_BRIDGE_SCRIPT = r'''
import os, re, sys, json, base64, subprocess
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GdkPixbuf

t_name, i_name, f_name = sys.argv[1], sys.argv[2], sys.argv[3]
prefer_dark_hint = (len(sys.argv) > 4 and sys.argv[4] == "1")
prefer_dark = prefer_dark_hint
settings = Gtk.Settings.get_default()
if settings:
    if not t_name:
        t_name = settings.get_property("gtk-theme-name") or ""
    if not i_name:
        i_name = settings.get_property("gtk-icon-theme-name") or ""
    if not f_name:
        f_name = settings.get_property("gtk-font-name") or "Sans 10"
    # Sumber kebenaran adalah GTK yang dipakai Nemo/desktop, bukan portal yang bisa basi
    try:
        prefer_dark = bool(settings.get_property("gtk-application-prefer-dark-theme"))
    except Exception:
        prefer_dark = prefer_dark_hint

def rgba_hex(c):
    return "#{:02x}{:02x}{:02x}".format(
        int(max(0, min(255, round(c.red * 255)))),
        int(max(0, min(255, round(c.green * 255)))),
        int(max(0, min(255, round(c.blue * 255))))
    )

colors = {}
try:
    variant = "dark" if (prefer_dark and "dark" not in t_name.lower()) else None
    prov = Gtk.CssProvider.get_named(t_name, variant) if t_name else None
    win = Gtk.OffscreenWindow()
    ctx = win.get_style_context()
    if prov:
        ctx.add_provider(prov, Gtk.STYLE_PROVIDER_PRIORITY_USER)
    for k in ("theme_bg_color", "theme_base_color", "theme_fg_color", "theme_selected_bg_color", "theme_selected_fg_color", "borders"):
        ok, col = ctx.lookup_color(k)
        if ok:
            colors[k] = rgba_hex(col)
except Exception:
    pass

# Parse juga file gtk.css / gtk-dark.css dari folder tema untuk akurasi 100%
if t_name:
    for base_d in (os.path.expanduser("~/.themes"), os.path.expanduser("~/.local/share/themes"), "/usr/share/themes"):
        t_dir = os.path.join(base_d, t_name, "gtk-3.0")
        if os.path.isdir(t_dir):
            mode_gelap = prefer_dark or ("dark" in t_name.lower())
            urutan_css = ("gtk-dark.css", "gtk.css") if mode_gelap else ("gtk.css", "gtk-dark.css")
            ketemu = False
            for fn in urutan_css:
                p = os.path.join(t_dir, fn)
                if not os.path.isfile(p):
                    continue
                try:
                    txt = open(p, "r", errors="ignore").read()
                    for k in ("theme_bg_color", "theme_base_color", "theme_fg_color", "theme_selected_bg_color", "theme_selected_fg_color", "borders"):
                        m = re.search(r"@define-color\s+" + k + r"\s+(#[0-9a-fA-F]{6})\b", txt)
                        if m:
                            colors[k] = m.group(1)
                            ketemu = True
                except Exception:
                    pass
                if ketemu:
                    break
            if ketemu:
                break

icon_specs = json.loads(sys.stdin.read())
icons_out = {}
try:
    it = Gtk.IconTheme.new()
    if i_name:
        it.set_custom_theme(i_name)
    else:
        it = Gtk.IconTheme.get_default()

    for key_id, (candidates, sz) in icon_specs.items():
        for cand in candidates:
            if it.has_icon(cand):
                try:
                    pb = it.load_icon(cand, sz, Gtk.IconLookupFlags.FORCE_SIZE)
                    if pb:
                        ok, buf = pb.save_to_bufferv("png", [], [])
                        if ok and buf:
                            icons_out[key_id] = base64.b64encode(bytes(buf)).decode("ascii")
                            break
                except Exception:
                    pass
except Exception:
    pass

workarea = None
try:
    disp = Gdk.Display.get_default()
    if disp:
        mon = disp.get_primary_monitor() or disp.get_monitor(0)
        if mon:
            wa = mon.get_workarea()
            if wa.width > 200 and wa.height > 200:
                workarea = [wa.x, wa.y, wa.width, wa.height]
except Exception:
    pass

print(json.dumps({
    "theme_name": t_name,
    "icon_theme": i_name,
    "font_name": f_name,
    "prefer_dark": bool(prefer_dark),
    "colors": colors,
    "icons": icons_out,
    "workarea": workarea
}))
'''

ICON_SPECS_MASTER = {
    "tb_add": (("list-add", "add", "document-new", "gtk-add"), 24),
    "tb_batch": (("edit-paste", "klipper", "clipboard", "gtk-paste"), 24),
    "tb_play": (("media-playback-start", "player_play", "gtk-media-play-ltr"), 24),
    "tb_pause": (("media-playback-pause", "player_pause", "gtk-media-pause"), 24),
    "tb_retry": (("view-refresh", "reload", "gtk-refresh"), 24),
    "tb_stop": (("media-playback-stop", "process-stop", "gtk-stop"), 24),
    "tb_stopall": (("process-stop", "dialog-error", "window-close", "gtk-cancel"), 24),
    "tb_del": (("user-trash", "user-trash-full", "edit-delete", "gtk-delete"), 24),
    "tb_clear": (("edit-clear-all", "edit-clear", "broom", "gtk-clear"), 24),
    "tb_opt": (("preferences-system", "emblem-system", "gtk-preferences", "configure"), 24),
    "tb_limit": (("utilities-system-monitor", "speedometer", "network-transmit-receive"), 24),
    "tb_term": (("utilities-terminal", "terminal", "openterm"), 24),
    "tb_queue": (("view-list-details", "view-list", "folder-download"), 24),
    "tb_update": (("system-software-update", "software-update-available", "view-refresh", "emblem-synchronizing"), 24),
    "view_icon": (("view-grid-symbolic", "view-app-grid-symbolic", "view-icon", "folder"), 20),
    "view_list": (("view-list-symbolic", "view-list-details-symbolic", "view-list"), 20),
    "view_compact": (("view-compact-symbolic", "view-list-compact-symbolic", "view-restore-symbolic"), 20),
    "cat_all": (("folder-download", "folder-downloads", "folder"), 18),
    "cat_cmp": (("package-x-generic", "application-x-archive", "folder-tar"), 18),
    "cat_doc": (("folder-documents", "x-office-document", "application-pdf"), 18),
    "cat_mus": (("folder-music", "audio-x-generic"), 18),
    "cat_pic": (("folder-pictures", "image-x-generic"), 18),
    "cat_vid": (("folder-videos", "video-x-generic"), 18),
    "cat_inc": (("emblem-synchronizing", "document-open-recent", "folder-recent"), 18),
    "cat_com": (("emblem-default", "emblem-ok-symbolic", "folder-saved-search"), 18),
    "file_vid_18": (("video-x-generic", "folder-videos", "applications-multimedia"), 18),
    "file_mus_18": (("audio-x-generic", "folder-music"), 18),
    "file_cmp_18": (("package-x-generic", "application-x-archive", "folder-tar"), 18),
    "file_doc_18": (("x-office-document", "application-pdf", "folder-documents", "text-x-generic"), 18),
    "file_pic_18": (("image-x-generic", "folder-pictures"), 18),
    "file_gen_18": (("folder-download", "text-x-generic", "applications-internet"), 18),
    "file_vid_24": (("video-x-generic", "folder-videos", "applications-multimedia"), 24),
    "file_mus_24": (("audio-x-generic", "folder-music"), 24),
    "file_cmp_24": (("package-x-generic", "application-x-archive", "folder-tar"), 24),
    "file_doc_24": (("x-office-document", "application-pdf", "folder-documents", "text-x-generic"), 24),
    "file_pic_24": (("image-x-generic", "folder-pictures"), 24),
    "file_gen_24": (("folder-download", "text-x-generic", "applications-internet"), 24),
    "file_vid_40": (("video-x-generic", "folder-videos", "applications-multimedia"), 40),
    "file_mus_40": (("audio-x-generic", "folder-music"), 40),
    "file_cmp_40": (("package-x-generic", "application-x-archive", "folder-tar"), 40),
    "file_doc_40": (("x-office-document", "application-pdf", "folder-documents", "text-x-generic"), 40),
    "file_pic_40": (("image-x-generic", "folder-pictures"), 40),
    "file_gen_40": (("folder-download", "text-x-generic", "applications-internet"), 40),
}

_raw_icon_b64_map = {}
_icon_cache_ctk = {}
_icon_cache_tk = {}
_icon_cache_sel = {}
_icon_keep_alive = []


def _tebak_aksen_dari_nama_tema(t_name):
    low = t_name.lower()
    palet = {
        "sand": "#c8ac69", "gold": "#c8ac69", "brown": "#a1887f",
        "aqua": "#2cabab", "cyan": "#00acc1", "teal": "#199ca8",
        "orange": "#e95420", "yaru": "#e95420", "red": "#e82127",
        "pink": "#e23180", "purple": "#8c5dd9", "grey": "#70737a",
        "gray": "#70737a", "navy": "#214e8a", "blue": "#3584e4",
    }
    for k, hx in palet.items():
        if k in low:
            return hx
    if "mint-y" in low or "mint-l" in low or "mint-x" in low:
        return "#8fa876"
    return "#3584e4"


def deteksi_tema_sistem_linux():
    global _raw_icon_b64_map
    t_sig, i_sig, f_sig = _baca_signature_tema_cepat()
    info = {
        "theme_name": t_sig,
        "icon_theme": i_sig,
        "font_family": "Sans",
        "font_size": 10,
        "is_dark": True,
        "bg_window": "#2b2b2b",
        "bg_header": "#232323",
        "bg_base": "#1e1e1e",
        "bg_card": "#2d2d2d",
        "bg_odd": "#252525",
        "fg_text": "#e6edf3",
        "fg_muted": "#9ca3af",
        "accent": _tebak_aksen_dari_nama_tema(t_sig),
        "accent_hover": "#1f6feb",
        "accent_fg": "#ffffff",
        "border": "#3c3c3c",
        "workarea": None
    }

    prefer_dark = _deteksi_prefer_dark_sistem()
    mode_gelap_gtk = prefer_dark
    try:
        sys_py = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable
        proc = subprocess.run(
            [sys_py, "-c", _BRIDGE_SCRIPT, t_sig, i_sig, f_sig, "1" if prefer_dark else "0"],
            input=json.dumps(ICON_SPECS_MASTER),
            text=True, capture_output=True, env=_clean_host_env(), timeout=4
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout.strip().splitlines()[-1])
            try:
                if "prefer_dark" in data:
                    mode_gelap_gtk = bool(data.get("prefer_dark"))
            except Exception:
                pass
            info["theme_name"] = data.get("theme_name") or t_sig
            info["icon_theme"] = data.get("icon_theme") or i_sig
            if data.get("workarea"):
                info["workarea"] = data.get("workarea")
            f_name = data.get("font_name") or f_sig or "Sans 10"

            m_font = re.match(r"^(.*?)\s+(\d+(?:\.\d+)?)$", f_name.strip())
            if m_font:
                fam = re.sub(r"\b(Regular|Medium|Bold|Italic|Light|Book)\b", "", m_font.group(1)).strip()
                if fam:
                    info["font_family"] = fam
                info["font_size"] = max(9, min(13, int(float(m_font.group(2)))))

            cols = data.get("colors", {})
            c_bg = cols.get("theme_bg_color")
            c_base = cols.get("theme_base_color")
            c_fg = cols.get("theme_fg_color")
            c_sel = cols.get("theme_selected_bg_color")
            c_sfg = cols.get("theme_selected_fg_color")
            c_bdr = cols.get("borders")

            if c_bg:
                # Warna tema GTK yang benar-benar dipakai Nemo/desktop menjadi acuan.
                # Sinyal portal bisa basi (mis. tetap "prefer-dark" saat tema sudah terang),
                # jadi jangan sampai menimpa tema terang yang valid.
                info["bg_window"] = c_bg
                info["is_dark"] = _luminositas_hex(c_bg) < 0.52
            else:
                info["is_dark"] = mode_gelap_gtk or ("dark" in info["theme_name"].lower() or "amoled" in info["theme_name"].lower() or "black" in info["theme_name"].lower())

            if c_base:
                info["bg_base"] = c_base
            else:
                info["bg_base"] = _blend_hex(info["bg_window"], "#000000" if info["is_dark"] else "#ffffff", 0.22)

            if c_fg:
                info["fg_text"] = c_fg
            else:
                info["fg_text"] = "#e6edf3" if info["is_dark"] else "#1f2328"

            # Jika tema Mint-L / Mint-Y punya nama aksen spesifik (misal Sand/Aqua), prioritaskan jika GTK mengembalikan biru default Adwaita
            tebakan_aksen = _tebak_aksen_dari_nama_tema(info["theme_name"])
            if c_sel and not (c_sel.lower() in ("#3584e4", "#4a90d9") and tebakan_aksen != "#3584e4"):
                info["accent"] = c_sel
            else:
                info["accent"] = tebakan_aksen

            if c_sfg and info["accent"] == c_sel and _kontras_rasio(c_sfg, info["accent"]) >= 4.0:
                info["accent_fg"] = c_sfg
            else:
                info["accent_fg"] = _warna_teks_terbaik(info["accent"])

            # Warna "borders" di tema WhiteSur/macOS nyaris hitam/putih; pakai turunan halus
            # seperti garis pemisah Nemo agar UI tidak penuh garis kontras tinggi.
            if c_bdr and 0.08 <= _luminositas_hex(c_bdr) <= 0.92:
                info["border"] = c_bdr
            else:
                info["border"] = _blend_hex(
                    info["bg_window"], info["fg_text"],
                    0.24 if info["is_dark"] else 0.14
                )

            info["accent_hover"] = _blend_hex(info["accent"], "#ffffff" if info["is_dark"] else "#000000", 0.15)
            info["bg_header"] = _blend_hex(info["bg_window"], "#000000" if info["is_dark"] else "#ffffff", 0.16)
            info["bg_card"] = _blend_hex(info["bg_base"], info["fg_text"], 0.06)
            info["bg_odd"] = _blend_hex(info["bg_base"], info["fg_text"], 0.035)
            info["fg_muted"] = _blend_hex(info["fg_text"], info["bg_base"], 0.42)

            icons_dict = data.get("icons", {})
            if icons_dict:
                _raw_icon_b64_map = icons_dict
                # Simpan referensi lama agar PhotoImage aktif tidak terhapus oleh Garbage Collector
                _icon_keep_alive.extend(_icon_cache_ctk.values())
                _icon_keep_alive.extend(_icon_cache_tk.values())
                if len(_icon_keep_alive) > 300:
                    del _icon_keep_alive[:150]
                _icon_cache_ctk.clear()
                _icon_cache_tk.clear()
        _icon_cache_sel.clear()
    except Exception:
        pass

    try:
        sig_now = (t_sig, i_sig, f_sig, _baca_mode_warna_sistem())
        _cached_theme_sig[0] = sig_now
        os.makedirs(CONFIG_DIR, exist_ok=True)
        cache_p = os.path.join(CONFIG_DIR, "theme_cache.json")
        tmp_p = cache_p + ".tmp"
        with open(tmp_p, "w", encoding="utf-8") as cf:
            json.dump({"sig": list(sig_now), "theme": info, "icons": _raw_icon_b64_map}, cf)
        os.replace(tmp_p, cache_p)
    except Exception:
        pass

    return info


def _baca_reg_dword_wdb(rel_path, nama, default=None):
    if not IS_WINDOWS:
        return default
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rel_path) as k:
            return int(winreg.QueryValueEx(k, nama)[0])
    except Exception:
        return default


def deteksi_tema_windows():
    """Tema terang/gelap + warna aksen dari registry Windows (tanpa GTK/D-Bus)."""
    is_dark = _baca_reg_dword_wdb(
        r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        "AppsUseLightTheme", 1
    ) == 0
    accent = "#0078d4"
    raw_accent = _baca_reg_dword_wdb(r"Software\Microsoft\Windows\DWM", "AccentColor", None)
    if raw_accent is not None:
        r = raw_accent & 0xFF
        g = (raw_accent >> 8) & 0xFF
        b = (raw_accent >> 16) & 0xFF
        accent = f"#{r:02x}{g:02x}{b:02x}"

    if is_dark:
        bg_window = "#202020"
        bg_base = "#171717"
        fg_text = "#f3f3f3"
    else:
        bg_window = "#f3f3f3"
        bg_base = "#ffffff"
        fg_text = "#1f2328"

    ha = accent.lstrip("#")
    lum_a = (0.299 * int(ha[0:2], 16) + 0.587 * int(ha[2:4], 16) + 0.114 * int(ha[4:6], 16)) / 255.0
    return {
        "theme_name": "windows-dark" if is_dark else "windows-light",
        "icon_theme": "",
        "font_family": "Segoe UI",
        "font_size": 10,
        "is_dark": is_dark,
        "bg_window": bg_window,
        "bg_base": bg_base,
        "bg_header": _blend_hex(bg_window, "#000000" if is_dark else "#ffffff", 0.12),
        "bg_card": _blend_hex(bg_base, fg_text, 0.06),
        "bg_odd": _blend_hex(bg_base, fg_text, 0.035),
        "fg_text": fg_text,
        "fg_muted": _blend_hex(fg_text, bg_base, 0.42),
        "accent": accent,
        "accent_hover": _blend_hex(accent, "#ffffff" if is_dark else "#000000", 0.15),
        "accent_fg": "#ffffff" if lum_a <= 0.68 else "#1f2328",
        "border": _blend_hex(bg_window, fg_text, 0.15),
        "workarea": None,
    }


_cached_theme_sig = [None]


def _muat_tema_awal_cepat_linux():
    global _raw_icon_b64_map
    cache_p = os.path.join(CONFIG_DIR, "theme_cache.json")
    try:
        if os.path.isfile(cache_p):
            with open(cache_p, "r", encoding="utf-8") as cf:
                data = json.load(cf)
            t_info = data.get("theme")
            icons_d = data.get("icons")
            sig_d = data.get("sig")
            if isinstance(t_info, dict) and t_info.get("bg_window") and isinstance(icons_d, dict) and icons_d:
                _raw_icon_b64_map = icons_d
                if isinstance(sig_d, list) and len(sig_d) == 4:
                    _cached_theme_sig[0] = tuple(sig_d)
                return t_info
    except Exception:
        pass
    return deteksi_tema_sistem_linux()


SYS_THEME = deteksi_tema_windows() if IS_WINDOWS else _muat_tema_awal_cepat_linux()
SYS_FONT = SYS_THEME["font_family"]

ctk.set_appearance_mode("Dark" if SYS_THEME["is_dark"] else "Light")
ctk.set_default_color_theme("blue")


def ambil_ikon_kunci(key_id, mode="ctk"):
    """Mengubah hasil render ikon sistem Linux menjadi CTkImage atau tk.PhotoImage"""
    cache = _icon_cache_ctk if mode == "ctk" else _icon_cache_tk
    if key_id in cache:
        return cache[key_id]

    b64_data = _raw_icon_b64_map.get(key_id)
    if not b64_data:
        cache[key_id] = None
        return None

    try:
        raw_bytes = base64.b64decode(b64_data)
        sz = ICON_SPECS_MASTER.get(key_id, ((), 20))[1]
        if mode == "tk":
            img_tk = tk.PhotoImage(data=raw_bytes)
            _icon_cache_tk[key_id] = img_tk
            return img_tk
        else:
            from PIL import Image
            pil_img = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
            if key_id.startswith(("tb_", "view_")):
                latar = _warna_kerangka("viewbox" if key_id.startswith("view_") else "toolbar")
                pil_img = _tingkatkan_kontras_ikon(
                    pil_img,
                    latar[1] if SYS_THEME["is_dark"] else latar[0],
                    SYS_THEME["fg_text"],
                )
            img_ctk = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(sz, sz))
            _icon_cache_ctk[key_id] = img_ctk
            return img_ctk
    except Exception:
        cache[key_id] = None
        return None


def ambil_ikon_warna(key_id, warna):
    """Ikon monokrom diwarnai solid; ikon penuh warna hanya ditingkatkan kontrasnya."""
    _accent = (globals().get("SYS_THEME") or {}).get("accent", "#3584e4")
    kunci = (key_id, str(warna), str(_accent))
    if kunci in _icon_cache_sel:
        return _icon_cache_sel[kunci]
    b64_data = _raw_icon_b64_map.get(key_id)
    if not b64_data:
        return None
    try:
        from PIL import Image
        raw_bytes = base64.b64decode(b64_data)
        pil_img = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
        px = list(pil_img.getdata())
        terlihat = [p for p in px if len(p) >= 4 and p[3] > 24]
        if terlihat:
            rata_kroma = sum(max(p[0], p[1], p[2]) - min(p[0], p[1], p[2]) for p in terlihat) / len(terlihat)
            if rata_kroma < 24:
                h = str(warna).lstrip("#")
                fr, fg, fb = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
                pil_img.putdata([(fr, fg, fb, p[3]) for p in px])
            else:
                pil_img = _tingkatkan_kontras_ikon(pil_img, _accent, warna, ambang=0.22)
        sz = ICON_SPECS_MASTER.get(key_id, ((), 20))[1]
        img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(sz, sz))
        _icon_cache_sel[kunci] = img
        return img
    except Exception:
        return None


def ambil_ikon_file_nemo(nama_atau_ikon, size=40):
    """Memetakan jenis berkas ke ikon asli dari Icon Theme sistem Linux (18px, 24px, atau 40px)"""
    raw = str(nama_atau_ikon)
    low = raw.lower()
    sz_tag = "18" if size <= 18 else ("24" if size <= 24 else "40")
    if "🎬" in raw or any(low.endswith(x) for x in ('.mp4', '.mkv', '.webm', '.ts', '.avi', '.mov', '.flv')):
        k = f"file_vid_{sz_tag}"
    elif "🎵" in raw or any(low.endswith(x) for x in ('.mp3', '.m4a', '.flac', '.wav', '.opus', '.ogg', '.aac')):
        k = f"file_mus_{sz_tag}"
    elif "📦" in raw or any(low.endswith(x) for x in ('.zip', '.rar', '.7z', '.tar', '.gz', '.iso', '.apk', '.exe', '.deb', '.appimage')):
        k = f"file_cmp_{sz_tag}"
    elif "📄" in raw or any(low.endswith(x) for x in ('.pdf', '.doc', '.docx', '.txt', '.epub', '.rtf', '.xls', '.xlsx', '.ppt', '.csv')):
        k = f"file_doc_{sz_tag}"
    elif "🖼️" in raw or any(low.endswith(x) for x in ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.svg')):
        k = f"file_pic_{sz_tag}"
    else:
        k = f"file_gen_{sz_tag}"
    return ambil_ikon_kunci(k, mode="tk")


active_tasks = {}
task_data = {}
all_tree_items = []
progress_popups = {}
last_popup_time = 0

_dialog_konfirmasi_registry = RegistryDialogKonfirmasiDownload()


def _hapus_dialog_konfirmasi_popup(popup):
    try:
        _dialog_konfirmasi_registry.tutup(popup=popup)
    except Exception:
        pass

CAT_FOLDER_VALS_EN = [
    "📦 Compressed (~/Downloads/Compressed)",
    "📄 Documents (~/Downloads/Documents)",
    "🎵 Music (~/Downloads/Music)",
    "🖼️ Pictures (~/Downloads/Pictures)",
    "🎬 Videos (~/Downloads/Videos)",
    "📁 General (~/Downloads)",
    "📌 Custom / Last Folder",
]
CAT_FOLDER_VALS_ID = [
    "📦 Arsip / Kompresi (~/Downloads/Compressed)",
    "📄 Dokumen (~/Downloads/Documents)",
    "🎵 Musik (~/Downloads/Music)",
    "🖼️ Gambar (~/Downloads/Pictures)",
    "🎬 Video (~/Downloads/Videos)",
    "📁 Umum (~/Downloads)",
    "📌 Kustom / Folder Terakhir",
]

FORMAT_VALS = FORMAT_VALS_EN
CODEC_VALS = CODEC_VALS_EN
COOKIES_VALS = COOKIES_VALS_EN
CAT_FOLDER_VALS = CAT_FOLDER_VALS_EN

global_speed_limit = ""
kategori_aktif = "All"
mode_terminal_aktif = False
batch_download_queue = []
batch_max_concurrent = 1

AUTOSTART_DESKTOP_PATH = os.path.expanduser("~/.config/autostart/wdb-downloader.desktop")
AUTOSTART_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_REG_NAME = "WDB Download Manager Pro"


def _autostart_aktif_windows():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH) as k:
            winreg.QueryValueEx(k, AUTOSTART_REG_NAME)
            return True
    except Exception:
        return False


def _autostart_aktif():
    if IS_WINDOWS:
        return _autostart_aktif_windows()
    return os.path.exists(AUTOSTART_DESKTOP_PATH)


def _set_autostart_windows(aktif):
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_SET_VALUE) as k:
        if aktif:
            winreg.SetValueEx(k, AUTOSTART_REG_NAME, 0, winreg.REG_SZ, _deteksi_perintah_autostart())
        else:
            try:
                winreg.DeleteValue(k, AUTOSTART_REG_NAME)
            except FileNotFoundError:
                pass


_aktifkan_dpi_windows()
app = ctk.CTk(className="wdb-downloader")
app.withdraw()
app.title("WDB Download Manager Pro")
app.geometry("980x620")
app.minsize(420, 320)
app.resizable(True, True)
try:
    app.attributes("-type", "normal")
except Exception:
    pass
app.configure(fg_color=_warna_kerangka("app"))

var_tema = ctk.BooleanVar(value=SYS_THEME["is_dark"])
DEFAULT_CATEGORY_FOLDERS = ("Compressed", "Documents", "Music", "Pictures", "Videos")
frequent_dirs = {}  # {path_norm: {"count": int, "last": float}}


def _folder_unduhan_default():
    dl_dir = os.path.expanduser("~/Downloads")
    try:
        os.makedirs(dl_dir, exist_ok=True)
        return dl_dir
    except Exception:
        return dl_dir if os.path.isdir(dl_dir) else os.path.expanduser("~")


def _siapkan_folder_kategori_default():
    """Membuat folder kategori bawaan di ~/Downloads/ sesuai kategori sidebar utama"""
    base_dl = _folder_unduhan_default()
    hasil = []
    for sub in DEFAULT_CATEGORY_FOLDERS:
        p = os.path.join(base_dl, sub)
        try:
            os.makedirs(p, exist_ok=True)
        except Exception:
            pass
        hasil.append(os.path.normpath(p))
    return hasil


def _dapatkan_set_folder_default():
    base_dl = os.path.normpath(_folder_unduhan_default())
    s = {base_dl}
    for sub in DEFAULT_CATEGORY_FOLDERS:
        s.add(os.path.normpath(os.path.join(base_dl, sub)))
    return s


def _deteksi_idx_kategori_folder(url="", filename="", fmt_idx=None):
    """Mengembalikan indeks 0..5 (Compressed, Documents, Music, Pictures, Videos, General)"""
    if fmt_idx is not None:
        if 5 <= fmt_idx <= 9:
            return 2  # Music
        if 0 <= fmt_idx <= 4:
            return 4  # Videos

    teks = f"{filename or ''} {url or ''}".lower()
    if any(ext in teks for ext in ('.zip', '.rar', '.7z', '.tar', '.gz', '.iso', '.apk', '.exe', '.deb', '.appimage')):
        return 0  # Compressed
    if any(ext in teks for ext in ('.pdf', '.doc', '.docx', '.txt', '.epub', '.rtf', '.xls', '.xlsx', '.ppt', '.csv')):
        return 1  # Documents
    if any(ext in teks for ext in ('.mp3', '.m4a', '.flac', '.wav', '.ogg', '.opus', '.aac')):
        return 2  # Music
    if any(ext in teks for ext in ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.svg')):
        return 3  # Pictures
    if any(k in teks for k in ('.mp4', '.mkv', '.webm', '.ts', '.m3u8', '.mpd', 'youtu', 'tiktok', 'instagram', 'facebook', 'fb.watch')):
        return 4  # Videos
    return 5  # General (~/Downloads)


def _path_dari_idx_kategori(cat_idx):
    """Mengembalikan path folder fisik untuk indeks kategori 0..5"""
    base_dl = _folder_unduhan_default()
    if 0 <= cat_idx < len(DEFAULT_CATEGORY_FOLDERS):
        target = os.path.join(base_dl, DEFAULT_CATEGORY_FOLDERS[cat_idx])
    else:
        target = base_dl
    try:
        os.makedirs(target, exist_ok=True)
    except Exception:
        pass
    return os.path.normpath(target)


def _idx_kategori_dari_path(path_dir):
    """Mencocokkan path ke indeks kategori 0..5, atau 6 jika folder kustom"""
    p = _normalisasi_path_destinasi(path_dir)
    base_dl = os.path.normpath(_folder_unduhan_default())
    if p == base_dl:
        return 5
    for idx, sub in enumerate(DEFAULT_CATEGORY_FOLDERS):
        if p == os.path.normpath(os.path.join(base_dl, sub)):
            return idx
    return 6  # Custom / Last Folder


def _dapatkan_folder_kategori_default(url="", filename="", fmt_idx=None):
    return _path_dari_idx_kategori(_deteksi_idx_kategori_folder(url, filename, fmt_idx=fmt_idx))


def _normalisasi_path_destinasi(raw_path):
    if not raw_path or not isinstance(raw_path, str):
        return ""
    p = raw_path.strip()
    if not p:
        return ""
    try:
        return os.path.normpath(os.path.expanduser(p))
    except Exception:
        return p


def _strip_auto_subfolder_angka(path_dir):
    """Mengelompokkan folder otomatis bernomor (/1, /2, dst.) kembali ke folder induknya"""
    p = _normalisasi_path_destinasi(path_dir)
    if not p:
        return ""
    bn = os.path.basename(p)
    parent = os.path.dirname(p)
    if bn.isdigit() and parent and parent != p and parent not in ("/", os.path.expanduser("~")):
        return parent
    return p


def _catat_destinasi_sering(path_dir):
    p = _strip_auto_subfolder_angka(path_dir)
    if not p:
        return
    ent = frequent_dirs.get(p)
    if isinstance(ent, dict):
        ent["count"] = int(ent.get("count", 0)) + 1
        ent["last"] = time.time()
    else:
        frequent_dirs[p] = {"count": 1, "last": time.time()}
    if len(frequent_dirs) > 100:
        oldest_key = min(frequent_dirs, key=lambda k: float(frequent_dirs[k].get("last", 0.0)))
        frequent_dirs.pop(oldest_key, None)


def _ekspor_frequent_dirs():
    ranked = sorted(
        frequent_dirs.items(),
        key=lambda kv: (int(kv[1].get("count", 0)), float(kv[1].get("last", 0.0))),
        reverse=True
    )[:40]
    return {k: {"count": int(v.get("count", 1)), "last": float(v.get("last", 0.0))} for k, v in ranked}


def _muat_frequent_dirs_dari_config(raw_dict):
    if not isinstance(raw_dict, dict):
        return
    for k, v in raw_dict.items():
        p = _strip_auto_subfolder_angka(k)
        if not p:
            continue
        if isinstance(v, dict):
            cnt = max(1, int(v.get("count", 1)))
            lst = float(v.get("last", 0.0))
        elif isinstance(v, (int, float)):
            cnt = max(1, int(v))
            lst = 0.0
        else:
            continue
        prev = frequent_dirs.get(p)
        if not prev or cnt > prev.get("count", 0):
            frequent_dirs[p] = {"count": cnt, "last": max(lst, prev.get("last", 0.0) if prev else 0.0)}


def _panen_destinasi_dari_riwayat(hist_list):
    """Menyerap frekuensi destinasi lama dari history.json tanpa menggandakan hitungan saat restart"""
    hist_counts = {}
    for item in (hist_list or []):
        p = _strip_auto_subfolder_angka(item.get("path", ""))
        if p:
            hist_counts[p] = hist_counts.get(p, 0) + 1
    for p, cnt in hist_counts.items():
        prev = frequent_dirs.get(p)
        if prev:
            if cnt > prev.get("count", 0):
                prev["count"] = cnt
        else:
            frequent_dirs[p] = {"count": cnt, "last": 0.0}


_siapkan_folder_kategori_default()
var_lokasi = ctk.StringVar(value=_folder_unduhan_default())
var_otomasi = ctk.BooleanVar(value=True)
var_auto_kategori = ctk.BooleanVar(value=True)
var_insecure_tls = ctk.BooleanVar(value=False)
var_url = ctk.StringVar()
var_show_settings = ctk.BooleanVar(value=False)
var_referer = ctk.StringVar()
var_bahasa = ctk.StringVar(value="English")
var_enable_tray = ctk.BooleanVar(value=True)
var_notif_done = ctk.BooleanVar(value=True)
var_notif_pos = ctk.StringVar(value="bottom_right")  # top_left, top_right, bottom_left, bottom_right
var_autostart = ctk.BooleanVar(value=_autostart_aktif())
var_source_dir = ctk.StringVar(value=deteksi_folder_sumber_wdb())
var_auto_check_app_update = ctk.BooleanVar(value=True)
# ── Flag & queue thread-safe agar worker thread tidak pernah menyentuh Tcl/Tk langsung ──
_APP_ALIVE = [True]
_shutting_down = [False]
_ui_event_queue = queue.Queue()
_UI_MAIN_THREAD = threading.main_thread()


def _post_ui(fn):
    """Antrekan callback UI dari thread mana pun (aman dari worker/HTTP thread)."""
    if not _APP_ALIVE[0]:
        return
    try:
        _ui_event_queue.put_nowait(fn)
    except Exception:
        pass


_draining_ui_queue = [False]


def _kuras_ui_queue():
    """Poller ringan di main thread untuk mengeksekusi event UI dari thread latar."""
    if not _APP_ALIVE[0]:
        return
    if _draining_ui_queue[0]:
        return
    _draining_ui_queue[0] = True
    try:
        for _ in range(40):
            try:
                fn = _ui_event_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as e:
                wdb_log.warning("Error callback UI dari queue: %s", e)
    finally:
        _draining_ui_queue[0] = False
        if _APP_ALIVE[0]:
            try:
                app.after(20, _kuras_ui_queue)
            except Exception:
                pass


def _safe_after(ms, fn):
    """Bungkus app.after agar selalu dieksekusi di main thread & tidak crash saat exit."""
    if not _APP_ALIVE[0]:
        return
    if threading.current_thread() is not _UI_MAIN_THREAD:
        if ms <= 0:
            _post_ui(fn)
        else:
            _post_ui(lambda _ms=ms, _fn=fn: _safe_after(_ms, _fn))
        return
    try:
        app.after(ms, fn)
    except Exception:
        pass


_last_user_input_t = [0.0]


def _tandai_aktivitas_user(event=None):
    _last_user_input_t[0] = time.monotonic()


def _user_sedang_aktif(jeda_detik=1.0):
    return (time.monotonic() - _last_user_input_t[0]) < jeda_detik


def _jalankan_warmup_bertahap(daftar_fn, jeda_ms=260, wajib_awal=2):
    """Jalankan jendela utama (Confirmation & Progress) tanpa tertunda input, sisanya saat idle."""
    antrean = list(daftar_fn)
    idx_langkah = [0]

    def _berikutnya():
        if not _APP_ALIVE[0] or not antrean:
            return
        if idx_langkah[0] >= wajib_awal and _user_sedang_aktif(0.7):
            _safe_after(350, _berikutnya)
            return
        idx_langkah[0] += 1
        fn = antrean.pop(0)
        try:
            fn()
        except Exception:
            pass
        if antrean and _APP_ALIVE[0]:
            _safe_after(jeda_ms, _berikutnya)

    _safe_after(0, _berikutnya)


try:
    app.bind_all("<ButtonPress>", _tandai_aktivitas_user, add="+")
    app.bind_all("<KeyPress>", _tandai_aktivitas_user, add="+")
except Exception:
    pass

app.after(20, _kuras_ui_queue)

def get_idx(val, val_list):
    try:
        return val_list.index(val)
    except Exception:
        return 0


def toggle_settings(*args):
    try:
        idx = get_idx(combo_format.get(), FORMAT_VALS)
        if idx >= 10:
            combo_codec.configure(state='disabled')
            combo_bitrate.configure(state='disabled')
            combo_fps.configure(state='disabled')
            entry_start.configure(state='disabled')
            entry_end.configure(state='disabled')
            chk_sponsor.configure(state='disabled')
            chk_thumb.configure(state='disabled')
            chk_subs.configure(state='disabled')
            if idx == 11:
                combo_browser.configure(state='normal')
            else:
                combo_browser.configure(state='disabled')
        else:
            combo_codec.configure(state='normal')
            combo_bitrate.configure(state='normal')
            combo_fps.configure(state='normal')
            combo_browser.configure(state='normal')
            entry_start.configure(state='normal')
            entry_end.configure(state='normal')
            chk_sponsor.configure(state='normal')
            chk_thumb.configure(state='normal')
            chk_subs.configure(state='normal')
    except Exception:
        pass


def simpan_sesi():
    try:
        fmt = get_idx(combo_format.get(), FORMAT_VALS)
        cdc = get_idx(combo_codec.get(), CODEC_VALS)
        bit = get_idx(combo_bitrate.get(), BITRATE_VALS)
        brw = get_idx(combo_browser.get(), COOKIES_VALS)
        fps = get_idx(combo_fps.get(), FPS_VALS)
        conn = get_idx(combo_conn.get(), CONN_VALS)
        data = {
            "tema": var_tema.get(), "lokasi": var_lokasi.get(),
            "otomasi": var_otomasi.get(), "bahasa": var_bahasa.get(),
            "format_idx": fmt, "codec_idx": cdc, "bitrate_idx": bit,
            "fps_idx": fps, "browser_idx": brw, "conn_idx": conn,
            "sponsor": var_sponsor.get(), "thumb": var_thumb.get(),
            "subs": var_subs.get(), "show_settings": var_show_settings.get(),
            "enable_tray": var_enable_tray.get(),
            "notif_done": var_notif_done.get(),
            "notif_pos": var_notif_pos.get(),
            "autostart": var_autostart.get(),
            "source_dir": var_source_dir.get().strip(),
            "auto_kategori": var_auto_kategori.get(),
            "allow_insecure_tls": var_insecure_tls.get(),
            "auto_check_app_update": var_auto_check_app_update.get(),
            "frequent_dirs": _ekspor_frequent_dirs()
        }
        simpan_config(data)
    except Exception:
        pass


def _sanitasi_cmd_riwayat(cmd_list, status_str=""):
    """Selalu menghapus header sensitif (Cookie/Authorization) sebelum perintah ditulis ke history.json"""
    if not cmd_list:
        return []
    out = []
    skip_next = False
    for idx, arg in enumerate(cmd_list):
        if skip_next:
            skip_next = False
            continue
        if arg in ('--add-header', '--header') and idx + 1 < len(cmd_list):
            h_name = str(cmd_list[idx + 1]).split(':', 1)[0].strip().lower()
            if h_name in ('cookie', 'authorization'):
                skip_next = True
                continue
        elif isinstance(arg, str) and arg.startswith(('--header=', '--add-header=')):
            h_name = arg.split('=', 1)[1].split(':', 1)[0].strip().lower()
            if h_name in ('cookie', 'authorization'):
                continue
        out.append(arg)
    return out


_simpan_riwayat_job = [None]


def _tulis_riwayat_sekarang():
    _simpan_riwayat_job[0] = None
    try:
        riwayat_baru = []
        for item_id in all_tree_items:
            if not tree.exists(item_id):
                continue
            vals = tree.item(item_id, "values")
            if len(vals) >= 8:
                t_data = task_data.get(item_id, {})
                riwayat_baru.append({
                    "name": bersihkan_ikon_nama(vals[0]), "progress": vals[1], "size": vals[2],
                    "status": vals[4], "date": vals[5], "path": vals[6],
                    "url": vals[7], "cmd": _sanitasi_cmd_riwayat(t_data.get('cmd', []), vals[4]),
                    "error": t_data.get('error', '')
                })
        simpan_history(riwayat_baru)
    except Exception as e:
        wdb_log.warning("Gagal menyusun riwayat untuk disimpan: %s", e)


def simpan_riwayat(segera=False):
    if _simpan_riwayat_job[0] is not None:
        try:
            app.after_cancel(_simpan_riwayat_job[0])
        except Exception:
            pass
        _simpan_riwayat_job[0] = None
    if segera or not _APP_ALIVE[0]:
        _tulis_riwayat_sekarang()
        return
    try:
        _simpan_riwayat_job[0] = app.after(600, _tulis_riwayat_sekarang)
    except Exception:
        _tulis_riwayat_sekarang()


def muat_sesi():
    data = muat_config()
    if isinstance(data, dict) and data:
        def _clamp_idx(key, val_list, default=0):
            if not val_list:
                return 0
            try:
                idx = int(data.get(key, default))
            except (TypeError, ValueError):
                idx = default
            return max(0, min(idx, len(val_list) - 1))

        def _safe_str(key, default=""):
            v = data.get(key, default)
            return v.strip() if isinstance(v, str) else default

        def _safe_bool(key, default=False):
            v = data.get(key, default)
            return bool(v) if isinstance(v, (bool, int)) else default

        try:
            var_tema.set(SYS_THEME["is_dark"])
            lok_saved = _safe_str("lokasi", "")
            var_lokasi.set(lok_saved if lok_saved else _folder_unduhan_default())
            var_otomasi.set(_safe_bool("otomasi", True))
            var_auto_kategori.set(_safe_bool("auto_kategori", True))
            var_insecure_tls.set(_safe_bool("allow_insecure_tls", False))
            var_auto_check_app_update.set(_safe_bool("auto_check_app_update", True))
            var_show_settings.set(_safe_bool("show_settings", False))
            var_enable_tray.set(_safe_bool("enable_tray", True))
            var_notif_done.set(_safe_bool("notif_done", True))

            pos_saved = _safe_str("notif_pos", "bottom_right")
            if pos_saved not in ("top_left", "top_right", "bottom_left", "bottom_right"):
                pos_saved = "bottom_right"
            var_notif_pos.set(pos_saved)
            var_autostart.set(_autostart_aktif())
            var_source_dir.set(deteksi_folder_sumber_wdb(_safe_str("source_dir", "")))
            _muat_frequent_dirs_dari_config(data.get("frequent_dirs"))

            lang_saved = _safe_str("bahasa", "English")
            if lang_saved not in ("English", "Bahasa Indonesia"):
                lang_saved = "English"
            var_bahasa.set(lang_saved)
            ganti_bahasa(lang_saved, simpan=False)
        except Exception:
            pass

        for key, combo_w, vals_list, def_i in (
            ("format_idx", combo_format, FORMAT_VALS, 0),
            ("codec_idx", combo_codec, CODEC_VALS, 0),
            ("bitrate_idx", combo_bitrate, BITRATE_VALS, 0),
            ("fps_idx", combo_fps, FPS_VALS, 0),
            ("browser_idx", combo_browser, COOKIES_VALS, 0),
            ("conn_idx", combo_conn, CONN_VALS, 3),
        ):
            try:
                combo_w.set(vals_list[_clamp_idx(key, vals_list, def_i)])
            except Exception:
                pass

        try:
            var_sponsor.set(_safe_bool("sponsor", False))
            var_thumb.set(_safe_bool("thumb", True))
            var_subs.set(_safe_bool("subs", False))
        except Exception:
            pass

        for ui_fn in (ubah_tema, toggle_settings, terapkan_ui_settings):
            try:
                ui_fn()
            except Exception:
                pass

    hist_list = muat_history()
    _panen_destinasi_dari_riwayat(hist_list)
    try:
        hist_list = sorted(hist_list, key=lambda x: str(x.get('date', '')), reverse=True)
    except Exception:
        pass
    for item in hist_list:
        try:
            name = beri_ikon_nama(item.get('name', 'Unknown'))
            prog = item.get('progress', '0%')
            stat = item.get('status', 'Unknown')
            tgl = item.get('date', '-')
            size_val = item.get('size', '-')
            # Status non-final apa pun (termasuk tahap persiapan/antre) adalah sisa
            # sesi lama dan harus tampil sebagai Paused, bukan seolah masih aktif.
            stat_low = str(stat).lower()
            if not any(k in stat_low for k in (
                "selesai", "done", "gagal", "failed", "batal", "cancel",
                "jeda", "paused", "complete", "sukses", "berhasil"
            )):
                stat = "Paused"
            item_id = tree.insert("", "end", values=(name, prog, size_val, "-", stat, tgl, item.get('path', ''), item.get('url', '')))
            task_data[item_id] = {
                'cmd': item.get('cmd', []), 'url': item.get('url', ''),
                'dir': item.get('path', ''), 'error': item.get('error', '')
            }
            all_tree_items.append(item_id)
        except Exception:
            pass


def saat_ditutup():
    if _shutting_down[0]:
        return
    _shutting_down[0] = True
    _APP_ALIVE[0] = False
    try:
        try:
            simpan_sesi()
        except Exception:
            pass
        for item_id in list(active_tasks.keys()):
            try:
                bunuh_proses_unduhan(item_id, active_tasks, task_data, bersihkan_frag=False)
                set_tree_col(item_id, 4, "Paused")
            except Exception:
                pass
        try:
            simpan_riwayat(segera=True)
        except Exception:
            pass
        try:
            matikan_agen_tray()
        except Exception:
            pass
        try:
            _hentikan_pemantau_tema()
        except Exception:
            pass
    finally:
        try:
            _pool_cf = globals().get("_confirm_dialog_pool")
            if _pool_cf is not None:
                _pool_cf.destroy_all()
        except Exception:
            pass
        try:
            for _entry in list(_dialog_konfirmasi_registry.daftar_aktif()):
                _p = _entry.get("popup")
                if _p is not None:
                    try:
                        _p.destroy()
                    except Exception:
                        pass
            _dialog_konfirmasi_registry.bersihkan()
        except Exception:
            pass
        try:
            for _pw in list(preloaded_progress_pool):
                try:
                    _pw['window'].destroy()
                except Exception:
                    pass
            preloaded_progress_pool.clear()
            for _ps in list(progress_popups.values()):
                try:
                    _ps['window'].destroy()
                except Exception:
                    pass
            progress_popups.clear()
        except Exception:
            pass
        for _wname in (
            "preloaded_props_win",
            "preloaded_input_win", "preloaded_confirm_win", "preloaded_toast_win",
            "_ac_win", "_tooltip_win"
        ):
            _w = globals().get(_wname)
            if _w is not None:
                try:
                    _w.destroy()
                except Exception:
                    pass
        try:
            app.destroy()
        except Exception:
            pass
        sys.exit(0)


def gain_focus():
    matikan_agen_tray()
    app.deiconify(); app.state('normal'); app.lift(); app.focus_force()


_tray_avail_cache = [None, 0.0]


def _apakah_system_tray_tersedia():
    """Memeriksa ketersediaan host System Tray via D-Bus pada sesi Wayland/GNOME agar jendela tidak hilang"""
    if IS_WINDOWS:
        return True
    de = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    if not IS_WAYLAND and "gnome" not in de:
        return True

    now = time.time()
    if _tray_avail_cache[0] is not None and (now - _tray_avail_cache[1]) < 10.0:
        return _tray_avail_cache[0]

    env = _clean_host_env()
    avail = None
    if shutil.which("busctl"):
        try:
            out = subprocess.check_output(
                [
                    "busctl", "--user", "get-property",
                    "org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher",
                    "org.kde.StatusNotifierWatcher", "IsStatusNotifierHostRegistered"
                ],
                text=True, env=env, stderr=subprocess.DEVNULL, timeout=1
            ).strip().lower()
            avail = ("true" in out)
        except Exception:
            avail = False
    elif shutil.which("gdbus"):
        try:
            out = subprocess.check_output(
                [
                    "gdbus", "call", "--session",
                    "--dest", "org.kde.StatusNotifierWatcher",
                    "--object-path", "/StatusNotifierWatcher",
                    "--method", "org.freedesktop.DBus.Properties.Get",
                    "org.kde.StatusNotifierWatcher", "IsStatusNotifierHostRegistered"
                ],
                text=True, env=env, stderr=subprocess.DEVNULL, timeout=1
            ).strip().lower()
            avail = ("true" in out)
        except Exception:
            avail = False

    if avail is None:
        avail = not IS_WAYLAND
    _tray_avail_cache[0] = avail
    _tray_avail_cache[1] = now
    return avail


def smart_minimize_to_tray():
    if not var_enable_tray.get() or not _apakah_system_tray_tersedia():
        return False
    if jalankan_agen_tray() is False:
        return False
    app.withdraw()
    return True


def handle_close_window():
    if smart_minimize_to_tray():
        return
    if len(active_tasks) > 0:
        is_id = (var_bahasa.get() == "Bahasa Indonesia")
        ok = konfirmasi_wdb(
            "Keluar dari WDB" if is_id else "Exit WDB",
            (
                f"Saat ini ada {len(active_tasks)} unduhan sedang berjalan dan akan dijeda jika aplikasi ditutup.\n\nYakin ingin keluar?"
                if is_id else
                f"There are currently {len(active_tasks)} active downloads that will be paused if you exit.\n\nAre you sure you want to quit?"
            ),
            teks_ok="Keluar" if is_id else "Exit",
            warna_ok="#cf222e",
            hover_ok="#a40e26"
        )
        if not ok:
            return
    saat_ditutup()


def cek_status_minimize():
    try:
        if app.state() == 'iconic':
            smart_minimize_to_tray()
    except Exception:
        pass


def on_unmap(event):
    if event.widget == app:
        app.after(80, cek_status_minimize)


app.protocol("WM_DELETE_WINDOW", handle_close_window)
app.bind("<Unmap>", on_unmap)

import ctypes

_APP_WIN_ICONS = []
_LIBX11_CACHE = [None]


def _cari_file_ikon_wdb():
    """Mencari berkas icon.png dari bundel aplikasi maupun jalur instalasi sistem Linux"""
    kandidat = [
        get_asset_path("icon.png"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png"),
        "/opt/wdb-downloader/icon.png",
        "/usr/share/pixmaps/wdb-downloader.png",
        os.path.join(CONFIG_DIR, "icon.png"),
    ]
    for p in kandidat:
        if p and os.path.isfile(p):
            return p
    return ""


def _muat_libx11():
    if _LIBX11_CACHE[0] is not None:
        return _LIBX11_CACHE[0]
    try:
        lib = ctypes.CDLL("libX11.so.6")
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        lib.XCloseDisplay.restype = ctypes.c_int
        lib.XFlush.argtypes = [ctypes.c_void_p]
        lib.XFlush.restype = ctypes.c_int
        lib.XFree.argtypes = [ctypes.c_void_p]
        lib.XFree.restype = ctypes.c_int
        lib.XQueryTree.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)), ctypes.POINTER(ctypes.c_uint)
        ]
        lib.XQueryTree.restype = ctypes.c_int
        lib.XGetClassHint.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
        lib.XGetClassHint.restype = ctypes.c_int
        lib.XSetClassHint.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
        lib.XSetClassHint.restype = ctypes.c_int
        _LIBX11_CACHE[0] = lib
    except Exception:
        _LIBX11_CACHE[0] = False
    return _LIBX11_CACHE[0]


class _XClassHintIn(ctypes.Structure):
    _fields_ = [("res_name", ctypes.c_char_p), ("res_class", ctypes.c_char_p)]


class _XClassHintOut(ctypes.Structure):
    _fields_ = [("res_name", ctypes.c_void_p), ("res_class", ctypes.c_void_p)]


def _set_x11_wm_class(win, res_name="wdb-downloader", res_class="Wdb-downloader"):
    """
    Menanam WM_CLASS asli pada jendela CTkToplevel (yang default-nya 'toplevel')
    agar xfce4-panel, Cinnamon, GNOME, dan KDE Wayland/X11 langsung mengenali ikon & grup WDB.
    """
    if win is None or win is app:
        return
    lib = _muat_libx11()
    if not lib:
        return
    dpy = None
    try:
        if not win.winfo_exists():
            return
        win.update_idletasks()
        cur_xid = int(win.winfo_id())
        if cur_xid <= 0:
            return
        dpy = lib.XOpenDisplay(None)
        if not dpy:
            return

        target_xid = None
        root_xid = ctypes.c_ulong(0)
        for _ in range(4):
            out = _XClassHintOut()
            if lib.XGetClassHint(dpy, cur_xid, ctypes.byref(out)):
                if out.res_name:
                    lib.XFree(out.res_name)
                if out.res_class:
                    lib.XFree(out.res_class)
                target_xid = cur_xid
                break
            parent_xid = ctypes.c_ulong(0)
            children_ptr = ctypes.POINTER(ctypes.c_ulong)()
            n_children = ctypes.c_uint(0)
            ok = lib.XQueryTree(
                dpy, cur_xid, ctypes.byref(root_xid), ctypes.byref(parent_xid),
                ctypes.byref(children_ptr), ctypes.byref(n_children)
            )
            if children_ptr:
                lib.XFree(children_ptr)
            if not ok or parent_xid.value == 0 or parent_xid.value == root_xid.value:
                break
            cur_xid = parent_xid.value

        if not target_xid:
            try:
                frm_xid = int(win.wm_frame(), 16)
                if frm_xid and frm_xid != root_xid.value:
                    target_xid = frm_xid
            except Exception:
                pass

        if target_xid:
            hint = _XClassHintIn(res_name.encode("utf-8"), res_class.encode("utf-8"))
            lib.XSetClassHint(dpy, target_xid, ctypes.byref(hint))
            lib.XFlush(dpy)
    except Exception:
        pass
    finally:
        if dpy:
            try:
                lib.XCloseDisplay(dpy)
            except Exception:
                pass


def _muat_ikon_jendela_multi_ukuran():
    """Memuat ikon WDB multi-ukuran (16-64px) secara permanen di RAM agar terbaca xfwm4/XFCE & tidak terhapus GC"""
    if _APP_WIN_ICONS:
        return _APP_WIN_ICONS
    icon_path = _cari_file_ikon_wdb()
    if not icon_path:
        return _APP_WIN_ICONS
    try:
        from PIL import Image
        base_img = Image.open(icon_path).convert("RGBA")
        resample = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS
        for sz in (64, 48, 32, 24, 16):
            resized = base_img.resize((sz, sz), resample)
            buf = io.BytesIO()
            resized.save(buf, format="PNG")
            _APP_WIN_ICONS.append(tk.PhotoImage(data=base64.b64encode(buf.getvalue()).decode("ascii")))
    except Exception:
        try:
            _APP_WIN_ICONS.append(tk.PhotoImage(file=icon_path))
        except Exception:
            pass
    return _APP_WIN_ICONS


def _pasang_ikon_jendela(win, set_default=False):
    """Memasang ikon WDB & WM_CLASS 1x per jendela (tidak dikirim ulang di setiap deiconify/Map)."""
    if win is None:
        return
    if not getattr(win, "_wdb_icon_applied", False):
        win._wdb_icon_applied = True
        icons = _muat_ikon_jendela_multi_ukuran()
        if icons:
            try:
                win.wm_iconphoto(set_default, *icons)
            except Exception:
                try:
                    win.iconphoto(set_default, icons[0])
                except Exception:
                    pass
        if IS_WINDOWS:
            try:
                ico_path = get_asset_path("icon.ico")
                if os.path.isfile(ico_path):
                    if set_default:
                        win.iconbitmap(default=ico_path)
                    else:
                        win.iconbitmap(ico_path)
            except Exception:
                pass

    if win is not app and not getattr(win, "_wdb_icon_bound", False):
        win._wdb_icon_bound = True

        def _set_wm_once(event=None, target=win):
            if event is not None and event.widget is not target:
                return
            if getattr(target, "_wdb_prerendering", False):
                return
            if getattr(target, "_wdb_wm_class_set", False):
                return
            try:
                if target.winfo_exists():
                    target._wdb_wm_class_set = True
                    app.after(80, lambda t=target: _set_x11_wm_class(t) if t.winfo_exists() else None)
            except Exception:
                pass

        try:
            win.bind("<" + "Map" + ">", _set_wm_once, add="+")
        except Exception:
            pass


def _geometri_tengah_jendela(w, h, parent_win=None):
    """
    Di Wayland: serahkan posisi ke kompositor (cukup WxH) agar muncul di monitor aktif.
    Di X11: pusatkan di monitor utama (workarea) atau di tengah parent agar aman di dual-monitor.
    """
    if IS_WAYLAND:
        return f"{w}x{h}"
    if parent_win is not None:
        try:
            if parent_win.winfo_exists() and parent_win.winfo_viewable():
                px = parent_win.winfo_rootx() + max(0, (parent_win.winfo_width() - w) // 2)
                py = parent_win.winfo_rooty() + max(0, (parent_win.winfo_height() - h) // 2)
                return f"{w}x{h}+{px}+{py}"
        except Exception:
            pass
    try:
        wa_x, wa_y, wa_w, wa_h = _dapatkan_area_layar_notifikasi()
        x = wa_x + max(0, (wa_w - w) // 2)
        y = wa_y + max(0, (wa_h - h) // 2)
        return f"{w}x{h}+{x}+{y}"
    except Exception:
        x = max(0, (app.winfo_screenwidth() - w) // 2)
        y = max(0, (app.winfo_screenheight() - h) // 2)
        return f"{w}x{h}+{x}+{y}"


def _buat_toplevel_wdb(win_type="dialog"):
    """Membuat CTkToplevel tersembunyi dengan WM_CLASS WDB, grup jendela, dan ikon multi-ukuran"""
    win = ctk.CTkToplevel(app)
    win.withdraw()
    win._wdb_win_type = win_type
    try:
        win.attributes("-type", win_type)
    except Exception:
        pass
    try:
        win.wm_group(app)
    except Exception:
        pass
    _pasang_ikon_jendela(win, set_default=False)
    return win


def _deteksi_perintah_autostart():
    """Menghasilkan perintah Exec yang valid baik untuk binary (PyInstaller/Nuitka/AppImage) maupun skrip .py"""
    if IS_WINDOWS:
        if getattr(sys, "frozen", False) or ("__compiled__" in globals()):
            return subprocess.list2cmdline([sys.executable, "--tray"])
        py_bin = sys.executable
        pyw = os.path.join(os.path.dirname(py_bin), "pythonw.exe")
        if not os.path.isfile(pyw):
            pyw = re.sub(r"python(\w*)\.exe$", r"pythonw\1.exe", py_bin, flags=re.IGNORECASE)
        if os.path.isfile(pyw):
            py_bin = pyw
        return subprocess.list2cmdline([py_bin, os.path.abspath(__file__), "--tray"])

    def _q(p):
        return f'"{p}"' if (" " in p) else p

    # 1. Jika dijalankan sebagai AppImage atau Nuitka onefile
    for env_k in ("APPIMAGE", "NUITKA_ONEFILE_BINARY"):
        p_env = os.environ.get(env_k, "").strip()
        if p_env and os.path.isfile(p_env):
            return f"{_q(p_env)} --tray"

    argv0 = sys.argv[0] if sys.argv else ""
    argv0_path = ""
    if argv0:
        if os.path.sep in argv0:
            argv0_path = os.path.abspath(argv0)
        else:
            argv0_path = shutil.which(argv0) or os.path.abspath(argv0)

    # 2. Jika dijalankan sebagai binary executable (misal /opt/wdb-downloader/wdb-downloader)
    is_compiled = (
        getattr(sys, "frozen", False)
        or ("__compiled__" in globals())
        or (argv0_path and os.path.isfile(argv0_path) and not argv0_path.lower().endswith(".py"))
    )
    if is_compiled:
        try:
            proc_exe = os.path.realpath("/proc/self/exe")
        except Exception:
            proc_exe = ""
        for cand in (argv0_path, proc_exe, sys.executable):
            if cand and os.path.isfile(cand) and not os.path.basename(cand).lower().startswith("python"):
                return f"{_q(cand)} --tray"
        if argv0_path and os.path.isfile(argv0_path):
            return f"{_q(argv0_path)} --tray"

    # 3. Mode skrip Python (.py)
    py_bin = sys.executable if (sys.executable and os.path.isfile(sys.executable)) else (shutil.which("python3") or "/usr/bin/python3")
    script_abs = argv0_path if (argv0_path and os.path.isfile(argv0_path)) else os.path.abspath(__file__)
    return f"{_q(py_bin)} {_q(script_abs)} --tray"


def _tulis_file_autostart():
    os.makedirs(os.path.dirname(AUTOSTART_DESKTOP_PATH), exist_ok=True)
    exec_cmd = _deteksi_perintah_autostart()
    icon_src = get_asset_path("icon.png")
    icon_abs = icon_src
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        icon_persist = os.path.join(CONFIG_DIR, "icon.png")
        if os.path.isfile(icon_src):
            shutil.copy2(icon_src, icon_persist)
            icon_abs = icon_persist
    except Exception:
        pass
    isi_desktop = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        "Name=WDB Download Manager Pro\n"
        "Comment=Start WDB Download Manager in System Tray\n"
        f"Exec={exec_cmd}\n"
        f"Icon={icon_abs}\n"
        "Terminal=false\n"
        "Categories=Network;FileTransfer;\n"
        "StartupNotify=false\n"
        "X-GNOME-Autostart-enabled=true\n"
        "X-GNOME-Autostart-Delay=3\n"
        "X-MATE-Autostart-enabled=true\n"
        "X-XFCE-Autostart-enabled=true\n"
        "Hidden=false\n"
    )
    with open(AUTOSTART_DESKTOP_PATH, "w", encoding="utf-8") as f:
        f.write(isi_desktop)
    try:
        os.chmod(AUTOSTART_DESKTOP_PATH, 0o755)
    except Exception:
        pass


def _perbaiki_autostart_jika_rusak():
    """Memperbaiki otomatis file autostart lama jika perintah Exec-nya mengarah ke file yang tidak ada"""
    if IS_WINDOWS:
        return
    if not os.path.exists(AUTOSTART_DESKTOP_PATH):
        return
    try:
        import shlex
        with open(AUTOSTART_DESKTOP_PATH, "r", encoding="utf-8", errors="ignore") as f:
            isi = f.read()
        m = re.search(r"^Exec=(.+)$", isi, re.MULTILINE)
        if not m:
            _tulis_file_autostart()
            return
        parts = shlex.split(m.group(1).strip())
        if not parts:
            _tulis_file_autostart()
            return
        prog = parts[0]
        prog_valid = os.path.isfile(prog) if os.path.sep in prog else (shutil.which(prog) is not None)
        if not prog_valid:
            _tulis_file_autostart()
    except Exception:
        pass


def toggle_autostart():
    """Mengaktifkan atau menonaktifkan Auto-Start WDB di background langsung ke System Tray (XDG Autostart)"""
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    aktif = var_autostart.get()
    try:
        if IS_WINDOWS:
            _set_autostart_windows(aktif)
        elif aktif:
            _tulis_file_autostart()
        else:
            if os.path.exists(AUTOSTART_DESKTOP_PATH):
                os.remove(AUTOSTART_DESKTOP_PATH)
        simpan_sesi()
    except Exception as e:
        var_autostart.set(_autostart_aktif())
        messagebox.showerror(
            "Error Auto-Start",
            f"Gagal mengatur Auto-Start: {str(e)}" if is_id else f"Failed to configure Auto-Start: {str(e)}"
        )


_perbaiki_autostart_jika_rusak()


_pasang_ikon_jendela(app, set_default=True)


def cek_url_sedang_aktif(url):
    """Cek hanya proses yang benar-benar berjalan/antre, bukan seluruh riwayat.

    Item riwayat berstatus Paused/Jeda (termasuk sisa tahap persiapan seperti
    "Fetching page..." atau "Queued (Batch)") tidak boleh memblokir tautan baru
    dari ekstensi. Pemeriksaan ini sengaja tidak menyentuh widget Tk agar aman
    dipanggil dari thread server HTTP.
    """
    if not url or not _APP_ALIVE[0]:
        return False

    url_norm = bersihkan_url_cloudflare(str(url).strip())

    def _url_sama(u):
        if not u:
            return False
        return bersihkan_url_cloudflare(str(u).strip()) == url_norm

    try:
        # active_tasks hanya berisi proses yang masih hidup. Proses yang dijeda
        # atau dibatalkan tidak boleh dianggap sebagai unduhan yang sedang jalan.
        for item_id, t_run in list(active_tasks.items()):
            if not isinstance(t_run, dict):
                continue
            if t_run.get('paused', False) or t_run.get('canceled', False):
                continue
            if _url_sama(task_data.get(item_id, {}).get('url', '')):
                return True

        # Item batch yang belum sempat masuk active_tasks tetap dianggap antre.
        for item_id in list(batch_download_queue):
            if _url_sama(task_data.get(item_id, {}).get('url', '')):
                return True

        # Jembatan singkat saat restart/limit-change: proses lama sudah berhenti
        # tetapi proses baru belum terdaftar di active_tasks.
        now = time.time()
        for item_id, info in list(task_data.items()):
            if not isinstance(info, dict) or item_id in active_tasks:
                continue
            if not (info.get('reloading_limit', False) or info.get('starting_until', 0) > now):
                continue
            if _url_sama(info.get('url', '')):
                return True
    except Exception:
        pass
    return False


batch_session = {
    'waiting_confirm': False,
    'active': False,
    'canceled': False,
    'start_now': True,
    'save_dir': '',
    'custom_title': '',
    'fmt_idx': None,
    'brw_idx': None,
    'buffer': []
}


def _proses_antrean_batch_otomatis():
    """Menjalankan item berikutnya dari antrean batch sesuai batas concurrent tanpa balapan thread"""
    now = time.time()
    sedang_jalan = len(active_tasks) + sum(
        1 for iid, d in task_data.items()
        if iid not in active_tasks and d.get('starting_until', 0) > now
    )
    slots_free = max(1, batch_max_concurrent) - sedang_jalan
    while slots_free > 0 and batch_download_queue:
        next_iid = batch_download_queue.pop(0)
        if next_iid in task_data and tree.exists(next_iid) and next_iid not in active_tasks:
            task_data[next_iid]['starting_until'] = now + 4.0
            restart_task(next_iid)
            slots_free -= 1


def _masukkan_item_batch_ke_antrean(url_baru, referer_baru="", filename_baru="", extra_headers=None):
    """Memasukkan 1 episode dari ekstensi ke antrean WDB memakai folder & pengaturan hasil Download Confirmation"""
    if not url_baru or cek_url_sedang_aktif(url_baru):
        return

    target_dir = batch_session['save_dir'] if (batch_session['active'] and batch_session['save_dir']) else var_lokasi.get().strip()
    if not target_dir:
        return

    custom_title = batch_session.get('custom_title', '').strip() if batch_session['active'] else ''
    if custom_title and filename_baru:
        m_ep = re.search(r'((?:Episode|Eps?|Ep)\s*\.?\s*\d+.*)$', filename_baru, flags=re.IGNORECASE)
        if m_ep:
            filename_baru = f"{custom_title} - {m_ep.group(1).strip()}"
        else:
            ext_fn = os.path.splitext(filename_baru)[1] or ".mp4"
            filename_baru = f"{custom_title}{ext_fn}"

    url_low = url_baru.lower()
    is_tiktok_cdn = any(k in url_low for k in ('tiktok.com/video/tos', 'tiktokcdn', 'byteoversea', 'ibytedtos', 'mime_type=video_'))
    is_raw_media = any(c in url_low for c in ('.m3u8', '.mpd', '.ts')) and not is_tiktok_cdn

    base_fmt = batch_session['fmt_idx'] if (batch_session['active'] and batch_session['fmt_idx'] is not None) else get_idx(combo_format.get(), FORMAT_VALS)
    base_brw = batch_session['brw_idx'] if (batch_session['active'] and batch_session['brw_idx'] is not None) else get_idx(combo_browser.get(), COOKIES_VALS)

    if is_tiktok_cdn:
        eff_fmt = 11
        eff_brw = base_brw if base_brw > 0 else 3
    elif is_raw_media:
        eff_fmt = base_fmt if base_fmt < 10 else 0
        eff_brw = 0
    else:
        eff_fmt = base_fmt
        eff_brw = base_brw

    saved_url = var_url.get()
    saved_ref = var_referer.get()
    var_url.set(url_baru)
    var_referer.set(referer_baru)

    iid = mulai_unduh(
        start_now=False,
        custom_filename=filename_baru,
        override_dir=target_dir,
        override_fmt_idx=eff_fmt,
        override_brw_idx=eff_brw,
        force_no_autofolder=True,
        skip_save_sesi=True,
        extra_headers=extra_headers
    )

    var_url.set(saved_url)
    var_referer.set(saved_ref)

    if iid:
        is_id = (var_bahasa.get() == "Bahasa Indonesia")
        if batch_session.get('start_now', True):
            set_tree_col(iid, 4, "Antre (Batch)" if is_id else "Queued (Batch)")
            batch_download_queue.append(iid)
            _proses_antrean_batch_otomatis()
        else:
            set_tree_col(iid, 4, "Jeda" if is_id else "Paused")


def _tangani_permintaan_ekstensi(u, r, fn, hdrs=None, hints=None):
    hdrs = hdrs or {}
    hints = hints or {}
    if fn and fn.startswith("[WDB_BATCH_SETUP]"):
        tampilkan_popup_batch_setup(u, r, fn[len("[WDB_BATCH_SETUP]"):].strip(), extra_headers=hdrs, hints=hints)
    elif fn and fn.startswith("[WDB_BATCH]"):
        clean_fn = fn[len("[WDB_BATCH]"):].strip()
        if batch_session['canceled']:
            return
        if batch_session['waiting_confirm']:
            batch_session['buffer'].append((u, r, clean_fn, hdrs))
        else:
            _masukkan_item_batch_ke_antrean(u, r, clean_fn, hdrs)
    else:
        tampilkan_popup_xdm(u, r, fn, hdrs, hints)


mulai_server_ekstensi(
    on_download_req=lambda u, r, fn, hdrs=None, hints=None: _post_ui(
        lambda _u=u, _r=r, _fn=fn, _h=dict(hdrs or {}), _hi=dict(hints or {}): _tangani_permintaan_ekstensi(_u, _r, _fn, _h, _hi)
    ),
    on_focus_req=lambda: _post_ui(gain_focus),
    on_quit_req=lambda: _post_ui(saat_ditutup),
    is_url_active_fn=cek_url_sedang_aktif
)

# Jika booting dalam mode --tray, langsung tampilkan ikon system tray begitu server port 6868 siap
if "--tray" in sys.argv:
    if jalankan_agen_tray() is False:
        app.deiconify()
    else:
        app.withdraw()


import colorsys

preloaded_progress_pool = []


def _prerender_jendela_di_ram(win, w, h, target_x=None, target_y=None, extra_warmup_fn=None):
    """Memanaskan layout & kanvas widget di RAM tanpa memetakan jendela ke X11 (bebas lag compositor)."""
    if win is None or not win.winfo_exists():
        return
    try:
        win.withdraw()
        target_geom = (
            f"{w}x{h}" if IS_WAYLAND
            else (
                _geometri_tengah_jendela(w, h)
                if (target_x is None or target_y is None)
                else f"{w}x{h}+{target_x}+{target_y}"
            )
        )
        win.geometry(target_geom)
        if extra_warmup_fn:
            extra_warmup_fn()
        win.update_idletasks()
        win._wdb_prerendered = True
    except Exception:
        pass

def _set_opt_jika_beda(opt_w, val):
    """Lewati CTkOptionMenu.set() jika nilainya sudah sama agar tidak memicu redraw kanvas."""
    try:
        if opt_w.get() != val:
            opt_w.set(val)
    except Exception:
        try:
            opt_w.set(val)
        except Exception:
            pass


def _tampilkan_jendela_instan(win, geom=None, topmost=True, topmost_ms=200):
    """Menampilkan CTkToplevel secara atomik (1 frame utuh) tanpa efek menggulung di X11."""
    if win is None or not win.winfo_exists():
        return
    if geom:
        win.geometry(geom)
    if IS_WAYLAND or IS_WINDOWS:
        win.update_idletasks()
        win.deiconify()
        win.lift()
        win.focus_force()
        return

    try:
        win.update_idletasks()
        try:
            win.attributes('-alpha', 0.0)
        except Exception:
            pass
        win.deiconify()
        win.update()
    finally:
        try:
            win.attributes('-alpha', 1.0)
        except Exception:
            pass
    if topmost:
        try:
            win.attributes('-topmost', True)
        except Exception:
            pass
    win.lift()
    win.focus_force()
    if topmost:
        app.after(topmost_ms, lambda w=win: w.attributes('-topmost', False) if w.winfo_exists() else None)


def _warna_kontras_aksen(hex_col, shift_deg):
    """Menghasilkan warna kontras dengan menggeser hue dari warna aksen sistem"""
    try:
        hx = hex_col.lstrip("#")
        r, g, b = int(hx[0:2], 16) / 255.0, int(hx[2:4], 16) / 255.0, int(hx[4:6], 16) / 255.0
        h, l, s = colorsys.rgb_to_hls(r, g, b)
        h_baru = (h + (shift_deg / 360.0)) % 1.0
        s_baru = max(0.72, s)
        l_baru = 0.56 if SYS_THEME["is_dark"] else 0.45
        rn, gn, bn = colorsys.hls_to_rgb(h_baru, l_baru, s_baru)
        return "#{:02x}{:02x}{:02x}".format(int(rn * 255), int(gn * 255), int(bn * 255))
    except Exception:
        return "#e67e22" if shift_deg < 180 else "#e04f80"


def _baca_limit_dari_cmd(cmd_list):
    """Membaca nilai speed limit yang tertanam pada argumen perintah yt-dlp / aria2c (termasuk mode handoff)"""
    if not cmd_list:
        return ""
    for idx, arg in enumerate(cmd_list):
        if arg in ("-r", "--limit-rate") and idx + 1 < len(cmd_list):
            return str(cmd_list[idx + 1]).strip()
        elif arg.startswith("--limit-rate="):
            return arg.split("=", 1)[1].strip()
        elif arg.startswith("--max-overall-download-limit="):
            return arg.split("=", 1)[1].strip()
        elif arg.startswith("--max-download-limit="):
            return arg.split("=", 1)[1].strip()
        elif arg.startswith("aria2c:") and "--max-overall-download-limit=" in arg:
            m = re.search(r"--max-overall-download-limit=([0-9.]+[KMG]?)", arg, re.IGNORECASE)
            if m:
                return m.group(1).strip()
    return ""


def _perbarui_limit_pada_cmd(cmd_list, limit_val, orig_conc=None):
    """
    Menyuntikkan atau menghapus argumen pembatas kecepatan pada yt-dlp, aria2c murni, dan aria2c handoff.
    Saat limit aktif pada yt-dlp, --concurrent-fragments dikunci ke 1 agar --limit-rate tidak dikalikan N thread.
    Saat limit dimatikan (Unlimited), --concurrent-fragments dikembalikan ke nilai aslinya (orig_conc).
    """
    if not cmd_list:
        return cmd_list
    lim = str(limit_val).strip().upper()
    exe_name = os.path.basename(cmd_list[0]).lower() if cmd_list else ""
    is_aria2_pure = ("aria2" in exe_name)

    baru = []
    skip_next = False
    replace_conc_next = False
    has_conc_arg = False

    for arg in cmd_list:
        if skip_next:
            skip_next = False
            continue
        if replace_conc_next:
            replace_conc_next = False
            if lim:
                baru.append("1")
            else:
                baru.append(str(orig_conc) if orig_conc else arg)
            continue
        if arg in ("-r", "--limit-rate"):
            skip_next = True
            continue
        if arg.startswith(("--limit-rate=", "--max-overall-download-limit=", "--max-download-limit=")):
            continue
        if arg in ("-N", "--concurrent-fragments") and not is_aria2_pure:
            has_conc_arg = True
            replace_conc_next = True
            baru.append("--concurrent-fragments")
            continue
        if arg.startswith("--concurrent-fragments=") and not is_aria2_pure:
            has_conc_arg = True
            if lim:
                baru.append("--concurrent-fragments=1")
            else:
                val_lama = arg.split("=", 1)[1]
                baru.append(f"--concurrent-fragments={orig_conc if orig_conc else val_lama}")
            continue
        if arg.startswith("aria2c:"):
            arg = re.sub(r"\s*--max-(?:overall-)?download-limit=[^\s]+", "", arg)
            if lim:
                arg = f"{arg} --max-overall-download-limit={lim}"
        baru.append(arg)

    if lim:
        if is_aria2_pure:
            baru.insert(1, f"--max-overall-download-limit={lim}")
        else:
            if not has_conc_arg:
                baru.insert(1, "1")
                baru.insert(1, "--concurrent-fragments")
            baru.insert(1, lim)
            baru.insert(1, "--limit-rate")
    return baru


def _terapkan_speed_limit_ke_tugas(item_id, limit_str, set_global=False):
    """Menerapkan batas kecepatan secara langsung (on-the-fly) tanpa memicu status Stopped/Canceled palsu"""
    global global_speed_limit
    lim_clean = str(limit_str).strip().upper()
    if lim_clean and lim_clean.isdigit():
        lim_clean += "K"

    if set_global:
        global_speed_limit = lim_clean
        perbarui_zebra_dan_status()

    if not item_id or item_id not in task_data:
        return

    t_info = task_data[item_id]
    old_cmd = t_info.get('cmd', [])
    if not old_cmd:
        return

    # Simpan jumlah concurrent-fragments asli sebelum dikunci ke 1 oleh Speed Limiter
    if not t_info.get('orig_conc_frags'):
        orig_c = None
        for flag in ('--concurrent-fragments', '-N'):
            if flag in old_cmd:
                try:
                    c_val = int(old_cmd[old_cmd.index(flag) + 1])
                    if c_val > 1:
                        orig_c = str(c_val)
                    break
                except Exception:
                    pass
        t_info['orig_conc_frags'] = orig_c or (combo_conn.get() if combo_conn.get() else "8")

    new_cmd = _perbarui_limit_pada_cmd(old_cmd, lim_clean, orig_conc=t_info.get('orig_conc_frags'))
    t_info['cmd'] = new_cmd
    t_info['speed_limit'] = lim_clean
    simpan_riwayat()

    is_running_or_reloading = (item_id in active_tasks) or t_info.get('reloading_limit', False)
    if not is_running_or_reloading:
        return

    if item_id in active_tasks:
        was_paused = active_tasks[item_id].get('paused', False)
        t_info['was_paused_before_reload'] = was_paused
    else:
        was_paused = t_info.get('was_paused_before_reload', False)

    seq = t_info.get('reload_seq', 0) + 1
    t_info['reload_seq'] = seq
    t_info['reloading_limit'] = True
    t_info['preserve_progress'] = True

    # Beri umpan balik instan pada indikator kecepatan saat mesin sedang restart menerapkan limit baru
    if not was_paused:
        is_id_now = (var_bahasa.get() == "Bahasa Indonesia")
        set_tree_col(item_id, 3, "-")
        if item_id in progress_popups:
            try:
                progress_popups[item_id]['lbl_spd'].configure(
                    text="Kecepatan: Menyesuaikan..." if is_id_now else "Speed: Adjusting..."
                )
            except Exception:
                pass

    old_task = active_tasks.get(item_id)
    old_proc = old_task.get('process') if old_task else None

    # Hentikan proses lama tanpa menghapus fragmen
    bunuh_proses_unduhan(item_id, active_tasks, task_data, bersihkan_frag=False)

    def _worker_hot_reload(my_seq=seq, old_t=old_task, old_p=old_proc, paused_state=was_paused):
        # 1. Tunggu proses lama benar-benar mati di OS
        if old_p is not None:
            t0 = time.time()
            while old_p.poll() is None and (time.time() - t0) < 2.5:
                time.sleep(0.03)
        # 2. Tunggu blok finally pada thread lama selesai menghapus old_t dari active_tasks
        if old_t is not None:
            t1 = time.time()
            while active_tasks.get(item_id) is old_t and (time.time() - t1) < 1.0:
                time.sleep(0.02)

        if not _APP_ALIVE[0]:
            return

        # Jika ada klik Apply baru yang lebih mutakhir, batalkan thread transisi lama ini
        if task_data.get(item_id, {}).get('reload_seq') != my_seq:
            return

        if paused_state:
            t_info['reloading_limit'] = False
            is_id_now = (var_bahasa.get() == "Bahasa Indonesia")
            _safe_after(0, lambda: [
                set_tree_col(item_id, 4, "Jeda" if is_id_now else "Paused"),
                set_tree_col(item_id, 3, "-"),
                seleksi_berubah(None)
            ])
            return

        cmd_terbaru = t_info.get('cmd', new_cmd)
        cb = buat_callbacks_engine()
        _safe_after(150, lambda: t_info.update({'reloading_limit': False}) if t_info.get('reload_seq') == my_seq else None)
        jalankan_tugas_unduhan(item_id, cmd_terbaru, t_info['dir'], t_info['url'], False, active_tasks, task_data, cb)

    threading.Thread(target=_worker_hot_reload, daemon=True).start()


def _buat_progress_window_ram(prerender=True):
    """
    Membangun jendela WDB Progress bergaya MDM/IDM lengkap dengan Tab 'Download status'
    & 'Speed Limiter' serta baris koneksi sesuai konfigurasi aktif di dalam RAM.
    """
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    prog_win = _buat_toplevel_wdb(win_type="normal")
    prog_win.withdraw()
    prog_win.title("WDB Progress")

    w_pop, h_pop = 560, 475
    prog_win.geometry(_geometri_tengah_jendela(w_pop, h_pop))
    prog_win.minsize(500, 400)
    _pasang_ikon_jendela(prog_win)

    prog_win.configure(fg_color=SYS_THEME["bg_window"])

    slot = {
        'item_id': None,
        'num_conn': 8,
        'hidden': True,
        'max_pct': 0.0,
        'details_shown': True,
        'active_tab': None,
        'pause_packed': True,
        'open_packed': False,
        'ref_frag_bytes': [4 * 1024 * 1024],
        'seen_frags': {},
        'frag_max_ratio': {},
        'max_conn_bytes': [0] * 32,
        'max_induk_bytes': [0],
        'indeterminate': False,
        'anim_running': False,
        'monitor_job': None
    }

    # HEADER TAB ALA MDM ("Download status" | "Speed Limiter")
    tabs_bar = ctk.CTkFrame(prog_win, fg_color="transparent")
    tabs_bar.pack(fill="x", padx=18, pady=(10, 4))

    top_card = ctk.CTkFrame(
        prog_win, height=114, fg_color=SYS_THEME["bg_card"], corner_radius=6,
        border_width=1, border_color=SYS_THEME["border"]
    )
    top_card.pack(fill="x", padx=18, pady=(0, 8))
    top_card.pack_propagate(False)

    tab_status_frame = ctk.CTkFrame(top_card, fg_color="transparent")
    tab_limiter_frame = ctk.CTkFrame(top_card, fg_color="transparent")

    def switch_prog_tab(nama_tab, force_colors=False):
        tab_berubah = (slot.get('active_tab') != nama_tab)
        slot['active_tab'] = nama_tab
        if nama_tab == "status":
            if tab_berubah:
                tab_limiter_frame.pack_forget()
                tab_status_frame.pack(fill="both", expand=True, padx=12, pady=8)
            if tab_berubah or force_colors:
                btn_tab_status.configure(
                    fg_color=SYS_THEME["accent"], text_color=SYS_THEME["accent_fg"],
                    hover_color=SYS_THEME["accent_hover"]
                )
                btn_tab_limiter.configure(
                    fg_color=SYS_THEME["bg_header"], text_color=SYS_THEME["fg_muted"],
                    hover_color=SYS_THEME["bg_card"]
                )
        else:
            if tab_berubah:
                tab_status_frame.pack_forget()
                tab_limiter_frame.pack(fill="both", expand=True, padx=12, pady=6)
            if tab_berubah or force_colors:
                btn_tab_limiter.configure(
                    fg_color=SYS_THEME["accent"], text_color=SYS_THEME["accent_fg"],
                    hover_color=SYS_THEME["accent_hover"]
                )
                btn_tab_status.configure(
                    fg_color=SYS_THEME["bg_header"], text_color=SYS_THEME["fg_muted"],
                    hover_color=SYS_THEME["bg_card"]
                )

    btn_tab_status = ctk.CTkButton(
        tabs_bar, text="Status unduhan" if is_id else "Download status",
        width=135, height=26, corner_radius=5,
        font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"),
        command=lambda: switch_prog_tab("status")
    )
    btn_tab_status.pack(side="left", padx=(0, 4))

    btn_tab_limiter = ctk.CTkButton(
        tabs_bar, text="Pembatas Kecepatan" if is_id else "Speed Limiter",
        width=135, height=26, corner_radius=5,
        font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"),
        command=lambda: switch_prog_tab("limiter")
    )
    btn_tab_limiter.pack(side="left")

    # ISI TAB 1: DOWNLOAD STATUS
    lbl_title = ctk.CTkLabel(
        tab_status_frame, text="WDB Progress", text_color=SYS_THEME["fg_text"],
        font=ctk.CTkFont(family=SYS_FONT, size=13, weight="bold"), anchor="w", justify="left"
    )
    lbl_title.pack(fill="x", pady=(0, 4))

    f_stat_size = ctk.CTkFrame(tab_status_frame, fg_color="transparent")
    f_stat_size.pack(fill="x")
    lbl_stat = ctk.CTkLabel(
        f_stat_size, text="Memulai koneksi..." if is_id else "Starting connection...",
        font=ctk.CTkFont(family=SYS_FONT, size=12), text_color=SYS_THEME["fg_muted"], anchor="w"
    )
    lbl_stat.pack(side="left")
    lbl_size = ctk.CTkLabel(
        f_stat_size, text="Size: -",
        font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"), text_color=SYS_THEME["accent"]
    )
    lbl_size.pack(side="right")

    f_info = ctk.CTkFrame(tab_status_frame, fg_color="transparent")
    f_info.pack(fill="x", pady=(4, 0))
    lbl_pct = ctk.CTkLabel(
        f_info, text="Mengunduh: 0%" if is_id else "Downloading: 0%",
        text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=13, weight="bold")
    )
    lbl_pct.pack(side="left")
    lbl_spd = ctk.CTkLabel(
        f_info, text="Kecepatan: -" if is_id else "Speed: -",
        text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12)
    )
    lbl_spd.pack(side="right")

    # ISI TAB 2: SPEED LIMITER ALA MDM / IDM
    var_use_limit = tk.BooleanVar(value=False)
    var_global_limit_chk = tk.BooleanVar(value=False)

    f_lim_top = ctk.CTkFrame(tab_limiter_frame, fg_color="transparent")
    f_lim_top.pack(fill="x", pady=(0, 6))

    def _sync_limiter_widgets_state():
        st = "normal" if var_use_limit.get() else "disabled"
        ent_lim_speed.configure(state=st)
        combo_lim_unit.configure(state=st)

    chk_use_limit = ctk.CTkCheckBox(
        f_lim_top,
        text="Gunakan Pembatas Kecepatan pada unduhan ini" if is_id else "Use Speed Limiter for this download",
        variable=var_use_limit, height=22, checkbox_width=18, checkbox_height=18,
        font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"),
        command=_sync_limiter_widgets_state
    )
    chk_use_limit.pack(side="left")

    lbl_lim_active = ctk.CTkLabel(
        f_lim_top, text="Aktif: Unlimited" if is_id else "Active: Unlimited",
        font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"),
        text_color=SYS_THEME["accent"]
    )
    lbl_lim_active.pack(side="right")

    f_lim_mid = ctk.CTkFrame(tab_limiter_frame, fg_color="transparent")
    f_lim_mid.pack(fill="x", pady=(0, 6))

    lbl_lim_max = ctk.CTkLabel(
        f_lim_mid, text="Kecepatan unduh maks.:" if is_id else "Maximum download speed:",
        font=ctk.CTkFont(family=SYS_FONT, size=12), text_color=SYS_THEME["fg_text"]
    )
    lbl_lim_max.pack(side="left", padx=(0, 8))

    ent_lim_speed = ctk.CTkEntry(
        f_lim_mid, width=85, height=28,
        font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"),
        fg_color=SYS_THEME["bg_base"], border_color=SYS_THEME["border"], text_color=SYS_THEME["fg_text"]
    )
    ent_lim_speed.insert(0, "500")
    ent_lim_speed.pack(side="left", padx=(0, 6))

    combo_lim_unit = ctk.CTkOptionMenu(
        f_lim_mid, values=["KB/s", "MB/s"], width=78, height=28,
        dynamic_resizing=False, font=ctk.CTkFont(family=SYS_FONT, size=12)
    )
    combo_lim_unit.set("KB/s")
    combo_lim_unit.pack(side="left", padx=(0, 10))

    def _apply_speed_limit_tab(event=None):
        iid = slot['item_id']
        is_id_now = (var_bahasa.get() == "Bahasa Indonesia")
        if var_use_limit.get():
            raw_num = ent_lim_speed.get().strip().replace(",", ".")
            is_mb = ("M" in combo_lim_unit.get().upper())
            try:
                val_f = float(raw_num)
                if val_f <= 0:
                    raise ValueError
            except Exception:
                val_f = 500.0
                is_mb = False
                ent_lim_speed.configure(state="normal")
                ent_lim_speed.delete(0, tk.END)
                ent_lim_speed.insert(0, "500")
                combo_lim_unit.set("KB/s")

            if is_mb:
                if val_f.is_integer():
                    lim_str = f"{max(1, int(val_f))}M"
                else:
                    lim_str = f"{max(16, int(round(val_f * 1024)))}K"
            else:
                lim_str = f"{max(16, int(round(val_f)))}K"
        else:
            lim_str = ""

        disp = f"{lim_str}B/s" if lim_str else "Unlimited"
        lbl_lim_active.configure(text=f"Aktif: {disp}" if is_id_now else f"Active: {disp}")
        _terapkan_speed_limit_ke_tugas(iid, lim_str, set_global=var_global_limit_chk.get())

    ent_lim_speed.bind("<Return>", _apply_speed_limit_tab)

    btn_lim_apply = ctk.CTkButton(
        f_lim_mid, text="Terapkan" if is_id else "Apply",
        width=85, height=28, font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"),
        command=_apply_speed_limit_tab
    )
    btn_lim_apply.pack(side="right")

    f_lim_bot = ctk.CTkFrame(tab_limiter_frame, fg_color="transparent")
    f_lim_bot.pack(fill="x")

    chk_lim_global = ctk.CTkCheckBox(
        f_lim_bot,
        text="Simpan juga sebagai batas kecepatan global" if is_id else "Also set as global speed limit for new downloads",
        variable=var_global_limit_chk, height=20, checkbox_width=16, checkbox_height=16,
        font=ctk.CTkFont(family=SYS_FONT, size=11)
    )
    chk_lim_global.pack(side="left")

    def _set_preset_speed(val_num, unit_str):
        var_use_limit.set(True)
        _sync_limiter_widgets_state()
        ent_lim_speed.delete(0, tk.END)
        ent_lim_speed.insert(0, str(val_num))
        combo_lim_unit.set(unit_str)
        _apply_speed_limit_tab()

    preset_btns = []
    for p_txt, p_val, p_unit in (("2M", 2, "MB/s"), ("1M", 1, "MB/s"), ("512K", 512, "KB/s"), ("256K", 256, "KB/s")):
        b_p = ctk.CTkButton(
            f_lim_bot, text=p_txt, width=42, height=20, corner_radius=4,
            fg_color=SYS_THEME["bg_header"], hover_color=SYS_THEME["accent"],
            text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=10, weight="bold"),
            command=lambda v=p_val, u=p_unit: _set_preset_speed(v, u)
        )
        b_p.pack(side="right", padx=(3, 0))
        preset_btns.append(b_p)

    _sync_limiter_widgets_state()
    switch_prog_tab("status")

    # PROGRESS BAR UTAMA & TOMBOL KONTROL (SELALU TAMPIL DI BAWAH KARTU TAB ALA MDM)
    bar = ctk.CTkProgressBar(prog_win, height=14, progress_color=SYS_THEME["accent"], fg_color=SYS_THEME["border"])
    bar.pack(fill="x", padx=18, pady=(2, 6))
    bar.set(0.0)

    def set_bar_indeterminate(active):
        try:
            if not prog_win.winfo_exists():
                return
            if active:
                if not slot['indeterminate']:
                    slot['indeterminate'] = True
                    bar.configure(mode="indeterminate", indeterminate_speed=1.2)
                if not slot['hidden'] and not slot['anim_running']:
                    slot['anim_running'] = True
                    bar.start()
            else:
                if slot['anim_running']:
                    slot['anim_running'] = False
                    bar.stop()
                if slot['indeterminate']:
                    slot['indeterminate'] = False
                    bar.configure(mode="determinate")
                    bar.set(min(1.0, slot.get('max_pct', 0.0) / 100.0))
        except Exception:
            pass

    def set_bar_anim_paused(paused):
        try:
            if not prog_win.winfo_exists() or not slot['indeterminate']:
                return
            if paused:
                if slot['anim_running']:
                    slot['anim_running'] = False
                    bar.stop()
            else:
                if not slot['hidden'] and not slot['anim_running']:
                    slot['anim_running'] = True
                    bar.start()
        except Exception:
            pass

    f_btn = ctk.CTkFrame(prog_win, fg_color="transparent")
    f_btn.pack(fill="x", pady=(2, 6), padx=18)

    def _batal_monitor_job():
        mj = slot.get('monitor_job')
        if mj:
            slot['monitor_job'] = None
            try:
                prog_win.after_cancel(mj)
            except Exception:
                pass

    def hide_cmd():
        iid = slot['item_id']
        slot['hidden'] = True
        _batal_monitor_job()
        set_bar_anim_paused(True)
        if iid and iid in progress_popups:
            progress_popups[iid]['hidden'] = True
        prog_win.withdraw()

    def release_to_pool():
        iid = slot['item_id']
        slot['item_id'] = None
        slot['hidden'] = True
        _batal_monitor_job()
        set_bar_indeterminate(False)
        if iid and iid in progress_popups:
            del progress_popups[iid]
        prog_win.withdraw()
        if slot not in preloaded_progress_pool:
            preloaded_progress_pool.append(slot)

    def open_file_cmd():
        iid = slot['item_id']
        if iid:
            buka_folder_file(None, specific_item=iid, open_file_only=True)

    def pause_cmd():
        iid = slot['item_id']
        if not iid:
            return
        is_id_current = (var_bahasa.get() == "Bahasa Indonesia")
        if iid in active_tasks:
            task = active_tasks[iid]
            p = task['process']
            if p and p.poll() is None:
                if not task['paused']:
                    try:
                        jeda_pohon_proses(p.pid)
                    except (ProcessLookupError, PermissionError, OSError):
                        return
                    task['paused'] = True
                    set_bar_anim_paused(True)
                    btn_pause_pop.configure(text="Lanjutkan" if is_id_current else "Resume")
                    lbl_stat.configure(text="Jeda" if is_id_current else "Paused")
                    set_tree_col(iid, 4, "Jeda" if is_id_current else "Paused")
                    set_tree_col(iid, 3, "-")
                else:
                    try:
                        lanjutkan_pohon_proses(p.pid)
                    except (ProcessLookupError, PermissionError, OSError):
                        return
                    task['paused'] = False
                    set_bar_anim_paused(False)
                    st_type = task.get('stream_type', '')
                    tag_s = f" ({st_type})" if st_type else ""
                    btn_pause_pop.configure(text="Jeda" if is_id_current else "Pause")
                    lbl_stat.configure(text=f"Mengunduh{tag_s}..." if is_id_current else f"Downloading{tag_s}...")
                    set_tree_col(iid, 4, f"Mengunduh{tag_s}" if is_id_current else f"Downloading{tag_s}...")
                seleksi_berubah(None)
        elif not task_data.get(iid, {}).get('reloading_limit', False):
            # Jika tugas sedang Paused di luar active_tasks (misal habis ubah limit saat Paused), langsung jalankan ulang!
            btn_pause_pop.configure(text="Jeda" if is_id_current else "Pause")
            lbl_stat.configure(text="Mengunduh..." if is_id_current else "Downloading...")
            restart_task(iid)
            seleksi_berubah(None)

    details_container = ctk.CTkFrame(prog_win, fg_color="transparent")

    def toggle_details_cmd():
        is_id_now = (var_bahasa.get() == "Bahasa Indonesia")
        cur_w = prog_win.winfo_width() if prog_win.winfo_width() > 300 else 560
        if slot['details_shown']:
            details_container.pack_forget()
            slot['details_shown'] = False
            btn_details.configure(text="Tampilkan detail >>" if is_id_now else "Show details >>")
            prog_win.minsize(500, 255)
            prog_win.geometry(f"{cur_w}x255")
        else:
            details_container.pack(side="bottom", fill="both", expand=True, padx=18, pady=(2, 14))
            slot['details_shown'] = True
            btn_details.configure(text="<< Sembunyikan detail" if is_id_now else "<< Hide details")
            prog_win.minsize(500, 400)
            prog_win.geometry(f"{cur_w}x475")

    btn_details = ctk.CTkButton(
        f_btn, text="<< Sembunyikan detail" if is_id else "<< Hide details",
        width=145, height=28, fg_color=("#cfcfcf", "#3a3a3a"),
        hover_color=("#b8b8b8", "#4a4a4a"), text_color=("black", "white"),
        command=toggle_details_cmd
    )
    btn_details.pack(side="left")

    btn_pause_pop = ctk.CTkButton(f_btn, text="Jeda" if is_id else "Pause", width=80, height=28, command=pause_cmd)
    btn_pause_pop.pack(side="right")
    btn_open = ctk.CTkButton(f_btn, text="Buka File" if is_id else "Open File", width=90, height=28, fg_color="#1abc9c", hover_color="#16a085", command=open_file_cmd)
    btn_hide = ctk.CTkButton(f_btn, text="Sembunyikan" if is_id else "Hide", width=95, height=28, fg_color="gray", hover_color="#555555", command=hide_cmd)
    btn_hide.pack(side="right", padx=8)

    details_container.pack(side="bottom", fill="both", expand=True, padx=18, pady=(2, 14))

    bg_box = SYS_THEME["bg_base"]
    hdr_bg = SYS_THEME["bg_header"]
    fg_txt = SYS_THEME["fg_text"]
    fg_sub = SYS_THEME["fg_muted"]
    bar_track_bg = SYS_THEME["bg_header"]

    table_outer = ctk.CTkFrame(details_container, fg_color=bg_box, corner_radius=6, border_width=1, border_color=SYS_THEME["border"])
    table_outer.pack(fill="both", expand=True)

    hdr_frame = tk.Frame(table_outer, bg=hdr_bg, height=24)
    hdr_frame.pack(side="top", fill="x", padx=1, pady=(1, 0))
    hdr_frame.pack_propagate(False)
    lbl_col_n = tk.Label(hdr_frame, text="N.", anchor="w", bg=hdr_bg, fg=fg_txt, font=(SYS_FONT, 9, "bold"), bd=0)
    lbl_col_n.place(x=10, y=3)
    lbl_col_dl = tk.Label(hdr_frame, text="Diunduh" if is_id else "Downloaded", anchor="w", bg=hdr_bg, fg=fg_txt, font=(SYS_FONT, 9, "bold"), bd=0)
    lbl_col_dl.place(x=44, y=3)
    lbl_col_info = tk.Label(hdr_frame, text="Info", anchor="w", bg=hdr_bg, fg=fg_txt, font=(SYS_FONT, 9, "bold"), bd=0)
    lbl_col_info.place(x=138, y=3)
    lbl_col_prog = tk.Label(hdr_frame, text="Progres Koneksi" if is_id else "Connection Progress", anchor="w", bg=hdr_bg, fg=fg_txt, font=(SYS_FONT, 9, "bold"), bd=0)
    lbl_col_prog.place(x=296, y=3)

    parts_canvas = tk.Canvas(table_outer, bg=bg_box, highlightthickness=0, bd=0, yscrollincrement=24)
    parts_scrollbar = ctk.CTkScrollbar(table_outer, orientation="vertical", command=parts_canvas.yview)
    parts_scrollbar.pack(side="right", fill="y", padx=(2, 3), pady=3)
    parts_canvas.pack(side="left", fill="both", expand=True, padx=(4, 2), pady=3)
    parts_canvas.configure(yscrollcommand=parts_scrollbar.set)

    ROW_H = 24
    BAR_X0 = 296
    canvas_w_state = [496]

    def _on_mousewheel(event):
        if event.num == 4 or getattr(event, 'delta', 0) > 0:
            parts_canvas.yview_scroll(-3, "units")
        elif event.num == 5 or getattr(event, 'delta', 0) < 0:
            parts_canvas.yview_scroll(3, "units")

    for w in (table_outer, parts_canvas):
        w.bind("<Button-4>", _on_mousewheel)
        w.bind("<Button-5>", _on_mousewheel)
        w.bind("<MouseWheel>", _on_mousewheel)

    conn_rows = []
    for idx_r in range(32):
        y0 = idx_r * ROW_H
        y1 = y0 + ROW_H
        ym = y0 + (ROW_H // 2)
        cw = canvas_w_state[0]
        bar_x1 = max(BAR_X0 + 40, cw - 44)
        row_bg = bg_box if idx_r % 2 == 0 else SYS_THEME["bg_odd"]
        bg_rect = parts_canvas.create_rectangle(0, y0, cw, y1, fill=row_bg, outline="", width=0)
        t_n = parts_canvas.create_text(10, ym, text=str(idx_r + 1), anchor="w", fill=fg_txt, font=("Monospace", 9, "bold"))
        t_dl = parts_canvas.create_text(44, ym, text="0.000 MB", anchor="w", fill=fg_txt, font=("Monospace", 9))
        t_inf = parts_canvas.create_text(138, ym, text="Waiting...", anchor="w", fill=fg_sub, font=(SYS_FONT, 9))
        bar_track = parts_canvas.create_rectangle(BAR_X0, ym - 5, bar_x1, ym + 5, fill=bar_track_bg, outline=SYS_THEME["border"], width=1)
        bar_fill = parts_canvas.create_rectangle(BAR_X0 + 1, ym - 4, BAR_X0 + 1, ym + 4, fill=SYS_THEME["accent"], outline="", width=0)
        t_pct = parts_canvas.create_text(cw - 6, ym, text="0%", anchor="e", fill=fg_txt, font=("Monospace", 8, "bold"))
        conn_rows.append({
            'idx': idx_r, 'y0': y0, 'y1': y1, 'ym': ym,
            'bg_rect': bg_rect, 't_n': t_n, 't_dl': t_dl, 't_inf': t_inf,
            'bar_track': bar_track, 'bar_fill': bar_fill, 't_pct': t_pct,
            'dl': "0.000 MB", 'inf': "Waiting...", 'pct': "0%",
            'ratio': 0.0, 'color': SYS_THEME["accent"], 'visible': True
        })

    def _relayout_conn_rows(new_w=None):
        cw = int(new_w) if (new_w and new_w > 120) else parts_canvas.winfo_width()
        if cw <= 120:
            cw = canvas_w_state[0]
        else:
            canvas_w_state[0] = cw
        bar_x1 = max(BAR_X0 + 40, cw - 44)
        bar_span = max(0, (bar_x1 - BAR_X0) - 2)
        for row in conn_rows:
            y0, y1, ym = row['y0'], row['y1'], row['ym']
            parts_canvas.coords(row['bg_rect'], 0, y0, cw, y1)
            parts_canvas.coords(row['bar_track'], BAR_X0, ym - 5, bar_x1, ym + 5)
            fx1 = BAR_X0 + 1 + int(bar_span * row['ratio'])
            parts_canvas.coords(row['bar_fill'], BAR_X0 + 1, ym - 4, fx1, ym + 4)
            parts_canvas.coords(row['t_pct'], cw - 6, ym)
        parts_canvas.configure(scrollregion=(0, 0, cw, max(1, slot['num_conn']) * ROW_H))

    parts_canvas.bind("<Configure>", lambda e: _relayout_conn_rows(e.width))

    prog_win.protocol("WM_DELETE_WINDOW", hide_cmd)

    slot.update({
        'window': prog_win, 'bar': bar, 'lbl_pct': lbl_pct, 'lbl_spd': lbl_spd,
        'lbl_stat': lbl_stat, 'lbl_size': lbl_size, 'btn_pause': btn_pause_pop,
        'btn_open': btn_open, 'lbl_title': lbl_title, 'btn_hide': btn_hide,
        'btn_details': btn_details, 'table_outer': table_outer, 'hdr_frame': hdr_frame,
        'lbl_col_n': lbl_col_n, 'lbl_col_dl': lbl_col_dl, 'lbl_col_info': lbl_col_info,
        'lbl_col_prog': lbl_col_prog, 'parts_canvas': parts_canvas, 'parts_inner': None,
        'conn_rows': conn_rows, 'canvas_w_state': canvas_w_state,
        'bar_x0': BAR_X0, 'row_h': ROW_H, 'relayout_conn_rows': _relayout_conn_rows,
        'hide_cmd': hide_cmd, 'destroy_cmd': release_to_pool,
        'top_card': top_card, 'btn_tab_status': btn_tab_status, 'btn_tab_limiter': btn_tab_limiter,
        'switch_prog_tab': switch_prog_tab, 'var_use_limit': var_use_limit,
        'var_global_limit_chk': var_global_limit_chk, 'chk_use_limit': chk_use_limit,
        'lbl_lim_active': lbl_lim_active, 'lbl_lim_max': lbl_lim_max,
        'ent_lim_speed': ent_lim_speed, 'combo_lim_unit': combo_lim_unit,
        'btn_lim_apply': btn_lim_apply, 'chk_lim_global': chk_lim_global,
        'preset_btns': preset_btns, 'sync_limiter_state': _sync_limiter_widgets_state,
        'set_indeterminate': set_bar_indeterminate, 'set_anim_paused': set_bar_anim_paused,
        'applied_theme_sig': None, 'applied_lang': var_bahasa.get()
    })
    _terapkan_tema_progress_slot(slot, force=True)

    if prerender:
        # Panaskan kedua tab (Speed Limiter + Download Status) di RAM agar bebas efek menggulung
        def _warm_tabs():
            switch_prog_tab("limiter")
            prog_win.update_idletasks()
            switch_prog_tab("status")

        _prerender_jendela_di_ram(prog_win, w_pop, h_pop, extra_warmup_fn=_warm_tabs)
    return slot


def _terapkan_tema_progress_slot(slot, force=False):
    """Menyelaraskan warna, aksen, dan font jendela WDB Progress hanya jika tema berubah"""
    try:
        pw = slot['window']
        if not pw.winfo_exists():
            return
        cur_sig = (SYS_THEME["theme_name"], SYS_THEME["icon_theme"], SYS_FONT, SYS_THEME["accent"], SYS_THEME["is_dark"])
        if not force and slot.get('applied_theme_sig') == cur_sig:
            return
        slot['applied_theme_sig'] = cur_sig

        pw.configure(fg_color=SYS_THEME["bg_window"])
        slot['top_card'].configure(fg_color=SYS_THEME["bg_card"], border_color=SYS_THEME["border"])
        slot['btn_tab_status'].configure(font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"))
        slot['btn_tab_limiter'].configure(font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"))
        slot['switch_prog_tab'](slot.get('active_tab') or 'status', force_colors=True)

        slot['lbl_title'].configure(text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=13, weight="bold"))
        slot['lbl_stat'].configure(text_color=SYS_THEME["fg_muted"], font=ctk.CTkFont(family=SYS_FONT, size=12))
        slot['lbl_size'].configure(text_color=SYS_THEME["accent"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"))
        slot['bar'].configure(progress_color=SYS_THEME["accent"], fg_color=SYS_THEME["border"])
        slot['lbl_pct'].configure(text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=13, weight="bold"))
        slot['lbl_spd'].configure(text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12))

        slot['chk_use_limit'].configure(
            fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"],
            border_color=SYS_THEME["border"], text_color=SYS_THEME["fg_text"],
            checkmark_color=SYS_THEME["accent_fg"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold")
        )
        slot['lbl_lim_active'].configure(text_color=SYS_THEME["accent"], font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"))
        slot['lbl_lim_max'].configure(text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12))
        slot['ent_lim_speed'].configure(
            fg_color=SYS_THEME["bg_base"], border_color=SYS_THEME["border"],
            text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold")
        )
        slot['combo_lim_unit'].configure(
            fg_color=SYS_THEME["accent"], button_color=SYS_THEME["accent_hover"],
            button_hover_color=SYS_THEME["accent"], text_color=SYS_THEME["accent_fg"],
            dropdown_fg_color=SYS_THEME["bg_card"], dropdown_hover_color=SYS_THEME["accent"],
            dropdown_text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12)
        )
        slot['btn_lim_apply'].configure(
            fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"],
            text_color=SYS_THEME["accent_fg"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold")
        )
        slot['chk_lim_global'].configure(
            fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"],
            border_color=SYS_THEME["border"], text_color=SYS_THEME["fg_muted"],
            checkmark_color=SYS_THEME["accent_fg"], font=ctk.CTkFont(family=SYS_FONT, size=11)
        )
        for bp in slot['preset_btns']:
            bp.configure(
                fg_color=SYS_THEME["bg_header"], hover_color=SYS_THEME["accent"],
                text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=10, weight="bold")
            )

        slot['btn_details'].configure(fg_color=SYS_THEME["bg_card"], hover_color=SYS_THEME["bg_header"], text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12))
        slot['btn_pause'].configure(fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"], text_color=SYS_THEME["accent_fg"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"))
        slot['btn_hide'].configure(fg_color=SYS_THEME["border"], hover_color=SYS_THEME["bg_header"], text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12))

        bg_b = SYS_THEME["bg_base"]
        bg_h = SYS_THEME["bg_header"]
        fg_t = SYS_THEME["fg_text"]
        fg_m = SYS_THEME["fg_muted"]
        slot['table_outer'].configure(fg_color=bg_b, border_color=SYS_THEME["border"])
        slot['hdr_frame'].configure(bg=bg_h)
        for hl in (slot['lbl_col_n'], slot['lbl_col_dl'], slot['lbl_col_info'], slot['lbl_col_prog']):
            hl.configure(bg=bg_h, fg=fg_t, font=(SYS_FONT, 9, "bold"))
        pc = slot['parts_canvas']
        pc.configure(bg=bg_b)
        for idx, row in enumerate(slot['conn_rows']):
            r_bg = bg_b if idx % 2 == 0 else SYS_THEME["bg_odd"]
            pc.itemconfigure(row['bg_rect'], fill=r_bg)
            pc.itemconfigure(row['t_n'], fill=fg_t)
            pc.itemconfigure(row['t_dl'], fill=fg_t)
            pc.itemconfigure(row['t_inf'], fill=fg_m, font=(SYS_FONT, 9))
            pc.itemconfigure(row['bar_track'], fill=bg_h, outline=SYS_THEME["border"])
            pc.itemconfigure(row['t_pct'], fill=fg_t)
    except Exception:
        pass


def _isi_ulang_progress_pool_ram(paksa=False):
    """Menjaga 1 jendela WDB Progress siap di RAM (dipaksa saat startup warmup)."""
    try:
        if not _APP_ALIVE[0] or len(preloaded_progress_pool) >= 1:
            return
        if not paksa and _user_sedang_aktif(0.7):
            _safe_after(400, lambda: _isi_ulang_progress_pool_ram(paksa=False))
            return
        preloaded_progress_pool.append(_buat_progress_window_ram(prerender=True))
    except Exception:
        pass


def _ambil_slot_progress_siap_pakai():
    """
    Mengambil slot WDB Progress dari RAM:
    1. Prioritaskan jendela yang sudah pernah tampil & sedang di-Hide dari unduhan selesai/terhenti
    2. Jika tidak ada, ambil dari preloaded_progress_pool (yang sudah di-premap offscreen)
    3. Jika sedang di-Hide oleh user, daur ulang jendela tersebut
    """
    for old_iid, old_slot in list(progress_popups.items()):
        if old_slot.get('hidden', False) and old_iid not in active_tasks:
            old_slot['destroy_cmd']()
            if preloaded_progress_pool:
                return preloaded_progress_pool.pop(-1)

    if preloaded_progress_pool:
        slot_ambil = preloaded_progress_pool.pop(0)
        # Isi ulang stok RAM di latar belakang agar unduhan berikutnya tetap instan
        app.after(600, lambda: _isi_ulang_progress_pool_ram(paksa=False))
        return slot_ambil

    for old_iid, old_slot in list(progress_popups.items()):
        if old_slot.get('hidden', False):
            old_slot['destroy_cmd']()
            if preloaded_progress_pool:
                return preloaded_progress_pool.pop(-1)

    # Fallback langsung tanpa offscreen pre-map ganda karena jendela segera ditampilkan
    return _buat_progress_window_ram(prerender=False)


def init_preloaded_progress_pool():
    _isi_ulang_progress_pool_ram(paksa=True)


def show_progress_popup(item_id, filename):
    filename = bersihkan_ikon_nama(filename)
    is_id = (var_bahasa.get() == "Bahasa Indonesia")

    if item_id in progress_popups:
        slot = progress_popups[item_id]
        _terapkan_tema_progress_slot(slot)
        slot['hidden'] = False
        if slot.get('indeterminate') and not active_tasks.get(item_id, {}).get('paused', False):
            slot['set_anim_paused'](False)
        prog_win = slot['window']
        _tampilkan_jendela_instan(prog_win, topmost=True, topmost_ms=150)
        if callable(slot.get('restart_monitor')):
            slot['restart_monitor']()
        return

    slot = _ambil_slot_progress_siap_pakai()
    _terapkan_tema_progress_slot(slot)
    prog_win = slot['window']

    cmd_list = task_data.get(item_id, {}).get('cmd', [])
    num_conn = 8
    try:
        orig_c = task_data.get(item_id, {}).get('orig_conc_frags')
        if orig_c:
            num_conn = int(orig_c)
        elif '--concurrent-fragments' in cmd_list:
            num_conn = int(cmd_list[cmd_list.index('--concurrent-fragments') + 1])
        elif '-x' in cmd_list:
            num_conn = int(cmd_list[cmd_list.index('-x') + 1])
        elif combo_conn.get():
            num_conn = int(combo_conn.get())
    except Exception:
        pass
    num_conn = max(1, min(num_conn, 32))

    slot['item_id'] = item_id
    slot['num_conn'] = num_conn
    slot['hidden'] = False
    slot['max_pct'] = 0.0
    slot['ref_frag_bytes'][0] = 4 * 1024 * 1024
    slot['seen_frags'].clear()
    slot['frag_max_ratio'].clear()
    slot['max_conn_bytes'][:] = [0] * 32
    slot['max_induk_bytes'][0] = 0

    init_pct = 0.0
    init_stat = ""
    init_size = "-"
    if tree.exists(item_id):
        v_t = tree.item(item_id, "values")
        if len(v_t) > 4:
            init_stat = str(v_t[4])
            init_size = str(v_t[2]) if v_t[2] else "-"
            m_p = re.search(r'([0-9.]+)', str(v_t[1]))
            if m_p:
                try:
                    init_pct = float(m_p.group(1))
                except Exception:
                    init_pct = 0.0

    tampil_fn = (filename[:62] + "…") if len(filename) > 63 else filename
    prog_win.title(tampil_fn if tampil_fn else "WDB Progress")
    slot['lbl_title'].configure(text=tampil_fn)
    slot['lbl_size'].configure(text=f"Size: {init_size}")
    slot['lbl_spd'].configure(text="Kecepatan: -" if is_id else "Speed: -")

    is_init_paused = active_tasks.get(item_id, {}).get('paused', False) or any(k in init_stat for k in ("Jeda", "Paused"))
    is_init_stopped = any(k in init_stat for k in ("Selesai", "Done", "Gagal", "Failed", "Batal", "Cancel"))
    mulai_indet = False
    if init_pct > 0.0 or is_init_paused or is_init_stopped:
        slot['set_indeterminate'](False)
        slot['max_pct'] = init_pct
        slot['bar'].set(min(1.0, init_pct / 100.0))
        slot['lbl_stat'].configure(text=init_stat if init_stat else ("Memulai koneksi..." if is_id else "Starting connection..."))
        pct_s = str(int(init_pct)) if float(init_pct).is_integer() else f"{init_pct:.1f}"
        slot['lbl_pct'].configure(text=f"Mengunduh: {pct_s}%" if is_id else f"Downloading: {pct_s}%")
    else:
        slot['set_indeterminate'](False)
        slot['bar'].set(0.0)
        slot['lbl_stat'].configure(text=init_stat if init_stat else ("Menyiapkan koneksi..." if is_id else "Preparing connection..."))
        slot['lbl_pct'].configure(text="Menyiapkan..." if is_id else "Preparing...")
        mulai_indet = True

    # Sinkronkan status Speed Limiter untuk tugas ini
    cur_lim = task_data.get(item_id, {}).get('speed_limit')
    if cur_lim is None:
        cur_lim = _baca_limit_dari_cmd(cmd_list) or global_speed_limit
    cur_lim = str(cur_lim).strip().upper()

    lang_now = var_bahasa.get()
    if slot.get('applied_lang') != lang_now:
        slot['applied_lang'] = lang_now
        slot['btn_tab_status'].configure(text="Status unduhan" if is_id else "Download status")
        slot['btn_tab_limiter'].configure(text="Pembatas Kecepatan" if is_id else "Speed Limiter")
        slot['chk_use_limit'].configure(text="Gunakan Pembatas Kecepatan pada unduhan ini" if is_id else "Use Speed Limiter for this download")
        slot['lbl_lim_max'].configure(text="Kecepatan unduh maks.:" if is_id else "Maximum download speed:")
        slot['btn_lim_apply'].configure(text="Terapkan" if is_id else "Apply")
        slot['chk_lim_global'].configure(text="Simpan juga sebagai batas kecepatan global" if is_id else "Also set as global speed limit for new downloads")
        slot['lbl_col_dl'].configure(text="Diunduh" if is_id else "Downloaded")
        slot['lbl_col_prog'].configure(text="Progres Koneksi" if is_id else "Connection Progress")

    slot['ent_lim_speed'].configure(state="normal")
    slot['ent_lim_speed'].delete(0, tk.END)
    if cur_lim:
        slot['var_use_limit'].set(True)
        m_lim = re.match(r"^([0-9.]+)\s*([KM])?", cur_lim)
        num_part = m_lim.group(1) if m_lim else "500"
        unit_part = "MB/s" if (m_lim and m_lim.group(2) == "M") else "KB/s"
        slot['ent_lim_speed'].insert(0, num_part)
        _set_opt_jika_beda(slot['combo_lim_unit'], unit_part)
        slot['lbl_lim_active'].configure(text=f"Aktif: {cur_lim}B/s" if is_id else f"Active: {cur_lim}B/s")
    else:
        slot['var_use_limit'].set(False)
        slot['ent_lim_speed'].insert(0, "500")
        _set_opt_jika_beda(slot['combo_lim_unit'], "KB/s")
        slot['lbl_lim_active'].configure(text="Aktif: Unlimited" if is_id else "Active: Unlimited")
    slot['var_global_limit_chk'].set(False)
    slot['sync_limiter_state']()
    slot['switch_prog_tab']("status")

    if slot.get('open_packed', False):
        slot['btn_open'].pack_forget()
        slot['open_packed'] = False
    slot['btn_pause'].configure(text="Jeda" if is_id else "Pause")
    if not slot.get('pause_packed', True):
        slot['btn_pause'].pack(side="right")
        slot['pause_packed'] = True

    slot['btn_hide'].configure(text="Sembunyikan" if is_id else "Hide", command=slot['hide_cmd'])
    slot['btn_details'].configure(
        text=("<< Sembunyikan detail" if is_id else "<< Hide details") if slot['details_shown']
        else ("Tampilkan detail >>" if is_id else "Show details >>")
    )

    pc = slot['parts_canvas']
    bar_x0 = slot['bar_x0']
    row_h = slot['row_h']
    conn_rows = slot['conn_rows']
    for idx, row in enumerate(conn_rows):
        if idx < num_conn:
            if not row['visible']:
                row['visible'] = True
                for k_it in ('bg_rect', 't_n', 't_dl', 't_inf', 'bar_track', 'bar_fill', 't_pct'):
                    pc.itemconfigure(row[k_it], state="normal")
            if row['dl'] != "0.000 MB":
                row['dl'] = "0.000 MB"
                pc.itemconfigure(row['t_dl'], text="0.000 MB")
            if row['inf'] != "Waiting...":
                row['inf'] = "Waiting..."
                pc.itemconfigure(row['t_inf'], text="Waiting...")
            if row['pct'] != "0%":
                row['pct'] = "0%"
                pc.itemconfigure(row['t_pct'], text="0%")
            row['ratio'] = 0.0
            row['color'] = SYS_THEME["accent"]
            pc.coords(row['bar_fill'], bar_x0 + 1, row['ym'] - 4, bar_x0 + 1, row['ym'] + 4)
            pc.itemconfigure(row['bar_fill'], fill=SYS_THEME["accent"])
        else:
            if row['visible']:
                row['visible'] = False
                for k_it in ('bg_rect', 't_n', 't_dl', 't_inf', 'bar_track', 'bar_fill', 't_pct'):
                    pc.itemconfigure(row[k_it], state="hidden")

    pc.configure(scrollregion=(0, 0, slot['canvas_w_state'][0], num_conn * row_h))
    pc.yview_moveto(0.0)
    progress_popups[item_id] = slot

    w_pop = 560
    h_pop = 475 if slot['details_shown'] else 255
    _tampilkan_jendela_instan(prog_win, _geometri_tengah_jendela(w_pop, h_pop), topmost=True, topmost_ms=150)
    if mulai_indet:
        def _mulai_anim_indet(_iid=item_id):
            if (
                slot['item_id'] == _iid
                and not slot.get('hidden')
                and slot.get('max_pct', 0.0) <= 0.0
                and prog_win.winfo_exists()
            ):
                slot['set_indeterminate'](True)
        prog_win.after(25, _mulai_anim_indet)

    def update_row_bar(row, ratio, color_hex):
        r = max(0.0, min(1.0, ratio))
        cw = slot['canvas_w_state'][0]
        bar_x1 = max(bar_x0 + 40, cw - 44)
        bar_span = max(0, (bar_x1 - bar_x0) - 2)
        if abs(row['ratio'] - r) > 0.002:
            row['ratio'] = r
            pc.coords(row['bar_fill'], bar_x0 + 1, row['ym'] - 4, bar_x0 + 1 + int(bar_span * r), row['ym'] + 4)
        if row['color'] != color_hex:
            row['color'] = color_hex
            pc.itemconfigure(row['bar_fill'], fill=color_hex)
        pct_str = f"{int(r * 100)}%"
        if row['pct'] != pct_str:
            row['pct'] = pct_str
            pc.itemconfigure(row['t_pct'], text=pct_str)

    def _jadwalkan_pantau(delay_ms):
        old_mj = slot.get('monitor_job')
        if old_mj:
            try:
                prog_win.after_cancel(old_mj)
            except Exception:
                pass
        slot['monitor_job'] = prog_win.after(delay_ms, pantau_part_lokal)

    def pantau_part_lokal():
        slot['monitor_job'] = None
        if slot['item_id'] != item_id or not prog_win.winfo_exists():
            return
        if slot.get('hidden'):
            return
        if active_tasks.get(item_id, {}).get('paused', False) and not task_data.get(item_id, {}).get('reloading_limit', False):
            _jadwalkan_pantau(900)
            return
        is_id_now = (var_bahasa.get() == "Bahasa Indonesia")

        t_dir = task_data.get(item_id, {}).get('dir', '')
        cur_title = slot['lbl_title'].cget("text").strip()
        seen_frags = slot['seen_frags']
        ref_frag_bytes = slot['ref_frag_bytes']
        frag_max_ratio = slot['frag_max_ratio']
        max_conn_bytes = slot['max_conn_bytes']
        max_induk_bytes = slot['max_induk_bytes']
        lbl_stat = slot['lbl_stat']
        lbl_size = slot['lbl_size']
        lbl_pct = slot['lbl_pct']
        bar = slot['bar']

        induk_bytes, active_frag_map = pindai_part_direktori(t_dir, cur_title, seen_frags, ref_frag_bytes)

        if induk_bytes > max_induk_bytes[0]:
            max_induk_bytes[0] = induk_bytes

        if max_induk_bytes[0] > 0 and (active_frag_map or seen_frags):
            induk_str = fmt_ukuran_bytes(max_induk_bytes[0])
            if lbl_size.cget("text") != f"Size: {induk_str}":
                lbl_size.configure(text=f"Size: {induk_str}")
            set_tree_col(item_id, 2, induk_str)

        is_reloading = task_data.get(item_id, {}).get('reloading_limit', False)
        task_asm_flag = active_tasks.get(item_id, {}).get('assembling', False)
        stat_now = lbl_stat.cget("text")
        is_done = ("Selesai" in stat_now or "Done" in stat_now) and not task_asm_flag and not is_reloading
        is_paused = ("Jeda" in stat_now or "Paused" in stat_now or active_tasks.get(item_id, {}).get('paused', False)) and not is_reloading
        is_failed = any(k in stat_now for k in ("Gagal", "Failed", "Batal", "Cancel")) and not is_reloading

        if task_asm_flag and not (is_done or is_paused or is_failed):
            slot['set_indeterminate'](False)
            asm_stat = "Menyatukan..." if is_id_now else "Assembly..."
            asm_pct = "Menyatukan: 100%" if is_id_now else "Assembly: 100%"
            if lbl_stat.cget("text") != asm_stat:
                lbl_stat.configure(text=asm_stat)
            if lbl_pct.cget("text") != asm_pct:
                lbl_pct.configure(text=asm_pct)
            bar.set(1.0)
            set_tree_col(item_id, 4, asm_stat)

        conn_bytes = [0] * num_conn
        conn_ratios = [0.0] * num_conn
        conn_infos = [""] * num_conn
        conn_colors = [SYS_THEME["accent"]] * num_conn

        if active_frag_map or seen_frags:
            for f_num, f_sz in seen_frags.items():
                if f_num not in active_frag_map:
                    s_idx = (f_num - 1) % num_conn
                    conn_bytes[s_idx] += f_sz

            slot_active_frag = {}
            for f_num, (f_sz, is_dl) in sorted(active_frag_map.items()):
                s_idx = (f_num - 1) % num_conn
                conn_bytes[s_idx] += f_sz
                slot_active_frag[s_idx] = (f_num, f_sz, is_dl)

            sum_tracked = sum(conn_bytes)
            if max_induk_bytes[0] > sum_tracked:
                extra_per_conn = (max_induk_bytes[0] - sum_tracked) // num_conn
                conn_bytes = [b + extra_per_conn for b in conn_bytes]

            for idx in range(num_conn):
                if conn_bytes[idx] > max_conn_bytes[idx]:
                    max_conn_bytes[idx] = conn_bytes[idx]
                else:
                    conn_bytes[idx] = max_conn_bytes[idx]

                col_dl = SYS_THEME["accent"]
                col_asm = _warna_kontras_aksen(col_dl, 150)
                col_done = _warna_kontras_aksen(col_dl, 215)

                if is_done:
                    conn_ratios[idx] = 1.0
                    conn_infos[idx] = "Selesai" if is_id_now else "Completed"
                    conn_colors[idx] = col_done
                elif task_asm_flag:
                    conn_ratios[idx] = 1.0
                    conn_infos[idx] = "Menyatukan..." if is_id_now else "Assembly..."
                    conn_colors[idx] = col_asm
                elif is_paused:
                    conn_ratios[idx] = bar.get()
                    conn_infos[idx] = "Jeda" if is_id_now else "Paused"
                    conn_colors[idx] = "#7f8c8d"
                elif is_failed:
                    conn_ratios[idx] = 0.0
                    conn_infos[idx] = "Terhenti" if is_id_now else "Stopped"
                    conn_colors[idx] = "#e74c3c"
                elif idx in slot_active_frag:
                    f_num, f_sz, is_dl = slot_active_frag[idx]
                    if is_dl:
                        raw_r = min(0.96, f_sz / ref_frag_bytes[0]) if ref_frag_bytes[0] > 0 else 0.5
                        prev_r = frag_max_ratio.get(f_num, 0.0)
                        if raw_r > prev_r:
                            frag_max_ratio[f_num] = raw_r
                        conn_ratios[idx] = frag_max_ratio.get(f_num, raw_r)
                        conn_infos[idx] = f"Menerima... (Seg #{f_num})" if is_id_now else f"Receiving... (Seg #{f_num})"
                        conn_colors[idx] = col_dl
                    else:
                        frag_max_ratio[f_num] = 1.0
                        conn_ratios[idx] = 1.0
                        conn_infos[idx] = f"Menyatukan Seg #{f_num}..." if is_id_now else f"Assembly Seg #{f_num}..."
                        conn_colors[idx] = col_asm
                else:
                    if task_data.get(item_id, {}).get('speed_limit'):
                        conn_ratios[idx] = 0.0
                        conn_infos[idx] = "Siaga (Limit aktif)" if is_id_now else "Standby (Limited)"
                        conn_colors[idx] = "#7f8c8d"
                    else:
                        conn_ratios[idx] = bar.get()
                        conn_infos[idx] = "Menerima data..." if is_id_now else "Receiving data..."
                        conn_colors[idx] = col_dl
        else:
            col_dl = SYS_THEME["accent"]
            col_asm = _warna_kontras_aksen(col_dl, 150)
            col_done = _warna_kontras_aksen(col_dl, 215)

            ov_prog = bar.get()
            total_dl_now = max_induk_bytes[0]
            if total_dl_now == 0:
                sz_txt = lbl_size.cget("text")
                m_mb = re.search(r'([0-9.]+)\s*(KiB|KB|MiB|MB|GiB|GB)', sz_txt, re.IGNORECASE)
                if m_mb:
                    val_n = float(m_mb.group(1))
                    unit_n = m_mb.group(2).upper()
                    mult = 1024 if "K" in unit_n else (1024**2 if "M" in unit_n else 1024**3)
                    total_dl_now = int(val_n * mult * (ov_prog if "/" not in sz_txt else 1.0))

            per_conn = total_dl_now // num_conn if num_conn > 0 else 0
            for idx in range(num_conn):
                if per_conn > max_conn_bytes[idx]:
                    max_conn_bytes[idx] = per_conn
                conn_bytes[idx] = max_conn_bytes[idx]
                conn_ratios[idx] = 1.0 if (is_done or task_asm_flag) else ov_prog
                if is_done:
                    conn_infos[idx] = "Selesai" if is_id_now else "Completed"
                    conn_colors[idx] = col_done
                elif task_asm_flag:
                    conn_infos[idx] = "Menyatukan..." if is_id_now else "Assembly..."
                    conn_colors[idx] = col_asm
                elif is_paused:
                    conn_infos[idx] = "Jeda" if is_id_now else "Paused"
                    conn_colors[idx] = "#7f8c8d"
                elif is_failed:
                    conn_infos[idx] = "Terhenti" if is_id_now else "Stopped"
                    conn_colors[idx] = "#e74c3c"
                elif ov_prog > 0 or total_dl_now > 0:
                    conn_infos[idx] = "Menerima data..." if is_id_now else "Receiving data..."
                    conn_colors[idx] = col_dl
                elif slot.get('indeterminate'):
                    pct_now = lbl_pct.cget("text").strip()
                    sumber_prep = pct_now if (pct_now and "%" not in pct_now and ":" not in pct_now) else stat_now
                    prep_short = (sumber_prep[:18] + "…") if len(sumber_prep) > 19 else sumber_prep
                    conn_infos[idx] = prep_short if prep_short else ("Menyiapkan..." if is_id_now else "Preparing...")
                    conn_colors[idx] = col_dl
                else:
                    conn_infos[idx] = "Menghubungkan..." if is_id_now else "Connecting..."
                    conn_colors[idx] = col_dl

        for idx in range(min(num_conn, len(conn_rows))):
            row = conn_rows[idx]
            dl_txt = fmt_mb_idm(conn_bytes[idx])
            inf_txt = conn_infos[idx]
            if len(inf_txt) > 22:
                inf_txt = inf_txt[:21] + "…"
            if row['dl'] != dl_txt:
                row['dl'] = dl_txt
                pc.itemconfigure(row['t_dl'], text=dl_txt)
            if row['inf'] != inf_txt:
                row['inf'] = inf_txt
                pc.itemconfigure(row['t_inf'], text=inf_txt)
            update_row_bar(row, conn_ratios[idx], conn_colors[idx])

        if item_id in active_tasks or is_reloading or not (is_done or is_failed):
            _jadwalkan_pantau(450)

    slot['restart_monitor'] = lambda: _jadwalkan_pantau(100)
    _jadwalkan_pantau(150)


# ==============================================================================
# NOTIFIKASI SELESAI ALA WDB PROGRESS RINGKAS (3 DETIK DI POJOK KANAN BAWAH)
# ==============================================================================
preloaded_toast_win = None
preloaded_toast_vars = {}
_toast_queue = []
_toast_visible = [False]
_toast_timer_job = [None]
_cached_x11_workarea = [None]


def _dapatkan_area_layar_notifikasi():
    """
    Mengembalikan (x, y, width, height) area kerja monitor utama yang aman dari taskbar/panel
    di semua distro & DE (Cinnamon, KDE Plasma, GNOME, XFCE, MATE, X11, & Wayland/XWayland).
    """
    wa = SYS_THEME.get("workarea")
    if wa and len(wa) == 4 and wa[2] > 200 and wa[3] > 200:
        return wa[0], wa[1], wa[2], wa[3]

    if IS_WINDOWS:
        try:
            import ctypes

            class _RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                            ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

            rect = _RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
        except Exception:
            pass

    if _cached_x11_workarea[0] is None:
        try:
            if shutil.which("xprop"):
                out = subprocess.check_output(
                    ["xprop", "-root", "_NET_WORKAREA"],
                    text=True, env=_clean_host_env(), stderr=subprocess.DEVNULL, timeout=1
                )
                m = re.search(r"=\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+)", out)
                if m:
                    _cached_x11_workarea[0] = (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)))
                else:
                    _cached_x11_workarea[0] = False
            else:
                _cached_x11_workarea[0] = False
        except Exception:
            _cached_x11_workarea[0] = False

    if _cached_x11_workarea[0]:
        return _cached_x11_workarea[0]

    # Fallback universal jika tanpa GTK/xprop: beri jarak aman 56px dari panel bawah
    return 0, 0, app.winfo_screenwidth(), max(300, app.winfo_screenheight() - 56)


def _batalkan_timer_toast():
    if _toast_timer_job[0]:
        try:
            app.after_cancel(_toast_timer_job[0])
        except Exception:
            pass
        _toast_timer_job[0] = None


def _tutup_toast_sekarang():
    _batalkan_timer_toast()
    _toast_visible[0] = False
    if preloaded_toast_win is not None and preloaded_toast_win.winfo_exists():
        try:
            preloaded_toast_win.withdraw()
        except Exception:
            pass
    if _toast_queue:
        app.after(180, _proses_antrean_toast)


def init_preloaded_toast_notif():
    """Membangun jendela notifikasi WDB Progress versi ringkas satu kali di dalam RAM"""
    global preloaded_toast_win, preloaded_toast_vars
    if preloaded_toast_win is not None and preloaded_toast_win.winfo_exists():
        return

    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    tw = tk.Toplevel(app)
    tw.withdraw()

    # Hint EWMH native Linux agar tidak masuk taskbar, tidak mencuri fokus, dan selalu di atas
    for win_type in ("notification", "tooltip"):
        try:
            tw.attributes("-type", win_type)
            break
        except Exception:
            continue

    tw.overrideredirect(True)
    try:
        tw.attributes("-topmost", True)
    except Exception:
        pass
    tw.configure(bg=SYS_THEME["bg_window"])

    w_t, h_t = 400, 138

    outer = ctk.CTkFrame(
        tw, corner_radius=0, fg_color=SYS_THEME["bg_window"],
        border_width=2, border_color=SYS_THEME["accent"]
    )
    outer.pack(fill="both", expand=True)

    # 1. HEADER BARIS ATAS: BADGE WDB PROGRESS SELESAI + TOMBOL TUTUP
    f_hdr = ctk.CTkFrame(outer, height=28, corner_radius=0, fg_color=SYS_THEME["bg_header"])
    f_hdr.pack(fill="x", padx=2, pady=(2, 0))
    f_hdr.pack_propagate(False)

    lbl_hdr = ctk.CTkLabel(
        f_hdr,
        text="✅ WDB Progress — Selesai" if is_id else "✅ WDB Progress — Completed",
        text_color="#2ecc71",
        font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"),
        anchor="w"
    )
    lbl_hdr.pack(side="left", padx=(10, 6))

    btn_close_t = ctk.CTkButton(
        f_hdr, text="✕", width=24, height=22, corner_radius=4,
        fg_color="transparent", hover_color=SYS_THEME["bg_card"],
        text_color=SYS_THEME["fg_muted"],
        font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"),
        command=_tutup_toast_sekarang
    )
    btn_close_t.pack(side="right", padx=4, pady=2)

    # 2. KONTEN RINGKAS ALA WDB PROGRESS (JUDUL, STATUS + UKURAN, PROGRESS BAR 100%, AKSI CEPAT)
    body = ctk.CTkFrame(outer, fg_color="transparent")
    body.pack(fill="both", expand=True, padx=12, pady=(6, 8))

    lbl_title_t = ctk.CTkLabel(
        body, text="WDB Download", text_color=SYS_THEME["fg_text"],
        font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"),
        anchor="w", justify="left"
    )
    lbl_title_t.pack(fill="x", pady=(0, 2))

    f_meta = ctk.CTkFrame(body, fg_color="transparent")
    f_meta.pack(fill="x", pady=(0, 5))

    lbl_stat_t = ctk.CTkLabel(
        f_meta,
        text="Selesai diunduh & disatukan" if is_id else "Downloaded & assembled",
        text_color=SYS_THEME["fg_muted"],
        font=ctk.CTkFont(family=SYS_FONT, size=11),
        anchor="w"
    )
    lbl_stat_t.pack(side="left")

    lbl_size_t = ctk.CTkLabel(
        f_meta, text="Size: -",
        text_color=SYS_THEME["accent"],
        font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold")
    )
    lbl_size_t.pack(side="right")

    bar_t = ctk.CTkProgressBar(body, height=8, progress_color="#2ecc71", fg_color=SYS_THEME["border"])
    bar_t.pack(fill="x", pady=(0, 7))
    bar_t.set(1.0)

    f_foot = ctk.CTkFrame(body, fg_color="transparent")
    f_foot.pack(fill="x")

    lbl_pct_t = ctk.CTkLabel(
        f_foot, text="Selesai: 100%" if is_id else "Done: 100%",
        text_color=SYS_THEME["fg_text"],
        font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold")
    )
    lbl_pct_t.pack(side="left")

    def _buka_file_toast():
        iid = preloaded_toast_vars.get('item_id')
        _tutup_toast_sekarang()
        if iid and tree.exists(iid):
            buka_folder_file(None, specific_item=iid, open_file_only=True)

    def _buka_folder_toast():
        iid = preloaded_toast_vars.get('item_id')
        _tutup_toast_sekarang()
        if iid and tree.exists(iid):
            buka_folder_file(None, specific_item=iid, open_file_only=False)

    btn_open_file_t = ctk.CTkButton(
        f_foot, text="▶ Buka File" if is_id else "▶ Open File",
        width=84, height=24, corner_radius=5,
        fg_color="#1abc9c", hover_color="#16a085", text_color="#ffffff",
        font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"),
        command=_buka_file_toast
    )
    btn_open_file_t.pack(side="right")

    btn_open_dir_t = ctk.CTkButton(
        f_foot, text="📂 Folder",
        width=74, height=24, corner_radius=5,
        fg_color=SYS_THEME["bg_card"], hover_color=SYS_THEME["bg_header"],
        text_color=SYS_THEME["fg_text"], border_width=1, border_color=SYS_THEME["border"],
        font=ctk.CTkFont(family=SYS_FONT, size=11),
        command=_buka_folder_toast
    )
    btn_open_dir_t.pack(side="right", padx=(0, 6))

    # Jeda timer otomatis 3 detik saat kursor berada di atas notifikasi agar tombol mudah diklik
    def _on_toast_enter(event=None):
        _batalkan_timer_toast()

    def _on_toast_leave(event=None):
        if not _toast_visible[0] or not tw.winfo_exists():
            return
        try:
            px, py = tw.winfo_pointerxy()
            tx, ty = tw.winfo_rootx(), tw.winfo_rooty()
            tw_w, tw_h = tw.winfo_width(), tw.winfo_height()
            if tx <= px <= (tx + tw_w) and ty <= py <= (ty + tw_h):
                return
        except Exception:
            pass
        _batalkan_timer_toast()
        _toast_timer_job[0] = app.after(1200, _tutup_toast_sekarang)

    tw.bind("<Enter>", _on_toast_enter)
    tw.bind("<Leave>", _on_toast_leave)

    preloaded_toast_win = tw
    preloaded_toast_vars = {
        'item_id': None, 'w': w_t, 'h': h_t,
        'outer': outer, 'f_hdr': f_hdr, 'lbl_hdr': lbl_hdr, 'btn_close': btn_close_t,
        'lbl_title': lbl_title_t, 'lbl_stat': lbl_stat_t, 'lbl_size': lbl_size_t,
        'bar': bar_t, 'lbl_pct': lbl_pct_t,
        'btn_open_file': btn_open_file_t, 'btn_open_dir': btn_open_dir_t
    }
    _terapkan_tema_toast_notif()

    pos_x, pos_y = _hitung_posisi_toast(w_t, h_t)
    _prerender_jendela_di_ram(tw, w_t, h_t, pos_x, pos_y)


def _terapkan_tema_toast_notif():
    """Menyelaraskan warna, aksen, dan font notifikasi ringkas dengan tema sistem Linux"""
    if preloaded_toast_win is None or not preloaded_toast_win.winfo_exists() or not preloaded_toast_vars:
        return
    try:
        v = preloaded_toast_vars
        preloaded_toast_win.configure(bg=SYS_THEME["bg_window"])
        v['outer'].configure(fg_color=SYS_THEME["bg_window"], border_color=SYS_THEME["accent"])
        v['f_hdr'].configure(fg_color=SYS_THEME["bg_header"])
        v['lbl_hdr'].configure(font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"))
        v['btn_close'].configure(hover_color=SYS_THEME["bg_card"], text_color=SYS_THEME["fg_muted"])
        v['lbl_title'].configure(text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"))
        v['lbl_stat'].configure(text_color=SYS_THEME["fg_muted"], font=ctk.CTkFont(family=SYS_FONT, size=11))
        v['lbl_size'].configure(text_color=SYS_THEME["accent"], font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"))
        v['bar'].configure(fg_color=SYS_THEME["border"])
        v['lbl_pct'].configure(text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"))
        v['btn_open_dir'].configure(
            fg_color=SYS_THEME["bg_card"], hover_color=SYS_THEME["bg_header"],
            text_color=SYS_THEME["fg_text"], border_color=SYS_THEME["border"],
            font=ctk.CTkFont(family=SYS_FONT, size=11)
        )
        v['btn_open_file'].configure(font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"))
    except Exception:
        pass


def _hitung_posisi_toast(w_t, h_t):
    """Menghitung koordinat (x, y) notifikasi sesuai pilihan 4 sudut layar (aman dari panel/taskbar)"""
    wa_x, wa_y, wa_w, wa_h = _dapatkan_area_layar_notifikasi()
    margin = 16
    pos = var_notif_pos.get()
    if pos == "top_left":
        pos_x = wa_x + margin
        pos_y = wa_y + margin
    elif pos == "top_right":
        pos_x = max(wa_x + 8, wa_x + wa_w - w_t - margin)
        pos_y = wa_y + margin
    elif pos == "bottom_left":
        pos_x = wa_x + margin
        pos_y = max(wa_y + 8, wa_y + wa_h - h_t - margin)
    else:  # bottom_right
        pos_x = max(wa_x + 8, wa_x + wa_w - w_t - margin)
        pos_y = max(wa_y + 8, wa_y + wa_h - h_t - margin)
    return int(pos_x), int(pos_y)


def _proses_antrean_toast():
    if not var_notif_done.get():
        _toast_queue.clear()
        return
    if _toast_visible[0] or not _toast_queue:
        return
    item_id, full_name, size_val = _toast_queue.pop(0)

    if preloaded_toast_win is None or not preloaded_toast_win.winfo_exists():
        init_preloaded_toast_notif()
    else:
        _terapkan_tema_toast_notif()

    tw = preloaded_toast_win
    v = preloaded_toast_vars
    is_id = (var_bahasa.get() == "Bahasa Indonesia")

    v['item_id'] = item_id
    tampil_fn = (full_name[:46] + "…") if len(full_name) > 47 else full_name
    sz_txt = size_val if (size_val and size_val != "-") else ("Selesai" if is_id else "Done")

    v['lbl_hdr'].configure(text="✅ WDB Progress — Selesai" if is_id else "✅ WDB Progress — Completed")
    v['lbl_title'].configure(text=tampil_fn)
    v['lbl_stat'].configure(text="Selesai diunduh & disatukan" if is_id else "Downloaded & assembled")
    v['lbl_size'].configure(text=f"Size: {sz_txt}" if (size_val and size_val != "-") else sz_txt)
    v['bar'].set(1.0)
    v['lbl_pct'].configure(text="Selesai: 100%" if is_id else "Done: 100%")
    v['btn_open_file'].configure(text="▶ Buka File" if is_id else "▶ Open File")

    # Hitung posisi sesuai pilihan sudut notifikasi (atas/bawah, kiri/kanan)
    w_t, h_t = v['w'], v['h']
    pos_x, pos_y = _hitung_posisi_toast(w_t, h_t)

    tw.geometry(f"{w_t}x{h_t}+{pos_x}+{pos_y}")
    tw.deiconify()
    try:
        tw.attributes("-topmost", True)
    except Exception:
        pass
    tw.lift()
    tw.update_idletasks()

    _toast_visible[0] = True
    _batalkan_timer_toast()
    _toast_timer_job[0] = app.after(3000, _tutup_toast_sekarang)


def _ubah_posisi_notifikasi(pos_baru):
    var_notif_pos.set(pos_baru)
    simpan_sesi()
    if var_notif_done.get():
        uji_notifikasi_toast()


def _kirim_notifikasi_native_linux(judul, isi):
    """Mengirim notifikasi D-Bus native Linux (selalu rapi di Wayland tanpa kendala overrideredirect)"""
    icon_p = _cari_file_ikon_wdb() or "wdb-downloader"
    env = _clean_host_env()
    if shutil.which("notify-send"):
        try:
            subprocess.Popen(
                ["notify-send", "-a", "WDB Download Manager", "-i", icon_p, "-t", "4000", judul, isi],
                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return True
        except Exception:
            pass
    if shutil.which("gdbus"):
        try:
            subprocess.Popen(
                [
                    "gdbus", "call", "--session",
                    "--dest", "org.freedesktop.Notifications",
                    "--object-path", "/org/freedesktop/Notifications",
                    "--method", "org.freedesktop.Notifications.Notify",
                    "WDB Download Manager", "0", icon_p, judul, isi, "[]", "{}", "4000"
                ],
                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return True
        except Exception:
            pass
    return False


def uji_notifikasi_toast():
    """Menampilkan pratinjau notifikasi selesai (native D-Bus di Wayland, mini-toast di X11)"""
    if not var_notif_done.get():
        return
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    nama_contoh = "Pratinjau Notifikasi WDB.mp4" if is_id else "WDB Notification Preview.mp4"
    if IS_WAYLAND:
        judul = "WDB Download — Selesai" if is_id else "WDB Download — Completed"
        if _kirim_notifikasi_native_linux(judul, f"{nama_contoh} (12.5 MB)"):
            return
    if _toast_visible[0]:
        _tutup_toast_sekarang()
    _toast_queue.append((None, nama_contoh, "12.5 MB"))
    if not _toast_visible[0]:
        _proses_antrean_toast()


def tampilkan_notifikasi_selesai_wdb(item_id):
    """Menampilkan notifikasi unduhan selesai (native D-Bus di Wayland, mini-toast di X11)"""
    if not var_notif_done.get():
        return
    nama_bersih = "Download"
    size_val = "-"
    try:
        if item_id and tree.exists(item_id):
            vals = tree.item(item_id, "values")
            if len(vals) > 0:
                nama_bersih = bersihkan_ikon_nama(vals[0])
            if len(vals) > 2:
                size_val = vals[2]
    except Exception:
        pass

    if IS_WAYLAND:
        is_id = (var_bahasa.get() == "Bahasa Indonesia")
        judul = "WDB Download — Selesai" if is_id else "WDB Download — Completed"
        isi = f"{nama_bersih} ({size_val})" if (size_val and size_val != "-") else nama_bersih
        if _kirim_notifikasi_native_linux(judul, isi):
            return

    _toast_queue.append((item_id, nama_bersih, size_val))
    if not _toast_visible[0]:
        _proses_antrean_toast()


def buat_dialog_confirm_popup():
    popup = _buat_toplevel_wdb("dialog")
    v = {}

    popup.withdraw()
    popup.title("🚀 WDB - Download Confirmation")

    w_pop, h_pop = 740, 525
    wa_x, wa_y, wa_w, wa_h = _dapatkan_area_layar_notifikasi()
    x = wa_x + max(0, (wa_w - w_pop) // 2)
    y = wa_y + max(0, (wa_h - h_pop) // 2)
    popup.geometry(f"{w_pop}x{h_pop}+{x}+{y}")
    popup.minsize(740, 525)
    popup.resizable(True, True)

    popup.configure(fg_color=SYS_THEME["bg_window"])
    is_id = (var_bahasa.get() == "Bahasa Indonesia")

    lbl_cap = ctk.CTkLabel(popup, text="Tautan media/berkas telah ditangkap dari peramban!" if is_id else "Media/file link captured from browser!", font=ctk.CTkFont(family=SYS_FONT, size=14, weight="bold"))
    lbl_cap.pack(pady=(15, 10))

    f_name = ctk.CTkFrame(popup, fg_color="transparent"); f_name.pack(fill="x", padx=20, pady=5)
    lbl_p_name = ctk.CTkLabel(f_name, text="Nama File :" if is_id else "File Name :", width=100, anchor="w"); lbl_p_name.pack(side="left")
    ent_name = ctk.CTkEntry(f_name, text_color="#f1c40f", font=ctk.CTkFont(family=SYS_FONT, weight="bold")); ent_name.pack(side="left", fill="x", expand=True)
    ent_name.bind("<ButtonRelease-3>", lambda e: tampilkan_menu_edit(e, ent_name))

    f_url = ctk.CTkFrame(popup, fg_color="transparent"); f_url.pack(fill="x", padx=20, pady=5)
    lbl_p_url = ctk.CTkLabel(f_url, text="Target URL :", width=100, anchor="w"); lbl_p_url.pack(side="left")
    ent_url = ctk.CTkEntry(f_url); ent_url.pack(side="left", fill="x", expand=True)
    ent_url.bind("<ButtonRelease-3>", lambda e: tampilkan_menu_edit(e, ent_url))

    f_ref = ctk.CTkFrame(popup, fg_color="transparent"); f_ref.pack(fill="x", padx=20, pady=5)
    lbl_p_ref = ctk.CTkLabel(f_ref, text="Referer URL :", width=100, anchor="w"); lbl_p_ref.pack(side="left")
    ent_ref = ctk.CTkEntry(f_ref); ent_ref.pack(side="left", fill="x", expand=True)
    ent_ref.bind("<ButtonRelease-3>", lambda e: tampilkan_menu_edit(e, ent_ref))

    f_cat = ctk.CTkFrame(popup, fg_color="transparent"); f_cat.pack(fill="x", padx=20, pady=5)
    lbl_p_cat = ctk.CTkLabel(f_cat, text="Kategori :" if is_id else "Category :", width=100, anchor="w"); lbl_p_cat.pack(side="left")
    c_cat = ctk.CTkOptionMenu(f_cat, values=CAT_FOLDER_VALS, dynamic_resizing=False, width=300)
    c_cat.pack(side="left", padx=(0, 14))
    v_auto_cat = tk.BooleanVar(value=var_auto_kategori.get())
    chk_p_autocat = ctk.CTkCheckBox(
        f_cat,
        text="Folder Kategori Default (~/Downloads)" if is_id else "Default Category Folder (~/Downloads)",
        variable=v_auto_cat
    )
    chk_p_autocat.pack(side="left")

    f_loc = ctk.CTkFrame(popup, fg_color="transparent"); f_loc.pack(fill="x", padx=20, pady=5)
    lbl_p_loc = ctk.CTkLabel(f_loc, text="Lokasi :" if is_id else "Save to :", width=100, anchor="w"); lbl_p_loc.pack(side="left")
    ent_loc = ctk.CTkEntry(f_loc); ent_loc.pack(side="left", fill="x", expand=True)
    ent_loc.bind("<ButtonRelease-3>", lambda e: tampilkan_menu_edit(e, ent_loc))

    def _sync_cat_dari_ent_loc(*args):
        try:
            idx_c = _idx_kategori_dari_path(ent_loc.get())
            c_cat.set(CAT_FOLDER_VALS[idx_c])
        except Exception:
            pass

    def _on_popup_cat_change(val_pilihan):
        _tutup_autocomplete_destinasi()
        idx_c = get_idx(val_pilihan, CAT_FOLDER_VALS)
        if 0 <= idx_c <= 5:
            target_p = _path_dari_idx_kategori(idx_c)
            ent_loc.delete(0, tk.END)
            ent_loc.insert(0, target_p)
        else:
            cur_last = _normalisasi_path_destinasi(var_lokasi.get())
            if cur_last and cur_last not in _dapatkan_set_folder_default():
                ent_loc.delete(0, tk.END)
                ent_loc.insert(0, cur_last)
            in_w = _resolve_text_widget(ent_loc)
            if in_w is not None:
                in_w.focus_set()
                _tampilkan_autocomplete_destinasi(ent_loc, in_w, on_select=_sync_cat_dari_ent_loc, force_full_list=True)

    def _on_popup_autocat_toggle():
        if v_auto_cat.get():
            idx_fmt_now = get_idx(c_fmt.get(), FORMAT_VALS)
            idx_det = _deteksi_idx_kategori_folder(ent_url.get(), ent_name.get(), fmt_idx=idx_fmt_now)
            c_cat.set(CAT_FOLDER_VALS[idx_det])
            ent_loc.delete(0, tk.END)
            ent_loc.insert(0, _path_dari_idx_kategori(idx_det))
        else:
            cur_last = _normalisasi_path_destinasi(var_lokasi.get())
            if cur_last and cur_last not in _dapatkan_set_folder_default():
                ent_loc.delete(0, tk.END)
                ent_loc.insert(0, cur_last)
                _sync_cat_dari_ent_loc()

    c_cat.configure(command=_on_popup_cat_change)
    chk_p_autocat.configure(command=_on_popup_autocat_toggle)
    _pasang_autocomplete_destinasi(ent_loc, on_select=_sync_cat_dari_ent_loc)
    _in_ent_loc = _resolve_text_widget(ent_loc)
    if _in_ent_loc is not None:
        _in_ent_loc.bind("<KeyRelease>", lambda e: _sync_cat_dari_ent_loc(), add="+")

    btn_loc_drop = ctk.CTkButton(
        f_loc, text="▾", width=32,
        command=lambda: _toggle_tombol_autocomplete(ent_loc, on_select=_sync_cat_dari_ent_loc)
    )
    btn_loc_drop.pack(side="left", padx=(6, 0))

    def browse_popup():
        _tutup_autocomplete_destinasi()
        popup.attributes('-topmost', False); popup.update()
        def run_dialog():
            title_txt = "Pilih Folder Simpan" if is_id else "Select Save Folder"
            chosen = ""
            if shutil.which("zenity"):
                res = subprocess.run(["zenity", "--file-selection", "--directory", f"--title={title_txt}"], capture_output=True, text=True, env=_clean_host_env())
                if res.returncode == 0 and res.stdout.strip():
                    chosen = res.stdout.strip()
            else:
                fol = filedialog.askdirectory(parent=popup, title=title_txt)
                if fol:
                    chosen = fol
            if chosen:
                ent_loc.delete(0, tk.END); ent_loc.insert(0, chosen)
                _catat_destinasi_sering(chosen)
                _sync_cat_dari_ent_loc()
            popup.lift()
            popup.focus_force()
        popup.after(100, run_dialog)

    btn_browse_pop = ctk.CTkButton(f_loc, text="📂 Browse", width=80, command=browse_popup)
    btn_browse_pop.pack(side="left", padx=(6, 0))

    f_opt1 = ctk.CTkFrame(popup, fg_color="transparent"); f_opt1.pack(fill="x", padx=20, pady=5)
    lbl_p_fmt = ctk.CTkLabel(f_opt1, text="Format :", width=100, anchor="w"); lbl_p_fmt.pack(side="left")
    c_fmt = ctk.CTkOptionMenu(f_opt1, values=FORMAT_VALS, dynamic_resizing=False, width=280)
    c_fmt.pack(side="left", padx=(0, 15))
    lbl_p_cdc = ctk.CTkLabel(f_opt1, text="Codec :", width=60, anchor="w"); lbl_p_cdc.pack(side="left")
    c_cdc = ctk.CTkOptionMenu(f_opt1, values=CODEC_VALS, dynamic_resizing=False)
    c_cdc.pack(side="left", fill="x", expand=True)

    f_opt2 = ctk.CTkFrame(popup, fg_color="transparent"); f_opt2.pack(fill="x", padx=20, pady=5)
    lbl_p_bit = ctk.CTkLabel(f_opt2, text="Bitrate :", width=100, anchor="w"); lbl_p_bit.pack(side="left")
    c_bit = ctk.CTkOptionMenu(f_opt2, values=BITRATE_VALS, dynamic_resizing=False, width=90)
    c_bit.pack(side="left", padx=(0, 10))
    lbl_p_fps = ctk.CTkLabel(f_opt2, text="FPS :", width=40, anchor="w"); lbl_p_fps.pack(side="left")
    c_fps = ctk.CTkOptionMenu(f_opt2, values=FPS_VALS, dynamic_resizing=False, width=80)
    c_fps.pack(side="left", padx=(0, 10))

    lbl_p_con = ctk.CTkLabel(f_opt2, text="Conn :" if not is_id else "Koneksi :", width=50, anchor="w"); lbl_p_con.pack(side="left")
    c_con = ctk.CTkOptionMenu(f_opt2, values=CONN_VALS, dynamic_resizing=False, width=60)
    c_con.pack(side="left", padx=(0, 10))

    lbl_p_brw = ctk.CTkLabel(f_opt2, text="Cookies :", width=60, anchor="w"); lbl_p_brw.pack(side="left")
    c_brw = ctk.CTkOptionMenu(f_opt2, values=COOKIES_VALS, dynamic_resizing=False)
    c_brw.pack(side="left", fill="x", expand=True)

    f_cookie_info = ctk.CTkFrame(popup, height=22, fg_color="transparent")
    f_cookie_info.pack(fill="x", padx=20, pady=(0, 2))
    f_cookie_info.pack_propagate(False)
    lbl_cookie_status = ctk.CTkLabel(
        f_cookie_info, text="", anchor="w",
        text_color=SYS_THEME["fg_muted"],
        font=ctk.CTkFont(family=SYS_FONT, size=11)
    )
    lbl_cookie_status.pack(side="left", fill="x", expand=True, padx=(100, 0))

    def _on_cookie_dropdown_change(*args):
        try:
            if v.get('auto_setting'):
                return
            v['user_overridden'] = True
            is_id_now = (var_bahasa.get() == "Bahasa Indonesia")
            lbl_cookie_status.configure(text=("Diatur manual" if is_id_now else "Manual"))
        except Exception:
            pass
    c_brw.configure(command=_on_cookie_dropdown_change)

    f_chk = ctk.CTkFrame(popup, fg_color="transparent"); f_chk.pack(fill="x", padx=20, pady=10)
    v_auto = tk.BooleanVar(value=var_otomasi.get()); v_spon = tk.BooleanVar(value=var_sponsor.get())
    v_thmb = tk.BooleanVar(value=var_thumb.get()); v_subs = tk.BooleanVar(value=var_subs.get())

    chk_p_auto = ctk.CTkCheckBox(f_chk, text="Auto Sub-Folders", variable=v_auto); chk_p_auto.pack(side="left", padx=(10, 15))
    chk_p_spon = ctk.CTkCheckBox(f_chk, text="Hapus Iklan" if is_id else "Remove Ads", variable=v_spon); chk_p_spon.pack(side="left", padx=10)
    chk_p_thmb = ctk.CTkCheckBox(f_chk, text="Thumbnail", variable=v_thmb); chk_p_thmb.pack(side="left", padx=10)
    chk_p_subs = ctk.CTkCheckBox(f_chk, text="Subtitle", variable=v_subs); chk_p_subs.pack(side="left", padx=10)

    def toggle_popup_setting(*args):
        try:
            idx = get_idx(c_fmt.get(), FORMAT_VALS)
            mode_key = 11 if idx == 11 else (10 if idx >= 10 else 0)
            if v.get('_ui_mode_state') != mode_key:
                v['_ui_mode_state'] = mode_key
                if idx >= 10:
                    c_cdc.configure(state='disabled'); c_bit.configure(state='disabled'); c_fps.configure(state='disabled')
                    chk_p_spon.configure(state='disabled'); chk_p_thmb.configure(state='disabled'); chk_p_subs.configure(state='disabled')
                    c_brw.configure(state='normal' if idx == 11 else 'disabled')
                else:
                    c_cdc.configure(state='normal'); c_bit.configure(state='normal'); c_brw.configure(state='normal'); c_fps.configure(state='normal')
                    chk_p_spon.configure(state='normal'); chk_p_thmb.configure(state='normal'); chk_p_subs.configure(state='normal')

            cur_loc_now = _normalisasi_path_destinasi(ent_loc.get())
            if cur_loc_now in _dapatkan_set_folder_default():
                auto_idx = _deteksi_idx_kategori_folder(ent_url.get(), ent_name.get(), fmt_idx=idx)
                auto_dir = _path_dari_idx_kategori(auto_idx)
                _set_opt_jika_beda(c_cat, CAT_FOLDER_VALS[auto_idx])
                if auto_dir and auto_dir != cur_loc_now:
                    ent_loc.delete(0, tk.END)
                    ent_loc.insert(0, auto_dir)
        except Exception:
            pass

    c_fmt.configure(command=lambda e: toggle_popup_setting())

    def _batal_popup_confirm():
        _tutup_autocomplete_destinasi()
        if v.get('is_batch_setup_mode'):
            v['is_batch_setup_mode'] = False
            batch_session['waiting_confirm'] = False
            batch_session['active'] = False
            batch_session['canceled'] = True
            batch_session['buffer'].clear()
        _kembalikan_dialog_konfirmasi_ke_pool(popup, v)

    def action_download(start_now=True):
        try:
            _tutup_autocomplete_destinasi()
            combo_format.configure(state='normal'); combo_codec.configure(state='normal')
            combo_bitrate.configure(state='normal'); combo_browser.configure(state='normal'); combo_fps.configure(state='normal')

            raw_loc = ent_loc.get().strip()
            raw_url = ent_url.get()
            raw_ref = ent_ref.get()
            user_filename = ent_name.get().strip()
            is_batch_now = bool(v.get('is_batch_setup_mode'))
            v_auto_now = v_auto.get()
            fmt_val_now = c_fmt.get()
            cdc_val_now = c_cdc.get()
            bit_val_now = c_bit.get()
            fps_val_now = c_fps.get()
            brw_val_now = c_brw.get()
            con_val_now = c_con.get()
            extra_hdrs = dict(v.get('extra_headers') or {})

            chosen_base_loc = _normalisasi_path_destinasi(raw_loc) or var_lokasi.get()
            var_auto_kategori.set(v_auto_cat.get())
            if not v_auto_cat.get() or chosen_base_loc not in _dapatkan_set_folder_default():
                var_lokasi.set(chosen_base_loc)
            _catat_destinasi_sering(chosen_base_loc)
            var_otomasi.set(v_auto_now); var_sponsor.set(v_spon.get()); var_thumb.set(v_thmb.get()); var_subs.set(v_subs.get())

            _set_opt_jika_beda(combo_format, fmt_val_now); _set_opt_jika_beda(combo_codec, cdc_val_now)
            _set_opt_jika_beda(combo_bitrate, bit_val_now); _set_opt_jika_beda(combo_fps, fps_val_now); _set_opt_jika_beda(combo_browser, brw_val_now)
            _set_opt_jika_beda(combo_conn, con_val_now)

            toggle_settings(); simpan_sesi()
            _kembalikan_dialog_konfirmasi_ke_pool(popup, v)

            # MODE KONFIRMASI FOLDER UNTUK ALL EP (BATCH)
            if is_batch_now:
                chosen_dir = raw_loc or var_lokasi.get().strip()
                raw_ser = re.sub(r"\s*\(\d+\s*Episode\)\s*$", "", user_filename, flags=re.IGNORECASE)
                raw_ser = re.sub(r"\.(mp4|mkv|webm|ts|avi|mov)$", "", raw_ser, flags=re.IGNORECASE)
                sub_ser = re.sub(r'[\\/:*?"<>|]+', '', raw_ser).strip()

                if v_auto_now and sub_ser:
                    chosen_dir = os.path.join(chosen_dir, sub_ser)

                os.makedirs(chosen_dir, exist_ok=True)
                batch_session['save_dir'] = chosen_dir
                batch_session['custom_title'] = sub_ser
                batch_session['fmt_idx'] = get_idx(fmt_val_now, FORMAT_VALS)
                batch_session['brw_idx'] = get_idx(brw_val_now, COOKIES_VALS)
                batch_session['start_now'] = start_now
                batch_session['waiting_confirm'] = False
                batch_session['canceled'] = False
                batch_session['active'] = True

                # Kuras semua episode yang sudah sempat masuk ke buffer selama dialog terbuka
                buffered = list(batch_session['buffer'])
                batch_session['buffer'].clear()
                for b_item in buffered:
                    if len(b_item) >= 4:
                        _masukkan_item_batch_ke_antrean(b_item[0], b_item[1], b_item[2], b_item[3])
                    else:
                        _masukkan_item_batch_ke_antrean(b_item[0], b_item[1], b_item[2])

                perbarui_zebra_dan_status()
                return

            item_id = mulai_unduh(
                start_now=start_now,
                custom_filename=user_filename,
                override_dir=chosen_base_loc,
                skip_save_sesi=True,
                extra_headers=extra_hdrs,
                override_url=raw_url,
                override_ref=raw_ref,
            )
            if start_now and item_id:
                try:
                    final_name = bersihkan_ikon_nama(tree.item(item_id, "values")[0])
                except Exception:
                    final_name = user_filename if user_filename else raw_url
                show_progress_popup(item_id, final_name)
            else:
                gain_focus()
        except Exception as e:
            messagebox.showerror("Download Error", f"Sistem tidak bisa mentransfer data: {str(e)}")

    f_btn = ctk.CTkFrame(popup, fg_color="transparent"); f_btn.pack(pady=10)
    btn_dl_now = ctk.CTkButton(f_btn, text="⬇️ Unduh Sekarang" if is_id else "⬇️ Download Now", font=ctk.CTkFont(family=SYS_FONT, weight="bold"), command=lambda: action_download(start_now=True))
    btn_dl_now.pack(side="left", padx=10, ipady=5)
    btn_dl_later = ctk.CTkButton(f_btn, text="⏳ Unduh Nanti" if is_id else "⏳ Download Later", fg_color="#E67E22", hover_color="#D35400", font=ctk.CTkFont(family=SYS_FONT, weight="bold"), command=lambda: action_download(start_now=False))
    btn_dl_later.pack(side="left", padx=10, ipady=5)
    btn_cancel_pop = ctk.CTkButton(f_btn, text="Batal" if is_id else "Cancel", fg_color="gray", hover_color="#555555", command=_batal_popup_confirm)
    btn_cancel_pop.pack(side="left", padx=10, ipady=5)

    popup.protocol("WM_DELETE_WINDOW", _batal_popup_confirm)

    v.clear()
    v.update({
        'popup': popup,
        'ent_name': ent_name, 'ent_url': ent_url, 'ent_ref': ent_ref, 'ent_loc': ent_loc,
        'c_cat': c_cat, 'v_auto_cat': v_auto_cat, 'chk_p_autocat': chk_p_autocat, 'lbl_p_cat': lbl_p_cat,
        'btn_loc_drop': btn_loc_drop,
        'c_fmt': c_fmt, 'c_cdc': c_cdc, 'c_bit': c_bit, 'c_fps': c_fps, 'c_con': c_con, 'c_brw': c_brw,
        'lbl_cookie_status': lbl_cookie_status,
        'user_overridden': False, 'auto_setting': False, 'hints': {},
        'probe_gen': 0, 'is_batch_setup_mode': False, 'extra_headers': {},
        'applied_theme_sig': None, 'applied_lang': var_bahasa.get(), '_ui_mode_state': 0, '_in_pool': False,
        'v_auto': v_auto, 'v_spon': v_spon, 'v_thmb': v_thmb, 'v_subs': v_subs,
        'toggle_fn': toggle_popup_setting,
        'lbl_cap': lbl_cap,
        'lbls': (lbl_p_name, lbl_p_url, lbl_p_ref, lbl_p_cat, lbl_p_loc, lbl_p_fmt, lbl_p_cdc, lbl_p_bit, lbl_p_fps, lbl_p_con, lbl_p_brw),
        'entries': (ent_url, ent_ref, ent_loc),
        'menus': (c_cat, c_fmt, c_cdc, c_bit, c_fps, c_con, c_brw),
        'checks': (chk_p_autocat, chk_p_auto, chk_p_spon, chk_p_thmb, chk_p_subs),
        'btn_browse': btn_browse_pop, 'btn_dl_now': btn_dl_now, 'btn_dl_later': btn_dl_later, 'btn_cancel': btn_cancel_pop
    })
    _set_opt_jika_beda(c_fmt, combo_format.get())
    _set_opt_jika_beda(c_cdc, combo_codec.get())
    _set_opt_jika_beda(c_bit, combo_bitrate.get())
    _set_opt_jika_beda(c_fps, combo_fps.get())
    _set_opt_jika_beda(c_con, combo_conn.get())
    _set_opt_jika_beda(c_brw, combo_browser.get())
    _terapkan_tema_confirm_popup(popup, v, force=True)
    _prerender_jendela_di_ram(popup, w_pop, h_pop, x, y)
    return popup, v


def _factory_confirm_pool_inst():
    popup, v = buat_dialog_confirm_popup()
    inst = {'popup': popup, 'vars': v}
    v['_pool_inst'] = inst
    return inst


def _reset_confirm_pool_inst(inst):
    if not isinstance(inst, dict):
        return
    popup = inst.get('popup')
    v = inst.get('vars')
    if isinstance(v, dict):
        v['probe_gen'] = int(v.get('probe_gen', 0)) + 1
        v['user_overridden'] = False
        v['auto_setting'] = False
        v['hints'] = {}
        v['extra_headers'] = {}
        v['is_batch_setup_mode'] = False
        v['dialog_entry'] = None
        v['dialog_url'] = ""
        try:
            if popup is not None and popup.winfo_exists():
                for ek in ('ent_name', 'ent_url', 'ent_ref', 'ent_loc'):
                    ew = v.get(ek)
                    if ew is not None:
                        ew.delete(0, tk.END)
                lbl_cs = v.get('lbl_cookie_status')
                if lbl_cs is not None:
                    lbl_cs.configure(text="")
        except Exception:
            pass
    try:
        if popup is not None and popup.winfo_exists():
            popup.withdraw()
    except Exception:
        pass


def _destroy_confirm_pool_inst(inst):
    if not isinstance(inst, dict):
        return
    popup = inst.get('popup')
    try:
        if popup is not None and popup.winfo_exists():
            popup.destroy()
    except Exception:
        pass


_confirm_dialog_pool = PoolRecycleDialog(
    factory=_factory_confirm_pool_inst,
    max_size=4,
    reset_fn=_reset_confirm_pool_inst,
    destroy_fn=_destroy_confirm_pool_inst,
)


def _kembalikan_dialog_konfirmasi_ke_pool(popup, v):
    if isinstance(v, dict) and v.get('_in_pool'):
        return
    if isinstance(v, dict):
        v['_in_pool'] = True
        v['probe_gen'] = int(v.get('probe_gen', 0)) + 1
    _hapus_dialog_konfirmasi_popup(popup)
    try:
        if popup is not None and popup.winfo_exists():
            popup.withdraw()
    except Exception:
        pass
    inst = v.get('_pool_inst') if isinstance(v, dict) else None
    if inst is not None:
        _confirm_dialog_pool.release(inst)
    else:
        try:
            if popup is not None and popup.winfo_exists():
                popup.destroy()
        except Exception:
            pass


def _hitung_geometri_confirm_cascade(entry, w_pop=740, h_pop=525):
    if IS_WAYLAND:
        return f"{w_pop}x{h_pop}"
    wa_x, wa_y, wa_w, wa_h = _dapatkan_area_layar_notifikasi()
    base_x = wa_x + max(0, (wa_w - w_pop) // 2)
    base_y = wa_y + max(0, (wa_h - h_pop) // 2)
    off_x, off_y = entry.get("posisi", (0, 0))
    x = min(max(wa_x + 8, base_x + off_x), max(wa_x + 8, wa_x + wa_w - w_pop - 8))
    y = min(max(wa_y + 8, base_y + off_y), max(wa_y + 8, wa_y + wa_h - h_pop - 8))
    return f"{w_pop}x{h_pop}+{x}+{y}"


def _sinkronkan_bahasa_confirm_popup(v):
    lang_now = var_bahasa.get()
    if v.get('applied_lang') == lang_now:
        return
    v['applied_lang'] = lang_now
    is_id = (lang_now == "Bahasa Indonesia")
    v['c_cat'].configure(values=CAT_FOLDER_VALS)
    v['c_fmt'].configure(values=FORMAT_VALS)
    v['c_cdc'].configure(values=CODEC_VALS)
    v['c_brw'].configure(values=COOKIES_VALS)
    v['lbl_p_cat'].configure(text="Kategori :" if is_id else "Category :")
    v['chk_p_autocat'].configure(text="Folder Kategori Default (~/Downloads)" if is_id else "Default Category Folder (~/Downloads)")
    v['lbls'][0].configure(text="Nama File :" if is_id else "File Name :")
    v['lbls'][4].configure(text="Lokasi :" if is_id else "Save to :")
    v['lbls'][9].configure(text="Koneksi :" if is_id else "Conn :")
    v['checks'][2].configure(text="Hapus Iklan" if is_id else "Remove Ads")
    v['btn_dl_now'].configure(text="⬇️ Unduh Sekarang" if is_id else "⬇️ Download Now")
    v['btn_dl_later'].configure(text="⏳ Unduh Nanti" if is_id else "⏳ Download Later")
    v['btn_cancel'].configure(text="Batal" if is_id else "Cancel")


def _prewarm_confirm_pool(target=1, paksa=False):
    if not _APP_ALIVE[0]:
        return
    if _confirm_dialog_pool.size() >= target:
        return
    if not paksa and _user_sedang_aktif(0.7):
        _safe_after(400, lambda t=target: _prewarm_confirm_pool(t, paksa=False))
        return
    inst = _factory_confirm_pool_inst()
    inst['vars']['_in_pool'] = True
    _confirm_dialog_pool.release(inst)
    if _confirm_dialog_pool.size() < target:
        _safe_after(450, lambda t=target: _prewarm_confirm_pool(t, paksa=False))


def init_preloaded_popup():
    _prewarm_confirm_pool(1, paksa=True)


def _ambil_standby_confirm_dialog():
    """Mengambil instance dari PoolRecycleDialog (tanpa membuat baru saat stok tersedia)."""
    for _ in range(5):
        inst = _confirm_dialog_pool.acquire()
        popup = inst.get('popup')
        v = inst.get('vars')
        try:
            if popup is not None and popup.winfo_exists() and isinstance(v, dict):
                v['_in_pool'] = False
                if _confirm_dialog_pool.size() < 1:
                    _safe_after(350, lambda: _prewarm_confirm_pool(1))
                return popup, v
        except Exception:
            pass
        _destroy_confirm_pool_inst(inst)
    popup, v = buat_dialog_confirm_popup()
    inst = {'popup': popup, 'vars': v}
    v['_pool_inst'] = inst
    v['_in_pool'] = False
    return popup, v


def _terapkan_tema_confirm_popup(popup=None, v=None, force=False):
    """Menyelaraskan warna, aksen, dan font jendela Download Confirmation hanya jika tema berubah."""
    if popup is None or not popup.winfo_exists() or not v:
        return
    cur_sig = (SYS_THEME["theme_name"], SYS_THEME["icon_theme"], SYS_FONT, SYS_THEME["accent"], SYS_THEME["is_dark"])
    if not force and v.get('applied_theme_sig') == cur_sig:
        return
    v['applied_theme_sig'] = cur_sig
    try:
        popup.configure(fg_color=SYS_THEME["bg_window"])
        v['lbl_cap'].configure(text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=14, weight="bold"))
        for lb in v['lbls']:
            lb.configure(text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12))
        if v.get('lbl_cookie_status') is not None:
            v['lbl_cookie_status'].configure(text_color=SYS_THEME["fg_muted"], font=ctk.CTkFont(family=SYS_FONT, size=11))

        v['ent_name'].configure(
            fg_color=SYS_THEME["bg_base"], border_color=SYS_THEME["border"],
            text_color="#f1c40f" if SYS_THEME["is_dark"] else SYS_THEME["fg_text"],
            font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold")
        )
        for ent in v['entries']:
            ent.configure(fg_color=SYS_THEME["bg_base"], border_color=SYS_THEME["border"], text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12))

        for mn in v['menus']:
            mn.configure(
                fg_color=SYS_THEME["accent"], button_color=SYS_THEME["accent_hover"], button_hover_color=SYS_THEME["accent"],
                text_color=SYS_THEME["accent_fg"], dropdown_fg_color=SYS_THEME["bg_card"],
                dropdown_hover_color=SYS_THEME["accent"], dropdown_text_color=SYS_THEME["fg_text"],
                font=ctk.CTkFont(family=SYS_FONT, size=12)
            )
        for ck in v['checks']:
            ck.configure(
                fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"],
                border_color=SYS_THEME["border"], text_color=SYS_THEME["fg_text"],
                checkmark_color=SYS_THEME["accent_fg"], font=ctk.CTkFont(family=SYS_FONT, size=12)
            )

        v['btn_browse'].configure(fg_color=SYS_THEME["border"], hover_color=SYS_THEME["bg_header"], text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12))
        v['btn_loc_drop'].configure(fg_color=SYS_THEME["border"], hover_color=SYS_THEME["accent"], text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=13, weight="bold"))
        v['btn_dl_now'].configure(fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"], text_color=SYS_THEME["accent_fg"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"))
        v['btn_dl_later'].configure(font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"))
        v['btn_cancel'].configure(fg_color=SYS_THEME["border"], hover_color=SYS_THEME["bg_header"], text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12))
    except Exception:
        pass


def _buka_atau_siapkan_dialog_confirm(url_baru, cap_txt, is_batch, extra_headers=None, hints=None):
    """Membuka dialog baru dari pool atau memfokuskan dialog aktif untuk URL yang sama."""
    entry, is_new = _dialog_konfirmasi_registry.buka_atau_fokus(url_baru)
    if not is_new:
        popup = entry.get("popup")
        if popup is not None and popup.winfo_exists():
            _tampilkan_jendela_instan(popup, topmost=False)
        return None, None, None
    popup, v = _ambil_standby_confirm_dialog()
    entry["popup"] = popup
    entry["vars"] = v
    v["dialog_entry"] = entry
    v["dialog_url"] = url_baru
    _terapkan_tema_confirm_popup(popup, v)

    v['is_batch_setup_mode'] = is_batch
    v['extra_headers'] = dict(extra_headers) if isinstance(extra_headers, dict) else {}
    v['hints'] = dict(hints) if isinstance(hints, dict) else {}
    v['user_overridden'] = False
    v['auto_setting'] = False
    if v['lbl_cap'].cget("text") != cap_txt:
        v['lbl_cap'].configure(text=cap_txt)
    _sinkronkan_bahasa_confirm_popup(v)
    return entry, popup, v


def _finalisasi_tampil_dialog_confirm(entry, popup, v, url_baru, referer_baru, fmt_val, brw_val):
    """Menyelaraskan opsi dropdown/checkbox, memulai deteksi cookies, lalu menampilkan dialog."""
    _set_opt_jika_beda(v['c_fmt'], fmt_val); _set_opt_jika_beda(v['c_cdc'], combo_codec.get())
    _set_opt_jika_beda(v['c_bit'], combo_bitrate.get()); _set_opt_jika_beda(v['c_fps'], combo_fps.get())
    _set_opt_jika_beda(v['c_con'], combo_conn.get()); _set_opt_jika_beda(v['c_brw'], brw_val)

    v['v_auto'].set(var_otomasi.get()); v['v_spon'].set(var_sponsor.get())
    v['v_thmb'].set(var_thumb.get()); v['v_subs'].set(var_subs.get())
    v['toggle_fn']()

    _jalankan_deteksi_cookies_popup(url_baru, referer_baru or url_baru, v.get('hints'), v=v, popup=popup)
    _tampilkan_jendela_instan(popup, _hitung_geometri_confirm_cascade(entry, 740, 525))


def tampilkan_popup_batch_setup(url_baru, referer_baru="", batch_label="", extra_headers=None, hints=None):
    """Membuka jendela Download Confirmation lebih dulu saat All Ep diklik agar user memilih folder simpan"""
    global last_popup_time
    last_popup_time = time.time()

    batch_session['waiting_confirm'] = True
    batch_session['active'] = False
    batch_session['canceled'] = False
    batch_session['custom_title'] = ''
    batch_session['buffer'].clear()

    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    cap_txt = (
        "Pilih folder simpan & pengaturan untuk Unduhan Massal (All Ep)!" if is_id
        else "Choose save folder & settings for Batch Download (All Ep)!"
    )
    entry, popup, v = _buka_atau_siapkan_dialog_confirm(
        url_baru, cap_txt, is_batch=True, extra_headers=extra_headers, hints=hints
    )
    if entry is None:
        return

    clean_page_url = url_baru.split("#wdb_batch_setup=")[0]
    v['ent_name'].delete(0, tk.END)
    v['ent_name'].insert(0, batch_label or "Series Batch")
    v['ent_url'].delete(0, tk.END); v['ent_url'].insert(0, clean_page_url)
    v['ent_ref'].delete(0, tk.END); v['ent_ref'].insert(0, referer_baru or clean_page_url)

    v['v_auto_cat'].set(var_auto_kategori.get())
    if var_auto_kategori.get():
        loc_batch = _path_dari_idx_kategori(4)  # Videos
        _set_opt_jika_beda(v['c_cat'], CAT_FOLDER_VALS[4])
    else:
        loc_batch = var_lokasi.get()
        _set_opt_jika_beda(v['c_cat'], CAT_FOLDER_VALS[_idx_kategori_dari_path(loc_batch)])
    v['ent_loc'].delete(0, tk.END); v['ent_loc'].insert(0, loc_batch)

    is_tt = "tiktok.com" in clean_page_url.lower()
    fmt_def = FORMAT_VALS[11] if is_tt else combo_format.get()
    brw_def = combo_browser.get()
    if is_tt and get_idx(brw_def, COOKIES_VALS) == 0:
        brw_def = COOKIES_VALS[3]

    _finalisasi_tampil_dialog_confirm(entry, popup, v, url_baru, referer_baru, fmt_def, brw_def)


def _map_sumber_cookies_ke_nilai_dropdown(source):
    try:
        s = str(source or "").strip()
        low = s.lower()
        if low in ("", "none", "tidak pakai"):
            return COOKIES_VALS[0]
        if "firefox" in low:
            return "Firefox"
        if "brave" in low:
            return "Brave"
        if "edge" in low or "edg" in low:
            return "Edge"
        if "chrome" in low or "chromium" in low:
            return "Chrome"
        if os.path.isfile(s):
            return COOKIES_VALS[5]
        if "file" in low:
            return COOKIES_VALS[5]
        return COOKIES_VALS[0]
    except Exception:
        return COOKIES_VALS[0]


def _set_status_label_cookies(res, is_id, v=None):
    try:
        lbl = v.get('lbl_cookie_status') if isinstance(v, dict) else None
        if lbl is None:
            return
        butuh = res.get('butuh_cookies') if isinstance(res, dict) else getattr(res, 'butuh_cookies', None)
        tingkat = res.get('tingkat') if isinstance(res, dict) else getattr(res, 'tingkat', '')
        alasan = (res.get('alasan_id') if (isinstance(res, dict) and is_id) else (res.get('alasan_en') if isinstance(res, dict) else ''))
        if not isinstance(res, dict):
            alasan = (res.alasan_id if is_id else res.alasan_en)
        if butuh is True:
            if tingkat == "recommended":
                teks = ("Cookies disarankan: " + str(alasan)) if is_id else ("Cookies recommended: " + str(alasan))
            else:
                teks = ("Cookies diperlukan: " + str(alasan)) if is_id else ("Cookies required: " + str(alasan))
        elif tingkat == "checking":
            teks = ("Memeriksa kebutuhan cookies...") if is_id else ("Checking cookie requirement...")
        else:
            teks = ("Publik (tanpa cookies)") if is_id else ("Public (no cookies)")
        if v.get('user_overridden'):
            teks = ("Diatur manual") if is_id else ("Manual")
        lbl.configure(text=teks)
    except Exception:
        pass


def _jalankan_deteksi_cookies_popup(url, referer, hints=None, v=None, popup=None):
    try:
        if not isinstance(v, dict) or not v:
            return
        is_id = (var_bahasa.get() == "Bahasa Indonesia")
        hints = hints if isinstance(hints, dict) else (v.get('hints') or {})
        from wdb_engine import deteksi_kebutuhan_cookies, probe_kebutuhan_cookies_async, pilih_sumber_cookies_otomatis

        def _terapkan_hasil_cookies_ke_ui(res_obj, pref_brw, is_id_now):
            if not v.get('user_overridden'):
                butuh = res_obj.get('butuh_cookies') if isinstance(res_obj, dict) else getattr(res_obj, 'butuh_cookies', None)
                if butuh is True:
                    src = pilih_sumber_cookies_otomatis(
                        preferensi_terakhir=pref_brw,
                        browser_hint=hints.get('browser_hint', '') if isinstance(hints, dict) else '',
                        cookies_file=os.path.join(CONFIG_DIR, 'cookies.txt'),
                    )
                    val = _map_sumber_cookies_ke_nilai_dropdown(src)
                    v['auto_setting'] = True
                    _set_opt_jika_beda(v['c_brw'], val)
                    v['auto_setting'] = False
                elif butuh is False:
                    v['auto_setting'] = True
                    _set_opt_jika_beda(v['c_brw'], COOKIES_VALS[0])
                    v['auto_setting'] = False
            _set_status_label_cookies(res_obj, is_id_now, v=v)

        res = deteksi_kebutuhan_cookies(url, referer=referer or url, headers=None, hints=hints)
        _terapkan_hasil_cookies_ke_ui(res, combo_browser.get(), is_id)

        perlu_probe = res.get('perlu_probe') if isinstance(res, dict) else getattr(res, 'perlu_probe', False)
        if perlu_probe and not v.get('user_overridden'):
            allow_insecure = bool(var_insecure_tls.get())
            pref_brw_now = combo_browser.get()
            probe_gen = int(v.get('probe_gen', 0)) + 1
            v['probe_gen'] = probe_gen

            def _worker(_url=url, _ref=referer or url, _insec=allow_insecure, _gen=probe_gen, _pref=pref_brw_now):
                try:
                    probe_res = probe_kebutuhan_cookies_async(
                        _url, referer=_ref, headers=None,
                        allow_insecure_tls=_insec, timeout=3.5,
                    )
                except Exception:
                    probe_res = None

                def _apply():
                    try:
                        if not v or not popup or not popup.winfo_exists():
                            return
                        if v.get('_in_pool') or v.get('probe_gen') != _gen:
                            return
                        is_id_now = (var_bahasa.get() == "Bahasa Indonesia")
                        if v.get('user_overridden'):
                            lbl = v.get('lbl_cookie_status')
                            if lbl is not None:
                                lbl.configure(text=("Diatur manual" if is_id_now else "Manual"))
                            return
                        if probe_res is None:
                            return
                        _terapkan_hasil_cookies_ke_ui(probe_res, _pref, is_id_now)
                    except Exception:
                        pass

                _post_ui(_apply)

            threading.Thread(target=_worker, daemon=True).start()
    except Exception:
        pass


_CIRI_FILE_LANGSUNG = ('.pdf', '.zip', '.rar', '.iso', '.exe', '.apk', '.tar', '.gz', '.7z', '.doc', 'filename=', '.epub')
_CIRI_HOST_PAKSA_CF = ('z-library', 'romsforever', '__cf_chl_tk=')


def tampilkan_popup_xdm(url_baru, referer_baru="", filename_baru="", extra_headers=None, hints=None):
    global last_popup_time
    last_popup_time = time.time()

    teks_deteksi = (url_baru + " " + filename_baru).lower()
    url_low = url_baru.lower()
    is_tiktok_cdn = any(k in url_low for k in ('tiktok.com/video/tos', 'tiktokcdn', 'byteoversea', 'ibytedtos', 'mime_type=video_'))
    is_file = any(c in teks_deteksi for c in _CIRI_FILE_LANGSUNG) and 'youtube.com' not in teks_deteksi and 'youtu.be' not in teks_deteksi and not is_tiktok_cdn
    is_raw_media = any(c in teks_deteksi for c in ['.m3u8', '.mp4', '.ts']) and not is_tiktok_cdn
    brw_default = COOKIES_VALS[0] if is_raw_media else combo_browser.get()

    if is_tiktok_cdn:
        fmt_default = FORMAT_VALS[11]
        if get_idx(brw_default, COOKIES_VALS) == 0:
            brw_default = COOKIES_VALS[3]
    elif is_file:
        if any(h in teks_deteksi for h in _CIRI_HOST_PAKSA_CF):
            fmt_default = FORMAT_VALS[11]
            brw_default = COOKIES_VALS[3]
        else:
            fmt_default = FORMAT_VALS[10]
    else:
        fmt_default = combo_format.get()

    is_id_now = (var_bahasa.get() == "Bahasa Indonesia")
    cap_txt = (
        "Tautan media/berkas telah ditangkap dari peramban!" if is_id_now
        else "Media/file link captured from browser!"
    )
    entry, popup, v = _buka_atau_siapkan_dialog_confirm(
        url_baru, cap_txt, is_batch=False, extra_headers=extra_headers, hints=hints
    )
    if entry is None:
        return

    v['ent_name'].delete(0, tk.END)
    if filename_baru:
        v['ent_name'].insert(0, os.path.basename(urllib.parse.unquote(filename_baru)))

    _tutup_autocomplete_destinasi()
    v['ent_url'].delete(0, tk.END); v['ent_url'].insert(0, url_baru)
    v['ent_ref'].delete(0, tk.END); v['ent_ref'].insert(0, referer_baru)

    v['v_auto_cat'].set(var_auto_kategori.get())
    auto_cat_idx = _deteksi_idx_kategori_folder(url_baru, filename_baru, fmt_idx=get_idx(fmt_default, FORMAT_VALS))
    if var_auto_kategori.get():
        loc_awal = _path_dari_idx_kategori(auto_cat_idx)
        cat_awal_idx = auto_cat_idx
    else:
        cur_def_loc = _normalisasi_path_destinasi(var_lokasi.get())
        if not cur_def_loc or cur_def_loc in _dapatkan_set_folder_default():
            loc_awal = _path_dari_idx_kategori(auto_cat_idx)
            cat_awal_idx = auto_cat_idx
        else:
            loc_awal = var_lokasi.get()
            cat_awal_idx = _idx_kategori_dari_path(loc_awal)
    _set_opt_jika_beda(v['c_cat'], CAT_FOLDER_VALS[cat_awal_idx])
    v['ent_loc'].delete(0, tk.END); v['ent_loc'].insert(0, loc_awal)

    _finalisasi_tampil_dialog_confirm(entry, popup, v, url_baru, referer_baru, fmt_default, brw_default)


def deteksi_tipe_url(*args):
    try:
        url = var_url.get().lower()
        if any(c in url for c in _CIRI_FILE_LANGSUNG) and 'youtube.com' not in url and 'youtu.be' not in url:
            if any(h in url for h in _CIRI_HOST_PAKSA_CF):
                _set_opt_jika_beda(combo_format, FORMAT_VALS[11])
            else:
                _set_opt_jika_beda(combo_format, FORMAT_VALS[10])
        toggle_settings()
    except Exception:
        pass


def pilih_folder():
    _tutup_autocomplete_destinasi()
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    if shutil.which("zenity"):
        res = subprocess.run(["zenity", "--file-selection", "--directory", "--title=Pilih Folder Simpan" if is_id else "--title=Select Save Folder"], capture_output=True, text=True, env=_clean_host_env())
        if res.returncode == 0 and res.stdout.strip():
            fol_sel = _normalisasi_path_destinasi(res.stdout.strip())
            var_lokasi.set(fol_sel); _catat_destinasi_sering(fol_sel); simpan_sesi(); perbarui_zebra_dan_status()
        return
    folder = filedialog.askdirectory()
    if folder:
        fol_sel = _normalisasi_path_destinasi(folder)
        var_lokasi.set(fol_sel); _catat_destinasi_sering(fol_sel); simpan_sesi(); perbarui_zebra_dan_status()


# ==============================================================================
# JEMBATAN CALLBACK ANTARA WDB_ENGINE DAN UI
# ==============================================================================
def buat_callbacks_engine():
    def _update_judul_popup(item_id, fn):
        bersih_fn = bersihkan_ikon_nama(fn)
        tampil_fn = (bersih_fn[:60] + "…") if len(bersih_fn) > 61 else bersih_fn
        if item_id in progress_popups:
            try:
                progress_popups[item_id]['lbl_title'].configure(text=tampil_fn)
                progress_popups[item_id]['window'].title(tampil_fn)
            except Exception:
                pass

    def _set_prep_stage(item_id, lbl_singkat, lbl_panjang):
        if active_tasks.get(item_id, {}).get('paused', False) or active_tasks.get(item_id, {}).get('assembling', False):
            return
        set_tree_col(item_id, 4, lbl_singkat)
        if item_id in progress_popups:
            pop = progress_popups[item_id]
            try:
                cur_st = pop['lbl_stat'].cget("text")
                if any(k in cur_st for k in ("Selesai", "Done", "Menyatukan", "Assembly", "Jeda", "Paused")):
                    return
                pop['lbl_stat'].configure(text=lbl_panjang)
                if pop.get('max_pct', 0.0) <= 0.0:
                    pop['lbl_pct'].configure(text=lbl_singkat)
                    pop['set_indeterminate'](True)
            except Exception:
                pass

    def _kunci_mode_menyatukan(item_id):
        is_id = (var_bahasa.get() == "Bahasa Indonesia")
        lbl_asm = "Menyatukan..." if is_id else "Assembly..."
        pct_asm = "Menyatukan: 100%" if is_id else "Assembly: 100%"
        set_tree_col(item_id, 4, lbl_asm)
        set_tree_col(item_id, 3, "-")
        set_tree_col(item_id, 1, "100%")
        if item_id in progress_popups:
            try:
                progress_popups[item_id]['set_indeterminate'](False)
                progress_popups[item_id]['max_pct'] = 100.0
                progress_popups[item_id]['lbl_stat'].configure(text=lbl_asm)
                progress_popups[item_id]['lbl_pct'].configure(text=pct_asm)
                progress_popups[item_id]['bar'].set(1.0)
            except Exception:
                pass

    def _update_ui_unduh(item_id, pct_str_num, val_float, spd_txt, sz_txt, lbl_singkat, lbl_panjang, is_asm):
        if item_id not in progress_popups:
            return
        is_id = (var_bahasa.get() == "Bahasa Indonesia")
        pop = progress_popups[item_id]
        if sz_txt:
            pop['lbl_size'].configure(text=f"Size: {sz_txt}")
        if is_asm or active_tasks.get(item_id, {}).get('assembling', False):
            _kunci_mode_menyatukan(item_id)
            return
        if spd_txt:
            pop['lbl_spd'].configure(text=f"Kecepatan: {spd_txt}" if is_id else f"Speed: {spd_txt}")
        if pct_str_num is not None:
            pop['set_indeterminate'](False)
            pct_val_now = val_float * 100.0
            prev_ui_max = pop.get('max_pct', 0.0)
            if pct_val_now >= prev_ui_max:
                pop['max_pct'] = pct_val_now
                pop['bar'].set(val_float)
                pop['lbl_pct'].configure(text=f"{lbl_singkat}: {pct_str_num}%")
        cur_st = pop['lbl_stat'].cget("text")
        if not any(k in cur_st for k in ("Selesai", "Done", "Menyatukan", "Assembly", "Jeda", "Paused")):
            pop['lbl_stat'].configure(text=lbl_panjang)
            set_tree_col(item_id, 4, lbl_singkat)

    def _reset_stream_ui(item_id, fn, ls, lp):
        t_info = task_data.get(item_id, {})
        preserve = t_info.get('preserve_progress', False)
        last_fn = t_info.get('last_stream_fn', '')
        t_info['last_stream_fn'] = fn

        set_tree_col(item_id, 0, beri_ikon_nama(fn))
        set_tree_col(item_id, 4, ls)
        _update_judul_popup(item_id, fn)

        if item_id in progress_popups:
            pop = progress_popups[item_id]
            pop['lbl_stat'].configure(text=lp)
            # Jangan reset bar ke 0% jika hanya me-restart karena Speed Limiter pada file stream yang sama!
            if preserve and (not last_fn or last_fn == fn):
                t_info['preserve_progress'] = False
                pop['set_indeterminate'](False)
                cur_max = pop.get('max_pct', 0.0)
                pct_s = str(int(cur_max)) if float(cur_max).is_integer() else f"{cur_max:.1f}"
                pop['lbl_pct'].configure(text=f"{ls}: {pct_s}%")
            else:
                t_info['preserve_progress'] = False
                pop['max_pct'] = 0.0
                pop['max_induk_bytes'][0] = 0
                pop['max_conn_bytes'][:] = [0] * 32
                pop['seen_frags'].clear()
                pop['frag_max_ratio'].clear()
                pop['bar'].set(0.0)
                pop['lbl_pct'].configure(text=f"{ls}: 0%")
                pop['set_indeterminate'](True)

    def _on_canceled(item_id):
        if task_data.get(item_id, {}).get('reloading_limit', False):
            return
        is_id = (var_bahasa.get() == "Bahasa Indonesia")
        set_tree_col(item_id, 4, "Dibatalkan" if is_id else "Canceled")
        set_tree_col(item_id, 3, "-")
        if item_id in progress_popups:
            pop = progress_popups[item_id]
            pop['set_indeterminate'](False)
            if pop.get('hidden', False):
                pop['destroy_cmd']()
            else:
                pop['lbl_stat'].configure(text="Dibatalkan" if is_id else "Canceled")
                pop['btn_hide'].configure(text="Tutup" if is_id else "Close", command=pop['destroy_cmd'])

    def _on_done(item_id):
        task_data.get(item_id, {})['reloading_limit'] = False
        is_id = (var_bahasa.get() == "Bahasa Indonesia")
        waktu_selesai = time.strftime("%Y-%m-%d %H:%M")
        set_tree_col(item_id, 4, "Selesai" if is_id else "Done")
        set_tree_col(item_id, 1, "100%")
        set_tree_col(item_id, 3, "-")
        set_tree_col(item_id, 5, waktu_selesai)

        tampilkan_toast = False
        if item_id in progress_popups:
            pop = progress_popups[item_id]
            pop['set_indeterminate'](False)
            is_win_hidden = pop.get('hidden', False) or (not pop['window'].winfo_exists()) or (pop['window'].state() == 'withdrawn')
            if is_win_hidden:
                tampilkan_toast = True
                pop['destroy_cmd']()
            else:
                pop['max_pct'] = 100.0
                pop['lbl_stat'].configure(text="Selesai" if is_id else "Done")
                pop['bar'].set(1.0)
                pop['lbl_pct'].configure(text="Selesai: 100%" if is_id else "Done: 100%")
                pop['btn_pause'].pack_forget()
                pop['pause_packed'] = False
                pop['btn_open'].pack(side="right", padx=(0, 8))
                pop['open_packed'] = True
                pop['btn_hide'].configure(text="Tutup" if is_id else "Close", command=pop['destroy_cmd'])
                if pop['window'].winfo_exists() and pop['window'].state() != 'withdrawn':
                    pop['window'].lift()
                    pop['window'].attributes('-topmost', True)
                    pop['window'].after(250, lambda: pop['window'].attributes('-topmost', False) if pop['window'].winfo_exists() else None)
                    pop['window'].focus_force()
        else:
            tampilkan_toast = True

        if tampilkan_toast:
            tampilkan_notifikasi_selesai_wdb(item_id)

    def _on_failed(item_id):
        if task_data.get(item_id, {}).get('reloading_limit', False):
            return
        is_id = (var_bahasa.get() == "Bahasa Indonesia")
        alasan = ringkas_pesan_error(task_data.get(item_id, {}).get('error', ''), is_id=is_id)
        teks_status = (f"Gagal ({alasan})" if alasan else "Gagal") if is_id else (f"Failed ({alasan})" if alasan else "Failed")
        teks_popup = (f"Gagal: {alasan}" if alasan else "Gagal / Error") if is_id else (f"Failed: {alasan}" if alasan else "Failed / Error")
        set_tree_col(item_id, 4, teks_status)
        set_tree_col(item_id, 3, "-")
        if item_id in progress_popups:
            pop = progress_popups[item_id]
            pop['set_indeterminate'](False)
            if pop.get('hidden', False):
                pop['destroy_cmd']()
            else:
                pop['lbl_stat'].configure(text=teks_popup)
                pop['btn_hide'].configure(text="Tutup" if is_id else "Close", command=pop['destroy_cmd'])

    return {
        'ui_call': lambda fn: _safe_after(0, fn),
        'get_is_id': lambda: (var_bahasa.get() == "Bahasa Indonesia"),
        'get_initial_name': lambda iid: tree.item(iid, "values")[0] if tree.exists(iid) else "Unknown",
        'set_tree_col': set_tree_col,
        'set_prep_stage': _set_prep_stage,
        'update_judul_popup': _update_judul_popup,
        'kunci_mode_menyatukan': _kunci_mode_menyatukan,
        'update_ui_unduh': _update_ui_unduh,
        'reset_stream_ui': _reset_stream_ui,
        'append_log': lambda txt: [log_text.insert(tk.END, txt), log_text.see(tk.END)],
        'on_canceled': _on_canceled,
        'on_done': _on_done,
        'on_failed': _on_failed,
        'on_finally': lambda: [seleksi_berubah(None), perbarui_zebra_dan_status(), app.after(350, _proses_antrean_batch_otomatis)]
    }


def restart_task(item_id):
    data = task_data.get(item_id)
    if not data or not data.get('cmd'):
        return

    while item_id in batch_download_queue:
        batch_download_queue.remove(item_id)

    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    set_tree_col(item_id, 1, "0%")
    set_tree_col(item_id, 2, "-")
    set_tree_col(item_id, 3, "-")
    set_tree_col(item_id, 4, "Memulai..." if is_id else "Starting...")

    if item_id in progress_popups:
        pop = progress_popups[item_id]
        try:
            pop['max_pct'] = 0.0
            pop['bar'].set(0.0)
            pop['lbl_stat'].configure(text="Menyiapkan koneksi..." if is_id else "Preparing connection...")
            pop['lbl_pct'].configure(text="Menyiapkan..." if is_id else "Preparing...")
            pop['set_indeterminate'](True)
            pop['lbl_spd'].configure(text="Kecepatan: -" if is_id else "Speed: -")
            pop['btn_pause'].configure(text="Jeda" if is_id else "Pause")
            if pop.get('open_packed', False):
                pop['btn_open'].pack_forget()
                pop['open_packed'] = False
            if not pop.get('pause_packed', True):
                pop['btn_pause'].pack(side="right")
                pop['pause_packed'] = True
            pop['btn_hide'].configure(text="Sembunyikan" if is_id else "Hide", command=pop['hide_cmd'])
            if callable(pop.get('restart_monitor')):
                pop['restart_monitor']()
        except Exception:
            pass

    old_task = active_tasks.get(item_id)
    old_proc = old_task.get('process') if old_task else None
    seq = data.get('reload_seq', 0) + 1
    data['reload_seq'] = seq

    if old_task is not None:
        data['reloading_limit'] = True
        bunuh_proses_unduhan(item_id, active_tasks, task_data, bersihkan_frag=False)

    def _worker_restart(my_seq=seq, old_t=old_task, old_p=old_proc):
        if old_p is not None:
            t0 = time.time()
            while old_p.poll() is None and (time.time() - t0) < 2.5:
                time.sleep(0.03)
        if old_t is not None:
            t1 = time.time()
            while active_tasks.get(item_id) is old_t and (time.time() - t1) < 1.0:
                time.sleep(0.02)
        if not _APP_ALIVE[0] or task_data.get(item_id, {}).get('reload_seq') != my_seq:
            return
        cb = buat_callbacks_engine()
        _safe_after(150, lambda: data.update({'reloading_limit': False}) if data.get('reload_seq') == my_seq else None)
        jalankan_tugas_unduhan(item_id, data['cmd'], data['dir'], data['url'], False, active_tasks, task_data, cb)

    threading.Thread(target=_worker_restart, daemon=True).start()


def mulai_unduh(start_now=True, custom_filename="", override_dir=None, override_fmt_idx=None, override_brw_idx=None, force_no_autofolder=False, skip_save_sesi=False, extra_headers=None, override_url=None, override_ref=None):
    url_src = override_url if override_url is not None else var_url.get()
    url = bersihkan_url_cloudflare(url_src.strip())
    base_dir = _normalisasi_path_destinasi(override_dir if override_dir else var_lokasi.get())
    if not url or not base_dir:
        return None

    _catat_destinasi_sering(base_dir)
    if not skip_save_sesi:
        simpan_sesi()

    custom_filename = sanitasi_nama_file(custom_filename) if custom_filename else ""
    parsed_url = urllib.parse.urlparse(url)
    tebakan_nama = custom_filename if custom_filename else sanitasi_nama_file(urllib.parse.unquote(os.path.basename(parsed_url.path)))
    if not tebakan_nama:
        tebakan_nama = url

    brw_idx = override_brw_idx if override_brw_idx is not None else get_idx(combo_browser.get(), COOKIES_VALS)
    if brw_idx == 5:
        cookie_path = os.path.join(CONFIG_DIR, 'cookies.txt')
        if not os.path.exists(cookie_path):
            messagebox.showerror("Cookies Hilang", f"File cookies.txt tidak ditemukan!\nLetakkan file cookies.txt ke:\n{cookie_path}")
            return None

    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    status_awal = ("Memulai..." if start_now else "Jeda") if is_id else ("Starting..." if start_now else "Paused")
    tgl_awal = time.strftime("%Y-%m-%d %H:%M")

    # Selalu sisipkan unduhan terbaru di baris paling atas (index 0)
    nama_berikon = beri_ikon_nama(tebakan_nama)
    item_id = tree.insert("", 0, values=(nama_berikon, "0%", "-", "-", status_awal, tgl_awal, base_dir, url))
    all_tree_items.insert(0, item_id)
    try:
        perbarui_zebra_dan_status()
        tree.yview_moveto(0.0)
    except Exception:
        pass

    ref_val = (override_ref if override_ref is not None else var_referer.get()).strip()
    if override_url is None:
        var_url.set("")
    if override_ref is None:
        var_referer.set("")

    is_auto_folder = False if force_no_autofolder else var_otomasi.get()
    if is_auto_folder:
        os.makedirs(base_dir, exist_ok=True)
        num = 1
        while os.path.exists(os.path.join(base_dir, str(num))):
            num += 1
        target_dir = os.path.join(base_dir, str(num))
        os.makedirs(target_dir, exist_ok=True)
    else:
        target_dir = base_dir
        os.makedirs(target_dir, exist_ok=True)
    set_tree_col(item_id, 6, target_dir)

    fmt_idx = override_fmt_idx if override_fmt_idx is not None else get_idx(combo_format.get(), FORMAT_VALS)
    cdc_idx = get_idx(combo_codec.get(), CODEC_VALS)

    cmd, final_url = rakit_perintah_unduh(
        url=url, target_dir=target_dir, custom_filename=custom_filename,
        fmt_idx=fmt_idx, cdc_idx=cdc_idx, brw_idx=brw_idx,
        conn_val=combo_conn.get(), bitrate_val=combo_bitrate.get(),
        fps_val=combo_fps.get(), ref_val=ref_val,
        start_time=entry_start.get().strip(), end_time=entry_end.get().strip(),
        sponsor_flag=var_sponsor.get(), thumb_flag=var_thumb.get(),
        subs_flag=var_subs.get(), global_speed_limit=global_speed_limit,
        extra_headers=extra_headers,
        allow_insecure_tls=var_insecure_tls.get()
    )
    if final_url != url:
        set_tree_col(item_id, 7, final_url)

    orig_conn_now = combo_conn.get() if combo_conn.get() else "8"
    if global_speed_limit:
        cmd = _perbarui_limit_pada_cmd(cmd, global_speed_limit, orig_conc=orig_conn_now)

    task_data[item_id] = {
        'cmd': cmd, 'url': final_url, 'dir': target_dir, 'error': '',
        'speed_limit': global_speed_limit, 'orig_conc_frags': orig_conn_now
    }
    simpan_riwayat()

    if start_now:
        cb = buat_callbacks_engine()
        threading.Thread(
            target=jalankan_tugas_unduhan,
            args=(item_id, cmd, target_dir, final_url, is_auto_folder, active_tasks, task_data, cb),
            daemon=True
        ).start()

    return item_id


preloaded_input_win = None
preloaded_input_vars = {}


def init_preloaded_input_dialog():
    """Membangun dialog input modern satu kali di dalam RAM agar muncul instan"""
    global preloaded_input_win, preloaded_input_vars
    if preloaded_input_win is not None and preloaded_input_win.winfo_exists():
        return

    dlg = _buat_toplevel_wdb("dialog")
    dlg.title("Input")
    dlg.resizable(False, False)

    w_d, h_d = 440, 165
    dlg.geometry(_geometri_tengah_jendela(w_d, h_d))

    lbl = ctk.CTkLabel(
        dlg, text="", anchor="w", justify="left",
        font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold")
    )
    lbl.pack(fill="x", padx=20, pady=(16, 6))

    ent = ctk.CTkEntry(dlg, height=34, font=ctk.CTkFont(family=SYS_FONT, size=12))
    ent.pack(fill="x", padx=20, pady=(0, 14))
    ent.bind("<ButtonRelease-3>", lambda e: tampilkan_menu_edit(e, ent))

    f_btn = ctk.CTkFrame(dlg, fg_color="transparent")
    f_btn.pack(fill="x", padx=20, pady=(0, 14))

    state = {'hasil': None, 'done_var': None}

    def _selesai(nilai):
        state['hasil'] = nilai
        try:
            dlg.grab_release()
        except Exception:
            pass
        dlg.withdraw()
        if state['done_var'] is not None:
            state['done_var'].set(True)

    def _ok(event=None):
        _selesai(ent.get())

    def _batal(event=None):
        _selesai(None)

    btn_cancel_d = ctk.CTkButton(f_btn, text="Cancel", width=95, height=30, command=_batal)
    btn_cancel_d.pack(side="right", padx=(8, 0))

    btn_ok_d = ctk.CTkButton(f_btn, text="OK", width=95, height=30, command=_ok)
    btn_ok_d.pack(side="right")

    ent.bind("<Return>", _ok)
    ent.bind("<KP_Enter>", _ok)
    dlg.bind("<Escape>", _batal)
    dlg.protocol("WM_DELETE_WINDOW", _batal)

    preloaded_input_win = dlg
    preloaded_input_vars = {
        'lbl': lbl, 'ent': ent, 'btn_cancel': btn_cancel_d, 'btn_ok': btn_ok_d,
        'state': state, 'w': w_d, 'h': h_d
    }
    _terapkan_tema_input_dialog()
    _prerender_jendela_di_ram(dlg, w_d, h_d)


def _terapkan_tema_input_dialog():
    if preloaded_input_win is None or not preloaded_input_win.winfo_exists() or not preloaded_input_vars:
        return
    try:
        is_dark = var_tema.get()
        bg_win = SYS_THEME["bg_window"] if is_dark else "#f4f6f8"
        bg_ent = SYS_THEME["bg_base"] if is_dark else "#ffffff"
        fg_txt = SYS_THEME["fg_text"] if is_dark else "#1f2328"
        bdr_col = SYS_THEME["border"] if is_dark else "#c0c8d0"

        v = preloaded_input_vars
        preloaded_input_win.configure(fg_color=bg_win)
        v['lbl'].configure(text_color=fg_txt, font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"))
        v['ent'].configure(fg_color=bg_ent, border_color=bdr_col, text_color=fg_txt, font=ctk.CTkFont(family=SYS_FONT, size=12))
        v['btn_cancel'].configure(
            fg_color=bdr_col, hover_color=SYS_THEME["bg_header"],
            text_color=fg_txt, font=ctk.CTkFont(family=SYS_FONT, size=12)
        )
        v['btn_ok'].configure(
            fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"],
            text_color=SYS_THEME["accent_fg"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold")
        )
    except Exception:
        pass


def dialog_input_wdb(judul, prompt_teks, initialvalue=""):
    """Dialog input modern yang sudah siap di RAM (terbuka instan tanpa menggulung)"""
    if preloaded_input_win is None or not preloaded_input_win.winfo_exists():
        init_preloaded_input_dialog()
    else:
        _terapkan_tema_input_dialog()

    dlg = preloaded_input_win
    v = preloaded_input_vars
    is_id = (var_bahasa.get() == "Bahasa Indonesia")

    dlg.title(judul)
    v['lbl'].configure(text=prompt_teks)
    v['btn_cancel'].configure(text="Batal" if is_id else "Cancel")

    ent = v['ent']
    ent.delete(0, tk.END)
    if initialvalue:
        ent.insert(0, initialvalue)
        ent.select_range(0, tk.END)

    dlg.geometry(_geometri_tengah_jendela(v['w'], v['h'], parent_win=app))
    _pasang_ikon_jendela(dlg)

    done_var = tk.BooleanVar(value=False)
    v['state']['hasil'] = None
    v['state']['done_var'] = done_var

    dlg.deiconify()
    try:
        dlg.transient(app)
        dlg.grab_set()
    except Exception:
        pass
    dlg.lift()
    ent.focus_force()
    app.wait_variable(done_var)
    return v['state']['hasil']


def menu_add_new():
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    url = dialog_input_wdb("Tambahkan Unduhan" if is_id else "Add Download", "Masukkan URL Unduhan:" if is_id else "Enter Download URL:")
    if url and url.strip():
        tampilkan_popup_xdm(url.strip())


def menu_add_clipboard():
    """Dialog Batch Download ala yt-dlp (-a batch.txt / Multi-URL) dengan antrean otomatis"""
    global batch_max_concurrent
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    is_dark = var_tema.get()

    bg_win = SYS_THEME["bg_window"] if is_dark else "#f4f6f8"
    bg_ent = SYS_THEME["bg_base"] if is_dark else "#ffffff"
    fg_txt = SYS_THEME["fg_text"] if is_dark else "#1f2328"
    fg_mut = SYS_THEME["fg_muted"] if is_dark else "#57606a"
    bdr_col = SYS_THEME["border"] if is_dark else "#c0c8d0"

    dlg = _buat_toplevel_wdb("dialog")
    dlg.title("Unduhan Massal (Batch / .txt)" if is_id else "Batch Download (Multi-URL / .txt)")
    dlg.configure(fg_color=bg_win)
    dlg.minsize(560, 420)

    w_d, h_d = 620, 460
    dlg.geometry(_geometri_tengah_jendela(w_d, h_d, parent_win=app))

    # Header & tombol bantu (Muat .txt / Tempel Clipboard / Bersihkan)
    f_top = ctk.CTkFrame(dlg, fg_color="transparent")
    f_top.pack(fill="x", padx=18, pady=(14, 6))

    lbl_hdr = ctk.CTkLabel(
        f_top,
        text="Masukkan daftar URL (1 URL per baris, baris diawali # diabaikan):" if is_id
        else "Enter URL list (1 URL per line, lines starting with # are ignored):",
        text_color=fg_txt, font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"), anchor="w"
    )
    lbl_hdr.pack(side="left", fill="x", expand=True)

    txt_urls = ctk.CTkTextbox(
        dlg, fg_color=bg_ent, border_width=1, border_color=bdr_col,
        text_color=fg_txt, font=ctk.CTkFont(family="Monospace", size=11)
    )
    txt_urls.pack(fill="both", expand=True, padx=18, pady=(0, 8))

    # Otomatis isi jika clipboard sudah berisi tautan HTTP/HTTPS
    try:
        cb_raw = app.clipboard_get()
        cb_urls = [ln.strip() for ln in cb_raw.splitlines() if ln.strip().startswith(("http://", "https://"))]
        if cb_urls:
            txt_urls.insert("1.0", "\n".join(cb_urls))
    except Exception:
        pass

    # Baris alat cepat
    f_tools = ctk.CTkFrame(dlg, fg_color="transparent")
    f_tools.pack(fill="x", padx=18, pady=(0, 8))

    def _muat_file_txt():
        path_txt = filedialog.askopenfilename(
            parent=dlg,
            title="Pilih File Daftar URL (.txt)" if is_id else "Select Batch URL File (.txt)",
            filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")]
        )
        if not path_txt:
            return
        try:
            with open(path_txt, "r", encoding="utf-8", errors="ignore") as f:
                isi = f.read().strip()
            if isi:
                if txt_urls.get("1.0", tk.END).strip():
                    txt_urls.insert(tk.END, "\n" + isi)
                else:
                    txt_urls.insert("1.0", isi)
        except Exception as e:
            messagebox.showerror("Error", str(e), parent=dlg)

    def _tempel_clipboard():
        try:
            cb_txt = app.clipboard_get().strip()
            if cb_txt:
                if txt_urls.get("1.0", tk.END).strip():
                    txt_urls.insert(tk.END, "\n" + cb_txt)
                else:
                    txt_urls.insert("1.0", cb_txt)
        except Exception:
            pass

    ctk.CTkButton(
        f_tools, text="📄 Muat .txt" if is_id else "📄 Load .txt", width=110, height=28,
        fg_color=SYS_THEME["bg_card"], hover_color=SYS_THEME["bg_header"],
        text_color=fg_txt, border_width=1, border_color=bdr_col,
        font=ctk.CTkFont(family=SYS_FONT, size=11), command=_muat_file_txt
    ).pack(side="left", padx=(0, 6))

    ctk.CTkButton(
        f_tools, text="📋 Tempel Clipboard" if is_id else "📋 Paste Clipboard", width=130, height=28,
        fg_color=SYS_THEME["bg_card"], hover_color=SYS_THEME["bg_header"],
        text_color=fg_txt, border_width=1, border_color=bdr_col,
        font=ctk.CTkFont(family=SYS_FONT, size=11), command=_tempel_clipboard
    ).pack(side="left", padx=(0, 6))

    ctk.CTkButton(
        f_tools, text="🧹 Bersihkan" if is_id else "🧹 Clear", width=90, height=28,
        fg_color=SYS_THEME["bg_card"], hover_color=SYS_THEME["bg_header"],
        text_color=fg_txt, border_width=1, border_color=bdr_col,
        font=ctk.CTkFont(family=SYS_FONT, size=11), command=lambda: txt_urls.delete("1.0", tk.END)
    ).pack(side="left")

    # Baris folder simpan
    f_loc = ctk.CTkFrame(dlg, fg_color="transparent")
    f_loc.pack(fill="x", padx=18, pady=(0, 8))

    ctk.CTkLabel(
        f_loc, text="📂 Simpan ke:" if is_id else "📂 Save to:", width=88, anchor="w",
        text_color=fg_txt, font=ctk.CTkFont(family=SYS_FONT, size=12)
    ).pack(side="left")

    ent_b_loc = ctk.CTkEntry(
        f_loc, height=30, fg_color=bg_ent, border_color=bdr_col,
        text_color=fg_txt, font=ctk.CTkFont(family=SYS_FONT, size=12)
    )
    ent_b_loc.insert(0, var_lokasi.get().strip())
    ent_b_loc.pack(side="left", fill="x", expand=True, padx=(0, 4))
    _pasang_autocomplete_destinasi(ent_b_loc)
    ctk.CTkButton(
        f_loc, text="▾", width=30, height=30,
        fg_color=bdr_col, hover_color=SYS_THEME["accent"], text_color=fg_txt,
        font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"),
        command=lambda: _toggle_tombol_autocomplete(ent_b_loc)
    ).pack(side="left", padx=(0, 6))

    def _pilih_folder_batch():
        fol = filedialog.askdirectory(parent=dlg, title="Pilih Folder Simpan" if is_id else "Select Save Folder")
        if fol:
            ent_b_loc.delete(0, tk.END)
            ent_b_loc.insert(0, fol)

    ctk.CTkButton(
        f_loc, text="Browse", width=72, height=30,
        fg_color=bdr_col, hover_color=SYS_THEME["bg_header"], text_color=fg_txt,
        font=ctk.CTkFont(family=SYS_FONT, size=11), command=_pilih_folder_batch
    ).pack(side="right")

    # Baris opsi antrean (jumlah bersamaan + mulai langsung)
    f_opt = ctk.CTkFrame(dlg, fg_color="transparent")
    f_opt.pack(fill="x", padx=18, pady=(0, 12))

    ctk.CTkLabel(
        f_opt, text="Unduhan bersamaan:" if is_id else "Simultaneous downloads:",
        text_color=fg_mut, font=ctk.CTkFont(family=SYS_FONT, size=12)
    ).pack(side="left", padx=(0, 8))

    combo_sim = ctk.CTkOptionMenu(
        f_opt, values=["1", "2", "3"], width=65, height=28, dynamic_resizing=False,
        fg_color=SYS_THEME["accent"], button_color=SYS_THEME["accent_hover"],
        text_color=SYS_THEME["accent_fg"], font=ctk.CTkFont(family=SYS_FONT, size=12)
    )
    combo_sim.set(str(batch_max_concurrent))
    combo_sim.pack(side="left", padx=(0, 16))

    var_start_batch = tk.BooleanVar(value=True)
    ctk.CTkCheckBox(
        f_opt, text="Langsung mulai antrean" if is_id else "Start queue immediately",
        variable=var_start_batch, text_color=fg_txt,
        fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"],
        border_color=bdr_col, checkmark_color=SYS_THEME["accent_fg"],
        font=ctk.CTkFont(family=SYS_FONT, size=12)
    ).pack(side="left")

    # Tombol aksi bawah
    f_btn = ctk.CTkFrame(dlg, fg_color="transparent")
    f_btn.pack(fill="x", padx=18, pady=(0, 14))

    def _eksekusi_batch():
        global batch_max_concurrent
        raw_lines = txt_urls.get("1.0", tk.END).splitlines()
        daftar_url = []
        seen_u = set()
        for ln in raw_lines:
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            if s.startswith(("http://", "https://")) and s not in seen_u:
                seen_u.add(s)
                daftar_url.append(s)

        if not daftar_url:
            messagebox.showwarning(
                "Daftar Kosong" if is_id else "Empty List",
                "Tidak ada URL valid (http:// atau https://) yang dimasukkan." if is_id
                else "No valid URLs (http:// or https://) were entered.",
                parent=dlg
            )
            return

        target_folder = ent_b_loc.get().strip() or var_lokasi.get().strip()
        try:
            batch_max_concurrent = max(1, min(3, int(combo_sim.get())))
        except Exception:
            batch_max_concurrent = 1

        mulai_otomatis = var_start_batch.get()
        dlg.destroy()

        saved_url = var_url.get()
        saved_ref = var_referer.get()
        item_baru = []

        for u in daftar_url:
            var_url.set(u)
            var_referer.set("")
            iid = mulai_unduh(start_now=False, override_dir=target_folder, skip_save_sesi=True)
            if iid:
                item_baru.append(iid)

        var_url.set(saved_url)
        var_referer.set(saved_ref)
        simpan_sesi()

        if mulai_otomatis and item_baru:
            for iid in item_baru:
                set_tree_col(iid, 4, "Antre (Batch)" if is_id else "Queued (Batch)")
                batch_download_queue.append(iid)
            _proses_antrean_batch_otomatis()

    ctk.CTkButton(
        f_btn, text="Batal" if is_id else "Cancel", width=95, height=32,
        fg_color=bdr_col, hover_color=SYS_THEME["bg_header"], text_color=fg_txt,
        font=ctk.CTkFont(family=SYS_FONT, size=12), command=dlg.destroy
    ).pack(side="right", padx=(8, 0))

    ctk.CTkButton(
        f_btn, text="⬇️ Tambahkan ke Antrean" if is_id else "⬇️ Add Batch Queue", width=175, height=32,
        fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"],
        text_color=SYS_THEME["accent_fg"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"),
        command=_eksekusi_batch
    ).pack(side="right")

    dlg.bind("<Escape>", lambda e: dlg.destroy())
    dlg.update_idletasks()
    dlg.deiconify()
    dlg.transient(app)
    dlg.grab_set()
    dlg.lift()
    txt_urls.focus_force()

_sedang_update_wdb = [False]
_sedang_cek_kode = [False]
_status_update_kode = {
    "has_changes": False,
    "changed_files": [],
    "reason": "up_to_date",
}


def _tip_update_dinamis():
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    if _sedang_update_wdb[0]:
        return "Sedang membangun & memasang pembaruan..." if is_id else "Building & installing update..."
    if _status_update_kode.get("has_changes"):
        daftar = ", ".join(_status_update_kode.get("changed_files", [])[:4])
        if is_id:
            return f"🔄 Perubahan kode terdeteksi ({daftar}) — Klik untuk Build, Install & Restart"
        return f"🔄 Code changes detected ({daftar}) — Click to Build, Install & Restart"
    return "Update WDB (Tidak ada perubahan kode)" if is_id else "Update WDB (No code changes)"


def _terapkan_status_tombol_update():
    """Mengaktifkan tombol & menu Update HANYA ketika perubahan kode sumber terdeteksi"""
    aktif = bool(_status_update_kode.get("has_changes")) and not _sedang_update_wdb[0]
    try:
        if "btn_tb_update" in globals():
            if aktif:
                btn_tb_update.configure(
                    state="normal",
                    fg_color=SYS_THEME["accent"],
                    hover_color=SYS_THEME["accent_hover"],
                    text_color=SYS_THEME["accent_fg"],
                )
            else:
                btn_tb_update.configure(
                    state="disabled",
                    fg_color="transparent",
                    hover_color=("#c8d0d8", SYS_THEME["bg_card"]),
                    text_color=("#8c959f", "#555b66"),
                )
    except Exception:
        pass
    try:
        if "menu_tasks" in globals():
            menu_tasks.entryconfig(5, state="normal" if aktif else "disabled")
    except Exception:
        pass


def _cek_perubahan_kode_async(ulang=False):
    """Memeriksa perubahan kode sumber WDB di background tanpa menyentuh Tk lintas-thread."""
    if IS_WINDOWS:
        _safe_after(0, _terapkan_status_tombol_update)
        return

    try:
        tersembunyi = (app.state() == "withdrawn")
    except Exception:
        tersembunyi = False

    if not (ulang and tersembunyi) and not _sedang_cek_kode[0] and not _sedang_update_wdb[0]:
        src_dir = var_source_dir.get()
        _sedang_cek_kode[0] = True

        def _worker(_src=src_dir, _ulang=ulang):
            try:
                hasil = cek_perubahan_kode_wdb(_src)
            except Exception:
                hasil = None

            def _apply():
                _sedang_cek_kode[0] = False
                if not isinstance(hasil, dict):
                    return
                berubah = (
                    hasil.get("has_changes") != _status_update_kode.get("has_changes")
                    or hasil.get("changed_files") != _status_update_kode.get("changed_files")
                    or hasil.get("reason") != _status_update_kode.get("reason")
                )
                _status_update_kode.update(hasil)
                if berubah or not _ulang:
                    _terapkan_status_tombol_update()

            _post_ui(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    if ulang and _APP_ALIVE[0]:
        _safe_after(10000, lambda: _cek_perubahan_kode_async(ulang=True))


def atur_folder_sumber_wdb():
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    judul = "Pilih Folder Kode Sumber WDB (wdb-downloader.py)" if is_id else "Select WDB Source Code Folder (wdb-downloader.py)"
    init_d = var_source_dir.get() or os.path.expanduser("~")
    fol = ""
    if shutil.which("zenity"):
        res = subprocess.run(
            ["zenity", "--file-selection", "--directory", f"--filename={init_d}/", f"--title={judul}"],
            capture_output=True, text=True, env=_clean_host_env()
        )
        if res.returncode == 0 and res.stdout.strip():
            fol = res.stdout.strip()
    else:
        fol = filedialog.askdirectory(initialdir=init_d, title=judul)

    if not fol:
        return
    valid = deteksi_folder_sumber_wdb(fol)
    if not valid or not os.path.isfile(os.path.join(valid, "wdb-downloader.py")):
        messagebox.showwarning(
            "Folder Tidak Valid" if is_id else "Invalid Folder",
            "Folder yang dipilih tidak berisi wdb-downloader.py, wdb_engine.py, dan wdb_server.py."
            if is_id else
            "Selected folder does not contain wdb-downloader.py, wdb_engine.py, and wdb_server.py."
        )
        return
    var_source_dir.set(valid)
    simpan_sesi()
    _cek_perubahan_kode_async(ulang=False)
    messagebox.showinfo(
        "Tersimpan" if is_id else "Saved",
        f"Folder kode sumber diatur ke:\n{valid}" if is_id else f"Source code folder set to:\n{valid}"
    )


def _restart_aplikasi_dengan_perintah(launch_cmd):
    """Menyimpan seluruh sesi & riwayat, melepaskan port 6868, lalu menjalankan biner WDB baru"""
    try:
        simpan_sesi()
        simpan_riwayat(segera=True)
    except Exception:
        pass
    try:
        if IS_WINDOWS:
            cmdline = subprocess.list2cmdline(list(launch_cmd))
            subprocess.Popen(
                f'ping -n 3 127.0.0.1 >nul & start "" {cmdline}',
                shell=True,
                env=_clean_host_env(),
                creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
        else:
            subprocess.Popen(
                ["bash", "-c", 'sleep 0.8; nohup "$@" >/dev/null 2>&1 &', "_", *launch_cmd],
                start_new_session=True,
                env=_clean_host_env(),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
    except Exception as e:
        _sedang_update_wdb[0] = False
        _terapkan_status_tombol_update()
        messagebox.showerror("Restart Error", str(e))
        return
    saat_ditutup()


def aksi_update_dan_restart_wdb():
    """1-Klik Build ulang dari kode sumber, install ke sistem, dan restart WDB otomatis (HANYA jika ada perubahan kode)"""
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    if IS_APPIMAGE:
        aksi_cek_update_appimage_manual()
        return
    if IS_WINDOWS:
        messagebox.showinfo(
            "Build Windows",
            "Build otomatis & install ke sistem hanya tersedia di Linux.\n\n"
            "Di Windows, jalankan windows\\build_windows.bat lalu installer-nya."
            if is_id else
            "Automatic build & system install is Linux-only.\n\n"
            "On Windows, run windows\\build_windows.bat and then its installer."
        )
        return
    if _sedang_update_wdb[0]:
        return

    src = deteksi_folder_sumber_wdb(var_source_dir.get())
    if not src:
        atur_folder_sumber_wdb()
        src = deteksi_folder_sumber_wdb(var_source_dir.get())
        if not src:
            return
    var_source_dir.set(src)
    simpan_sesi()

    # Validasi ketat: cegah build/install jika tidak ada perubahan kode
    hasil_cek = cek_perubahan_kode_wdb(src)
    _status_update_kode.update(hasil_cek)
    _terapkan_status_tombol_update()
    if not hasil_cek.get("has_changes"):
        messagebox.showinfo(
            "WDB Update",
            "Tidak ada perubahan kode terdeteksi. WDB sudah menggunakan versi terbaru."
            if is_id else
            "No code changes detected. WDB is already running the latest build."
        )
        return

    if len(active_tasks) > 0:
        ok_lanjut = konfirmasi_wdb(
            "Update & Restart WDB",
            f"Saat ini ada {len(active_tasks)} unduhan aktif yang akan dijeda sementara saat WDB merestart. Lanjutkan update?"
            if is_id else
            f"There are currently {len(active_tasks)} active downloads that will pause during restart. Continue update?",
            teks_ok="Update & Restart",
            warna_ok=SYS_THEME["accent"],
            hover_ok=SYS_THEME["accent_hover"]
        )
        if not ok_lanjut:
            return

    _sedang_update_wdb[0] = True
    _terapkan_status_tombol_update()

    if not mode_terminal_aktif:
        toggle_terminal_view()

    lbl_status_right.configure(
        text="🔨 Membangun & menginstal pembaruan..." if is_id else "🔨 Building & installing update...",
        text_color=SYS_THEME["accent"]
    )

    def _log_ui(txt):
        _safe_after(0, lambda t=txt: [log_text.insert(tk.END, t), log_text.see(tk.END)])

    def _selesai_atau_gagal(ok, pesan):
        def _ui():
            _sedang_update_wdb[0] = False
            _cek_perubahan_kode_async(ulang=False)
            perbarui_zebra_dan_status()
            if ok:
                messagebox.showinfo("WDB Update", pesan)
            else:
                messagebox.showerror("WDB Update", pesan)
        _safe_after(0, _ui)

    def _siap_restart(launch_cmd):
        _safe_after(0, lambda: _restart_aplikasi_dengan_perintah(launch_cmd))

    threading.Thread(
        target=jalankan_build_install_restart,
        args=(src, _log_ui, _siap_restart, _selesai_atau_gagal, is_id),
        daemon=True
    ).start()


def aksi_update_ytdlp():
    """1-Klik memperbarui mesin yt-dlp"""
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    if _sedang_update_wdb[0]:
        return
    _sedang_update_wdb[0] = True
    if not mode_terminal_aktif:
        toggle_terminal_view()

    def _log_ui(txt):
        _safe_after(0, lambda t=txt: [log_text.insert(tk.END, t), log_text.see(tk.END)])

    def _selesai(ok, pesan):
        def _ui():
            _sedang_update_wdb[0] = False
            if ok:
                messagebox.showinfo("Update yt-dlp", pesan)
            else:
                messagebox.showerror("Update yt-dlp", pesan)
        _safe_after(0, _ui)

    threading.Thread(
        target=jalankan_update_ytdlp,
        args=(_log_ui, _selesai, is_id),
        daemon=True
    ).start()
def _normalisasi_limit_kecepatan(raw_str):
    s = re.sub(r'\s+', '', str(raw_str or "").strip()).upper()
    s = re.sub(r'B?/S$', '', s)
    if not s or s in ("0", "0K", "0M", "UNLIMITED", "NONE"):
        return ""
    m = re.match(r'^([0-9]+(?:\.[0-9]+)?)([KM])?$', s)
    if not m:
        return None
    val_f = float(m.group(1))
    unit = m.group(2) or "K"
    if val_f <= 0:
        return ""
    if unit == "M":
        if val_f.is_integer():
            return f"{max(1, int(val_f))}M"
        return f"{max(16, int(round(val_f * 1024)))}K"
    return f"{max(16, int(round(val_f)))}K"


def menu_speed_limiter():
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    global global_speed_limit
    limit = dialog_input_wdb(
        "Pembatas Kecepatan" if is_id else "Speed Limiter",
        "Batas kecepatan (contoh: 500K, 2M — kosongkan untuk Unlimited):" if is_id else "Speed limit (e.g. 500K, 2M — leave empty for Unlimited):",
        initialvalue=global_speed_limit
    )
    if limit is None:
        return

    lim_clean = _normalisasi_limit_kecepatan(limit)
    if lim_clean is None:
        messagebox.showwarning(
            "Format Tidak Valid" if is_id else "Invalid Format",
            "Gunakan format seperti 500K, 2M, atau kosongkan untuk Unlimited." if is_id
            else "Use formats like 500K, 2M, or leave empty for Unlimited."
        )
        return

    global_speed_limit = lim_clean
    perbarui_zebra_dan_status()

    for iid in set(list(active_tasks.keys()) + list(batch_download_queue)):
        _terapkan_speed_limit_ke_tugas(iid, lim_clean, set_global=False)
        if iid in progress_popups:
            pop = progress_popups[iid]
            try:
                pop['ent_lim_speed'].configure(state="normal")
                pop['ent_lim_speed'].delete(0, tk.END)
                if lim_clean:
                    pop['var_use_limit'].set(True)
                    m_lim = re.match(r"^([0-9.]+)\s*([KM])?", lim_clean)
                    pop['ent_lim_speed'].insert(0, m_lim.group(1) if m_lim else "500")
                    pop['combo_lim_unit'].set("MB/s" if (m_lim and m_lim.group(2) == "M") else "KB/s")
                    pop['lbl_lim_active'].configure(text=f"Aktif: {lim_clean}B/s" if is_id else f"Active: {lim_clean}B/s")
                else:
                    pop['var_use_limit'].set(False)
                    pop['ent_lim_speed'].insert(0, "500")
                    pop['combo_lim_unit'].set("KB/s")
                    pop['lbl_lim_active'].configure(text="Aktif: Unlimited" if is_id else "Active: Unlimited")
                pop['sync_limiter_state']()
            except Exception:
                pass


def perbarui_zebra_dan_status(sync_nemo=True):
    try:
        is_id = (var_bahasa.get() == "Bahasa Indonesia")
        children = tree.get_children()
        for idx, iid in enumerate(children):
            tree.item(iid, tags=('evenrow' if idx % 2 == 0 else 'oddrow',))

        total_all = 0; total_inc = 0; total_com = 0
        for iid in all_tree_items:
            if not tree.exists(iid):
                continue
            total_all += 1
            vals = tree.item(iid, "values")
            st = vals[4].lower() if len(vals) > 4 else ""
            if "selesai" in st or "done" in st or "complete" in st:
                total_com += 1
            else:
                total_inc += 1

        has_cat_ico = ambil_ikon_kunci("cat_all", "ctk") is not None
        p_all = "▾ " if has_cat_ico else "▾ 📁 "
        p_inc = "▸ " if has_cat_ico else "▸ ⏳ "
        p_com = "▸ " if has_cat_ico else "▸ ✅ "

        btn_cat_all.configure(text=f"{p_all}Semua Unduhan ({total_all})" if is_id else f"{p_all}All Downloads ({total_all})")
        btn_cat_inc.configure(text=f"{p_inc}Belum Selesai ({total_inc})" if is_id else f"{p_inc}Unfinished ({total_inc})")
        btn_cat_com.configure(text=f"{p_com}Selesai ({total_com})" if is_id else f"{p_com}Finished ({total_com})")

        jml_tampil = len(children)
        lbl_status_left.configure(text=f"{jml_tampil} unduhan" if is_id else f"{jml_tampil} downloads")

        lim_txt = global_speed_limit if global_speed_limit else "Unlimited"
        try:
            app_w_now = app.winfo_width()
        except Exception:
            app_w_now = 980
        if 100 < app_w_now < 620:
            lbl_status_center.configure(text=f"⚡ {lim_txt}")
        else:
            lok_tampil = var_lokasi.get()
            max_lok = 24 if (100 < app_w_now < 840) else 52
            if len(lok_tampil) > max_lok:
                lok_tampil = "…" + lok_tampil[-(max_lok - 1):]
            lbl_status_center.configure(text=f"📂 {lok_tampil}   |   ⚡ Limit: {lim_txt}")

        dl_aktif = len(active_tasks)
        spd_aktif = ""
        for iid in active_tasks:
            if tree.exists(iid):
                v_spd = tree.item(iid, "values")[3]
                if v_spd and v_spd != "-":
                    spd_aktif = v_spd
                    break
        if dl_aktif > 0:
            spd_info = f", {spd_aktif}" if spd_aktif else ""
            lbl_status_right.configure(
                text=f"⬇ {dl_aktif} mengunduh{spd_info}" if is_id else f"⬇ {dl_aktif} downloading{spd_info}",
                text_color=SYS_THEME["accent"]
            )
        else:
            lbl_status_right.configure(
                text="0 mengunduh (Siaga)" if is_id else "0 downloading (Idle)",
                text_color=SYS_THEME["fg_muted"]
            )

        if sync_nemo and mode_tampilan_nemo in ("icon", "compact") and not mode_terminal_aktif:
            cur_items = list(tree.get_children())
            if cur_items != nemo_last_items_order:
                render_tampilan_nemo(force_layout=True)
    except Exception:
        pass


def ganti_bahasa(lang, simpan=True):
    global FORMAT_VALS, CODEC_VALS, COOKIES_VALS, CAT_FOLDER_VALS
    try:
        idx_fmt = get_idx(combo_format.get(), FORMAT_VALS)
        idx_cdc = get_idx(combo_codec.get(), CODEC_VALS)
        idx_brw = get_idx(combo_browser.get(), COOKIES_VALS)

        is_id = (lang == "Bahasa Indonesia")
        has_cat_ico = ambil_ikon_kunci("cat_all", "ctk") is not None

        if is_id:
            FORMAT_VALS = FORMAT_VALS_ID; CODEC_VALS = CODEC_VALS_ID; COOKIES_VALS = COOKIES_VALS_ID; CAT_FOLDER_VALS = CAT_FOLDER_VALS_ID
            lbl_url_target.configure(text="🌐 URL Cepat:")
            lbl_simpan.configure(text="📂 Simpan:")
            try: lbl_conn_ui.configure(text="Koneksi:")
            except Exception: pass
            lbl_potong.configure(text="Potong:")
            lbl_mulai.configure(text="Mulai:")
            lbl_akhir.configure(text="Akhir:")
            chk_otomasi.configure(text="Auto Folder")
            chk_sponsor.configure(text="Hapus Iklan")
            btn_unduh.configure(text="⬇️ UNDUH SEKARANG")
            tree.heading("Name", text="Nama Berkas")
            tree.heading("Progress", text="Progres")
            tree.heading("Size", text="Ukuran")
            tree.heading("Speed", text="Kecepatan")
            tree.heading("Status", text="Status")
            tree.heading("Date", text="Tanggal Ditambahkan")
            menu_tasks.entryconfig(0, label="Tambah Unduhan Baru")
            menu_tasks.entryconfig(1, label="Tambah Massal dari Clipboard")
            menu_tasks.entryconfig(3, label="Ganti Bahasa (ID/EN)")
            menu_tasks.entryconfig(5, label="🔄 Build, Install & Restart WDB")
            menu_tasks.entryconfig(6, label="📂 Atur Folder Kode Sumber...")
            menu_tasks.entryconfig(7, label="⬆️ Update Mesin yt-dlp")
            menu_tasks.entryconfig(9, label="Keluar")
            menubar.entryconfig(1, label="Tugas")
            menubar.entryconfig(2, label="Berkas")
            menubar.entryconfig(3, label="Tampilan")
            menubar.entryconfig(4, label="Unduhan")
            lbl_cat.configure(text="Kategori")
            btn_cat_cmp.configure(text="  Arsip / Kompresi" if has_cat_ico else "    📦 Arsip / Kompresi")
            btn_cat_doc.configure(text="  Dokumen" if has_cat_ico else "    📄 Dokumen")
            btn_cat_mus.configure(text="  Musik" if has_cat_ico else "    🎵 Musik")
            btn_cat_pic.configure(text="  Gambar" if has_cat_ico else "    🖼️ Gambar")
            btn_cat_vid.configure(text="  Video" if has_cat_ico else "    🎬 Video")
        else:
            FORMAT_VALS = FORMAT_VALS_EN; CODEC_VALS = CODEC_VALS_EN; COOKIES_VALS = COOKIES_VALS_EN; CAT_FOLDER_VALS = CAT_FOLDER_VALS_EN
            lbl_url_target.configure(text="🌐 Quick URL:")
            lbl_simpan.configure(text="📂 Save to:")
            try: lbl_conn_ui.configure(text="Conn:")
            except Exception: pass
            lbl_potong.configure(text="Trim:")
            lbl_mulai.configure(text="Start:")
            lbl_akhir.configure(text="End:")
            chk_otomasi.configure(text="Auto Folder")
            chk_sponsor.configure(text="Remove Ads")
            btn_unduh.configure(text="⬇️ DOWNLOAD NOW")
            tree.heading("Name", text="File Name")
            tree.heading("Progress", text="Progress")
            tree.heading("Size", text="Size")
            tree.heading("Speed", text="Transfer Rate")
            tree.heading("Status", text="Status")
            tree.heading("Date", text="Added / Modified")
            menu_tasks.entryconfig(0, label="Add new download")
            menu_tasks.entryconfig(1, label="Add batch from clipboard")
            menu_tasks.entryconfig(3, label="Switch to Indonesian / English")
            menu_tasks.entryconfig(5, label="🔄 Build, Install & Restart WDB")
            menu_tasks.entryconfig(6, label="📂 Set Source Code Folder...")
            menu_tasks.entryconfig(7, label="⬆️ Update yt-dlp Engine")
            menu_tasks.entryconfig(9, label="Exit")
            menubar.entryconfig(1, label="Tasks")
            menubar.entryconfig(2, label="File")
            menubar.entryconfig(3, label="View")
            menubar.entryconfig(4, label="Downloads")
            lbl_cat.configure(text="Categories")
            btn_cat_cmp.configure(text="  Compressed" if has_cat_ico else "    📦 Compressed")
            btn_cat_doc.configure(text="  Documents" if has_cat_ico else "    📄 Documents")
            btn_cat_mus.configure(text="  Music" if has_cat_ico else "    🎵 Music")
            btn_cat_pic.configure(text="  Pictures" if has_cat_ico else "    🖼️ Pictures")
            btn_cat_vid.configure(text="  Video" if has_cat_ico else "    🎬 Video")

        combo_format.configure(values=FORMAT_VALS); combo_format.set(FORMAT_VALS[idx_fmt])
        combo_codec.configure(values=CODEC_VALS); combo_codec.set(CODEC_VALS[idx_cdc])
        combo_browser.configure(values=COOKIES_VALS); combo_browser.set(COOKIES_VALS[idx_brw])

        if "menu_notif" in globals():
            menu_view.entryconfig(7, label="Aktifkan System Tray (Mode Pintar)" if is_id else "Enable System Tray (Smart Mode)")
            menu_view.entryconfig(8, label="Auto-Start di System Tray saat PC Nyala" if is_id else "Auto-Start in System Tray on Boot")
            menu_view.entryconfig(10, label="Notifikasi Download Selesai" if is_id else "Finish Notification")
            menu_notif.entryconfig(0, label="Aktifkan Notifikasi Selesai" if is_id else "Enable Finish Notification")
            menu_notif.entryconfig(2, label="↖ Kiri Atas" if is_id else "↖ Top Left")
            menu_notif.entryconfig(3, label="↗ Kanan Atas" if is_id else "↗ Top Right")
            menu_notif.entryconfig(4, label="↙ Kiri Bawah" if is_id else "↙ Bottom Left")
            menu_notif.entryconfig(5, label="↘ Kanan Bawah" if is_id else "↘ Bottom Right")
            menu_notif.entryconfig(7, label="🔔 Uji Tampilan Notifikasi" if is_id else "🔔 Test Notification")
        if "menu_dl" in globals():
            menu_dl.entryconfig(3, label="Folder Kategori Otomatis (~/Downloads)" if is_id else "Auto Category Folder (~/Downloads)")
            menu_dl.entryconfig(4, label="Izinkan TLS Tidak Aman (Lewati Cek SSL)" if is_id else "Allow Insecure TLS (Skip SSL Check)")
            menu_dl.entryconfig(6, label="📄 Buka Folder Log" if is_id else "📄 Open Log Folder")

        for item_id, pop in progress_popups.items():
            try:
                pop['btn_tab_status'].configure(text="Status unduhan" if is_id else "Download status")
                pop['btn_tab_limiter'].configure(text="Pembatas Kecepatan" if is_id else "Speed Limiter")
                pop['chk_use_limit'].configure(text="Gunakan Pembatas Kecepatan pada unduhan ini" if is_id else "Use Speed Limiter for this download")
                pop['lbl_lim_max'].configure(text="Kecepatan unduh maks.:" if is_id else "Maximum download speed:")
                pop['btn_lim_apply'].configure(text="Terapkan" if is_id else "Apply")
                pop['chk_lim_global'].configure(text="Simpan juga sebagai batas kecepatan global" if is_id else "Also set as global speed limit for new downloads")
                act_txt = pop['lbl_lim_active'].cget("text")
                if ":" in act_txt:
                    v_act = act_txt.split(":", 1)[1].strip()
                    pop['lbl_lim_active'].configure(text=f"Aktif: {v_act}" if is_id else f"Active: {v_act}")

                pop['btn_hide'].configure(text="Sembunyikan" if is_id else "Hide")
                st_type = active_tasks.get(item_id, {}).get('stream_type', '')
                tag_s = f" ({st_type})" if st_type else ""
                if "Selesai" in pop['lbl_stat'].cget("text") or "Done" in pop['lbl_stat'].cget("text"):
                    pop['lbl_stat'].configure(text="Selesai" if is_id else "Done")
                    pop['btn_hide'].configure(text="Tutup" if is_id else "Close")
                    pop['btn_open'].configure(text="Buka File" if is_id else "Open File")
                    pop['lbl_pct'].configure(text="Selesai: 100%" if is_id else "Done: 100%")
                elif "Gagal" in pop['lbl_stat'].cget("text") or "Failed" in pop['lbl_stat'].cget("text"):
                    pop['lbl_stat'].configure(text="Gagal / Error" if is_id else "Failed / Error")
                elif "Batal" in pop['lbl_stat'].cget("text") or "Cancel" in pop['lbl_stat'].cget("text"):
                    pop['lbl_stat'].configure(text="Dibatalkan" if is_id else "Canceled")
                else:
                    if active_tasks.get(item_id, {}).get('paused', False):
                        pop['lbl_stat'].configure(text="Jeda" if is_id else "Paused")
                        pop['btn_pause'].configure(text="Lanjutkan" if is_id else "Resume")
                    else:
                        pop['lbl_stat'].configure(text=f"Mengunduh{tag_s}..." if is_id else f"Downloading{tag_s}...")
                        pop['btn_pause'].configure(text="Jeda" if is_id else "Pause")

                pct_txt = pop['lbl_pct'].cget("text")
                if "%" in pct_txt and ":" in pct_txt:
                    val = pct_txt.split(":")[1].strip()
                    st_now = pop['lbl_stat'].cget("text")
                    if "Selesai" in st_now or "Done" in st_now:
                        pop['lbl_pct'].configure(text=f"Selesai: {val}" if is_id else f"Done: {val}")
                    elif "Menyatukan" in st_now or "Assembly" in st_now:
                        pop['lbl_pct'].configure(text=f"Menyatukan: {val}" if is_id else f"Assembly: {val}")
                    else:
                        pop['lbl_pct'].configure(text=f"Mengunduh{tag_s}: {val}" if is_id else f"Downloading{tag_s}: {val}")

                spd_txt = pop['lbl_spd'].cget("text")
                if ":" in spd_txt:
                    val = spd_txt.split(":")[1].strip()
                    pop['lbl_spd'].configure(text=f"Kecepatan: {val}" if is_id else f"Speed: {val}")
            except Exception:
                pass

        terapkan_ui_settings()
        seleksi_berubah()
        perbarui_zebra_dan_status()
        if simpan:
            simpan_sesi()
    except Exception:
        pass


def toggle_bahasa():
    baru = "Bahasa Indonesia" if var_bahasa.get() == "English" else "English"
    var_bahasa.set(baru)
    ganti_bahasa(baru)


def sorot_tombol_kategori(kat):
    global kategori_aktif
    kategori_aktif = kat
    mapping = {
        "All": btn_cat_all, "Compressed": btn_cat_cmp, "Documents": btn_cat_doc,
        "Music": btn_cat_mus, "Pictures": btn_cat_pic, "Videos": btn_cat_vid,
        "Incomplete": btn_cat_inc, "Completed": btn_cat_com
    }
    for k, b in mapping.items():
        _kunci_ico = getattr(b, "_key_ico", None)
        if k == kat:
            _ico_aktif = ambil_ikon_warna(_kunci_ico, SYS_THEME["accent_fg"]) if _kunci_ico else None
            b.configure(
                fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"],
                text_color=SYS_THEME["accent_fg"],
                image=_ico_aktif if _ico_aktif else (ambil_ikon_kunci(_kunci_ico, "ctk") if _kunci_ico else None),
            )
        else:
            b.configure(
                fg_color="transparent", hover_color=("#d0d7de", SYS_THEME["bg_card"]),
                text_color=("#1f2328", SYS_THEME["fg_text"]),
                image=ambil_ikon_kunci(_kunci_ico, "ctk") if _kunci_ico else None,
            )


def filter_tree(kategori):
    sorot_tombol_kategori(kategori)
    for item in tree.get_children():
        tree.detach(item)

    for item_id in all_tree_items:
        if not tree.exists(item_id):
            continue

        vals = tree.item(item_id, "values")
        if len(vals) < 8:
            continue

        name = vals[0].lower()
        url = vals[7].lower()
        stat = vals[4].lower()

        show = True
        if kategori == "All":
            pass
        elif kategori == "Incomplete" and ("selesai" in stat or "done" in stat):
            show = False
        elif kategori == "Completed" and not ("selesai" in stat or "done" in stat):
            show = False
        elif kategori == "Compressed" and not any(ext in name or ext in url for ext in ['.zip', '.rar', '.7z', '.tar', '.gz', '.iso', '.apk', '.exe', '.deb', '.appimage']):
            show = False
        elif kategori == "Documents" and not any(ext in name or ext in url for ext in ['.pdf', '.doc', '.docx', '.txt', '.epub', '.rtf', '.xls', '.xlsx', '.ppt', '.csv']):
            show = False
        elif kategori == "Music" and not any(ext in name or ext in url for ext in ['.mp3', '.m4a', '.flac', '.wav', '.ogg', '.opus']):
            show = False
        elif kategori == "Pictures" and not any(ext in name or ext in url for ext in ['.jpg', '.png', '.jpeg', '.webp', '.gif', '.svg']):
            show = False
        elif kategori == "Videos" and not any(ext in name or ext in url for ext in ['.mp4', '.mkv', '.webm', '.ts', 'youtu', 'tiktok', 'ig', 'fb']):
            show = False

        if show:
            tree.reattach(item_id, "", "end")
    perbarui_zebra_dan_status()


def terapkan_ui_settings():
    # Workspace selalu ter-pack; panel Options disisipkan di atasnya tanpa
    # melepas workspace (menghindari kedip dan panel yang tidak bisa ditutup).
    if workspace_container.winfo_manager() != "pack":
        workspace_container.pack(side="top", fill="both", expand=True, padx=10, pady=(0, 6))
    if var_show_settings.get():
        if setting_frame.winfo_manager() != "pack":
            setting_frame.pack(side="top", fill="x", padx=10, pady=(0, 6), before=workspace_container)
        _ico_opt = ambil_ikon_warna("tb_opt", SYS_THEME["accent_fg"])
        btn_tb_opt.configure(
            fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"],
            text_color=SYS_THEME["accent_fg"], image=_ico_opt, text="" if _ico_opt else "⚙"
        )
    else:
        if setting_frame.winfo_manager() == "pack":
            setting_frame.pack_forget()
        _ico_opt = ambil_ikon_kunci("tb_opt", "ctk")
        btn_tb_opt.configure(
            fg_color="transparent", hover_color=("#c8d0d8", SYS_THEME["bg_card"]),
            text_color=("#0969da", "#79c0ff"), image=_ico_opt, text="" if _ico_opt else "⚙"
        )


def aksi_toggle_ui():
    var_show_settings.set(not var_show_settings.get())
    terapkan_ui_settings()
    simpan_sesi()


def toggle_terminal_view():
    global mode_terminal_aktif
    mode_terminal_aktif = not mode_terminal_aktif
    if mode_terminal_aktif:
        tree_frame.pack_forget()
        nemo_view_frame.pack_forget()
        log_frame.pack(side="top", fill="both", expand=True)
        ico_q = ambil_ikon_warna("tb_queue", SYS_THEME["accent_fg"])
        btn_tb_term.configure(fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"], text_color=SYS_THEME["accent_fg"], image=ico_q, text="" if ico_q else "📋")
    else:
        log_frame.pack_forget()
        ico_t = ambil_ikon_kunci("tb_term", "ctk")
        btn_tb_term.configure(fg_color="transparent", hover_color=("#c8d0d8", SYS_THEME["bg_card"]), text_color=("#1a7f37", "#56d364"), image=ico_t, text="" if ico_t else "🖥")
        ubah_mode_tampilan_nemo(mode_tampilan_nemo)


def _terapkan_tema_ke_menu(m):
    is_dark = var_tema.get()
    _chrome_menu = _warna_kerangka("toolbar")
    bg_m = _chrome_menu[1] if is_dark else _chrome_menu[0]
    fg_m = SYS_THEME["fg_text"] if is_dark else "#1f2328"
    dis_fg = SYS_THEME["fg_muted"] if is_dark else "#6e7781"
    try:
        m.configure(
            bg=bg_m, fg=fg_m,
            activebackground=SYS_THEME["accent"],
            activeforeground=SYS_THEME["accent_fg"],
            selectcolor=SYS_THEME["accent"],
            disabledforeground=dis_fg,
            font=(SYS_FONT, SYS_THEME["font_size"]),
            bd=0, relief="flat", activeborderwidth=0
        )
    except Exception:
        pass


def ubah_tema(*args):
    var_tema.set(SYS_THEME["is_dark"])
    target_mode = "Dark" if var_tema.get() else "Light"
    if ctk.get_appearance_mode().lower() != target_mode.lower():
        ctk.set_appearance_mode(target_mode)
    if var_tema.get():
        bg_b = SYS_THEME["bg_base"]
        bg_h = SYS_THEME["bg_header"]
        bg_o = SYS_THEME["bg_odd"]
        fg_t = SYS_THEME["fg_text"]
        style.configure("Treeview", background=bg_b, foreground=fg_t, fieldbackground=bg_b, font=(SYS_FONT, SYS_THEME["font_size"]))
        style.configure("Treeview.Heading", background=bg_h, foreground=fg_t, font=(SYS_FONT, SYS_THEME["font_size"], "bold"))
        style.map("Treeview", background=[("selected", SYS_THEME["accent"])], foreground=[("selected", SYS_THEME["accent_fg"])])
        tree.tag_configure('oddrow', background=bg_o)
        tree.tag_configure('evenrow', background=bg_b)
    else:
        style.configure("Treeview", background=SYS_THEME["bg_base"], foreground=SYS_THEME["fg_text"], fieldbackground=SYS_THEME["bg_base"], font=(SYS_FONT, SYS_THEME["font_size"]))
        style.configure("Treeview.Heading", background=_warna_kerangka("toolbar")[0], foreground=SYS_THEME["fg_text"], font=(SYS_FONT, SYS_THEME["font_size"], "bold"))
        style.map("Treeview", background=[("selected", SYS_THEME["accent"])], foreground=[("selected", SYS_THEME["accent_fg"])])
        tree.tag_configure('oddrow', background=SYS_THEME["bg_odd"])
        tree.tag_configure('evenrow', background=SYS_THEME["bg_base"])

    if "menubar" in globals():
        for m_obj in (menubar, menu_tasks, menu_file, menu_view, menu_notif, menu_dl, menu_riwayat):
            _terapkan_tema_ke_menu(m_obj)

    sorot_tombol_kategori(kategori_aktif)
    if "nemo_canvas" in globals() and mode_tampilan_nemo in ("icon", "compact") and not mode_terminal_aktif:
        render_tampilan_nemo(force_layout=True)


def _resolve_text_widget(w):
    """Mengambil widget tk.Entry atau tk.Text asli dari CTkEntry/CTkTextbox maupun widget Tk standar"""
    if w is None:
        return None
    if isinstance(w, ctk.CTkEntry) and hasattr(w, "_entry"):
        return w._entry
    if isinstance(w, ctk.CTkTextbox) and hasattr(w, "_textbox"):
        return w._textbox
    if isinstance(w, (tk.Entry, tk.Text)):
        return w
    return None


def _apakah_teks_bisa_edit(inner_w):
    try:
        return str(inner_w.cget("state")) == "normal"
    except Exception:
        return False


def _siapkan_teks_untuk_edit(inner_w):
    """Memfokuskan widget teks & otomatis menghapus placeholder CTkEntry sebelum menempel teks"""
    try:
        inner_w.focus_set()
        parent = getattr(inner_w, "master", None)
        if isinstance(parent, ctk.CTkEntry) and getattr(parent, "_placeholder_text_active", False):
            if hasattr(parent, "_entry_focus_in"):
                parent._entry_focus_in()
    except Exception:
        pass


def _ambil_seleksi_widget(inner_w):
    try:
        if isinstance(inner_w, tk.Entry):
            if inner_w.select_present():
                return inner_w.get()[inner_w.index("sel.first"):inner_w.index("sel.last")]
        elif isinstance(inner_w, tk.Text):
            if inner_w.tag_ranges("sel"):
                return inner_w.get("sel.first", "sel.last")
    except Exception:
        pass
    return ""


def _ambil_teks_clipboard(inner_w, prioritas_primary=False):
    """Membaca teks dari CLIPBOARD atau X11 PRIMARY dengan deteksi cerdas agar tidak menimpa dengan teks seleksi sendiri"""
    sel_sendiri = _ambil_seleksi_widget(inner_w) if prioritas_primary else ""
    urutan = ("PRIMARY", "CLIPBOARD") if prioritas_primary else ("CLIPBOARD", "PRIMARY")
    kandidat_cadangan = ""
    for sel_name in urutan:
        try:
            txt = app.clipboard_get() if sel_name == "CLIPBOARD" else inner_w.selection_get(selection="PRIMARY")
            if not txt:
                continue
            # Jika klik tengah saat teks lama di widget yang sama sedang diblok, utamakan CLIPBOARD bila berbeda
            if prioritas_primary and sel_name == "PRIMARY" and sel_sendiri and txt == sel_sendiri:
                kandidat_cadangan = txt
                continue
            return txt
        except Exception:
            continue
    return kandidat_cadangan


def _init_undo_entry(inner_w):
    if not isinstance(inner_w, tk.Entry):
        return
    try:
        cur = inner_w.get()
        if not hasattr(inner_w, "_wdb_undo_stack") or getattr(inner_w, "_wdb_last_val", None) != cur:
            inner_w._wdb_undo_stack = [cur]
            inner_w._wdb_redo_stack = []
            inner_w._wdb_last_val = cur
    except Exception:
        pass


def _rekam_undo_entry(inner_w):
    if not isinstance(inner_w, tk.Entry):
        return
    try:
        if not inner_w.winfo_exists():
            return
        cur = inner_w.get()
        stack = getattr(inner_w, "_wdb_undo_stack", None)
        if stack is None:
            inner_w._wdb_undo_stack = [cur]
            inner_w._wdb_redo_stack = []
            inner_w._wdb_last_val = cur
            return
        if not stack or stack[-1] != cur:
            stack.append(cur)
            if len(stack) > 60:
                del stack[:-60]
            inner_w._wdb_redo_stack = []
            inner_w._wdb_last_val = cur
    except Exception:
        pass


def _undo_redo_teks(inner_w, mode="undo"):
    if not _apakah_teks_bisa_edit(inner_w):
        return "break"
    if isinstance(inner_w, tk.Text):
        try:
            if not inner_w.cget("undo"):
                inner_w.configure(undo=True, autoseparators=True, maxundo=64)
            if mode == "undo":
                inner_w.edit_undo()
            else:
                inner_w.edit_redo()
        except Exception:
            pass
        return "break"

    if isinstance(inner_w, tk.Entry):
        _init_undo_entry(inner_w)
        u_stack = getattr(inner_w, "_wdb_undo_stack", [])
        r_stack = getattr(inner_w, "_wdb_redo_stack", [])
        try:
            if mode == "undo" and len(u_stack) > 1:
                r_stack.append(u_stack.pop())
                val = u_stack[-1]
                inner_w.delete(0, tk.END)
                inner_w.insert(0, val)
                inner_w.icursor(tk.END)
                inner_w._wdb_last_val = val
            elif mode == "redo" and r_stack:
                val = r_stack.pop()
                u_stack.append(val)
                inner_w.delete(0, tk.END)
                inner_w.insert(0, val)
                inner_w.icursor(tk.END)
                inner_w._wdb_last_val = val
        except Exception:
            pass
    return "break"


def _hapus_kata_teks(inner_w, arah="kiri"):
    if not _apakah_teks_bisa_edit(inner_w):
        return "break"
    _siapkan_teks_untuk_edit(inner_w)
    if isinstance(inner_w, tk.Entry):
        _init_undo_entry(inner_w)
        try:
            if inner_w.select_present():
                inner_w.delete("sel.first", "sel.last")
            else:
                txt = inner_w.get()
                pos = inner_w.index(tk.INSERT)
                if arah == "kiri" and pos > 0:
                    m = re.search(r'[\w-]+\s*$|[^\w\s]+\s*$|^\s+$|\s+$', txt[:pos])
                    start = m.start() if m else max(0, pos - 1)
                    inner_w.delete(start, pos)
                elif arah == "kanan" and pos < len(txt):
                    m = re.match(r'\s*[\w-]+|\s*[^\w\s]+|\s+', txt[pos:])
                    end = pos + m.end() if m else min(len(txt), pos + 1)
                    inner_w.delete(pos, end)
            _rekam_undo_entry(inner_w)
        except Exception:
            pass
        return "break"

    if isinstance(inner_w, tk.Text):
        try:
            if inner_w.tag_ranges("sel"):
                inner_w.delete("sel.first", "sel.last")
            elif arah == "kiri":
                inner_w.delete("insert -1c wordstart", "insert")
            else:
                inner_w.delete("insert", "insert wordend")
        except Exception:
            pass
    return "break"


def aksi_menu(aksi, widget_override=None, prioritas_primary=False, klik_pos=None):
    inner_w = _resolve_text_widget(widget_override if widget_override is not None else app.focus_get())
    if inner_w is None:
        return "break"

    try:
        if aksi == "select_all":
            inner_w.focus_set()
            if isinstance(inner_w, tk.Entry):
                inner_w.select_range(0, tk.END)
                inner_w.icursor(tk.END)
            elif isinstance(inner_w, tk.Text):
                inner_w.tag_add("sel", "1.0", "end-1c")
                inner_w.mark_set(tk.INSERT, "end-1c")
                inner_w.see(tk.INSERT)
            return "break"

        if aksi == "copy":
            teks = _ambil_seleksi_widget(inner_w)
            if teks:
                app.clipboard_clear()
                app.clipboard_append(teks)
            return "break"

        if aksi == "cut":
            teks = _ambil_seleksi_widget(inner_w)
            if teks:
                app.clipboard_clear()
                app.clipboard_append(teks)
            if _apakah_teks_bisa_edit(inner_w):
                _siapkan_teks_untuk_edit(inner_w)
                if isinstance(inner_w, tk.Entry):
                    _init_undo_entry(inner_w)
                    if inner_w.select_present():
                        inner_w.delete("sel.first", "sel.last")
                    _rekam_undo_entry(inner_w)
                elif isinstance(inner_w, tk.Text):
                    if inner_w.tag_ranges("sel"):
                        inner_w.delete("sel.first", "sel.last")
            return "break"

        if aksi == "paste":
            if not _apakah_teks_bisa_edit(inner_w):
                return "break"
            _siapkan_teks_untuk_edit(inner_w)
            teks = _ambil_teks_clipboard(inner_w, prioritas_primary=prioritas_primary)
            if not teks:
                return "break"
            if isinstance(inner_w, tk.Entry):
                _init_undo_entry(inner_w)
                teks_clean = re.sub(r'[\r\n]+', '', teks)
                if inner_w.select_present():
                    inner_w.delete("sel.first", "sel.last")
                elif klik_pos is not None:
                    try:
                        inner_w.icursor(f"@{klik_pos[0]}")
                    except Exception:
                        pass
                inner_w.insert(tk.INSERT, teks_clean)
                _rekam_undo_entry(inner_w)
            elif isinstance(inner_w, tk.Text):
                if inner_w.tag_ranges("sel"):
                    inner_w.delete("sel.first", "sel.last")
                elif klik_pos is not None:
                    try:
                        inner_w.mark_set(tk.INSERT, f"@{klik_pos[0]},{klik_pos[1]}")
                    except Exception:
                        pass
                inner_w.insert(tk.INSERT, teks)
                inner_w.see(tk.INSERT)
            return "break"

        if aksi == "delete":
            if not _apakah_teks_bisa_edit(inner_w):
                return "break"
            _siapkan_teks_untuk_edit(inner_w)
            if isinstance(inner_w, tk.Entry):
                _init_undo_entry(inner_w)
                inner_w.delete(0, tk.END)
                _rekam_undo_entry(inner_w)
            elif isinstance(inner_w, tk.Text):
                inner_w.delete("1.0", tk.END)
            return "break"

        if aksi == "undo":
            return _undo_redo_teks(inner_w, "undo")

        if aksi == "redo":
            return _undo_redo_teks(inner_w, "redo")
    except Exception:
        pass
    return "break"


def bersih_riwayat():
    for item in all_tree_items[:]:
        if not tree.exists(item):
            continue
        vals = tree.item(item, "values")
        if len(vals) > 4 and vals[4].startswith(("Selesai", "Gagal", "Dibatalkan", "Done", "Failed", "Canceled")):
            if item in task_data:
                del task_data[item]
            if item in all_tree_items:
                all_tree_items.remove(item)
            tree.delete(item)
    perbarui_zebra_dan_status()
    simpan_riwayat()


def hapus_terpilih_toolbar():
    for itm in list(tree.selection()):
        hapus_list_item(itm)


_status_kanan_job = [None]


def _perbarui_status_kanan_cepat():
    """Update ringan hanya lbl_status_right (kecepatan & jumlah unduhan aktif), tanpa re-tag Treeview."""
    _status_kanan_job[0] = None
    try:
        is_id = (var_bahasa.get() == "Bahasa Indonesia")
        dl_aktif = len(active_tasks)
        spd_aktif = ""
        for iid in active_tasks:
            if tree.exists(iid):
                v_spd = tree.item(iid, "values")[3]
                if v_spd and v_spd != "-":
                    spd_aktif = v_spd
                    break
        if dl_aktif > 0:
            spd_info = f", {spd_aktif}" if spd_aktif else ""
            lbl_status_right.configure(
                text=f"⬇ {dl_aktif} mengunduh{spd_info}" if is_id else f"⬇ {dl_aktif} downloading{spd_info}",
                text_color=SYS_THEME["accent"]
            )
        else:
            lbl_status_right.configure(
                text="0 mengunduh (Siaga)" if is_id else "0 downloading (Idle)",
                text_color=SYS_THEME["fg_muted"]
            )
    except Exception:
        pass


def set_tree_col(item_id, col_idx, val):
    try:
        vals = list(tree.item(item_id, "values"))
        if len(vals) > col_idx:
            if vals[col_idx] == val:
                return
            vals[col_idx] = val
            tree.item(item_id, values=vals)
            # Perbarui teks kartu Nemo secara instan & in-place (tanpa kedip!)
            if col_idx in (0, 1, 2, 3, 4) and mode_tampilan_nemo in ("icon", "compact") and not mode_terminal_aktif:
                update_item_nemo_cepat(item_id)
            if col_idx == 3:
                if _status_kanan_job[0] is None and _APP_ALIVE[0]:
                    _status_kanan_job[0] = app.after(250, _perbarui_status_kanan_cepat)
            elif col_idx == 4:
                perbarui_zebra_dan_status(sync_nemo=False)
            if col_idx in (0, 4, 5, 6, 7):
                simpan_riwayat()
    except Exception:
        pass


def _set_ikon_btn_pause(mode_state):
    btn_pause._pause_mode = mode_state
    key_map = {"play": ("tb_play", "▶"), "pause": ("tb_pause", "⏸"), "retry": ("tb_retry", "🔄")}
    k_id, fb_txt = key_map.get(mode_state, ("tb_play", "▶"))
    ico = ambil_ikon_kunci(k_id, "ctk")
    btn_pause.configure(image=ico, text="" if ico else fb_txt)


def seleksi_berubah(event=None):
    terpilih = tree.selection()
    if not terpilih:
        btn_pause.configure(state='disabled')
        _set_ikon_btn_pause("play")
        btn_cancel.configure(state='disabled')
        btn_tb_del.configure(state='disabled')
        return
    btn_tb_del.configure(state='normal')
    item_id = terpilih[0]
    if item_id in active_tasks:
        btn_pause.configure(state='normal')
        btn_cancel.configure(state='normal')
        if active_tasks[item_id]['paused']:
            _set_ikon_btn_pause("play")
        else:
            _set_ikon_btn_pause("pause")
    else:
        btn_pause.configure(state='normal')
        _set_ikon_btn_pause("retry")
        btn_cancel.configure(state='disabled')


def aksi_pause_resume():
    terpilih = tree.selection()
    if not terpilih:
        return
    item_id = terpilih[0]
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    if item_id in active_tasks:
        task = active_tasks[item_id]
        p = task['process']
        if p and p.poll() is None:
            if not task['paused']:
                try:
                    jeda_pohon_proses(p.pid)
                except (ProcessLookupError, PermissionError, OSError):
                    return
                task['paused'] = True
                _set_ikon_btn_pause("play")
                set_tree_col(item_id, 4, "Jeda" if is_id else "Paused")
                set_tree_col(item_id, 3, "-")
                if item_id in progress_popups:
                    progress_popups[item_id]['set_anim_paused'](True)
                    progress_popups[item_id]['btn_pause'].configure(text="Lanjutkan" if is_id else "Resume")
                    progress_popups[item_id]['lbl_stat'].configure(text="Jeda" if is_id else "Paused")
            else:
                try:
                    lanjutkan_pohon_proses(p.pid)
                except (ProcessLookupError, PermissionError, OSError):
                    return
                task['paused'] = False
                st_type = task.get('stream_type', '')
                tag_s = f" ({st_type})" if st_type else ""
                _set_ikon_btn_pause("pause")
                set_tree_col(item_id, 4, f"Mengunduh{tag_s}" if is_id else f"Downloading{tag_s}")
                if item_id in progress_popups:
                    progress_popups[item_id]['set_anim_paused'](False)
                    progress_popups[item_id]['btn_pause'].configure(text="Jeda" if is_id else "Pause")
                    progress_popups[item_id]['lbl_stat'].configure(text=f"Mengunduh{tag_s}..." if is_id else f"Downloading{tag_s}...")
    else:
        restart_task(item_id)


def batal_terpilih():
    terpilih = tree.selection()
    if not terpilih:
        return
    for item_id in terpilih:
        bunuh_proses_unduhan(item_id, active_tasks, task_data, bersihkan_frag=False)


def hentikan_semua():
    batch_download_queue.clear()
    for item_id in list(active_tasks.keys()):
        bunuh_proses_unduhan(item_id, active_tasks, task_data, bersihkan_frag=False)


def refresh_url_item(item_id):
    vals = tree.item(item_id, "values")
    if len(vals) >= 8:
        url = vals[7]
        if url.startswith("http"):
            _buka_dengan_os(url)


def tampilkan_ulang_popup(item_id):
    vals = tree.item(item_id, "values")
    stat_now = vals[4] if len(vals) > 4 else ""
    if item_id in active_tasks or any(k in stat_now for k in ("Mengunduh", "Downloading", "Menyatukan", "Assembly")):
        try:
            final_name = bersihkan_ikon_nama(vals[0])
        except Exception:
            final_name = "Unknown"
        show_progress_popup(item_id, final_name)
    else:
        is_id = (var_bahasa.get() == "Bahasa Indonesia")
        messagebox.showinfo("Info", "Berkas ini sudah selesai atau terhenti. Progres tidak tersedia." if is_id else "This file is done or stopped. Progress not available.")


def ganti_nama_file_faktual(item_id):
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    vals = tree.item(item_id, "values")
    if len(vals) < 8:
        return

    nama_lama = bersihkan_ikon_nama(vals[0])
    folder = vals[6]
    if not folder or not nama_lama:
        return

    path_lama = os.path.join(folder, nama_lama)
    if not os.path.exists(path_lama) or not os.path.isfile(path_lama):
        messagebox.showwarning("File Missing", "File fisik tidak ditemukan di hard disk." if is_id else "Physical file not found on disk.")
        return

    ext = "." + nama_lama.split(".")[-1] if "." in nama_lama else ""
    nama_tanpa_ext = nama_lama[:-len(ext)] if ext else nama_lama

    nama_baru_mentah = dialog_input_wdb("Ubah Nama Berkas" if is_id else "Rename File", "Masukkan nama baru:" if is_id else "Enter new name:", initialvalue=nama_tanpa_ext)
    if not nama_baru_mentah or nama_baru_mentah == nama_tanpa_ext:
        return

    nama_baru = sanitasi_nama_file(nama_baru_mentah + ext)
    if not nama_baru or nama_baru == nama_lama:
        return
    path_baru = os.path.join(folder, nama_baru)
    try:
        os.rename(path_lama, path_baru)
        set_tree_col(item_id, 0, beri_ikon_nama(nama_baru))
    except Exception as e:
        messagebox.showerror("Error", f"Gagal mengubah nama: {str(e)}" if is_id else f"Failed to rename: {str(e)}")


def ganti_url_resume(item_id):
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    data = task_data.get(item_id)
    if not data or not data.get('cmd'):
        return

    url_baru = dialog_input_wdb(
        "Perbarui Tautan Unduhan" if is_id else "Update Download URL",
        "Masukkan URL baru yang segar dari browser untuk melanjutkan (.part):" if is_id else "Enter fresh URL from browser to resume (.part):",
        initialvalue=data.get('url', '')
    )
    if not url_baru or not url_baru.strip().lower().startswith(("http://", "https://")):
        return
    url_baru = bersihkan_url_cloudflare(url_baru.strip())

    cmd_list = list(data['cmd'])
    is_aria2 = bool(cmd_list and os.path.basename(cmd_list[0]).lower().startswith("aria2"))
    if is_aria2 and '-o' not in cmd_list and tree.exists(item_id):
        nama_lama = bersihkan_ikon_nama(tree.item(item_id, "values")[0]).strip()
        if nama_lama and not nama_lama.lower().startswith(("http://", "https://")):
            cmd_list[-1:-1] = ['-o', os.path.basename(nama_lama)]

    cmd_list[-1] = url_baru
    data['cmd'] = cmd_list
    data['url'] = url_baru
    set_tree_col(item_id, 7, url_baru)
    simpan_riwayat()
    restart_task(item_id)


def _pilih_baris_klik_kanan(event):
    item_id = tree.identify_row(event.y)
    if item_id and item_id not in tree.selection():
        tree.selection_set(item_id)


def klik_kanan_tree(event):
    item_id = tree.identify_row(event.y)
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    if item_id:
        if item_id not in tree.selection():
            tree.selection_set(item_id)
        menu_riwayat.delete(0, tk.END)

        menu_riwayat.add_command(label="▶ Start/Resume Download" if not is_id else "▶ Mulai/Lanjutkan", command=aksi_pause_resume)
        menu_riwayat.add_command(label="⏹ Stop Download" if not is_id else "⏹ Hentikan", command=batal_terpilih)
        menu_riwayat.add_command(label="🛑 Stop All" if not is_id else "🛑 Hentikan Semua", command=hentikan_semua)
        menu_riwayat.add_separator()
        menu_riwayat.add_command(label="📊 Show Progress Popup" if not is_id else "📊 Tampilkan Popup Progres", command=lambda: tampilkan_ulang_popup(item_id))
        menu_riwayat.add_separator()
        menu_riwayat.add_command(label="✏️ Rename File" if not is_id else "✏️ Ubah Nama Berkas", command=lambda: ganti_nama_file_faktual(item_id))
        menu_riwayat.add_command(label="❌ Remove from List" if not is_id else "❌ Hapus dari Daftar", command=hapus_terpilih_toolbar)
        menu_riwayat.add_command(label="🗑️ Delete from Disk" if not is_id else "🗑️ Hapus dari Disk", command=hapus_terpilih_dari_disk)
        menu_riwayat.add_command(label="🧹 Remove All Completed" if not is_id else "🧹 Bersihkan Yang Selesai", command=bersih_riwayat)
        menu_riwayat.add_command(label="🔄 Redownload" if not is_id else "🔄 Unduh Ulang", command=lambda: restart_task(item_id))
        menu_riwayat.add_command(label="🔗 Update URL & Resume" if not is_id else "🔗 Perbarui URL & Lanjutkan", command=lambda: ganti_url_resume(item_id))
        menu_riwayat.add_separator()
        menu_riwayat.add_command(label="📂 Open / Open Folder" if not is_id else "📂 Buka Folder Simpan", command=lambda: buka_folder_file(None))
        menu_riwayat.add_command(label="🌐 Open URL in Browser" if not is_id else "🌐 Buka Tautan di Peramban", command=lambda: refresh_url_item(item_id))
        menu_riwayat.add_command(label="ℹ️ Properties", command=lambda: tampilkan_properties(item_id))

        menu_riwayat.tk_popup(event.x_root, event.y_root)


def copy_url_item(item_id):
    vals = tree.item(item_id, "values")
    if len(vals) >= 8:
        app.clipboard_clear()
        app.clipboard_append(vals[7])


preloaded_props_win = None
preloaded_props_vars = {}


def _ambil_ikon_ctk_file_besar(nama_file):
    """Mengambil ikon berkas 40px dari Icon Theme sistem Linux dalam format CTkImage"""
    low = str(nama_file).lower()
    if any(low.endswith(x) for x in ('.mp4', '.mkv', '.webm', '.ts', '.avi', '.mov', '.flv')):
        k = "file_vid_40"
    elif any(low.endswith(x) for x in ('.mp3', '.m4a', '.flac', '.wav', '.opus', '.ogg', '.aac')):
        k = "file_mus_40"
    elif any(low.endswith(x) for x in ('.zip', '.rar', '.7z', '.tar', '.gz', '.iso', '.apk', '.exe', '.deb', '.appimage')):
        k = "file_cmp_40"
    elif any(low.endswith(x) for x in ('.pdf', '.doc', '.docx', '.txt', '.epub', '.rtf', '.xls', '.xlsx', '.ppt', '.csv')):
        k = "file_doc_40"
    elif any(low.endswith(x) for x in ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.svg')):
        k = "file_pic_40"
    else:
        k = "file_gen_40"
    return ambil_ikon_kunci(k, mode="ctk")


def init_preloaded_properties():
    """Membangun jendela Download Properties elegan satu kali di dalam RAM agar terbuka instan"""
    global preloaded_props_win, preloaded_props_vars
    if preloaded_props_win is not None and preloaded_props_win.winfo_exists():
        return

    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    pw = _buat_toplevel_wdb("dialog")
    pw.title("Properti Unduhan" if is_id else "Download Properties")
    w_p, h_p = 560, 405
    pw.geometry(_geometri_tengah_jendela(w_p, h_p))
    pw.minsize(520, 390)
    pw.resizable(True, False)

    pw.configure(fg_color=SYS_THEME["bg_window"])

    # 1. KARTU HEADER: IKON BERKAS BESAR + NAMA FILE + BADGE STATUS, UKURAN, & TANGGAL
    hdr_card = ctk.CTkFrame(
        pw, fg_color=SYS_THEME["bg_card"], corner_radius=8,
        border_width=1, border_color=SYS_THEME["border"]
    )
    hdr_card.pack(fill="x", padx=18, pady=(16, 10))

    hdr_inner = ctk.CTkFrame(hdr_card, fg_color="transparent")
    hdr_inner.pack(fill="x", padx=14, pady=12)

    ico_box = ctk.CTkFrame(
        hdr_inner, width=54, height=54, corner_radius=10,
        fg_color=SYS_THEME["bg_base"], border_width=1, border_color=SYS_THEME["border"]
    )
    ico_box.pack(side="left", padx=(0, 12))
    ico_box.pack_propagate(False)

    lbl_ico = ctk.CTkLabel(ico_box, text="📄", font=ctk.CTkFont(family=SYS_FONT, size=24))
    lbl_ico.place(relx=0.5, rely=0.5, anchor="center")

    title_col = ctk.CTkFrame(hdr_inner, fg_color="transparent")
    title_col.pack(side="left", fill="both", expand=True)

    lbl_filename = ctk.CTkLabel(
        title_col, text="-", text_color=SYS_THEME["fg_text"],
        font=ctk.CTkFont(family=SYS_FONT, size=13, weight="bold"),
        anchor="w", justify="left", wraplength=420
    )
    lbl_filename.pack(fill="x", pady=(0, 6))

    badges_row = ctk.CTkFrame(title_col, fg_color="transparent")
    badges_row.pack(fill="x")

    badge_status = ctk.CTkLabel(
        badges_row, text="Done", fg_color="#2ecc71", text_color="#ffffff",
        corner_radius=5, font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"),
        padx=10, pady=2
    )
    badge_status.pack(side="left", padx=(0, 8))

    badge_size = ctk.CTkLabel(
        badges_row, text="0 MB", fg_color=SYS_THEME["bg_base"], text_color=SYS_THEME["accent"],
        corner_radius=5, font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"),
        padx=10, pady=2
    )
    badge_size.pack(side="left", padx=(0, 8))

    lbl_date_val = ctk.CTkLabel(
        badges_row, text="-", text_color=SYS_THEME["fg_muted"],
        font=ctk.CTkFont(family=SYS_FONT, size=11)
    )
    lbl_date_val.pack(side="right")

    # 2. KARTU DETAIL: NAMA BERKAS, TARGET URL, LOKASI SIMPAN, & INFO TEKNIS
    body_card = ctk.CTkFrame(
        pw, fg_color=SYS_THEME["bg_card"], corner_radius=8,
        border_width=1, border_color=SYS_THEME["border"]
    )
    body_card.pack(fill="both", expand=True, padx=18, pady=(0, 10))

    # Baris Nama File (Bisa diblok & disalin)
    r_name = ctk.CTkFrame(body_card, fg_color="transparent")
    r_name.pack(fill="x", padx=14, pady=(12, 6))
    lbl_k_name = ctk.CTkLabel(
        r_name, text="Nama Berkas" if is_id else "File Name", width=110, anchor="w",
        text_color=SYS_THEME["fg_muted"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold")
    )
    lbl_k_name.pack(side="left")
    ent_p_name = ctk.CTkEntry(
        r_name, height=30, fg_color=SYS_THEME["bg_base"],
        border_color=SYS_THEME["border"], text_color=SYS_THEME["fg_text"],
        font=ctk.CTkFont(family=SYS_FONT, size=12)
    )
    ent_p_name.pack(side="left", fill="x", expand=True)
    ent_p_name.bind("<ButtonRelease-3>", lambda e: tampilkan_menu_edit(e, ent_p_name))

    # Baris Target URL + Tombol Copy
    r_url = ctk.CTkFrame(body_card, fg_color="transparent")
    r_url.pack(fill="x", padx=14, pady=6)
    lbl_k_url = ctk.CTkLabel(
        r_url, text="Target URL", width=110, anchor="w",
        text_color=SYS_THEME["fg_muted"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold")
    )
    lbl_k_url.pack(side="left")
    ent_p_url = ctk.CTkEntry(
        r_url, height=30, fg_color=SYS_THEME["bg_base"],
        border_color=SYS_THEME["border"], text_color=SYS_THEME["accent"],
        font=ctk.CTkFont(family=SYS_FONT, size=12)
    )
    ent_p_url.pack(side="left", fill="x", expand=True, padx=(0, 6))
    ent_p_url.bind("<ButtonRelease-3>", lambda e: tampilkan_menu_edit(e, ent_p_url))

    def _salin_teks_prop(entry_w, btn_w):
        is_id_now = (var_bahasa.get() == "Bahasa Indonesia")
        val = entry_w.get().strip()
        if val:
            app.clipboard_clear()
            app.clipboard_append(val)
            old_t = btn_w.cget("text")
            btn_w.configure(text="✓ Tersalin" if is_id_now else "✓ Copied")
            pw.after(1100, lambda: btn_w.configure(text="Salin" if is_id_now else "Copy") if pw.winfo_exists() else None)

    btn_copy_url = ctk.CTkButton(
        r_url, text="Salin" if is_id else "Copy", width=68, height=30,
        fg_color=SYS_THEME["bg_header"], hover_color=SYS_THEME["accent"],
        text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"),
        command=lambda: _salin_teks_prop(ent_p_url, btn_copy_url)
    )
    btn_copy_url.pack(side="right")

    # Baris Lokasi Simpan + Tombol Copy
    r_loc = ctk.CTkFrame(body_card, fg_color="transparent")
    r_loc.pack(fill="x", padx=14, pady=6)
    lbl_k_loc = ctk.CTkLabel(
        r_loc, text="Lokasi Simpan" if is_id else "Save Location", width=110, anchor="w",
        text_color=SYS_THEME["fg_muted"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold")
    )
    lbl_k_loc.pack(side="left")
    ent_p_loc = ctk.CTkEntry(
        r_loc, height=30, fg_color=SYS_THEME["bg_base"],
        border_color=SYS_THEME["border"], text_color=SYS_THEME["fg_text"],
        font=ctk.CTkFont(family=SYS_FONT, size=12)
    )
    ent_p_loc.pack(side="left", fill="x", expand=True, padx=(0, 6))
    ent_p_loc.bind("<ButtonRelease-3>", lambda e: tampilkan_menu_edit(e, ent_p_loc))

    btn_copy_loc = ctk.CTkButton(
        r_loc, text="Salin" if is_id else "Copy", width=68, height=30,
        fg_color=SYS_THEME["bg_header"], hover_color=SYS_THEME["accent"],
        text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"),
        command=lambda: _salin_teks_prop(ent_p_loc, btn_copy_loc)
    )
    btn_copy_loc.pack(side="right")

    # Baris Info Mesin & Progres
    r_meta = ctk.CTkFrame(body_card, fg_color="transparent")
    r_meta.pack(fill="x", padx=14, pady=(6, 12))
    lbl_k_eng = ctk.CTkLabel(
        r_meta, text="Mesin / Progres" if is_id else "Engine / Progress", width=110, anchor="w",
        text_color=SYS_THEME["fg_muted"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold")
    )
    lbl_k_eng.pack(side="left")
    lbl_v_eng = ctk.CTkLabel(
        r_meta, text="-", anchor="w",
        text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12)
    )
    lbl_v_eng.pack(side="left", fill="x", expand=True)

    # 3. BARIS TOMBOL AKSI BAWAH
    f_actions = ctk.CTkFrame(pw, fg_color="transparent")
    f_actions.pack(fill="x", padx=18, pady=(0, 14))

    def _tutup_props(event=None):
        pw.withdraw()

    def _buka_file_props():
        iid = preloaded_props_vars.get('item_id')
        if iid:
            buka_folder_file(None, specific_item=iid, open_file_only=True)

    def _buka_folder_props():
        iid = preloaded_props_vars.get('item_id')
        if iid:
            buka_folder_file(None, specific_item=iid, open_file_only=False)

    def _buka_url_props():
        iid = preloaded_props_vars.get('item_id')
        if iid:
            refresh_url_item(iid)

    btn_open_file_p = ctk.CTkButton(
        f_actions, text="▶ Buka File" if is_id else "▶ Open File", width=105, height=32,
        fg_color="#1abc9c", hover_color="#16a085", text_color="#ffffff",
        font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"),
        command=_buka_file_props
    )
    btn_open_file_p.pack(side="left", padx=(0, 6))

    btn_open_dir_p = ctk.CTkButton(
        f_actions, text="📂 Buka Folder" if is_id else "📂 Open Folder", width=115, height=32,
        fg_color=SYS_THEME["bg_card"], hover_color=SYS_THEME["bg_header"], text_color=SYS_THEME["fg_text"],
        border_width=1, border_color=SYS_THEME["border"],
        font=ctk.CTkFont(family=SYS_FONT, size=12),
        command=_buka_folder_props
    )
    btn_open_dir_p.pack(side="left", padx=(0, 6))

    btn_open_web_p = ctk.CTkButton(
        f_actions, text="🌐 Buka URL" if is_id else "🌐 Open URL", width=105, height=32,
        fg_color=SYS_THEME["bg_card"], hover_color=SYS_THEME["bg_header"], text_color=SYS_THEME["fg_text"],
        border_width=1, border_color=SYS_THEME["border"],
        font=ctk.CTkFont(family=SYS_FONT, size=12),
        command=_buka_url_props
    )
    btn_open_web_p.pack(side="left")

    btn_close_p = ctk.CTkButton(
        f_actions, text="Tutup" if is_id else "Close", width=95, height=32,
        fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"],
        text_color=SYS_THEME["accent_fg"],
        font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"),
        command=_tutup_props
    )
    btn_close_p.pack(side="right")

    pw.bind("<Escape>", _tutup_props)
    pw.protocol("WM_DELETE_WINDOW", _tutup_props)
    pw.update_idletasks()

    preloaded_props_win = pw
    preloaded_props_vars = {
        'item_id': None, 'hdr_card': hdr_card, 'ico_box': ico_box, 'lbl_ico': lbl_ico,
        'lbl_filename': lbl_filename, 'badge_status': badge_status, 'badge_size': badge_size,
        'lbl_date_val': lbl_date_val, 'body_card': body_card,
        'lbl_k_name': lbl_k_name, 'lbl_k_url': lbl_k_url, 'lbl_k_loc': lbl_k_loc, 'lbl_k_eng': lbl_k_eng,
        'ent_p_name': ent_p_name, 'ent_p_url': ent_p_url, 'ent_p_loc': ent_p_loc, 'lbl_v_eng': lbl_v_eng,
        'btn_copy_url': btn_copy_url, 'btn_copy_loc': btn_copy_loc,
        'btn_open_file_p': btn_open_file_p, 'btn_open_dir_p': btn_open_dir_p,
        'btn_open_web_p': btn_open_web_p, 'btn_close_p': btn_close_p
    }
    _terapkan_tema_properties_popup()
    _prerender_jendela_di_ram(pw, w_p, h_p)


def _terapkan_tema_properties_popup():
    """Menyelaraskan warna, aksen, dan font jendela Download Properties dengan SYS_THEME"""
    if preloaded_props_win is None or not preloaded_props_win.winfo_exists() or not preloaded_props_vars:
        return
    try:
        v = preloaded_props_vars
        preloaded_props_win.configure(fg_color=SYS_THEME["bg_window"])
        v['hdr_card'].configure(fg_color=SYS_THEME["bg_card"], border_color=SYS_THEME["border"])
        v['ico_box'].configure(fg_color=SYS_THEME["bg_base"], border_color=SYS_THEME["border"])
        v['lbl_filename'].configure(text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=13, weight="bold"))
        v['badge_size'].configure(fg_color=SYS_THEME["bg_base"], text_color=SYS_THEME["accent"], font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"))
        v['lbl_date_val'].configure(text_color=SYS_THEME["fg_muted"], font=ctk.CTkFont(family=SYS_FONT, size=11))
        v['body_card'].configure(fg_color=SYS_THEME["bg_card"], border_color=SYS_THEME["border"])

        for lk in (v['lbl_k_name'], v['lbl_k_url'], v['lbl_k_loc'], v['lbl_k_eng']):
            lk.configure(text_color=SYS_THEME["fg_muted"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"))

        v['ent_p_name'].configure(fg_color=SYS_THEME["bg_base"], border_color=SYS_THEME["border"], text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12))
        v['ent_p_url'].configure(fg_color=SYS_THEME["bg_base"], border_color=SYS_THEME["border"], text_color=SYS_THEME["accent"], font=ctk.CTkFont(family=SYS_FONT, size=12))
        v['ent_p_loc'].configure(fg_color=SYS_THEME["bg_base"], border_color=SYS_THEME["border"], text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12))
        v['lbl_v_eng'].configure(text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=12))

        for bc in (v['btn_copy_url'], v['btn_copy_loc']):
            bc.configure(fg_color=SYS_THEME["bg_header"], hover_color=SYS_THEME["accent"], text_color=SYS_THEME["fg_text"], font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"))

        for bo in (v['btn_open_dir_p'], v['btn_open_web_p']):
            bo.configure(
                fg_color=SYS_THEME["bg_card"], hover_color=SYS_THEME["bg_header"],
                text_color=SYS_THEME["fg_text"], border_color=SYS_THEME["border"],
                font=ctk.CTkFont(family=SYS_FONT, size=12)
            )
        v['btn_open_file_p'].configure(font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"))
        v['btn_close_p'].configure(
            fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"],
            text_color=SYS_THEME["accent_fg"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold")
        )
    except Exception:
        pass


def tampilkan_properties(item_id):
    if not item_id or not tree.exists(item_id):
        return
    vals = tree.item(item_id, "values")
    if len(vals) < 8:
        return

    if preloaded_props_win is None or not preloaded_props_win.winfo_exists():
        init_preloaded_properties()
    else:
        _terapkan_tema_properties_popup()

    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    v = preloaded_props_vars
    v['item_id'] = item_id

    raw_name = vals[0]
    nama_bersih = bersihkan_ikon_nama(raw_name)
    prog_val = vals[1]
    size_val = vals[2] if vals[2] and vals[2] != "-" else ("Tidak diketahui" if is_id else "Unknown")
    stat_val = vals[4]
    date_val = vals[5]
    dir_val = vals[6]
    url_val = vals[7]

    preloaded_props_win.title("Properti Unduhan" if is_id else "Download Properties")

    # Pasang ikon 40px dari Icon Theme sistem Linux
    ctk_ico = _ambil_ikon_ctk_file_besar(nama_bersih)
    if ctk_ico:
        v['lbl_ico'].configure(image=ctk_ico, text="")
    else:
        ikon_fb = raw_name.split(" ")[0] if " " in raw_name else "📄"
        v['lbl_ico'].configure(image=None, text=ikon_fb)

    tampil_judul = (nama_bersih[:88] + "…") if len(nama_bersih) > 89 else nama_bersih
    v['lbl_filename'].configure(text=tampil_judul)
    v['badge_status'].configure(text=stat_val, fg_color=_warna_status_nemo(stat_val))
    v['badge_size'].configure(text=size_val)
    v['lbl_date_val'].configure(text=f"🕒 {date_val}")

    v['lbl_k_name'].configure(text="Nama Berkas" if is_id else "File Name")
    v['lbl_k_loc'].configure(text="Lokasi Simpan" if is_id else "Save Location")
    v['lbl_k_eng'].configure(text="Mesin / Progres" if is_id else "Engine / Progress")
    v['btn_copy_url'].configure(text="Salin" if is_id else "Copy")
    v['btn_copy_loc'].configure(text="Salin" if is_id else "Copy")
    v['btn_open_file_p'].configure(text="▶ Buka File" if is_id else "▶ Open File")
    v['btn_open_dir_p'].configure(text="📂 Buka Folder" if is_id else "📂 Open Folder")
    v['btn_open_web_p'].configure(text="🌐 Buka URL" if is_id else "🌐 Open URL")
    v['btn_close_p'].configure(text="Tutup" if is_id else "Close")

    for ent_w, txt_val in ((v['ent_p_name'], nama_bersih), (v['ent_p_url'], url_val), (v['ent_p_loc'], dir_val)):
        ent_w.configure(state="normal")
        ent_w.delete(0, tk.END)
        ent_w.insert(0, txt_val)
        ent_w.xview_moveto(0.0)

    # Deteksi mesin unduhan, jumlah koneksi, dan batas kecepatan dari cmd
    t_info = task_data.get(item_id, {})
    cmd_l = t_info.get('cmd', [])
    exe_str = os.path.basename(cmd_l[0]) if cmd_l else "yt-dlp / aria2c"
    conn_str = "8"
    if '--concurrent-fragments' in cmd_l:
        try:
            conn_str = str(cmd_l[cmd_l.index('--concurrent-fragments') + 1])
        except Exception:
            pass
    elif '-x' in cmd_l:
        try:
            conn_str = str(cmd_l[cmd_l.index('-x') + 1])
        except Exception:
            pass
    lim_str = t_info.get('speed_limit') or _baca_limit_dari_cmd(cmd_l) or "Unlimited"
    if lim_str != "Unlimited" and not lim_str.endswith("B/s"):
        lim_str = f"{lim_str}B/s"

    if is_id:
        meta_txt = f"{exe_str}  •  {prog_val} selesai  •  {conn_str} koneksi  •  Limit: {lim_str}"
    else:
        meta_txt = f"{exe_str}  •  {prog_val} completed  •  {conn_str} connections  •  Limit: {lim_str}"
    alasan_err = ringkas_pesan_error(t_info.get('error', ''), is_id=is_id)
    if alasan_err and any(k in stat_val.lower() for k in ("gagal", "failed")):
        meta_txt += f"  •  ⚠️ {alasan_err}"
    v['lbl_v_eng'].configure(text=meta_txt)

    # Aktifkan tombol "Buka File" hanya jika file fisik sudah ada di disk
    full_path = os.path.join(dir_val, nama_bersih) if dir_val and nama_bersih else ""
    if full_path and os.path.isfile(full_path):
        v['btn_open_file_p'].configure(state="normal", fg_color="#1abc9c")
    else:
        v['btn_open_file_p'].configure(state="disabled", fg_color=SYS_THEME["border"])

    preloaded_props_win.geometry(_geometri_tengah_jendela(560, 405, parent_win=app))
    _pasang_ikon_jendela(preloaded_props_win)

    preloaded_props_win.deiconify()
    if not IS_WAYLAND:
        preloaded_props_win.attributes("-topmost", True)
    preloaded_props_win.lift()
    preloaded_props_win.focus_force()
    app.after(150, lambda: preloaded_props_win.attributes("-topmost", False) if preloaded_props_win.winfo_exists() else None)


preloaded_confirm_win = None
preloaded_confirm_vars = {}


def init_preloaded_confirm_dialog():
    """Membangun dialog konfirmasi satu kali di dalam RAM agar muncul instan"""
    global preloaded_confirm_win, preloaded_confirm_vars
    if preloaded_confirm_win is not None and preloaded_confirm_win.winfo_exists():
        return

    dlg = _buat_toplevel_wdb("dialog")
    dlg.title("Confirm")
    dlg.resizable(False, False)

    w_d, h_d = 460, 175
    dlg.geometry(_geometri_tengah_jendela(w_d, h_d))

    lbl = ctk.CTkLabel(
        dlg, text="", font=ctk.CTkFont(family=SYS_FONT, size=12),
        anchor="w", justify="left", wraplength=415
    )
    lbl.pack(fill="both", expand=True, padx=20, pady=(16, 10))

    f_btn = ctk.CTkFrame(dlg, fg_color="transparent")
    f_btn.pack(fill="x", padx=20, pady=(0, 14))

    state = {'hasil': False, 'done_var': None}

    def _selesai(val):
        state['hasil'] = val
        try:
            dlg.grab_release()
        except Exception:
            pass
        dlg.withdraw()
        if state['done_var'] is not None:
            state['done_var'].set(True)

    def _ya(event=None):
        _selesai(True)

    def _tidak(event=None):
        _selesai(False)

    btn_no = ctk.CTkButton(f_btn, text="Cancel", width=95, height=30, command=_tidak)
    btn_no.pack(side="right", padx=(8, 0))

    btn_yes = ctk.CTkButton(f_btn, text="Delete", width=125, height=30, text_color="#ffffff", command=_ya)
    btn_yes.pack(side="right")

    dlg.bind("<Return>", _ya)
    dlg.bind("<Escape>", _tidak)
    dlg.protocol("WM_DELETE_WINDOW", _tidak)

    preloaded_confirm_win = dlg
    preloaded_confirm_vars = {
        'lbl': lbl, 'btn_no': btn_no, 'btn_yes': btn_yes,
        'state': state, 'w': w_d, 'h': h_d
    }
    _terapkan_tema_confirm_dialog()
    _prerender_jendela_di_ram(dlg, w_d, h_d)


def _terapkan_tema_confirm_dialog():
    if preloaded_confirm_win is None or not preloaded_confirm_win.winfo_exists() or not preloaded_confirm_vars:
        return
    try:
        is_dark = var_tema.get()
        bg_win = SYS_THEME["bg_window"] if is_dark else "#f4f6f8"
        fg_txt = SYS_THEME["fg_text"] if is_dark else "#1f2328"
        bdr_col = SYS_THEME["border"] if is_dark else "#c0c8d0"

        v = preloaded_confirm_vars
        preloaded_confirm_win.configure(fg_color=bg_win)
        v['lbl'].configure(text_color=fg_txt, font=ctk.CTkFont(family=SYS_FONT, size=12))
        v['btn_no'].configure(
            fg_color=bdr_col, hover_color=SYS_THEME["bg_header"],
            text_color=fg_txt, font=ctk.CTkFont(family=SYS_FONT, size=12)
        )
        v['btn_yes'].configure(font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"))
    except Exception:
        pass


def konfirmasi_wdb(judul, pesan, teks_ok="Delete", warna_ok="#cf222e", hover_ok="#a40e26"):
    """Dialog konfirmasi bergaya sistem Linux yang sudah siap di RAM (terbuka instan)"""
    if preloaded_confirm_win is None or not preloaded_confirm_win.winfo_exists():
        init_preloaded_confirm_dialog()
    else:
        _terapkan_tema_confirm_dialog()

    dlg = preloaded_confirm_win
    v = preloaded_confirm_vars
    is_id = (var_bahasa.get() == "Bahasa Indonesia")

    dlg.title(judul)
    v['lbl'].configure(text=pesan)
    v['btn_no'].configure(text="Batal" if is_id else "Cancel")
    v['btn_yes'].configure(text=teks_ok, fg_color=warna_ok, hover_color=hover_ok)

    dlg.geometry(_geometri_tengah_jendela(v['w'], v['h'], parent_win=app))
    _pasang_ikon_jendela(dlg)

    done_var = tk.BooleanVar(value=False)
    v['state']['hasil'] = False
    v['state']['done_var'] = done_var

    dlg.deiconify()
    try:
        dlg.transient(app)
        dlg.grab_set()
    except Exception:
        pass
    dlg.lift()
    dlg.focus_force()
    app.wait_variable(done_var)
    return v['state']['hasil']


def hapus_list_item(item_id):
    if not item_id:
        return
    while item_id in batch_download_queue:
        batch_download_queue.remove(item_id)
    if item_id in active_tasks:
        bunuh_proses_unduhan(item_id, active_tasks, task_data, bersihkan_frag=False)
    if item_id in progress_popups:
        try:
            progress_popups[item_id]['destroy_cmd']()
        except Exception:
            progress_popups.pop(item_id, None)
    if item_id in task_data:
        del task_data[item_id]
    if item_id in all_tree_items:
        all_tree_items.remove(item_id)
    if tree.exists(item_id):
        tree.delete(item_id)
    perbarui_zebra_dan_status()
    simpan_riwayat()
    seleksi_berubah(None)


def _kumpulkan_nama_terkait(item_id):
    """Mengambil nama berkas & semua nama potensial dari metadata/cmd untuk penghapusan bersih"""
    vals = tree.item(item_id, "values") if tree.exists(item_id) else ()
    nama_utama = bersihkan_ikon_nama(vals[0]) if len(vals) > 0 else ""
    t_dir = vals[6] if len(vals) > 6 else task_data.get(item_id, {}).get('dir', '')
    t_info = task_data.get(item_id, {})

    extras = []
    if t_info.get('last_stream_fn'):
        extras.append(t_info['last_stream_fn'])
    cmd_l = t_info.get('cmd', [])
    if '-o' in cmd_l:
        try:
            o_val = cmd_l[cmd_l.index('-o') + 1]
            if o_val and '%(' not in o_val:
                extras.append(os.path.basename(o_val))
        except Exception:
            pass
    return t_dir, nama_utama, extras


def hapus_dari_disk_item(item_id):
    """Mematikan proses jika aktif, menghapus dari riwayat, dan membersihkan file fisik + seluruh .part di disk"""
    if not item_id:
        return
    while item_id in batch_download_queue:
        batch_download_queue.remove(item_id)
    t_dir, nama_utama, extras = _kumpulkan_nama_terkait(item_id)
    was_active = (item_id in active_tasks)
    proc_ref = active_tasks[item_id].get('process') if was_active else None

    if was_active:
        bunuh_proses_unduhan(item_id, active_tasks, task_data, bersihkan_frag=False)

    if item_id in progress_popups:
        try:
            progress_popups[item_id]['destroy_cmd']()
        except Exception:
            progress_popups.pop(item_id, None)
    if item_id in task_data:
        del task_data[item_id]
    if item_id in all_tree_items:
        all_tree_items.remove(item_id)
    if tree.exists(item_id):
        tree.delete(item_id)

    perbarui_zebra_dan_status()
    simpan_riwayat()
    seleksi_berubah(None)

    def _bersihkan_fisik_bg():
        if proc_ref is not None:
            t0 = time.time()
            while proc_ref.poll() is None and (time.time() - t0) < 1.5:
                time.sleep(0.04)
            time.sleep(0.1)
        hapus_file_dan_part_di_disk(t_dir, nama_utama, extra_names=extras)

    if was_active:
        threading.Thread(target=_bersihkan_fisik_bg, daemon=True).start()
    else:
        hapus_file_dan_part_di_disk(t_dir, nama_utama, extra_names=extras)


def hapus_terpilih_dari_disk():
    """Menghapus item terpilih (satu atau banyak) dari riwayat sekaligus file & part-nya dari disk"""
    terpilih = list(tree.selection())
    if not terpilih:
        return
    is_id = (var_bahasa.get() == "Bahasa Indonesia")

    if len(terpilih) == 1:
        nm = bersihkan_ikon_nama(tree.item(terpilih[0], "values")[0]) if tree.exists(terpilih[0]) else ""
        nm_pendek = (nm[:70] + "…") if len(nm) > 71 else nm
        judul = "Hapus dari Disk" if is_id else "Delete from Disk"
        pesan = (
            f"Hapus unduhan ini dari riwayat sekaligus hapus berkas fisik dan semua file .part-nya secara permanen?\n\n📄 {nm_pendek}"
            if is_id else
            f"Remove this download from history and permanently delete its file and all .part files from disk?\n\n📄 {nm_pendek}"
        )
    else:
        judul = "Hapus dari Disk" if is_id else "Delete from Disk"
        pesan = (
            f"Hapus {len(terpilih)} item terpilih dari riwayat sekaligus hapus seluruh berkas fisik dan file .part-nya secara permanen?"
            if is_id else
            f"Remove {len(terpilih)} selected items from history and permanently delete all their files and .part files from disk?"
        )

    if not konfirmasi_wdb(judul, pesan, teks_ok="Hapus dari Disk" if is_id else "Delete from Disk"):
        return

    for itm in terpilih:
        hapus_dari_disk_item(itm)


def buka_folder_file(event, specific_item=None, open_file_only=False):
    item_id = specific_item
    if not item_id:
        terpilih = tree.selection()
        if not terpilih:
            return
        item_id = terpilih[0]

    vals = tree.item(item_id, "values")
    if len(vals) >= 7:
        path_folder = vals[6]
        nama_file = bersihkan_ikon_nama(vals[0])
        if path_folder and os.path.exists(path_folder):
            if open_file_only and nama_file:
                path_lengkap = os.path.join(path_folder, nama_file)
                if os.path.exists(path_lengkap) and os.path.isfile(path_lengkap):
                    _buka_dengan_os(path_lengkap)
                    return
            _buka_dengan_os(path_folder)


_last_edit_menu_serial = [None]


def tampilkan_menu_edit(e, widget_target=None):
    inner_w = _resolve_text_widget(widget_target if widget_target is not None else getattr(e, "widget", None))
    if inner_w is None:
        return "break"
    ev_serial = getattr(e, "serial", None)
    if ev_serial is not None and _last_edit_menu_serial[0] == ev_serial:
        return "break"
    _last_edit_menu_serial[0] = ev_serial

    try:
        inner_w.focus_set()
    except Exception:
        pass

    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    bisa_edit = _apakah_teks_bisa_edit(inner_w)
    ada_seleksi = bool(_ambil_seleksi_widget(inner_w))
    ada_clip = bool(_ambil_teks_clipboard(inner_w, prioritas_primary=False))
    try:
        ada_isi = bool(inner_w.get() if isinstance(inner_w, tk.Entry) else inner_w.get("1.0", "end-1c"))
    except Exception:
        ada_isi = False

    parent_win = inner_w.winfo_toplevel()
    menu_edit = tk.Menu(parent_win, tearoff=0)
    _terapkan_tema_ke_menu(menu_edit)

    menu_edit.add_command(
        label=("✂️ Potong" if is_id else "✂️ Cut") + "    (Ctrl+X)",
        state="normal" if (bisa_edit and ada_seleksi) else "disabled",
        command=lambda: aksi_menu("cut", inner_w)
    )
    menu_edit.add_command(
        label=("📋 Salin" if is_id else "📋 Copy") + "    (Ctrl+C)",
        state="normal" if ada_seleksi else "disabled",
        command=lambda: aksi_menu("copy", inner_w)
    )
    menu_edit.add_command(
        label=("📥 Tempel" if is_id else "📥 Paste") + "    (Ctrl+V)",
        state="normal" if (bisa_edit and ada_clip) else "disabled",
        command=lambda: aksi_menu("paste", inner_w)
    )
    menu_edit.add_separator()
    menu_edit.add_command(
        label=("☑️ Pilih Semua" if is_id else "☑️ Select All") + "    (Ctrl+A)",
        state="normal" if ada_isi else "disabled",
        command=lambda: aksi_menu("select_all", inner_w)
    )
    menu_edit.add_command(
        label="🗑️ Hapus Semua" if is_id else "🗑️ Clear All",
        state="normal" if (bisa_edit and ada_isi) else "disabled",
        command=lambda: aksi_menu("delete", inner_w)
    )
    try:
        menu_edit.tk_popup(e.x_root, e.y_root)
    finally:
        try:
            menu_edit.grab_release()
        except Exception:
            pass
    return "break"


def _on_teks_ctrl_key(event):
    inner_w = _resolve_text_widget(event.widget)
    if inner_w is None:
        return None
    ks = (event.keysym or "").lower()
    shift_on = bool(event.state & 0x0001)

    if ks == "a":
        return aksi_menu("select_all", inner_w)
    elif ks == "c":
        return aksi_menu("copy", inner_w)
    elif ks == "x":
        return aksi_menu("cut", inner_w)
    elif ks == "v":
        return aksi_menu("paste", inner_w)
    elif ks == "z":
        return aksi_menu("redo" if shift_on else "undo", inner_w)
    elif ks == "y":
        return aksi_menu("redo", inner_w)
    elif ks == "backspace":
        return _hapus_kata_teks(inner_w, "kiri")
    elif ks == "delete":
        return _hapus_kata_teks(inner_w, "kanan")
    elif ks == "insert":
        return aksi_menu("copy", inner_w)
    return None


def _on_teks_middle_paste(event):
    inner_w = _resolve_text_widget(event.widget)
    if inner_w is None:
        return "break"
    return aksi_menu("paste", inner_w, prioritas_primary=True, klik_pos=(event.x, event.y))


def _on_entry_focus_in(event):
    inner_w = _resolve_text_widget(event.widget)
    if isinstance(inner_w, tk.Entry):
        _init_undo_entry(inner_w)
    elif isinstance(inner_w, tk.Text):
        try:
            if not inner_w.cget("undo"):
                inner_w.configure(undo=True, autoseparators=True, maxundo=64)
        except Exception:
            pass


def _on_entry_keypress(event):
    inner_w = _resolve_text_widget(event.widget)
    if isinstance(inner_w, tk.Entry) and not (event.state & 0x0004):
        if event.char or event.keysym in ("BackSpace", "Delete"):
            inner_w.after_idle(lambda w=inner_w: _rekam_undo_entry(w))


def pasang_fitur_teks_universal():
    """Menerapkan klik-kanan edit, klik-tengah paste, & shortcut teks ke SEMUA Entry dan Text di semua dialog"""
    for cls_name in ("Entry", "Text"):
        app.bind_class(cls_name, "<ButtonRelease-3>", lambda e: tampilkan_menu_edit(e, e.widget), add="+")
        app.bind_class(cls_name, "<Button-2>", _on_teks_middle_paste)
        app.bind_class(cls_name, "<Control-Key>", _on_teks_ctrl_key)
        app.bind_class(cls_name, "<Shift-Insert>", lambda e: aksi_menu("paste", e.widget))
        app.bind_class(cls_name, "<Shift-Delete>", lambda e: aksi_menu("cut", e.widget))
        app.bind_class(cls_name, "<FocusIn>", _on_entry_focus_in, add="+")
    app.bind_class("Entry", "<KeyPress>", _on_entry_keypress, add="+")


pasang_fitur_teks_universal()


# ==============================================================================
# AUTOCOMPLETE REKOMENDASI DESTINASI "SAVE TO" (FREKUENSI + KATEGORI + SUBFOLDER)
# ==============================================================================
_ac_win = None
_ac_frame = None
_ac_listbox = None
_ac_state = {
    "entry": None,
    "inner": None,
    "on_select": None,
    "items": [],
    "visible": False,
    "hide_job": None,
}


def _cari_rekomendasi_destinasi(query_raw, show_all_if_exact=False):
    """
    Menyusun daftar rekomendasi folder simpan:
    1. Destinasi yang sering digunakan (berdasarkan frekuensi & terakhir dipakai)
    2. Folder kategori default di ~/Downloads/ (Compressed, Documents, Music, Pictures, Videos)
    3. Subfolder nyata di disk yang cocok saat user mengetik path (mis. /media/...)
    """
    q = (query_raw or "").strip()
    q_exp = os.path.expanduser(q) if q.startswith("~") else q
    q_low = q_exp.lower()

    def_base = os.path.normpath(_folder_unduhan_default())
    def_cats = [os.path.normpath(os.path.join(def_base, sub)) for sub in DEFAULT_CATEGORY_FOLDERS]
    def_all = [def_base] + def_cats
    def_set = set(def_all)

    # 1. Urutkan destinasi favorit berdasarkan frekuensi & waktu terakhir dipakai
    ranked_freq = sorted(
        frequent_dirs.items(),
        key=lambda kv: (int(kv[1].get("count", 0)), float(kv[1].get("last", 0.0))),
        reverse=True
    )

    kandidat = []  # (prioritas, label_tampil, path_asli)
    seen = set()

    def _tambah(prio, ikon, p_norm):
        if not p_norm or p_norm in seen:
            return
        seen.add(p_norm)
        kandidat.append((prio, f" {ikon}  {p_norm}", p_norm))

    # Cocokkan daftar sering dipakai (saat query kosong, batasi 4 teratas agar 5 folder kategori default selalu tampil)
    freq_added_empty = 0
    for p, meta in ranked_freq:
        p_norm = _normalisasi_path_destinasi(p)
        if not p_norm:
            continue
        p_low = p_norm.lower()
        ikon = "⭐" if int(meta.get("count", 0)) >= 2 else "🕒"
        if not q_low:
            if p_norm not in def_set and freq_added_empty >= 4:
                continue
            _tambah(0, ikon, p_norm)
            if p_norm not in def_set:
                freq_added_empty += 1
        elif p_low.startswith(q_low):
            _tambah(0, ikon, p_norm)
        elif q_low in p_low:
            _tambah(1, ikon, p_norm)

    # Cocokkan lokasi aktif & folder kategori default ~/Downloads/*
    cur_var = _normalisasi_path_destinasi(var_lokasi.get())
    for p_def in ([cur_var] if cur_var else []) + def_all:
        if not p_def or p_def in seen:
            continue
        p_low = p_def.lower()
        ikon = "📁" if p_def in def_set else "🕒"
        if not q_low:
            _tambah(2, ikon, p_def)
        elif p_low.startswith(q_low):
            _tambah(2, ikon, p_def)
        elif q_low in p_low:
            _tambah(3, ikon, p_def)

    # Lengkapi juga dengan folder asli di filesystem saat user mengetik path (mis. /media atau /media/D)
    if q_exp and (os.path.sep in q_exp):
        scan_targets = []
        if q_exp.endswith(os.path.sep) and os.path.isdir(q_exp):
            scan_targets.append((q_exp, ""))
        else:
            if os.path.isdir(q_exp):
                scan_targets.append((q_exp, ""))
            parent_d = os.path.dirname(q_exp)
            base_pref = os.path.basename(q_exp).lower()
            if parent_d and os.path.isdir(parent_d):
                scan_targets.append((parent_d, base_pref))

        fs_added = 0
        for s_dir, pref in scan_targets:
            if fs_added >= 8:
                break
            try:
                checked = 0
                for ent in os.scandir(s_dir):
                    checked += 1
                    if checked > 160 or fs_added >= 8:
                        break
                    nm = ent.name
                    if nm.startswith(".") and not pref.startswith("."):
                        continue
                    if pref and not nm.lower().startswith(pref):
                        continue
                    try:
                        if not ent.is_dir():
                            continue
                    except Exception:
                        continue
                    p_sub = os.path.normpath(ent.path)
                    if p_sub not in seen:
                        _tambah(4, "📂", p_sub)
                        fs_added += 1
            except Exception:
                pass

    kandidat.sort(key=lambda x: x[0])

    # Jika teks persis sama dengan satu-satunya hasil dan tidak diminta tampil penuh, jangan ganggu user
    if not show_all_if_exact and len(kandidat) == 1 and kandidat[0][2].lower() == q_low:
        return []
    if show_all_if_exact and not kandidat:
        return _cari_rekomendasi_destinasi("", show_all_if_exact=True)

    return [(lbl, path) for _, lbl, path in kandidat[:10]]


def _pastikan_jendela_autocomplete():
    global _ac_win, _ac_frame, _ac_listbox
    if _ac_win is not None and _ac_win.winfo_exists():
        return

    w = tk.Toplevel(app)
    w.withdraw()
    w.overrideredirect(True)
    for w_type in ("tooltip", "dropdown_menu"):
        try:
            w.attributes("-type", w_type)
            break
        except Exception:
            continue
    try:
        w.attributes("-topmost", True)
    except Exception:
        pass

    frm = tk.Frame(w, bd=1, relief="solid", bg=SYS_THEME["accent"], highlightthickness=0)
    frm.pack(fill="both", expand=True)

    lb = tk.Listbox(
        frm,
        activestyle="none",
        exportselection=False,
        takefocus=0,
        bd=0,
        highlightthickness=0,
        relief="flat",
        selectmode=tk.SINGLE,
    )
    lb.pack(fill="both", expand=True, padx=1, pady=1)

    def _on_ac_hover(event):
        idx = lb.nearest(event.y)
        if 0 <= idx < len(_ac_state["items"]):
            lb.selection_clear(0, tk.END)
            lb.selection_set(idx)

    def _on_ac_click(event):
        if _ac_state["hide_job"]:
            try:
                app.after_cancel(_ac_state["hide_job"])
            except Exception:
                pass
            _ac_state["hide_job"] = None
        idx = lb.nearest(event.y)
        if 0 <= idx < len(_ac_state["items"]):
            _pilih_item_autocomplete(idx)
        return "break"

    lb.bind("<Motion>", _on_ac_hover)
    lb.bind("<Button-1>", _on_ac_click)

    _ac_win = w
    _ac_frame = frm
    _ac_listbox = lb
    _terapkan_tema_autocomplete()


def _terapkan_tema_autocomplete():
    if _ac_win is None or not _ac_win.winfo_exists() or _ac_listbox is None:
        return
    try:
        is_dark = var_tema.get()
        bg_lb = SYS_THEME["bg_base"] if is_dark else "#ffffff"
        fg_lb = SYS_THEME["fg_text"] if is_dark else "#1f2328"
        bdr = SYS_THEME["accent"]
        _ac_win.configure(bg=bdr)
        _ac_frame.configure(bg=bdr)
        _ac_listbox.configure(
            bg=bg_lb,
            fg=fg_lb,
            selectbackground=SYS_THEME["accent"],
            selectforeground=SYS_THEME["accent_fg"],
            font=(SYS_FONT, max(9, SYS_THEME["font_size"])),
        )
    except Exception:
        pass


def _tutup_autocomplete_destinasi():
    if _ac_state["hide_job"]:
        try:
            app.after_cancel(_ac_state["hide_job"])
        except Exception:
            pass
        _ac_state["hide_job"] = None
    _ac_state["visible"] = False
    _ac_state["items"] = []
    if _ac_win is not None and _ac_win.winfo_exists():
        try:
            _ac_win.withdraw()
        except Exception:
            pass


def _pilih_item_autocomplete(idx):
    items = _ac_state["items"]
    inner_w = _ac_state["inner"]
    on_select = _ac_state["on_select"]
    if not (0 <= idx < len(items)) or inner_w is None:
        _tutup_autocomplete_destinasi()
        return

    chosen_path = items[idx]
    _tutup_autocomplete_destinasi()
    try:
        _siapkan_teks_untuk_edit(inner_w)
        _init_undo_entry(inner_w)
        inner_w.delete(0, tk.END)
        inner_w.insert(0, chosen_path)
        inner_w.icursor(tk.END)
        inner_w.xview_moveto(1.0)
        _rekam_undo_entry(inner_w)
        inner_w._wdb_ac_last_txt = chosen_path
    except Exception:
        pass
    if callable(on_select):
        try:
            on_select(chosen_path)
        except Exception:
            pass


def _tampilkan_autocomplete_destinasi(entry_w, inner_w, on_select=None, show_all_if_exact=False, force_full_list=False):
    if entry_w is None or inner_w is None or not inner_w.winfo_exists():
        return
    if not _apakah_teks_bisa_edit(inner_w):
        _tutup_autocomplete_destinasi()
        return
    if _ac_state["hide_job"]:
        try:
            app.after_cancel(_ac_state["hide_job"])
        except Exception:
            pass
        _ac_state["hide_job"] = None

    query_src = "" if force_full_list else inner_w.get()
    hasil = _cari_rekomendasi_destinasi(query_src, show_all_if_exact=(show_all_if_exact or force_full_list))
    if not hasil:
        _tutup_autocomplete_destinasi()
        return

    _pastikan_jendela_autocomplete()
    _terapkan_tema_autocomplete()

    _ac_state["entry"] = entry_w
    _ac_state["inner"] = inner_w
    _ac_state["on_select"] = on_select
    _ac_state["items"] = [p for _, p in hasil]

    _ac_listbox.delete(0, tk.END)
    for lbl, _ in hasil:
        _ac_listbox.insert(tk.END, lbl)
    _ac_listbox.configure(height=len(hasil))
    _ac_listbox.selection_clear(0, tk.END)
    _ac_listbox.selection_set(0)

    try:
        entry_w.update_idletasks()
        ex = entry_w.winfo_rootx()
        ey = entry_w.winfo_rooty()
        ew = max(entry_w.winfo_width(), 280)
        eh = entry_w.winfo_height()
        row_h = max(21, int(SYS_THEME["font_size"] * 2.15))
        pop_h = len(hasil) * row_h + 6

        scr_w = app.winfo_screenwidth()
        scr_h = app.winfo_screenheight()
        px = max(6, min(ex, scr_w - ew - 6))
        py = ey + eh + 2
        if py + pop_h > scr_h - 16:
            py = max(6, ey - pop_h - 2)

        try:
            _ac_win.transient(entry_w.winfo_toplevel())
        except Exception:
            pass
        _ac_win.geometry(f"{ew}x{pop_h}+{px}+{py}")
        _ac_win.deiconify()
        try:
            _ac_win.attributes("-topmost", True)
        except Exception:
            pass
        _ac_win.lift()
        _ac_state["visible"] = True
    except Exception:
        _tutup_autocomplete_destinasi()


def _toggle_tombol_autocomplete(entry_w, on_select=None):
    in_w = _resolve_text_widget(entry_w)
    if in_w is None:
        return
    if _ac_state["visible"] and _ac_state["inner"] is in_w:
        _tutup_autocomplete_destinasi()
        return
    in_w.focus_set()
    _tampilkan_autocomplete_destinasi(entry_w, in_w, on_select=on_select, force_full_list=True)


def _pasang_autocomplete_destinasi(entry_w, on_select=None):
    """Memasang dropdown rekomendasi destinasi saat user mengetik manual atau menekan Panah Bawah di kolom Save to"""
    inner_w = _resolve_text_widget(entry_w)
    if inner_w is None:
        return
    inner_w._wdb_ac_last_txt = inner_w.get()

    skip_keys = {
        "Up", "Down", "Left", "Right", "Home", "End",
        "Return", "KP_Enter", "Escape", "Tab", "ISO_Left_Tab",
        "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R",
        "Super_L", "Super_R", "Caps_Lock",
    }

    def _on_key_release(event):
        ks = getattr(event, "keysym", "")
        if ks in skip_keys or (event.state & (0x0008 | 0x0040)):
            return
        cur_txt = inner_w.get()
        if cur_txt == getattr(inner_w, "_wdb_ac_last_txt", None) and ks not in ("BackSpace", "Delete"):
            return
        inner_w._wdb_ac_last_txt = cur_txt
        _tampilkan_autocomplete_destinasi(entry_w, inner_w, on_select=on_select, show_all_if_exact=False)

    def _on_down(event):
        if _ac_state["visible"] and _ac_state["inner"] is inner_w and _ac_state["items"]:
            sel = _ac_listbox.curselection()
            nxt = (sel[0] + 1) % len(_ac_state["items"]) if sel else 0
            _ac_listbox.selection_clear(0, tk.END)
            _ac_listbox.selection_set(nxt)
            _ac_listbox.see(nxt)
            return "break"
        _tampilkan_autocomplete_destinasi(entry_w, inner_w, on_select=on_select, show_all_if_exact=True)
        return "break"

    def _on_up(event):
        if _ac_state["visible"] and _ac_state["inner"] is inner_w and _ac_state["items"]:
            sel = _ac_listbox.curselection()
            prv = (sel[0] - 1) % len(_ac_state["items"]) if sel else len(_ac_state["items"]) - 1
            _ac_listbox.selection_clear(0, tk.END)
            _ac_listbox.selection_set(prv)
            _ac_listbox.see(prv)
            return "break"

    def _on_accept(event):
        if _ac_state["visible"] and _ac_state["inner"] is inner_w and _ac_state["items"]:
            sel = _ac_listbox.curselection()
            idx = sel[0] if sel else 0
            _pilih_item_autocomplete(idx)
            return "break"

    def _on_escape(event):
        if _ac_state["visible"] and _ac_state["inner"] is inner_w:
            _tutup_autocomplete_destinasi()
            return "break"

    def _on_focus_in(event):
        inner_w._wdb_ac_last_txt = inner_w.get()

    def _on_focus_out(event):
        if _ac_state["hide_job"]:
            try:
                app.after_cancel(_ac_state["hide_job"])
            except Exception:
                pass
        _ac_state["hide_job"] = app.after(150, _tutup_autocomplete_destinasi)

    inner_w.bind("<KeyRelease>", _on_key_release, add="+")
    inner_w.bind("<Down>", _on_down)
    inner_w.bind("<Up>", _on_up)
    inner_w.bind("<Return>", _on_accept)
    inner_w.bind("<KP_Enter>", _on_accept)
    inner_w.bind("<Tab>", _on_accept)
    inner_w.bind("<Escape>", _on_escape)
    inner_w.bind("<FocusIn>", _on_focus_in, add="+")
    inner_w.bind("<FocusOut>", _on_focus_out, add="+")

    top_w = entry_w.winfo_toplevel()
    if not getattr(top_w, "_wdb_ac_top_bound", False):
        top_w._wdb_ac_top_bound = True
        top_w.bind("<Unmap>", lambda e: _tutup_autocomplete_destinasi(), add="+")


# ==============================================================================
# TATA LETAK UI UTAMA WDB BERGAYA MDM + FITUR VIEW NEMO (ICON / LIST / COMPACT)
# ==============================================================================
mode_tampilan_nemo = "list"  # Pilihan: "icon", "list", "compact"

toolbar_frame = ctk.CTkFrame(
    app, height=58, corner_radius=0,
    fg_color=_warna_kerangka("toolbar"),
    border_width=1, border_color=_warna_kerangka("border")
)
toolbar_frame.pack(side="top", fill="x")

# SISTEM FLOATING TOOLTIP PRELOADED DI RAM (MENGIKUTI TEMA & FONT SISTEM)
_tooltip_win = tk.Toplevel(app)
_tooltip_win.withdraw()
_tooltip_win.overrideredirect(True)
try:
    _tooltip_win.attributes("-type", "tooltip")
    _tooltip_win.attributes("-topmost", True)
except Exception:
    pass

_tooltip_lbl = tk.Label(
    _tooltip_win, text="", font=(SYS_FONT, max(9, SYS_THEME["font_size"] - 1), "bold"),
    bg=SYS_THEME["bg_header"], fg=SYS_THEME["fg_text"],
    bd=1, relief="solid", padx=8, pady=4
)
_tooltip_lbl.pack()
_tooltip_hide_job = [None]
_tooltip_show_job = [None]
_tooltip_active_widget = [None]
_tooltip_hover_iid = [None]
_tooltip_mouse_pos = [0, 0]


def _tampilkan_floating_tooltip(widget, text_fn):
    if _tooltip_hide_job[0]:
        try:
            app.after_cancel(_tooltip_hide_job[0])
        except Exception:
            pass
        _tooltip_hide_job[0] = None
    if _tooltip_show_job[0]:
        try:
            app.after_cancel(_tooltip_show_job[0])
        except Exception:
            pass
        _tooltip_show_job[0] = None

    _tooltip_hover_iid[0] = None
    _tooltip_active_widget[0] = widget
    teks = text_fn() if callable(text_fn) else str(text_fn)
    if not teks:
        return

    is_dark = var_tema.get()
    bg_tip = SYS_THEME["bg_header"] if is_dark else "#24292f"
    fg_tip = SYS_THEME["fg_text"] if is_dark else "#ffffff"
    _tooltip_lbl.configure(
        text=teks, bg=bg_tip, fg=fg_tip,
        font=(SYS_FONT, max(9, SYS_THEME["font_size"] - 1), "bold"),
        wraplength=0, justify="center"
    )
    _tooltip_win.update_idletasks()

    tip_w = _tooltip_win.winfo_reqwidth()
    bx = widget.winfo_rootx() + (widget.winfo_width() // 2) - (tip_w // 2)
    by = widget.winfo_rooty() + widget.winfo_height() + 6

    scr_w = app.winfo_screenwidth()
    bx = max(6, min(bx, scr_w - tip_w - 6))

    try:
        _tooltip_win.transient(widget.winfo_toplevel())
    except Exception:
        pass
    _tooltip_win.geometry(f"+{bx}+{by}")
    _tooltip_win.deiconify()
    _tooltip_win.lift()


def _sembunyikan_floating_tooltip(widget=None):
    def _do_hide():
        _tooltip_hide_job[0] = None
        _tooltip_active_widget[0] = None
        _tooltip_hover_iid[0] = None
        _tooltip_win.withdraw()

    if _tooltip_hide_job[0]:
        try:
            app.after_cancel(_tooltip_hide_job[0])
        except Exception:
            pass
    _tooltip_hide_job[0] = app.after(45, _do_hide)


def _tampilkan_tooltip_di_kursor(teks, x_root, y_root):
    """Menampilkan nama lengkap file mengambang di dekat kursor mouse (clamp otomatis agar tidak terpotong layar)"""
    if _tooltip_hide_job[0]:
        try:
            app.after_cancel(_tooltip_hide_job[0])
        except Exception:
            pass
        _tooltip_hide_job[0] = None

    if not teks:
        return

    is_dark = var_tema.get()
    bg_tip = SYS_THEME["bg_header"] if is_dark else "#24292f"
    fg_tip = SYS_THEME["fg_text"] if is_dark else "#ffffff"
    _tooltip_lbl.configure(
        text=teks, bg=bg_tip, fg=fg_tip,
        font=(SYS_FONT, max(9, SYS_THEME["font_size"] - 1), "bold"),
        wraplength=540, justify="left"
    )
    _tooltip_win.update_idletasks()

    tip_w = _tooltip_win.winfo_reqwidth()
    tip_h = _tooltip_win.winfo_reqheight()
    scr_w = app.winfo_screenwidth()
    scr_h = app.winfo_screenheight()

    bx = x_root + 14
    by = y_root + 20
    if bx + tip_w > scr_w - 8:
        bx = max(8, scr_w - tip_w - 8)
    if by + tip_h > scr_h - 8:
        by = max(8, y_root - tip_h - 14)

    try:
        _tooltip_win.transient(app)
    except Exception:
        pass
    _tooltip_win.geometry(f"+{bx}+{by}")
    _tooltip_win.deiconify()
    _tooltip_win.lift()


def _batal_tooltip_file(segera=False):
    if _tooltip_show_job[0]:
        try:
            app.after_cancel(_tooltip_show_job[0])
        except Exception:
            pass
        _tooltip_show_job[0] = None
    _tooltip_hover_iid[0] = None
    if segera:
        if _tooltip_hide_job[0]:
            try:
                app.after_cancel(_tooltip_hide_job[0])
            except Exception:
                pass
            _tooltip_hide_job[0] = None
        _tooltip_win.withdraw()
    else:
        _sembunyikan_floating_tooltip()


def _jadwalkan_sembunyi_tooltip_file():
    """Jeda sembunyi 60ms agar perpindahan kursor antar-label di dalam 1 kartu Icon/Compact tidak berkedip"""
    def _do_hide():
        _tooltip_hide_job[0] = None
        _batal_tooltip_file(segera=True)

    if _tooltip_hide_job[0]:
        try:
            app.after_cancel(_tooltip_hide_job[0])
        except Exception:
            pass
    _tooltip_hide_job[0] = app.after(60, _do_hide)


def _jadwalkan_tooltip_file(iid, x_root, y_root):
    if not iid or not tree.exists(iid):
        _batal_tooltip_file(segera=True)
        return

    _tooltip_mouse_pos[0] = x_root
    _tooltip_mouse_pos[1] = y_root

    if _tooltip_hide_job[0]:
        try:
            app.after_cancel(_tooltip_hide_job[0])
        except Exception:
            pass
        _tooltip_hide_job[0] = None

    vals = tree.item(iid, "values")
    full_name = bersihkan_ikon_nama(vals[0]) if vals else ""
    if not full_name:
        _batal_tooltip_file(segera=True)
        return

    if _tooltip_hover_iid[0] == iid and (_tooltip_win.state() != "withdrawn" or _tooltip_show_job[0]):
        return

    if _tooltip_show_job[0]:
        try:
            app.after_cancel(_tooltip_show_job[0])
        except Exception:
            pass
        _tooltip_show_job[0] = None

    sudah_tampil = (_tooltip_win.state() != "withdrawn" and _tooltip_hover_iid[0] is not None)
    _tooltip_hover_iid[0] = iid

    if sudah_tampil:
        _tampilkan_tooltip_di_kursor(full_name, x_root, y_root)
    else:
        def _munculkan(target_iid=iid):
            _tooltip_show_job[0] = None
            if _tooltip_hover_iid[0] != target_iid or not tree.exists(target_iid):
                return
            v = tree.item(target_iid, "values")
            nm = bersihkan_ikon_nama(v[0]) if v else ""
            if nm:
                _tampilkan_tooltip_di_kursor(nm, _tooltip_mouse_pos[0], _tooltip_mouse_pos[1])

        _tooltip_show_job[0] = app.after(220, _munculkan)


def _perbarui_posisi_kursor_tooltip_file(iid, x_root, y_root):
    _tooltip_mouse_pos[0] = x_root
    _tooltip_mouse_pos[1] = y_root
    if _tooltip_hover_iid[0] != iid:
        _jadwalkan_tooltip_file(iid, x_root, y_root)


def pasang_tooltip_floating(widget, teks_id, teks_en=None, dynamic_fn=None):
    def _ambil_teks():
        if dynamic_fn:
            return dynamic_fn()
        is_id = (var_bahasa.get() == "Bahasa Indonesia")
        return teks_id if is_id else (teks_en if teks_en else teks_id)

    widget.bind("<Enter>", lambda e: _tampilkan_floating_tooltip(widget, _ambil_teks), add="+")
    widget.bind("<Leave>", lambda e: _sembunyikan_floating_tooltip(widget), add="+")
    widget.bind("<ButtonPress>", lambda e: _sembunyikan_floating_tooltip(widget), add="+")


_toolbar_buttons_meta = []


def buat_tombol_toolbar(parent, key_ico, ikon_fb, cmd, tip_id, tip_en, warna_teks=("black", "#e6edf3"), hover=("#c8d0d8", SYS_THEME["bg_card"]), state="normal", side="left", width=50, dynamic_tip_fn=None):
    ico_ctk = ambil_ikon_kunci(key_ico, "ctk")
    b = ctk.CTkButton(
        parent, text="" if ico_ctk else ikon_fb, image=ico_ctk, width=width, height=44, corner_radius=8,
        fg_color="transparent", hover_color=hover, text_color=warna_teks,
        font=ctk.CTkFont(family=SYS_FONT, size=22, weight="bold"), command=cmd, state=state
    )
    b._key_ico = key_ico
    b._ikon_fb = ikon_fb
    b.pack(side=side, padx=3, pady=5)
    pasang_tooltip_floating(b, tip_id, tip_en, dynamic_fn=dynamic_tip_fn)
    _toolbar_buttons_meta.append(b)
    return b


def _tip_pause_dinamis():
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    m = getattr(btn_pause, "_pause_mode", "play")
    if m == "pause":
        return "Jeda Unduhan (Space)" if is_id else "Pause Download (Space)"
    elif m == "retry":
        return "Ulangi Unduhan (Space)" if is_id else "Retry Download (Space)"
    return "Mulai / Lanjutkan (Space)" if is_id else "Start / Resume (Space)"


def _tip_terminal_dinamis():
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    if mode_terminal_aktif:
        return "Tampilkan Tabel Antrean" if is_id else "Show Queue Table"
    return "Tampilkan Log Terminal" if is_id else "Show Terminal Log"


btn_tb_add = buat_tombol_toolbar(toolbar_frame, "tb_add", "➕", menu_add_new, "Tambah URL Baru", "Add New URL", warna_teks=("#0969da", "#58a6ff"))
btn_tb_batch = buat_tombol_toolbar(toolbar_frame, "tb_batch", "📋", menu_add_clipboard, "Tambah Massal dari Clipboard", "Batch URL from Clipboard", warna_teks=("#8250df", "#bc8cff"))

sep_tb_1 = tk.Frame(toolbar_frame, width=1, bg=SYS_THEME["border"])
sep_tb_1.pack(side="left", fill="y", padx=4, pady=10)

btn_pause = buat_tombol_toolbar(toolbar_frame, "tb_play", "▶", aksi_pause_resume, "Lanjutkan", "Resume", warna_teks=("#1a7f37", "#3fb950"), state="disabled", dynamic_tip_fn=_tip_pause_dinamis)
btn_pause._pause_mode = "play"
btn_cancel = buat_tombol_toolbar(toolbar_frame, "tb_stop", "⏹", batal_terpilih, "Hentikan Unduhan", "Stop Download", warna_teks=("#cf222e", "#ff7b72"), state="disabled")
btn_tb_stopall = buat_tombol_toolbar(toolbar_frame, "tb_stopall", "🛑", hentikan_semua, "Hentikan Semua Unduhan", "Stop All Downloads", warna_teks=("#9a6700", "#d29922"))

sep_tb_2 = tk.Frame(toolbar_frame, width=1, bg=SYS_THEME["border"])
sep_tb_2.pack(side="left", fill="y", padx=4, pady=10)

btn_tb_del = buat_tombol_toolbar(toolbar_frame, "tb_del", "🗑", hapus_terpilih_toolbar, "Hapus Terpilih (Delete)", "Delete Selected (Delete)", warna_teks=("#cf222e", "#ffa198"), state="disabled")
btn_clear = buat_tombol_toolbar(toolbar_frame, "tb_clear", "🧹", bersih_riwayat, "Bersihkan yang Selesai", "Remove All Completed", warna_teks=("#bf3989", "#f778ba"))

sep_tb_3 = tk.Frame(toolbar_frame, width=1, bg=SYS_THEME["border"])
sep_tb_3.pack(side="left", fill="y", padx=4, pady=10)

btn_tb_opt = buat_tombol_toolbar(toolbar_frame, "tb_opt", "⚙", aksi_toggle_ui, "Opsi & Pengaturan Format", "Format & Advanced Options", warna_teks=("#0969da", "#79c0ff"))
btn_tb_limit = buat_tombol_toolbar(toolbar_frame, "tb_limit", "⚡", menu_speed_limiter, "Batas Kecepatan Unduh", "Download Speed Limiter", warna_teks=("#9a6700", "#e3b341"))
btn_tb_term = buat_tombol_toolbar(toolbar_frame, "tb_term", "🖥", toggle_terminal_view, "Log Terminal", "Terminal Log", warna_teks=("#1a7f37", "#56d364"), dynamic_tip_fn=_tip_terminal_dinamis)
btn_tb_update = buat_tombol_toolbar(toolbar_frame, "tb_update", "🔄", aksi_update_dan_restart_wdb, "Update WDB (Tidak ada perubahan kode)", "Update WDB (No code changes)", warna_teks=("#8c959f", "#555b66"), state="disabled", dynamic_tip_fn=_tip_update_dinamis)

# KELOMPOK TOMBOL PENGUBAH TAMPILAN ALA NEMO FILE MANAGER DI KANAN ATAS TOOLBAR
nemo_view_box = ctk.CTkFrame(toolbar_frame, corner_radius=8, fg_color=("#cfd6de", SYS_THEME["bg_base"]), border_width=1, border_color=("#b0b8c0", SYS_THEME["border"]))
nemo_view_box.pack(side="right", padx=8, pady=6)

_ico_v_icon = ambil_ikon_kunci("view_icon", "ctk")
btn_view_icon = ctk.CTkButton(
    nemo_view_box, text="" if _ico_v_icon else "⊞", image=_ico_v_icon, width=42, height=38, corner_radius=6,
    fg_color="transparent", hover_color=("#b8c0c8", SYS_THEME["bg_card"]),
    text_color=("black", SYS_THEME["fg_text"]), font=ctk.CTkFont(family=SYS_FONT, size=20, weight="bold"),
    command=lambda: ubah_mode_tampilan_nemo("icon")
)
btn_view_icon.pack(side="left", padx=(3, 1), pady=3)
pasang_tooltip_floating(btn_view_icon, "Tampilan Ikon (Icon View)", "Icon View")

_ico_v_list = ambil_ikon_kunci("view_list", "ctk")
btn_view_list = ctk.CTkButton(
    nemo_view_box, text="" if _ico_v_list else "☰", image=_ico_v_list, width=42, height=38, corner_radius=6,
    fg_color=SYS_THEME["accent"], hover_color=("#b8c0c8", SYS_THEME["bg_card"]),
    text_color=SYS_THEME["accent_fg"], font=ctk.CTkFont(family=SYS_FONT, size=19, weight="bold"),
    command=lambda: ubah_mode_tampilan_nemo("list")
)
btn_view_list.pack(side="left", padx=1, pady=3)
pasang_tooltip_floating(btn_view_list, "Tampilan Daftar (List View)", "List View")

_ico_v_compact = ambil_ikon_kunci("view_compact", "ctk")
btn_view_compact = ctk.CTkButton(
    nemo_view_box, text="" if _ico_v_compact else "☷", image=_ico_v_compact, width=42, height=38, corner_radius=6,
    fg_color="transparent", hover_color=("#b8c0c8", SYS_THEME["bg_card"]),
    text_color=("black", SYS_THEME["fg_text"]), font=ctk.CTkFont(family=SYS_FONT, size=19, weight="bold"),
    command=lambda: ubah_mode_tampilan_nemo("compact")
)
btn_view_compact.pack(side="left", padx=(1, 3), pady=3)
pasang_tooltip_floating(btn_view_compact, "Tampilan Ringkas (Compact View)", "Compact View")

# 2. BOTTOM STATUS BAR ALA MDM
statusbar_frame = ctk.CTkFrame(app, height=26, corner_radius=0, fg_color=("#d0d7de", SYS_THEME["bg_header"]), border_width=1, border_color=("#b8c0c8", SYS_THEME["border"]))
statusbar_frame.pack(side="bottom", fill="x")

lbl_status_left = ctk.CTkLabel(statusbar_frame, text="0 downloads", font=ctk.CTkFont(family=SYS_FONT, size=11), text_color=("#333333", SYS_THEME["fg_muted"]))
lbl_status_left.pack(side="left", padx=12, pady=2)

lbl_status_center = ctk.CTkLabel(statusbar_frame, text="", font=ctk.CTkFont(family=SYS_FONT, size=11), text_color=("#555555", SYS_THEME["fg_muted"]))
lbl_status_center.pack(side="left", expand=True, pady=2)

lbl_status_right = ctk.CTkLabel(statusbar_frame, text="0 downloading (Idle)", font=ctk.CTkFont(family=SYS_FONT, size=11, weight="bold"), text_color=SYS_THEME["fg_muted"])
lbl_status_right.pack(side="right", padx=12, pady=2)

# 3. QUICK DOWNLOAD BAR KHAS WDB (GRID RESPONSIF 1 BARIS <-> 2 BARIS SAAT TILING)
quick_bar = ctk.CTkFrame(app, corner_radius=8, fg_color=("#e8ecf0", SYS_THEME["bg_card"]), border_width=1, border_color=("#c0c8d0", SYS_THEME["border"]))
quick_bar.pack(side="top", fill="x", padx=10, pady=(8, 6))
quick_bar.grid_columnconfigure(1, weight=1)

lbl_url_target = ctk.CTkLabel(quick_bar, text="🌐 Quick URL:", font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"))

var_url.trace_add("write", deteksi_tipe_url)
input_url = ctk.CTkEntry(quick_bar, textvariable=var_url, placeholder_text="Paste media or file link here...", width=100, font=ctk.CTkFont(family=SYS_FONT, size=13), height=32)
input_url.bind("<ButtonRelease-3>", lambda e: tampilkan_menu_edit(e, input_url))
input_url.bind("<Return>", lambda e: mulai_unduh())

lbl_simpan = ctk.CTkLabel(quick_bar, text="📂 Save to:", font=ctk.CTkFont(family=SYS_FONT, size=12))

loc_quick_wrap = ctk.CTkFrame(quick_bar, fg_color="transparent")
entry_lokasi = ctk.CTkEntry(loc_quick_wrap, textvariable=var_lokasi, width=165, height=32, font=ctk.CTkFont(family=SYS_FONT, size=12))
entry_lokasi.pack(side="left", fill="x", expand=True)
entry_lokasi.bind("<ButtonRelease-3>", lambda e: tampilkan_menu_edit(e, entry_lokasi))
_on_sel_quick_loc = lambda p: [_catat_destinasi_sering(p), simpan_sesi(), perbarui_zebra_dan_status()]
_pasang_autocomplete_destinasi(entry_lokasi, on_select=_on_sel_quick_loc)
btn_loc_drop_quick = ctk.CTkButton(
    loc_quick_wrap, text="▾", width=28, height=32,
    fg_color=_warna_kerangka("tombol"), hover_color=_warna_kerangka("border"),
    text_color=("#1f2328", SYS_THEME["fg_text"]),
    font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"),
    command=lambda: _toggle_tombol_autocomplete(entry_lokasi, on_select=_on_sel_quick_loc)
)
btn_loc_drop_quick.pack(side="left", padx=(4, 0))

btn_browse_quick = ctk.CTkButton(quick_bar, text="Browse", width=68, height=32, fg_color=_warna_kerangka("tombol"), hover_color=_warna_kerangka("border"), text_color=("#1f2328", SYS_THEME["fg_text"]), font=ctk.CTkFont(family=SYS_FONT, size=12), command=pilih_folder)

btn_unduh = ctk.CTkButton(quick_bar, text="⬇️ DOWNLOAD NOW", height=32, width=155, fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"], text_color=SYS_THEME["accent_fg"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"), command=mulai_unduh)


def _susun_quick_bar(mode_lebar):
    for w_qb in (lbl_url_target, input_url, lbl_simpan, loc_quick_wrap, btn_browse_quick, btn_unduh):
        w_qb.grid_forget()
    if mode_lebar == "wide":
        entry_lokasi.configure(width=165)
        btn_unduh.configure(width=155)
        lbl_url_target.grid(row=0, column=0, padx=(12, 6), pady=8, sticky="w")
        input_url.grid(row=0, column=1, padx=(0, 10), pady=8, sticky="ew")
        lbl_simpan.grid(row=0, column=2, padx=(0, 6), pady=8, sticky="w")
        loc_quick_wrap.grid(row=0, column=3, padx=(0, 6), pady=8, sticky="ew")
        btn_browse_quick.grid(row=0, column=4, padx=(0, 8), pady=8)
        btn_unduh.grid(row=0, column=5, padx=(0, 10), pady=8, sticky="e")
    else:
        entry_lokasi.configure(width=100)
        btn_unduh.configure(width=130 if mode_lebar == "narrow" else 148)
        lbl_url_target.grid(row=0, column=0, padx=(10, 6), pady=(8, 4), sticky="w")
        input_url.grid(row=0, column=1, columnspan=4, padx=(0, 8), pady=(8, 4), sticky="ew")
        btn_unduh.grid(row=0, column=5, padx=(0, 10), pady=(8, 4), sticky="ew")
        lbl_simpan.grid(row=1, column=0, padx=(10, 6), pady=(0, 8), sticky="w")
        loc_quick_wrap.grid(row=1, column=1, columnspan=4, padx=(0, 8), pady=(0, 8), sticky="ew")
        btn_browse_quick.grid(row=1, column=5, padx=(0, 10), pady=(0, 8), sticky="ew")


_susun_quick_bar("wide")

# 4. PANEL OPSI LANJUTAN WDB
setting_frame = ctk.CTkFrame(app, corner_radius=8, fg_color=("#e8ecf0", SYS_THEME["bg_card"]), border_width=1, border_color=("#c0c8d0", SYS_THEME["border"]))

f_row1 = ctk.CTkFrame(setting_frame, fg_color="transparent"); f_row1.pack(fill="x", padx=12, pady=(8, 4))
ctk.CTkLabel(f_row1, text="Format:", width=65, anchor="w").pack(side="left")
combo_format = ctk.CTkOptionMenu(f_row1, values=FORMAT_VALS, dynamic_resizing=False, width=260, height=28)
combo_format.pack(side="left", padx=(0, 15)); combo_format.configure(command=lambda e: [toggle_settings(), simpan_sesi()])
ctk.CTkLabel(f_row1, text="Codec:", width=55, anchor="w").pack(side="left")
combo_codec = ctk.CTkOptionMenu(f_row1, values=CODEC_VALS, dynamic_resizing=False, width=180, height=28)
combo_codec.pack(side="left", padx=(0, 15))
ctk.CTkLabel(f_row1, text="Cookies:", width=60, anchor="w").pack(side="left")
combo_browser = ctk.CTkOptionMenu(f_row1, values=COOKIES_VALS, dynamic_resizing=False, width=150, height=28)
combo_browser.pack(side="left")

f_row2 = ctk.CTkFrame(setting_frame, fg_color="transparent"); f_row2.pack(fill="x", padx=12, pady=4)
ctk.CTkLabel(f_row2, text="Bitrate:", width=65, anchor="w").pack(side="left")
combo_bitrate = ctk.CTkOptionMenu(f_row2, values=BITRATE_VALS, dynamic_resizing=False, width=85, height=28)
combo_bitrate.pack(side="left", padx=(0, 12))
ctk.CTkLabel(f_row2, text="FPS:", width=38, anchor="w").pack(side="left")
combo_fps = ctk.CTkOptionMenu(f_row2, values=FPS_VALS, dynamic_resizing=False, width=80, height=28)
combo_fps.pack(side="left", padx=(0, 12))
lbl_conn_ui = ctk.CTkLabel(f_row2, text="Conn:", width=48, anchor="w"); lbl_conn_ui.pack(side="left")
combo_conn = ctk.CTkOptionMenu(f_row2, values=CONN_VALS, dynamic_resizing=False, width=68, height=28)
combo_conn.pack(side="left", padx=(0, 15))

lbl_potong = ctk.CTkLabel(f_row2, text="Trim:", width=42, anchor="w"); lbl_potong.pack(side="left")
lbl_mulai = ctk.CTkLabel(f_row2, text="Start:"); lbl_mulai.pack(side="left")
entry_start = ctk.CTkEntry(f_row2, width=65, height=28); entry_start.pack(side="left", padx=4); entry_start.bind("<ButtonRelease-3>", lambda e: tampilkan_menu_edit(e, entry_start))
lbl_akhir = ctk.CTkLabel(f_row2, text="End:"); lbl_akhir.pack(side="left")
entry_end = ctk.CTkEntry(f_row2, width=65, height=28); entry_end.pack(side="left", padx=4); entry_end.bind("<ButtonRelease-3>", lambda e: tampilkan_menu_edit(e, entry_end))

f_row3 = ctk.CTkFrame(setting_frame, fg_color="transparent"); f_row3.pack(fill="x", padx=12, pady=(4, 8))
ctk.CTkLabel(f_row3, text="Referer:", width=65, anchor="w").pack(side="left")
entry_ref = ctk.CTkEntry(f_row3, textvariable=var_referer, width=220, height=28); entry_ref.pack(side="left", padx=(0, 15)); entry_ref.bind("<ButtonRelease-3>", lambda e: tampilkan_menu_edit(e, entry_ref))

var_sponsor = tk.BooleanVar(value=False); var_thumb = tk.BooleanVar(value=True); var_subs = tk.BooleanVar(value=False)
chk_sponsor = ctk.CTkCheckBox(f_row3, text="Remove Ads", variable=var_sponsor, command=simpan_sesi)
chk_sponsor.pack(side="left", padx=8)
chk_thumb = ctk.CTkCheckBox(f_row3, text="Thumbnail", variable=var_thumb, command=simpan_sesi)
chk_thumb.pack(side="left", padx=8)
chk_subs = ctk.CTkCheckBox(f_row3, text="Subtitle", variable=var_subs, command=simpan_sesi)
chk_subs.pack(side="left", padx=8)
chk_otomasi = ctk.CTkCheckBox(f_row3, text="Auto Folder", variable=var_otomasi, command=simpan_sesi)
chk_otomasi.pack(side="left", padx=8)

# 5. WORKSPACE UTAMA
workspace_container = ctk.CTkFrame(app, fg_color="transparent")
workspace_container.pack(side="top", fill="both", expand=True, padx=10, pady=(0, 6))

sidebar = ctk.CTkFrame(workspace_container, width=205, corner_radius=6, fg_color=_warna_kerangka("sidebar"), border_width=1, border_color=_warna_kerangka("border"))
sidebar.pack(side="left", fill="y", padx=(0, 8))
sidebar.pack_propagate(False)

cat_header = ctk.CTkFrame(sidebar, height=28, corner_radius=0, fg_color=_warna_kerangka("cat_header"))
cat_header.pack(side="top", fill="x", padx=1, pady=(1, 4))

lbl_cat = ctk.CTkLabel(cat_header, text="Categories", font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold"))
lbl_cat.pack(side="left", padx=10, pady=2)

var_show_sidebar = ctk.BooleanVar(value=True)
_sidebar_user_pref = [True]
_sidebar_auto_hidden = [False]


def toggle_sidebar():
    if var_show_sidebar.get():
        sidebar.pack_forget()
        var_show_sidebar.set(False)
        _sidebar_user_pref[0] = False
        _sidebar_auto_hidden[0] = False
    else:
        sidebar.pack(side="left", fill="y", padx=(0, 8), before=main_frame)
        var_show_sidebar.set(True)
        _sidebar_user_pref[0] = True
        _sidebar_auto_hidden[0] = False
    app.after(60, _seimbangkan_kolom_tree)

btn_close_cat = ctk.CTkButton(cat_header, text="✕", width=22, height=22, corner_radius=4, fg_color="transparent", hover_color=("#b8c0c8", SYS_THEME["bg_card"]), text_color=("black", "white"), command=toggle_sidebar)
btn_close_cat.pack(side="right", padx=4, pady=2)


_sidebar_buttons_meta = []


def buat_item_kategori(teks, kat_id, key_ico=""):
    ico_sys = ambil_ikon_kunci(key_ico, "ctk") if key_ico else None
    teks_tampil = re.sub(r'[📁📦📄🎵🖼️🎬⏳✅]\s*', '', teks) if ico_sys else teks
    b = ctk.CTkButton(
        sidebar, text=teks_tampil, image=ico_sys, compound="left", height=30, corner_radius=5,
        fg_color="transparent", hover_color=("#d0d7de", SYS_THEME["bg_card"]),
        text_color=("black", SYS_THEME["fg_text"]), anchor="w",
        font=ctk.CTkFont(family=SYS_FONT, size=12), command=lambda: filter_tree(kat_id)
    )
    b._key_ico = key_ico
    b.pack(fill="x", padx=6, pady=1)
    _sidebar_buttons_meta.append(b)
    return b


btn_cat_all = buat_item_kategori("▾ 📁 All Downloads (0)", "All", "cat_all")
btn_cat_cmp = buat_item_kategori("    📦 Compressed", "Compressed", "cat_cmp")
btn_cat_doc = buat_item_kategori("    📄 Documents", "Documents", "cat_doc")
btn_cat_mus = buat_item_kategori("    🎵 Music", "Music", "cat_mus")
btn_cat_pic = buat_item_kategori("    🖼️ Pictures", "Pictures", "cat_pic")
btn_cat_vid = buat_item_kategori("    🎬 Video", "Videos", "cat_vid")

lbl_type = ctk.CTkFrame(sidebar, height=1, fg_color=("#c0c8d0", SYS_THEME["border"]))
lbl_type.pack(fill="x", padx=10, pady=6)

btn_cat_inc = buat_item_kategori("▸ ⏳ Unfinished (0)", "Incomplete", "cat_inc")
btn_cat_com = buat_item_kategori("▸ ✅ Finished (0)", "Completed", "cat_com")

main_frame = ctk.CTkFrame(workspace_container, corner_radius=6, fg_color=("#ffffff", SYS_THEME["bg_base"]), border_width=1, border_color=("#b8c0c8", SYS_THEME["border"]))
main_frame.pack(side="left", fill="both", expand=True)

style = ttk.Style(); style.theme_use("default")
style.configure("Treeview", background="#181a1d", foreground="#e6e6e6", rowheight=28, fieldbackground="#181a1d", borderwidth=0, font=("Sans", 10))
style.map('Treeview', background=[('selected', '#1f538d')], foreground=[('selected', 'white')])
style.configure("Treeview.Heading", background="#24282e", foreground="#dcdcdc", relief="flat", font=("Sans", 10, "bold"), padding=(6, 5))
style.map("Treeview.Heading", background=[('active', '#323842')])


def sort_treeview(col, reverse):
    l = [(tree.set(k, col), k) for k in tree.get_children('')]
    try:
        l.sort(key=lambda t: float(t[0].replace('%', '').replace('MiB/s', '').replace('KiB/s', '').strip()), reverse=reverse)
    except Exception:
        l.sort(reverse=reverse)
    for index, (val, k) in enumerate(l):
        tree.move(k, '', index)
    perbarui_zebra_dan_status()
    tree.heading(col, command=lambda _col=col: sort_treeview(_col, not reverse))


tree_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
tree_frame.pack(side="top", fill="both", expand=True, padx=2, pady=2)

tree_scroll = ctk.CTkScrollbar(tree_frame); tree_scroll.pack(side="right", fill="y")
tree = ttk.Treeview(
    tree_frame,
    columns=("Name", "Progress", "Size", "Speed", "Status", "Date", "Dir", "URL"),
    displaycolumns=("Name", "Size", "Status", "Progress", "Speed", "Date"),
    show="headings", yscrollcommand=tree_scroll.set, selectmode="extended"
)
tree.heading("Name", text="File Name", command=lambda: sort_treeview("Name", False))
tree.heading("Size", text="Size", command=lambda: sort_treeview("Size", False))
tree.heading("Status", text="Status", command=lambda: sort_treeview("Status", False))
tree.heading("Progress", text="Progress", command=lambda: sort_treeview("Progress", False))
tree.heading("Speed", text="Transfer Rate", command=lambda: sort_treeview("Speed", False))
tree.heading("Date", text="Added / Modified", command=lambda: sort_treeview("Date", False))

# PENGATUR KOLOM AKORDEON PROPORSIONAL (BISA DITARIK BEBAS TANPA MENTAL & TETAP RAPI)
KOLOM_DISP = ("Name", "Size", "Status", "Progress", "Speed", "Date")
MIN_LEBAR_KOLOM = {
    "Name": 130,
    "Size": 75,
    "Status": 95,
    "Progress": 62,
    "Speed": 78,
    "Date": 110
}

tree.column("Name", width=260, minwidth=130, anchor="w", stretch=False)
tree.column("Size", width=90, minwidth=75, anchor="e", stretch=False)
tree.column("Status", width=115, minwidth=95, anchor="center", stretch=False)
tree.column("Progress", width=70, minwidth=62, anchor="center", stretch=False)
tree.column("Speed", width=88, minwidth=78, anchor="e", stretch=False)
tree.column("Date", width=120, minwidth=110, anchor="center", stretch=False)

tree.pack(side="left", fill="both", expand=True)
tree_scroll.configure(command=tree.yview)

tree.tag_configure('oddrow', background='#1e2227')
tree.tag_configure('evenrow', background='#181a1d')

_sedang_atur_kolom = False
_lebar_tree_terakhir = [0]
_kolom_aktif_terakhir = [KOLOM_DISP]
_lebar_kolom_terakhir = {
    "Name": 260, "Size": 90, "Status": 115,
    "Progress": 70, "Speed": 88, "Date": 120
}


def _seimbangkan_kolom_tree(event=None, mode_tarik=False):
    """
    Saat jendela di-tile/resize sempit, kolom sekunder otomatis bersembunyi agar tabel tetap rapi.
    Saat kolom ditarik manual, kolom yang ditarik mengikuti kursor dan kolom di kanannya menyesuaikan proporsional.
    """
    global _sedang_atur_kolom
    if _sedang_atur_kolom or mode_tampilan_nemo != "list":
        return
    try:
        avail_w = tree.winfo_width() - 4
        if avail_w < 180:
            return

        if avail_w >= 560:
            active_cols = KOLOM_DISP
        elif avail_w >= 430:
            active_cols = ("Name", "Size", "Status", "Progress", "Speed")
        else:
            active_cols = ("Name", "Size", "Status", "Progress")

        cols_changed = (active_cols != _kolom_aktif_terakhir[0])
        if not mode_tarik and not cols_changed and abs(avail_w - _lebar_tree_terakhir[0]) < 3:
            return

        _sedang_atur_kolom = True
        if cols_changed:
            _kolom_aktif_terakhir[0] = active_cols
            tree.configure(displaycolumns=active_cols)
        if not mode_tarik:
            _lebar_tree_terakhir[0] = avail_w

        baca_lebar = {col: tree.column(col, "width") for col in active_cols}
        min_total = sum(MIN_LEBAR_KOLOM[c] for c in active_cols)

        if mode_tarik and avail_w >= min_total:
            idx_tarik = None
            for idx, col in enumerate(active_cols):
                if abs(baca_lebar[col] - _lebar_kolom_terakhir[col]) >= 2:
                    idx_tarik = idx
                    break

            if idx_tarik is None:
                return

            if idx_tarik == len(active_cols) - 1:
                col_ujung = active_cols[-1]
                lebar_tengah = sum(baca_lebar[c] for c in active_cols[1:-1])
                max_ujung = avail_w - lebar_tengah - MIN_LEBAR_KOLOM["Name"]
                w_ujung_baru = max(MIN_LEBAR_KOLOM[col_ujung], min(baca_lebar[col_ujung], max_ujung))
                baca_lebar[col_ujung] = w_ujung_baru
                baca_lebar["Name"] = max(MIN_LEBAR_KOLOM["Name"], avail_w - lebar_tengah - w_ujung_baru)
            else:
                col_tarik = active_cols[idx_tarik]
                kolom_kiri = active_cols[:idx_tarik]
                kolom_kanan = active_cols[idx_tarik + 1:]

                lebar_kiri_tetap = sum(_lebar_kolom_terakhir[c] for c in kolom_kiri)
                for c in kolom_kiri:
                    baca_lebar[c] = _lebar_kolom_terakhir[c]

                min_kanan_total = sum(MIN_LEBAR_KOLOM[c] for c in kolom_kanan)
                max_tarik = avail_w - lebar_kiri_tetap - min_kanan_total
                w_tarik_baru = max(MIN_LEBAR_KOLOM[col_tarik], min(baca_lebar[col_tarik], max_tarik))
                baca_lebar[col_tarik] = w_tarik_baru

                sisa_kanan = avail_w - lebar_kiri_tetap - w_tarik_baru
                ekstra_kanan = max(0, sisa_kanan - min_kanan_total)

                bobot_lama = {c: max(1, _lebar_kolom_terakhir[c] - MIN_LEBAR_KOLOM[c]) for c in kolom_kanan}
                total_bobot = sum(bobot_lama.values())

                terbagi = 0
                for i_k, c_k in enumerate(kolom_kanan):
                    if i_k == len(kolom_kanan) - 1:
                        baca_lebar[c_k] = MIN_LEBAR_KOLOM[c_k] + max(0, ekstra_kanan - terbagi)
                    else:
                        jatah = int(round(ekstra_kanan * (bobot_lama[c_k] / total_bobot)))
                        baca_lebar[c_k] = MIN_LEBAR_KOLOM[c_k] + jatah
                        terbagi += jatah
        elif avail_w < min_total:
            skala = avail_w / max(1, min_total)
            terbagi = 0
            for idx, col in enumerate(active_cols):
                if idx == len(active_cols) - 1:
                    baca_lebar[col] = max(40, avail_w - terbagi)
                else:
                    w_c = max(44, int(round(MIN_LEBAR_KOLOM[col] * skala)))
                    baca_lebar[col] = w_c
                    terbagi += w_c
        else:
            ekstra_total = max(0, avail_w - min_total)
            bobot_semua = {c: max(1, _lebar_kolom_terakhir[c] - MIN_LEBAR_KOLOM[c]) for c in active_cols}
            total_bobot = sum(bobot_semua.values())

            terbagi = 0
            for idx, col in enumerate(active_cols):
                if idx == len(active_cols) - 1:
                    baca_lebar[col] = MIN_LEBAR_KOLOM[col] + max(0, ekstra_total - terbagi)
                else:
                    jatah = int(round(ekstra_total * (bobot_semua[col] / total_bobot)))
                    baca_lebar[col] = MIN_LEBAR_KOLOM[col] + jatah
                    terbagi += jatah

        for col in active_cols:
            w_final = int(baca_lebar[col])
            _lebar_kolom_terakhir[col] = w_final
            if tree.column(col, "width") != w_final:
                tree.column(col, width=w_final)
    except Exception:
        pass
    finally:
        _sedang_atur_kolom = False


tree.bind("<Configure>", lambda e: _seimbangkan_kolom_tree(e, mode_tarik=False))
tree.bind("<B1-Motion>", lambda e: app.after(5, lambda: _seimbangkan_kolom_tree(e, mode_tarik=True)))
tree.bind("<ButtonRelease-1>", lambda e: app.after(5, lambda: _seimbangkan_kolom_tree(e, mode_tarik=True)))


# ==============================================================================
# KANVAS TAMPILAN NEMO VIRTUALIZED (INSTAN <5ms SEJAK BUKA PERTAMA & ANTI-KEDIP)
# ==============================================================================
nemo_view_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
nemo_scroll = ctk.CTkScrollbar(nemo_view_frame, orientation="vertical")
nemo_scroll.pack(side="right", fill="y", padx=(2, 2), pady=2)

nemo_canvas = tk.Canvas(nemo_view_frame, bg="#181a1d", highlightthickness=0, bd=0, yscrollincrement=24, takefocus=1)
nemo_canvas.pack(side="left", fill="both", expand=True, padx=4, pady=4)
nemo_canvas.configure(yscrollcommand=nemo_scroll.set)

nemo_cards_pool = []        # Dipertahankan untuk kompatibilitas reset tema
nemo_canvas_slots = []      # Pool kecil item kanvas (hanya ~20-45 kartu di layar)
nemo_iid_to_slot = {}
nemo_cols_count = [3]
nemo_last_width = [0]
nemo_last_height = [0]
nemo_last_items_order = []
nemo_fokus_iid = [None]

nemo_layout = {
    'cols': 3, 'card_w': 175, 'card_h': 114,
    'gap_x': 10, 'gap_y': 10, 'pad_x': 6, 'pad_y': 6,
    'total_h': 420, 'w_canvas': 700, 'h_canvas': 420
}


def _nemo_yview(*args):
    _batal_tooltip_file(segera=True)
    nemo_canvas.yview(*args)
    _render_viewport_nemo()


nemo_scroll.configure(command=_nemo_yview)


def _on_nemo_wheel(event):
    _batal_tooltip_file(segera=True)
    if event.num == 4 or getattr(event, 'delta', 0) > 0:
        nemo_canvas.yview_scroll(-3, "units")
    elif event.num == 5 or getattr(event, 'delta', 0) < 0:
        nemo_canvas.yview_scroll(3, "units")
    _render_viewport_nemo()


nemo_canvas.bind("<Button-4>", _on_nemo_wheel)
nemo_canvas.bind("<Button-5>", _on_nemo_wheel)
nemo_canvas.bind("<MouseWheel>", _on_nemo_wheel)


def _warna_status_nemo(stat_txt):
    st = stat_txt.lower()
    if "selesai" in st or "done" in st or "complete" in st:
        return "#2ecc71"
    elif "menyatukan" in st or "assembly" in st or "jeda" in st or "paused" in st:
        return "#f39c12"
    elif "gagal" in st or "failed" in st or "batal" in st or "cancel" in st or "error" in st:
        return "#e74c3c"
    return "#3498db"


def _format_teks_kartu_nemo(iid, card_w=None):
    vals = tree.item(iid, "values")
    raw_name = vals[0] if len(vals) > 0 else "Unknown"
    ikon = raw_name.split(" ")[0] if " " in raw_name else "🌐"
    bersih_nm = bersihkan_ikon_nama(raw_name)
    prog = vals[1] if len(vals) > 1 else "0%"
    sz = vals[2] if len(vals) > 2 else "-"
    spd = vals[3] if len(vals) > 3 else "-"
    stat = vals[4] if len(vals) > 4 else "-"

    cw = card_w if card_w else nemo_layout['card_w']
    if mode_tampilan_nemo == "icon":
        max_nm = max(28, int((cw - 16) / 4.8))
        pendek_nm = (bersih_nm[:max_nm] + "…") if len(bersih_nm) > max_nm + 1 else bersih_nm
        if spd and spd != "-" and any(k in stat.lower() for k in ("mengunduh", "downloading")):
            sub_txt = f"{sz} • {prog} ({spd})"
        else:
            sub_txt = f"{sz} • {stat} ({prog})"
        max_sub = max(22, int((cw - 14) / 6.2))
        if len(sub_txt) > max_sub:
            sub_txt = sub_txt[:max_sub - 1] + "…"
    else:
        avail_txt = max(120, cw - 54)
        max_nm = max(18, int(avail_txt / 7.2))
        pendek_nm = (bersih_nm[:max_nm] + "…") if len(bersih_nm) > max_nm + 1 else bersih_nm
        if spd and spd != "-" and any(k in stat.lower() for k in ("mengunduh", "downloading")):
            sub_txt = f"{sz}  •  {prog} ({spd})"
        else:
            sub_txt = f"{sz}  •  {stat} ({prog})"
        max_sub = max(20, int(avail_txt / 6.2))
        if len(sub_txt) > max_sub:
            sub_txt = sub_txt[:max_sub - 1] + "…"

    return ikon, pendek_nm, sub_txt, stat


def _iid_dari_koordinat_nemo(x_ev, y_ev):
    """Menentukan ID item dari posisi klik/hover mouse secara instan O(1)"""
    if not nemo_last_items_order:
        return None
    cx = nemo_canvas.canvasx(x_ev)
    cy = nemo_canvas.canvasy(y_ev)
    pad_x = nemo_layout['pad_x']
    pad_y = nemo_layout['pad_y']
    card_w = nemo_layout['card_w']
    card_h = nemo_layout['card_h']
    cols = nemo_layout['cols']
    step_x = card_w + nemo_layout['gap_x']
    step_y = card_h + nemo_layout['gap_y']

    if cx < pad_x or cy < pad_y or step_x <= 0 or step_y <= 0:
        return None
    c_idx = int((cx - pad_x) // step_x)
    r_idx = int((cy - pad_y) // step_y)
    if c_idx < 0 or c_idx >= cols or r_idx < 0:
        return None
    if (cx - pad_x) - c_idx * step_x > card_w or (cy - pad_y) - r_idx * step_y > card_h:
        return None

    idx = r_idx * cols + c_idx
    if 0 <= idx < len(nemo_last_items_order):
        return nemo_last_items_order[idx]
    return None


def update_item_nemo_cepat(iid):
    """Memperbarui HANYA 1 kartu yang terlihat di layar secara in-place tanpa menyentuh kartu lain"""
    if mode_tampilan_nemo == "list" or mode_terminal_aktif:
        return
    slot = nemo_iid_to_slot.get(iid)
    if not slot or not slot.get('visible') or not tree.exists(iid):
        return
    try:
        vals = tree.item(iid, "values")
        raw_name = vals[0] if len(vals) > 0 else "Unknown"
        ikon, pendek_nm, sub_txt, stat = _format_teks_kartu_nemo(iid, nemo_layout['card_w'])

        ico_sz = 40 if mode_tampilan_nemo == "icon" else 24
        tk_img = ambil_ikon_file_nemo(raw_name, size=ico_sz)
        if tk_img is not None:
            if slot.get('img_ref') is not tk_img:
                slot['img_ref'] = tk_img
                nemo_canvas.itemconfigure(slot['ico_img'], image=tk_img, state="normal")
            nemo_canvas.itemconfigure(slot['ico_txt'], state="hidden")
        else:
            slot['img_ref'] = None
            nemo_canvas.itemconfigure(slot['ico_img'], state="hidden")
            nemo_canvas.itemconfigure(slot['ico_txt'], text=ikon, state="normal")

        nemo_canvas.itemconfigure(slot['nm'], text=pendek_nm)
        if not slot['selected']:
            nemo_canvas.itemconfigure(slot['sub'], text=sub_txt, fill=_warna_status_nemo(stat))
        else:
            nemo_canvas.itemconfigure(slot['sub'], text=sub_txt)
    except Exception:
        pass


def update_seleksi_nemo_cepat():
    """Memperbarui warna sorotan HANYA pada kartu yang sedang tampak di viewport (instan)"""
    if mode_tampilan_nemo == "list" or mode_terminal_aktif:
        return
    try:
        is_dark = var_tema.get()
        selected_set = set(tree.selection())

        for iid, slot in nemo_iid_to_slot.items():
            if not slot.get('visible') or not tree.exists(iid):
                continue
            is_sel = (iid in selected_set)
            if slot['selected'] == is_sel and slot['dark'] == is_dark:
                continue

            slot['selected'] = is_sel
            slot['dark'] = is_dark
            vals = tree.item(iid, "values")
            stat = vals[4] if len(vals) > 4 else "-"

            if is_sel:
                bg_card = _blend_hex(SYS_THEME["accent"], SYS_THEME["bg_base"], 0.25) if is_dark else "#cce5ff"
                bd_col = SYS_THEME["accent"]
                fg_nm = SYS_THEME["accent_fg"] if is_dark else "#003366"
                fg_meta = "#e6f2ff" if is_dark else "#004085"
            else:
                bg_card = SYS_THEME["bg_card"] if is_dark else "#f4f6f8"
                bd_col = SYS_THEME["border"] if is_dark else "#d0d7de"
                fg_nm = SYS_THEME["fg_text"] if is_dark else "#1f2328"
                fg_meta = _warna_status_nemo(stat)

            nemo_canvas.itemconfigure(slot['rect'], fill=bg_card, outline=bd_col)
            nemo_canvas.itemconfigure(slot['ico_txt'], fill=fg_nm)
            nemo_canvas.itemconfigure(slot['nm'], fill=fg_nm)
            nemo_canvas.itemconfigure(slot['sub'], fill=fg_meta)
    except Exception:
        pass


def _pastikan_kartu_terlihat(iid):
    """Menggulir kanvas Nemo secara otomatis saat memilih file dengan tombol panah keyboard"""
    if iid not in nemo_last_items_order:
        return
    try:
        idx = nemo_last_items_order.index(iid)
        cols = max(1, nemo_layout['cols'])
        r_idx = idx // cols
        step_y = nemo_layout['card_h'] + nemo_layout['gap_y']
        c_top = nemo_layout['pad_y'] + r_idx * step_y
        c_bot = c_top + nemo_layout['card_h']
        total_h = max(1, nemo_layout['total_h'])
        canvas_h = nemo_canvas.winfo_height()
        if canvas_h < 150:
            canvas_h = nemo_layout['h_canvas']
        if total_h <= canvas_h:
            return
        v_top, _ = nemo_canvas.yview()
        vis_top = v_top * total_h
        vis_bot = vis_top + canvas_h
        if c_top < vis_top:
            nemo_canvas.yview_moveto(max(0.0, (c_top - 8) / total_h))
            _render_viewport_nemo()
        elif c_bot > vis_bot:
            nemo_canvas.yview_moveto(min(1.0, (c_bot - canvas_h + 8) / total_h))
            _render_viewport_nemo()
    except Exception:
        pass


def _klik_kartu_nemo(event, iid, buka_menu=False):
    _batal_tooltip_file(segera=True)
    nemo_canvas.focus_set()
    nemo_fokus_iid[0] = iid
    if event.state & 0x0004:  # Tombol Ctrl ditekan
        if iid in tree.selection():
            tree.selection_remove(iid)
        else:
            tree.selection_add(iid)
    else:
        if not buka_menu or iid not in tree.selection():
            tree.selection_set(iid)
    try:
        tree.focus(iid)
    except Exception:
        pass
    seleksi_berubah()
    update_seleksi_nemo_cepat()

    if buka_menu:
        is_id = (var_bahasa.get() == "Bahasa Indonesia")
        menu_riwayat.delete(0, tk.END)
        menu_riwayat.add_command(label="▶ Start/Resume Download" if not is_id else "▶ Mulai/Lanjutkan", command=aksi_pause_resume)
        menu_riwayat.add_command(label="⏹ Stop Download" if not is_id else "⏹ Hentikan", command=batal_terpilih)
        menu_riwayat.add_command(label="🛑 Stop All" if not is_id else "🛑 Hentikan Semua", command=hentikan_semua)
        menu_riwayat.add_separator()
        menu_riwayat.add_command(label="📊 Show Progress Popup" if not is_id else "📊 Tampilkan Popup Progres", command=lambda: tampilkan_ulang_popup(iid))
        menu_riwayat.add_separator()
        menu_riwayat.add_command(label="✏️ Rename File" if not is_id else "✏️ Ubah Nama Berkas", command=lambda: ganti_nama_file_faktual(iid))
        menu_riwayat.add_command(label="❌ Remove from List" if not is_id else "❌ Hapus dari Daftar", command=hapus_terpilih_toolbar)
        menu_riwayat.add_command(label="🗑️ Delete from Disk" if not is_id else "🗑️ Hapus dari Disk", command=hapus_terpilih_dari_disk)
        menu_riwayat.add_command(label="🧹 Remove All Completed" if not is_id else "🧹 Bersihkan Yang Selesai", command=bersih_riwayat)
        menu_riwayat.add_command(label="🔄 Redownload" if not is_id else "🔄 Unduh Ulang", command=lambda: restart_task(iid))
        menu_riwayat.add_command(label="🔗 Update URL & Resume" if not is_id else "🔗 Perbarui URL & Lanjutkan", command=lambda: ganti_url_resume(iid))
        menu_riwayat.add_separator()
        menu_riwayat.add_command(label="📂 Open / Open Folder" if not is_id else "📂 Buka Folder Simpan", command=lambda: buka_folder_file(None, specific_item=iid))
        menu_riwayat.add_command(label="🌐 Open URL in Browser" if not is_id else "🌐 Buka Tautan di Peramban", command=lambda: refresh_url_item(iid))
        menu_riwayat.add_command(label="ℹ️ Properties", command=lambda: tampilkan_properties(iid))
        menu_riwayat.tk_popup(event.x_root, event.y_root)
    return "break"


def _on_nemo_left_click(event):
    iid = _iid_dari_koordinat_nemo(event.x, event.y)
    if iid:
        return _klik_kartu_nemo(event, iid, False)
    _batal_tooltip_file(segera=True)
    nemo_canvas.focus_set()
    tree.selection_remove(tree.selection())
    seleksi_berubah()
    update_seleksi_nemo_cepat()


def _on_nemo_right_press(event):
    iid = _iid_dari_koordinat_nemo(event.x, event.y)
    if iid:
        return _klik_kartu_nemo(event, iid, False)


def _on_nemo_right_release(event):
    iid = _iid_dari_koordinat_nemo(event.x, event.y)
    if iid:
        return _klik_kartu_nemo(event, iid, True)


def _on_nemo_double_click(event):
    iid = _iid_dari_koordinat_nemo(event.x, event.y)
    if iid:
        tree.selection_set(iid)
        double_click_action(event)


def _on_nemo_hover_motion(event):
    iid = _iid_dari_koordinat_nemo(event.x, event.y)
    if iid:
        _perbarui_posisi_kursor_tooltip_file(iid, event.x_root, event.y_root)
    else:
        _batal_tooltip_file(segera=True)


nemo_canvas.bind("<Button-1>", _on_nemo_left_click)
nemo_canvas.bind("<Button-3>", _on_nemo_right_press)
nemo_canvas.bind("<ButtonRelease-3>", _on_nemo_right_release)
nemo_canvas.bind("<Double-1>", _on_nemo_double_click)
nemo_canvas.bind("<Motion>", _on_nemo_hover_motion)
nemo_canvas.bind("<Leave>", lambda e: _batal_tooltip_file(segera=True))


def _render_viewport_nemo():
    """Menggambar HANYA kartu yang masuk dalam area pandang viewport (+1 baris buffer) secara instan"""
    if mode_tampilan_nemo == "list" or mode_terminal_aktif:
        return
    try:
        items = nemo_last_items_order
        n_items = len(items)
        cols = nemo_layout['cols']
        card_w = nemo_layout['card_w']
        card_h = nemo_layout['card_h']
        gap_x = nemo_layout['gap_x']
        gap_y = nemo_layout['gap_y']
        pad_x = nemo_layout['pad_x']
        pad_y = nemo_layout['pad_y']
        total_h = nemo_layout['total_h']
        h_canvas = nemo_canvas.winfo_height()
        if h_canvas < 150:
            h_canvas = nemo_layout['h_canvas']

        v_top, _ = nemo_canvas.yview()
        y_top = max(0, int(v_top * total_h))
        y_bot = y_top + h_canvas

        step_x = card_w + gap_x
        step_y = card_h + gap_y
        total_rows = (n_items + cols - 1) // cols if n_items > 0 else 0

        first_row = max(0, int((y_top - pad_y) // step_y) - 1)
        last_row = min(total_rows - 1, int((y_bot - pad_y) // step_y) + 1)

        start_idx = first_row * cols
        end_idx = min(n_items, (last_row + 1) * cols) if total_rows > 0 else 0
        needed = max(0, end_idx - start_idx)

        while len(nemo_canvas_slots) < needed:
            rect_id = nemo_canvas.create_rectangle(0, 0, 1, 1, outline="", fill="", width=1, state="hidden")
            ico_img_id = nemo_canvas.create_image(0, 0, anchor="center", state="hidden")
            ico_txt_id = nemo_canvas.create_text(0, 0, text="", anchor="center", state="hidden")
            nm_id = nemo_canvas.create_text(0, 0, text="", anchor="center", state="hidden")
            sub_id = nemo_canvas.create_text(0, 0, text="", anchor="center", state="hidden")
            nemo_canvas_slots.append({
                'rect': rect_id, 'ico_img': ico_img_id, 'ico_txt': ico_txt_id,
                'nm': nm_id, 'sub': sub_id, 'visible': False, 'iid': None,
                'selected': None, 'dark': None, 'img_ref': None
            })

        nemo_iid_to_slot.clear()
        is_dark = var_tema.get()
        selected_set = set(tree.selection())
        is_icon = (mode_tampilan_nemo == "icon")
        ico_sz = 40 if is_icon else 24

        font_ico = (SYS_FONT, 24) if is_icon else (SYS_FONT, 15)
        font_nm = (SYS_FONT, 9, "bold")
        font_sub = (SYS_FONT, 8, "bold") if is_icon else (SYS_FONT, 8)

        for slot_i, idx in enumerate(range(start_idx, end_idx)):
            iid = items[idx]
            if not tree.exists(iid):
                continue
            slot = nemo_canvas_slots[slot_i]
            nemo_iid_to_slot[iid] = slot
            slot['iid'] = iid
            slot['visible'] = True

            r_idx = idx // cols
            c_idx = idx % cols
            x0 = pad_x + c_idx * step_x
            y0 = pad_y + r_idx * step_y
            x1 = x0 + card_w
            y1 = y0 + card_h

            vals = tree.item(iid, "values")
            raw_name = vals[0] if len(vals) > 0 else "Unknown"
            ikon, pendek_nm, sub_txt, stat = _format_teks_kartu_nemo(iid, card_w)
            is_sel = (iid in selected_set)

            if is_sel:
                bg_card = _blend_hex(SYS_THEME["accent"], SYS_THEME["bg_base"], 0.25) if is_dark else "#cce5ff"
                bd_col = SYS_THEME["accent"]
                fg_nm = SYS_THEME["accent_fg"] if is_dark else "#003366"
                fg_meta = "#e6f2ff" if is_dark else "#004085"
            else:
                bg_card = SYS_THEME["bg_card"] if is_dark else "#f4f6f8"
                bd_col = SYS_THEME["border"] if is_dark else "#d0d7de"
                fg_nm = SYS_THEME["fg_text"] if is_dark else "#1f2328"
                fg_meta = _warna_status_nemo(stat)

            slot['selected'] = is_sel
            slot['dark'] = is_dark

            nemo_canvas.coords(slot['rect'], x0, y0, x1, y1)
            nemo_canvas.itemconfigure(slot['rect'], fill=bg_card, outline=bd_col, width=1, state="normal")

            tk_img = ambil_ikon_file_nemo(raw_name, size=ico_sz)
            if is_icon:
                cx = (x0 + x1) // 2
                ico_x, ico_y = cx, y0 + 28
                nm_x, nm_y = cx, y0 + 68
                sub_x, sub_y = cx, y1 - 13
                nm_anchor, nm_just, nm_w = "center", "center", max(80, card_w - 14)
                sub_anchor, sub_just = "center", "center"
            else:
                cy = (y0 + y1) // 2
                ico_x, ico_y = x0 + 22, cy
                nm_x, nm_y = x0 + 42, y0 + 16
                sub_x, sub_y = x0 + 42, y0 + 35
                nm_anchor, nm_just, nm_w = "w", "left", 0
                sub_anchor, sub_just = "w", "left"

            if tk_img is not None:
                slot['img_ref'] = tk_img
                nemo_canvas.coords(slot['ico_img'], ico_x, ico_y)
                nemo_canvas.itemconfigure(slot['ico_img'], image=tk_img, state="normal")
                nemo_canvas.itemconfigure(slot['ico_txt'], state="hidden")
            else:
                slot['img_ref'] = None
                nemo_canvas.itemconfigure(slot['ico_img'], state="hidden")
                nemo_canvas.coords(slot['ico_txt'], ico_x, ico_y)
                nemo_canvas.itemconfigure(slot['ico_txt'], text=ikon, fill=fg_nm, font=font_ico, state="normal")

            nemo_canvas.coords(slot['nm'], nm_x, nm_y)
            nemo_canvas.itemconfigure(slot['nm'], text=pendek_nm, fill=fg_nm, font=font_nm, anchor=nm_anchor, justify=nm_just, width=nm_w, state="normal")

            nemo_canvas.coords(slot['sub'], sub_x, sub_y)
            nemo_canvas.itemconfigure(slot['sub'], text=sub_txt, fill=fg_meta, font=font_sub, anchor=sub_anchor, justify=sub_just, state="normal")

        for slot_i in range(needed, len(nemo_canvas_slots)):
            slot = nemo_canvas_slots[slot_i]
            if slot['visible']:
                slot['visible'] = False
                slot['iid'] = None
                nemo_canvas.itemconfigure(slot['rect'], state="hidden")
                nemo_canvas.itemconfigure(slot['ico_img'], state="hidden")
                nemo_canvas.itemconfigure(slot['ico_txt'], state="hidden")
                nemo_canvas.itemconfigure(slot['nm'], state="hidden")
                nemo_canvas.itemconfigure(slot['sub'], state="hidden")
    except Exception:
        pass


def render_tampilan_nemo(event=None, force_layout=False):
    """Menghitung metrik grid virtual & merender viewport aktif secara instan (<5ms)"""
    if mode_tampilan_nemo == "list" or mode_terminal_aktif:
        return
    try:
        is_dark = var_tema.get()
        bg_main = SYS_THEME["bg_base"] if is_dark else "#ffffff"
        if nemo_canvas.cget("bg") != bg_main:
            nemo_canvas.configure(bg=bg_main)

        items = list(tree.get_children())
        nemo_last_items_order[:] = items

        w_canvas = nemo_canvas.winfo_width()
        if w_canvas < 200:
            w_canvas = max(600, main_frame.winfo_width() - 28)

        h_canvas = nemo_canvas.winfo_height()
        if h_canvas < 150:
            h_canvas = max(420, main_frame.winfo_height() - 12)

        pad_x, pad_y = 6, 6
        if mode_tampilan_nemo == "icon":
            gap_x, gap_y, card_h = 10, 10, 114
            cols = max(1, (w_canvas - pad_x * 2 + gap_x) // (175 + gap_x))
        else:
            gap_x, gap_y, card_h = 8, 6, 50
            cols = max(1, (w_canvas - pad_x * 2 + gap_x) // (245 + gap_x))

        card_w = max(140, (w_canvas - pad_x * 2 - (cols - 1) * gap_x) // cols)
        n_items = len(items)
        total_rows = (n_items + cols - 1) // cols if n_items > 0 else 0
        total_h = max(h_canvas, pad_y * 2 + total_rows * card_h + max(0, total_rows - 1) * gap_y)

        nemo_layout.update({
            'cols': cols, 'card_w': card_w, 'card_h': card_h,
            'gap_x': gap_x, 'gap_y': gap_y, 'pad_x': pad_x, 'pad_y': pad_y,
            'total_h': total_h, 'w_canvas': w_canvas, 'h_canvas': h_canvas
        })
        nemo_cols_count[0] = cols
        nemo_last_width[0] = w_canvas
        nemo_last_height[0] = h_canvas

        v_top, _ = nemo_canvas.yview()
        nemo_canvas.configure(scrollregion=(0, 0, w_canvas, total_h))
        if total_h <= h_canvas or (v_top * total_h) > max(0, total_h - h_canvas):
            nemo_canvas.yview_moveto(0.0)

        _render_viewport_nemo()
    except Exception:
        pass


def _on_nemo_canvas_resize(event):
    if mode_tampilan_nemo == "list" or mode_terminal_aktif:
        return
    if abs(event.width - nemo_last_width[0]) >= 6 or abs(event.height - nemo_last_height[0]) >= 20:
        render_tampilan_nemo(force_layout=True)


nemo_canvas.bind("<Configure>", _on_nemo_canvas_resize)


def ubah_mode_tampilan_nemo(mode_baru, render=True):
    """Mengganti tampilan antara Icon View (⊞), List View (☰), dan Compact View (☷) secara instan"""
    global mode_tampilan_nemo, mode_terminal_aktif
    _batal_tooltip_file(segera=True)
    mode_sebelumnya = mode_tampilan_nemo
    mode_tampilan_nemo = mode_baru

    if mode_terminal_aktif and mode_baru != mode_sebelumnya:
        toggle_terminal_view()

    mapping_btn = {
        "icon": (btn_view_icon, "view_icon", "⊞"),
        "list": (btn_view_list, "view_list", "☰"),
        "compact": (btn_view_compact, "view_compact", "☷"),
    }
    for m, (b, _kunci_v, _fb_v) in mapping_btn.items():
        if m == mode_baru:
            _ico_v = ambil_ikon_warna(_kunci_v, SYS_THEME["accent_fg"])
            b.configure(
                fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"],
                text_color=SYS_THEME["accent_fg"], image=_ico_v, text="" if _ico_v else _fb_v
            )
        else:
            _ico_v = ambil_ikon_kunci(_kunci_v, "ctk")
            b.configure(
                fg_color="transparent", hover_color=("#b8c0c8", SYS_THEME["bg_card"]),
                text_color=("black", SYS_THEME["fg_text"]), image=_ico_v, text="" if _ico_v else _fb_v
            )

    # Refresh tema (render=False) dengan mode sama tidak boleh repack/focus.
    if mode_baru == mode_sebelumnya and not render:
        return
    if mode_terminal_aktif and mode_baru == mode_sebelumnya:
        return

    if mode_baru == "list":
        nemo_view_frame.pack_forget()
        tree_frame.pack(side="top", fill="both", expand=True, padx=2, pady=2)
        tree.focus_set()
        terpilih = tree.selection()
        if terpilih:
            tree.focus(terpilih[0])
            tree.see(terpilih[0])
        app.after(30, _seimbangkan_kolom_tree)
    else:
        tree_frame.pack_forget()
        nemo_view_frame.pack(side="top", fill="both", expand=True, padx=2, pady=2)
        if mode_sebelumnya != mode_baru:
            nemo_canvas.yview_moveto(0.0)
        nemo_canvas.focus_set()
    if render:
        render_tampilan_nemo(force_layout=True)

def double_click_action(event=None):
    terpilih = tree.selection()
    if not terpilih:
        return
    item_id = terpilih[0]
    vals = tree.item(item_id, "values")
    if len(vals) < 5:
        return
    status = vals[4].lower()
    if "selesai" in status or "done" in status:
        buka_folder_file(None, specific_item=item_id, open_file_only=True)
    else:
        tampilkan_ulang_popup(item_id)


# ==============================================================================
# PENGENDALI KEYBOARD UNIVERSAL (BERFUNGSI DI LIST VIEW, ICON VIEW, & COMPACT VIEW)
# ==============================================================================
def on_universal_keydown(event):
    # Jangan bajak shortcut Window Manager (Alt / Super) untuk tiling & navigasi DE
    if event.state & (0x0008 | 0x0040):
        return
    # Jangan bajak tombol saat pengguna sedang mengetik di kotak input URL / Lokasi / Trim
    fokus_w = app.focus_get()
    if isinstance(fokus_w, (tk.Entry, ctk.CTkEntry, tk.Text, ctk.CTkTextbox)):
        return

    items = list(tree.get_children())
    terpilih = list(tree.selection())
    ks = event.keysym

    # 1. Shortcut Ctrl + A (Pilih Semua) & Ctrl + C (Salin URL)
    if event.state & 0x0004:
        if ks.lower() == 'a':
            tree.selection_set(items)
            seleksi_berubah()
            update_seleksi_nemo_cepat()
            return "break"
        elif ks.lower() == 'c':
            if terpilih:
                copy_url_item(terpilih[0])
            return "break"

    # 2. Tombol Aksi Cepat (Delete, Enter, Space, F2)
    if ks == 'Delete':
        hapus_terpilih_toolbar()
        return "break"
    elif ks in ('Return', 'KP_Enter'):
        double_click_action(None)
        return "break"
    elif ks == 'space':
        aksi_pause_resume()
        return "break"
    elif ks == 'F2':
        if terpilih:
            ganti_nama_file_faktual(terpilih[0])
        return "break"

    # 3. Navigasi Tombol Panah (Up, Down, Left, Right, Home, End)
    if ks in ('Up', 'Down', 'Left', 'Right', 'Home', 'End'):
        if not items:
            return "break"

        cur_iid = nemo_fokus_iid[0] if (nemo_fokus_iid[0] in items) else (terpilih[-1] if terpilih and terpilih[-1] in items else items[0])
        cur_idx = items.index(cur_iid) if cur_iid in items else 0

        if mode_tampilan_nemo == "list":
            if ks in ('Up', 'Left'):
                new_idx = max(0, cur_idx - 1)
            elif ks in ('Down', 'Right'):
                new_idx = min(len(items) - 1, cur_idx + 1)
            elif ks == 'Home':
                new_idx = 0
            else:
                new_idx = len(items) - 1
        else:
            cols = max(1, nemo_cols_count[0])
            if ks == 'Left':
                new_idx = max(0, cur_idx - 1)
            elif ks == 'Right':
                new_idx = min(len(items) - 1, cur_idx + 1)
            elif ks == 'Up':
                new_idx = max(0, cur_idx - cols)
            elif ks == 'Down':
                new_idx = min(len(items) - 1, cur_idx + cols)
            elif ks == 'Home':
                new_idx = 0
            else:
                new_idx = len(items) - 1

        target_iid = items[new_idx]
        nemo_fokus_iid[0] = target_iid

        if event.state & 0x0001:  # Shift ditekan -> tambah seleksi
            tree.selection_add(target_iid)
        else:
            tree.selection_set(target_iid)

        try:
            tree.focus(target_iid)
            if mode_tampilan_nemo == "list":
                tree.see(target_iid)
            else:
                _pastikan_kartu_terlihat(target_iid)
        except Exception:
            pass

        seleksi_berubah()
        update_seleksi_nemo_cepat()
        return "break"


def _saat_tree_dipilih(event=None):
    terpilih = tree.selection()
    if terpilih:
        nemo_fokus_iid[0] = terpilih[-1]
    seleksi_berubah(event)
    update_seleksi_nemo_cepat()


def _on_tree_hover_motion(event):
    # Abaikan saat sedang menyeret (drag) batas kolom atau seleksi
    if event.state & 0x0100:
        _batal_tooltip_file(segera=True)
        return
    region = tree.identify_region(event.x, event.y)
    if region not in ("cell", "tree"):
        _batal_tooltip_file(segera=True)
        return
    iid = tree.identify_row(event.y)
    if not iid:
        _batal_tooltip_file(segera=True)
        return
    _jadwalkan_tooltip_file(iid, event.x_root, event.y_root)


tree.bind("<<TreeviewSelect>>", _saat_tree_dipilih)
tree.bind("<Double-1>", double_click_action)
tree.bind("<Key>", on_universal_keydown)
tree.bind("<Motion>", _on_tree_hover_motion, add="+")
tree.bind("<Leave>", lambda e: _batal_tooltip_file(segera=True), add="+")
tree.bind("<ButtonPress>", lambda e: _batal_tooltip_file(segera=True), add="+")
tree.bind("<Button-4>", lambda e: _batal_tooltip_file(segera=True), add="+")
tree.bind("<Button-5>", lambda e: _batal_tooltip_file(segera=True), add="+")
tree.bind("<MouseWheel>", lambda e: _batal_tooltip_file(segera=True), add="+")
nemo_canvas.bind("<Key>", on_universal_keydown)
app.bind("<Key>", on_universal_keydown)

menu_riwayat = tk.Menu(app, tearoff=0)
tree.bind("<Button-3>", _pilih_baris_klik_kanan)
tree.bind("<ButtonRelease-3>", klik_kanan_tree)

log_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
log_text = ctk.CTkTextbox(log_frame, font=ctk.CTkFont(family="Monospace", size=11), fg_color="#0d1117", text_color="#4af626")
log_text.pack(fill="both", expand=True, padx=4, pady=4)


def _auto_cek_update_appimage_startup():
    def _worker():
        try:
            info = cek_update_appimage()
        except Exception:
            info = {"status": "error"}
        def _ui():
            try:
                if not _APP_ALIVE[0]:
                    return
                if info.get("status") == "update_available":
                    _tampilkan_dialog_update_appimage(info)
                else:
                    try:
                        wdb_log.info("AppImage update check: %s", info.get("status"))
                    except Exception:
                        pass
            except Exception:
                pass
        _post_ui(_ui)
    threading.Thread(target=_worker, daemon=True).start()


def aksi_cek_update_appimage_manual():
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    def _worker():
        try:
            info = cek_update_appimage()
        except Exception as e:
            info = {"status": "error", "error": str(e)}
        def _ui():
            try:
                if not _APP_ALIVE[0]:
                    return
                st = info.get("status")
                if st == "update_available":
                    _tampilkan_dialog_update_appimage(info)
                elif st == "up_to_date":
                    messagebox.showinfo(
                        "Update AppImage",
                        ("AppImage sudah versi terbaru." if is_id else "AppImage is already up to date.")
                    )
                elif st == "rate_limited":
                    messagebox.showwarning(
                        "Update AppImage",
                        ("Terkena rate limit GitHub. Coba lagi nanti." if is_id else "GitHub rate limit hit. Try again later.")
                    )
                else:
                    messagebox.showerror(
                        "Update AppImage",
                        ("Gagal mengecek update: {}".format(info.get("error", "")) if is_id else "Failed to check update: {}".format(info.get("error", "")))
                    )
            except Exception:
                pass
        _post_ui(_ui)
    threading.Thread(target=_worker, daemon=True).start()


def _tampilkan_dialog_update_appimage(info):
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    top = ctk.CTkToplevel(app)
    top.title("Update AppImage" if not is_id else "Pembaruan AppImage")
    top.geometry("520x420")
    top.transient(app)
    try:
        top.grab_set()
    except Exception:
        pass

    frm = ctk.CTkFrame(top)
    frm.pack(fill="both", expand=True, padx=12, pady=12)

    versi_now = info.get("current_version", APP_VERSION)
    versi_new = info.get("latest_version", "")
    ctk.CTkLabel(frm, text=("Versi sekarang: {}  ->  Terbaru: {}".format(versi_now, versi_new) if is_id else "Current: {}  ->  Latest: {}".format(versi_now, versi_new)), font=ctk.CTkFont(size=13, weight="bold")).pack(anchor="w", pady=4)
    ukuran = info.get("asset_size", 0)
    try:
        ukuran_txt = "{:.1f} MB".format(ukuran / (1024*1024)) if ukuran else "-"
    except Exception:
        ukuran_txt = "-"
    ctk.CTkLabel(frm, text=("Ukuran file: {}".format(ukuran_txt) if is_id else "File size: {}".format(ukuran_txt))).pack(anchor="w", pady=2)

    txt = ctk.CTkTextbox(frm, height=160)
    txt.pack(fill="both", expand=True, pady=8)
    txt.insert("1.0", str(info.get("notes", "") or ""))
    txt.configure(state="disabled")

    progress = ctk.CTkProgressBar(frm)
    progress.pack(fill="x", pady=4)
    progress.set(0)
    status_lbl = ctk.CTkLabel(frm, text="")
    status_lbl.pack(anchor="w", pady=2)

    btn_frame = ctk.CTkFrame(frm, fg_color="transparent")
    btn_frame.pack(fill="x", pady=8)

    _downloading = [False]
    _cancel = [threading.Event()]

    def _set_status(t):
        try:
            status_lbl.configure(text=t)
        except Exception:
            pass

    def do_download(install_and_restart):
        if _downloading[0]:
            if not messagebox.askyesno("Update AppImage", "Ada unduhan aktif. Lanjutkan?" if is_id else "Download in progress. Continue?"):
                return
            _cancel[0].set()
        _downloading[0] = True
        _cancel[0] = threading.Event()
        ev = _cancel[0]

        def _worker():
            last_prog_t = [0.0]

            def prog(done, total):
                if not total or total <= 0:
                    return
                now_t = time.monotonic()
                if (now_t - last_prog_t[0]) < 0.1 and done < total:
                    return
                last_prog_t[0] = now_t
                ratio = min(1.0, done / total)
                _post_ui(lambda r=ratio: progress.set(r) if top.winfo_exists() else None)

            res = unduh_dan_pasang_appimage(info, progress_fn=prog, log_fn=lambda m: None, cancel_event=ev)

            def _ui():
                _downloading[0] = False
                try:
                    if not _APP_ALIVE[0]:
                        return
                    st = res.get("status")
                    if st == "installed":
                        _set_status("Selesai. Merestart..." if is_id else "Done. Restarting...")
                        relaunch = res.get("relaunch_path")
                        env = siapkan_env_relaunch_appimage()
                        try:
                            subprocess.Popen([relaunch], env=env, start_new_session=True, close_fds=True)
                        except Exception as e:
                            messagebox.showerror("Update AppImage", str(e))
                            return
                        saat_ditutup()
                    elif st == "downloaded_only":
                        _set_status("Tersimpan di Downloads." if is_id else "Saved to Downloads.")
                        messagebox.showinfo("Update AppImage", res.get("message", ""))
                    elif st != "cancelled":
                        _set_status(res.get("error", "Gagal."))
                        messagebox.showerror("Update AppImage", res.get("error", "Gagal."))
                except Exception:
                    pass

            _post_ui(_ui)
        threading.Thread(target=_worker, daemon=True).start()

    def on_update_restart():
        do_download(True)
    def on_download_only():
        do_download(False)
    def on_open_release():
        try:
            _buka_dengan_os(info.get("release_url", ""))
        except Exception:
            pass
    def on_later():
        try:
            top.destroy()
        except Exception:
            pass
    def on_cancel():
        try:
            _cancel[0].set()
        except Exception:
            pass

    ctk.CTkButton(btn_frame, text=("Update & Restart" if not is_id else "Perbarui & Restart"), command=on_update_restart).pack(side="left", padx=4)
    ctk.CTkButton(btn_frame, text=("Download to Downloads" if not is_id else "Unduh ke Downloads"), command=on_download_only).pack(side="left", padx=4)
    ctk.CTkButton(btn_frame, text=("Open Release Page" if not is_id else "Buka Halaman Rilis"), command=on_open_release).pack(side="left", padx=4)
    ctk.CTkButton(btn_frame, text=("Later" if not is_id else "Nanti"), command=on_later).pack(side="left", padx=4)
    ctk.CTkButton(btn_frame, text=("Cancel" if not is_id else "Batal"), command=on_cancel).pack(side="left", padx=4)


menubar = tk.Menu(app, bd=0, relief="flat", activeborderwidth=0)

menu_tasks = tk.Menu(menubar, tearoff=0)
menu_tasks.add_command(label="Add new download", command=menu_add_new)
menu_tasks.add_command(label="Add batch download from clipboard", command=menu_add_clipboard)
menu_tasks.add_separator()
menu_tasks.add_command(label="Switch to Indonesian / English", command=toggle_bahasa)
menu_tasks.add_separator()
menu_tasks.add_command(label="🔄 Build, Install & Restart WDB", command=aksi_update_dan_restart_wdb, state="disabled")
menu_tasks.add_command(label="📂 Set Source Code Folder...", command=atur_folder_sumber_wdb)
menu_tasks.add_command(label="⬆️ Update yt-dlp Engine", command=aksi_update_ytdlp)
menu_tasks.add_separator()
menu_tasks.add_checkbutton(label="Auto-Check AppImage Updates" if False else ("Cek Update AppImage Otomatis" if False else "Auto-Check AppImage Updates / Cek Update AppImage Otomatis"), variable=var_auto_check_app_update, command=simpan_sesi)
menu_tasks.add_command(label="Check for AppImage Update... / Cek Update AppImage...", command=aksi_cek_update_appimage_manual)
menu_tasks.add_separator()
menu_tasks.add_command(label="Exit", command=saat_ditutup)
menubar.add_cascade(label="Tasks", menu=menu_tasks)

menu_file = tk.Menu(menubar, tearoff=0)
menu_file.add_command(label="Start/Resume Download", command=aksi_pause_resume)
menu_file.add_command(label="Stop Download", command=batal_terpilih)
menu_file.add_command(label="Stop All", command=hentikan_semua)
menu_file.add_separator()
menu_file.add_command(label="Remove from List", command=hapus_terpilih_toolbar)
menu_file.add_command(label="Delete from Disk", command=hapus_terpilih_dari_disk)
menu_file.add_command(label="Remove All Completed", command=bersih_riwayat)
menu_file.add_command(label="Redownload", command=lambda: restart_task(tree.selection()[0] if tree.selection() else None))
menu_file.add_separator()
menu_file.add_command(label="Open / Open Folder", command=lambda: buka_folder_file(None))
menu_file.add_command(label="Properties", command=lambda: tampilkan_properties(tree.selection()[0] if tree.selection() else None))
menubar.add_cascade(label="File", menu=menu_file)

menu_view = tk.Menu(menubar, tearoff=0)
menu_view.add_command(label="⊞ Icon View (Nemo Style)", command=lambda: ubah_mode_tampilan_nemo("icon"))
menu_view.add_command(label="☰ List View (Detailed Table)", command=lambda: ubah_mode_tampilan_nemo("list"))
menu_view.add_command(label="☷ Compact View (Nemo Style)", command=lambda: ubah_mode_tampilan_nemo("compact"))
menu_view.add_separator()
menu_view.add_command(label="Show / Hide Categories Sidebar", command=toggle_sidebar)
menu_view.add_command(label="Switch Queue Table / Terminal Log", command=toggle_terminal_view)
menu_view.add_separator()
menu_view.add_checkbutton(label="Enable System Tray (Smart Mode)", variable=var_enable_tray, command=simpan_sesi)
menu_view.add_checkbutton(label="Auto-Start in System Tray on Boot", variable=var_autostart, command=toggle_autostart)
menu_view.add_separator()

menu_notif = tk.Menu(menu_view, tearoff=0)
menu_notif.add_checkbutton(label="Enable Finish Notification", variable=var_notif_done, command=simpan_sesi)
menu_notif.add_separator()
menu_notif.add_radiobutton(label="↖ Top Left", variable=var_notif_pos, value="top_left", command=lambda: _ubah_posisi_notifikasi("top_left"))
menu_notif.add_radiobutton(label="↗ Top Right", variable=var_notif_pos, value="top_right", command=lambda: _ubah_posisi_notifikasi("top_right"))
menu_notif.add_radiobutton(label="↙ Bottom Left", variable=var_notif_pos, value="bottom_left", command=lambda: _ubah_posisi_notifikasi("bottom_left"))
menu_notif.add_radiobutton(label="↘ Bottom Right", variable=var_notif_pos, value="bottom_right", command=lambda: _ubah_posisi_notifikasi("bottom_right"))
menu_notif.add_separator()
menu_notif.add_command(label="🔔 Test Notification", command=uji_notifikasi_toast)
menu_view.add_cascade(label="Finish Notification", menu=menu_notif)

menubar.add_cascade(label="View", menu=menu_view)

def toggle_insecure_tls():
    """Mengaktifkan/menonaktifkan bypass SSL dengan konfirmasi peringatan keamanan"""
    is_id = (var_bahasa.get() == "Bahasa Indonesia")
    if var_insecure_tls.get():
        ok = konfirmasi_wdb(
            "Peringatan Keamanan TLS" if is_id else "TLS Security Warning",
            (
                "Menonaktifkan verifikasi sertifikat SSL/TLS membuat unduhan rentan terhadap serangan Man-in-the-Middle (MITM).\n\n"
                "Aktifkan opsi ini hanya sementara untuk server tepercaya yang sertifikatnya bermasalah. Lanjutkan?"
            ) if is_id else (
                "Disabling SSL/TLS certificate verification makes downloads vulnerable to Man-in-the-Middle (MITM) attacks.\n\n"
                "Enable this only temporarily for trusted servers with certificate issues. Continue?"
            ),
            teks_ok="Aktifkan (Tidak Aman)" if is_id else "Enable (Insecure)",
            warna_ok="#d35400",
            hover_ok="#a04000"
        )
        if not ok:
            var_insecure_tls.set(False)
            return
    simpan_sesi()


def buka_folder_log():
    """Membuka direktori log WDB (~/.local/state/wdb-downloader)"""
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        _buka_dengan_os(LOG_DIR)
    except Exception as e:
        wdb_log.warning("Gagal membuka folder log: %s", e)


menu_dl = tk.Menu(menubar, tearoff=0)
menu_dl.add_command(label="Options", command=aksi_toggle_ui)
menu_dl.add_command(label="Speed Limiter", command=menu_speed_limiter)
menu_dl.add_separator()
menu_dl.add_checkbutton(label="Auto Category Folder (~/Downloads)", variable=var_auto_kategori, command=simpan_sesi)
menu_dl.add_checkbutton(label="Allow Insecure TLS (Skip SSL Check)", variable=var_insecure_tls, command=toggle_insecure_tls)
menu_dl.add_separator()
menu_dl.add_command(label="📄 Open Log Folder", command=buka_folder_log)
menubar.add_cascade(label="Downloads", menu=menu_dl)

app.config(menu=menubar)

muat_sesi()


def rapikan_urutan_riwayat_awal():
    try:
        items_with_date = []
        for iid in all_tree_items:
            if not tree.exists(iid):
                continue
            vals = list(tree.item(iid, "values"))
            vals[0] = beri_ikon_nama(vals[0])
            tree.item(iid, values=vals)
            tgl_str = vals[5] if len(vals) > 5 else ""
            items_with_date.append((tgl_str, iid))
        items_with_date.sort(key=lambda x: x[0], reverse=True)
        all_tree_items.clear()
        for idx, (_, iid) in enumerate(items_with_date):
            tree.move(iid, "", idx)
            all_tree_items.append(iid)
        sorot_tombol_kategori("All")
        perbarui_zebra_dan_status()
        app.after(80, _seimbangkan_kolom_tree)
    except Exception:
        pass


def _baca_signature_warna_tema():
    """Nama tema + icon + font + mode warna sistem (terang/gelap)."""
    return tuple(_baca_signature_tema_cepat()) + (_baca_mode_warna_sistem(),)


_sig_tema_terakhir = [_cached_theme_sig[0]]
_sedang_reload_tema = [False]
_tema_perlu_refresh = [False]
_pantau_tema_siap = [False]


def _segarkan_seluruh_tema_dan_ikon_ui():
    """Menerapkan warna tema, font, dan ikon sistem Linux secara langsung ke seluruh widget aktif"""
    global SYS_FONT
    SYS_FONT = SYS_THEME["font_family"]
    var_tema.set(SYS_THEME["is_dark"])

    app.configure(fg_color=_warna_kerangka("app"))
    toolbar_frame.configure(fg_color=_warna_kerangka("toolbar"), border_color=_warna_kerangka("border"))
    statusbar_frame.configure(fg_color=_warna_kerangka("status"), border_color=_warna_kerangka("border"))
    quick_bar.configure(fg_color=_warna_kerangka("quick"), border_color=_warna_kerangka("border"))
    setting_frame.configure(fg_color=_warna_kerangka("quick"), border_color=_warna_kerangka("border"))
    sidebar.configure(fg_color=_warna_kerangka("sidebar"), border_color=_warna_kerangka("border"))
    cat_header.configure(fg_color=_warna_kerangka("cat_header"))
    main_frame.configure(fg_color=_warna_kerangka("main"), border_color=_warna_kerangka("border"))
    nemo_view_box.configure(fg_color=_warna_kerangka("viewbox"), border_color=_warna_kerangka("border"))
    lbl_type.configure(fg_color=SYS_THEME["border"])
    try:
        _warna_quick = _warna_kerangka("tombol")
        for _bq in (btn_loc_drop_quick, btn_browse_quick):
            _bq.configure(
                fg_color=_warna_quick,
                hover_color=_warna_kerangka("border"),
                text_color=("#1f2328", SYS_THEME["fg_text"]),
            )
        for _bl in (lbl_status_left, lbl_status_center, lbl_status_right):
            _bl.configure(text_color=("#57606a", SYS_THEME["fg_muted"]))
    except Exception:
        pass
    for sp in (sep_tb_1, sep_tb_2, sep_tb_3):
        sp.configure(bg=SYS_THEME["border"])

    btn_unduh.configure(
        fg_color=SYS_THEME["accent"], hover_color=SYS_THEME["accent_hover"],
        text_color=SYS_THEME["accent_fg"], font=ctk.CTkFont(family=SYS_FONT, size=12, weight="bold")
    )

    for b in _toolbar_buttons_meta:
        if b is btn_pause:
            _set_ikon_btn_pause(getattr(btn_pause, "_pause_mode", "play"))
        elif b is btn_tb_term:
            k_t = "tb_queue" if mode_terminal_aktif else "tb_term"
            ico_t = ambil_ikon_warna(k_t, SYS_THEME["accent_fg"]) if mode_terminal_aktif else ambil_ikon_kunci(k_t, "ctk")
            b.configure(image=ico_t, text="" if ico_t else ("📋" if mode_terminal_aktif else "🖥"))
        else:
            ico_b = ambil_ikon_kunci(b._key_ico, "ctk")
            b.configure(image=ico_b, text="" if ico_b else b._ikon_fb, hover_color=("#c8d0d8", SYS_THEME["bg_card"]))

    for vk, vb, fb_v in (("view_icon", btn_view_icon, "⊞"), ("view_list", btn_view_list, "☰"), ("view_compact", btn_view_compact, "☷")):
        iv = ambil_ikon_kunci(vk, "ctk")
        vb.configure(image=iv, text="" if iv else fb_v, hover_color=("#b8c0c8", SYS_THEME["bg_card"]))

    for sb in _sidebar_buttons_meta:
        ico_s = ambil_ikon_kunci(sb._key_ico, "ctk")
        sb.configure(image=ico_s, hover_color=("#d0d7de", SYS_THEME["bg_card"]), font=ctk.CTkFont(family=SYS_FONT, size=12))

    # Reset cache mode kartu Nemo agar ikon & font diperbarui
    for slot in nemo_cards_pool:
        slot["mode"] = None
        slot["dark"] = None

    ubah_tema()
    # Perbarui tema seluruh dialog Download Confirmation di pool & yang sedang aktif.
    for _inst in list(getattr(_confirm_dialog_pool, "_pool", [])):
        if isinstance(_inst, dict):
            _terapkan_tema_confirm_popup(_inst.get("popup"), _inst.get("vars"))
    for _ent in list(_dialog_konfirmasi_registry.daftar_aktif()):
        _terapkan_tema_confirm_popup(_ent.get("popup"), _ent.get("vars"))
    _terapkan_tema_properties_popup()
    _terapkan_tema_toast_notif()
    _terapkan_tema_input_dialog()
    _terapkan_tema_confirm_dialog()
    _terapkan_tema_autocomplete()
    for p_slot in list(progress_popups.values()) + list(preloaded_progress_pool):
        _terapkan_tema_progress_slot(p_slot)
    ubah_mode_tampilan_nemo(mode_tampilan_nemo, render=False)
    terapkan_ui_settings()
    ganti_bahasa(var_bahasa.get())
    perbarui_zebra_dan_status()
    _terapkan_status_tombol_update()
    if _pantau_tema_siap[0]:
        try:
            simpan_sesi()
        except Exception:
            pass


_WATCHER_SCRIPT = '''
import os
import sys
try:
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    _nama_skema = [
        "org.cinnamon.desktop.interface",
        "org.gnome.desktop.interface",
        "org.mate.interface",
    ]
    _kunci = (
        "gtk-theme", "icon-theme", "font-name",
        "color-scheme", "gtk-application-prefer-dark-theme",
    )
    _pegang = []
    for _nama in _nama_skema:
        try:
            _skema = Gio.SettingsSchemaSource.get_default().lookup(_nama, True)
            if _skema is None:
                continue
            _st = Gio.Settings.new_full(_skema, None, None)
            for _k in _kunci:
                if _k in _skema.list_keys():
                    _st.connect("changed::" + _k, lambda *a: print("1", flush=True))
            _pegang.append(_st)
        except Exception:
            pass
    try:
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
        _gs = Gtk.Settings.get_default()
        if _gs:
            for _p in (
                "gtk-theme-name", "gtk-icon-theme-name",
                "gtk-font-name", "gtk-application-prefer-dark-theme",
            ):
                _gs.connect("notify::" + _p, lambda *a: print("1", flush=True))
    except Exception:
        pass
    _loop = GLib.MainLoop()
    _ppid_awal = os.getppid()

    def _cek_induk():
        try:
            # Orphan bisa diadopsi systemd --user (bukan PID 1), jadi bandingkan
            # dengan induk asli, bukan dengan angka 1.
            if os.getppid() != _ppid_awal:
                _loop.quit()
                return False
        except Exception:
            pass
        return True

    GLib.timeout_add_seconds(15, _cek_induk)
    print("READY", flush=True)
    _loop.run()
except Exception:
    print("ERR", flush=True)
'''

_pemantau_tema_proc = [None]
_pemantau_tema_aktif = [False]
_tema_sinyal_terakhir = [0.0]
_tema_debounce_aktif = [False]
_tema_perlu_deteksi = [False]
_tick_pantau_tema = [0]


def _periksa_tema_sekarang():
    """Deteksi tema di thread latar; hasilnya diterapkan oleh tick Tk."""
    if _sedang_reload_tema[0]:
        _tema_perlu_deteksi[0] = True
        return
    _sedang_reload_tema[0] = True
    try:
        for _ in range(3):
            sig_baru = _baca_signature_warna_tema()
            if sig_baru[:3] == ("", "", "") and not _tema_perlu_deteksi[0]:
                return
            if sig_baru == _sig_tema_terakhir[0] and not _tema_perlu_deteksi[0]:
                return
            _tema_perlu_deteksi[0] = False
            global SYS_THEME
            SYS_THEME = deteksi_tema_sistem_linux()
            sig_akhir = _baca_signature_warna_tema()
            _sig_tema_terakhir[0] = sig_akhir
            if sig_akhir and sig_akhir != sig_baru:
                _tema_perlu_deteksi[0] = True
            _tema_perlu_refresh[0] = True
            if not _tema_perlu_deteksi[0]:
                return
    except Exception:
        pass
    finally:
        _sedang_reload_tema[0] = False


def _sinyal_tema_berubah():
    """Dipanggil dari thread watcher; debounce agar satu perubahan tidak
    memicu beberapa kali render/kedip."""
    _tema_sinyal_terakhir[0] = time.monotonic()
    if _tema_debounce_aktif[0]:
        return
    _tema_debounce_aktif[0] = True

    def _tunggu_sinyal():
        try:
            while True:
                sisa = 0.16 - (time.monotonic() - _tema_sinyal_terakhir[0])
                if sisa <= 0:
                    break
                time.sleep(min(sisa, 0.04))
        finally:
            _tema_debounce_aktif[0] = False
        try:
            _periksa_tema_sekarang()
        except Exception:
            pass

    threading.Thread(target=_tunggu_sinyal, daemon=True).start()


def _mulai_pemantau_tema_instan():
    """Watcher GSettings/GTK persisten: perubahan tema langsung terdeteksi,
    tanpa menunggu polling 1.8 detik."""
    if IS_WINDOWS or _pemantau_tema_proc[0] is not None:
        return

    def _jalan():
        sys_py = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable
        try:
            proses = subprocess.Popen(
                [sys_py, "-c", _WATCHER_SCRIPT],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, bufsize=1, env=_clean_host_env(),
            )
        except Exception:
            return
        _pemantau_tema_proc[0] = proses
        try:
            for baris in proses.stdout:
                baris = baris.strip()
                if baris == "READY":
                    _pemantau_tema_aktif[0] = True
                elif baris == "1":
                    _sinyal_tema_berubah()
        except Exception:
            pass
        finally:
            _pemantau_tema_aktif[0] = False
            _pemantau_tema_proc[0] = None
            try:
                proses.terminate()
            except Exception:
                pass

    threading.Thread(target=_jalan, daemon=True).start()


def _hentikan_pemantau_tema():
    _pemantau_tema_aktif[0] = False
    proses = _pemantau_tema_proc[0]
    _pemantau_tema_proc[0] = None
    if proses:
        try:
            proses.terminate()
        except Exception:
            pass


def _pantau_tema_sistem_berkala():
    """Tick ringan di thread Tk: terapkan hasil deteksi, plus fallback polling
    bila watcher instan tidak tersedia/mati."""
    if IS_WINDOWS:
        return

    if _tema_perlu_refresh[0] and not _sedang_reload_tema[0]:
        _tema_perlu_refresh[0] = False
        try:
            _segarkan_seluruh_tema_dan_ikon_ui()
        except Exception:
            pass

    _tick_pantau_tema[0] += 1
    if not _pemantau_tema_aktif[0] and _tick_pantau_tema[0] % 20 == 0:
        threading.Thread(target=_periksa_tema_sekarang, daemon=True).start()

    app.after(120, _pantau_tema_sistem_berkala)


def _panaskan_ikon_file_nemo():
    """Pre-decode 12 ikon berkas (24px & 40px) ke cache RAM agar Icon/Compact View pertama langsung instan"""
    for prefix in ("file_vid", "file_mus", "file_cmp", "file_doc", "file_pic", "file_gen"):
        ambil_ikon_kunci(f"{prefix}_24", mode="tk")
        ambil_ikon_kunci(f"{prefix}_40", mode="tk")


def _panaskan_semua_jendela_di_ram():
    """Merender 2 jendela utama (Confirmation & Progress) di RAM dulu, lalu jendela sekunder saat idle."""
    _jalankan_warmup_bertahap([
        init_preloaded_popup,
        init_preloaded_progress_pool,
        init_preloaded_toast_notif,
        init_preloaded_input_dialog,
        init_preloaded_confirm_dialog,
        init_preloaded_properties,
    ], jeda_ms=220, wajib_awal=2)


_layout_tier_terakhir = ["wide"]
_resize_debounce_job = [None]


def _terapkan_layout_responsif():
    """Menyesuaikan toolbar, Quick Bar, panel Options, & sidebar secara mulus saat window tiling/resize"""
    _resize_debounce_job[0] = None
    try:
        if not app.winfo_exists() or app.state() == "withdrawn":
            return
        w = app.winfo_width()
        if w < 100:
            return

        tier = "wide" if w >= 820 else ("medium" if w >= 580 else "narrow")
        if tier != _layout_tier_terakhir[0]:
            _layout_tier_terakhir[0] = tier

            # 1. Padatkan toolbar & tombol view Nemo agar semua ikon tetap muat tanpa terpotong
            tb_w = 50 if tier == "wide" else (36 if tier == "medium" else 30)
            tb_px = 3 if tier == "wide" else (1 if tier == "medium" else 0)
            for b in _toolbar_buttons_meta:
                b.configure(width=tb_w)
                b.pack_configure(padx=tb_px)

            sep_px = 4 if tier == "wide" else (2 if tier == "medium" else 1)
            for sp in (sep_tb_1, sep_tb_2, sep_tb_3):
                sp.pack_configure(padx=sep_px)

            vw = 42 if tier == "wide" else (32 if tier == "medium" else 28)
            for vb in (btn_view_icon, btn_view_list, btn_view_compact):
                vb.configure(width=vw)

            # 2. Quick Bar: 1 baris (lebar) <-> 2 baris rapi (tiled)
            _susun_quick_bar(tier)

            # 3. Panel Opsi Lanjutan: persempit dropdown saat tiled agar tidak terpotong
            if tier == "wide":
                combo_format.configure(width=260)
                combo_codec.configure(width=180)
                combo_browser.configure(width=150)
                entry_ref.configure(width=220)
            elif tier == "medium":
                combo_format.configure(width=175)
                combo_codec.configure(width=130)
                combo_browser.configure(width=110)
                entry_ref.configure(width=140)
            else:
                combo_format.configure(width=130)
                combo_codec.configure(width=100)
                combo_browser.configure(width=92)
                entry_ref.configure(width=95)

        # 4. Auto-lipat sidebar saat tiled sempit (<740px), lalu kembalikan saat dilebarkan lagi
        if w < 740:
            if var_show_sidebar.get():
                sidebar.pack_forget()
                var_show_sidebar.set(False)
                _sidebar_auto_hidden[0] = True
        else:
            if _sidebar_auto_hidden[0] and _sidebar_user_pref[0] and not var_show_sidebar.get():
                sidebar.pack(side="left", fill="y", padx=(0, 8), before=main_frame)
                var_show_sidebar.set(True)
                _sidebar_auto_hidden[0] = False

        perbarui_zebra_dan_status()
        _seimbangkan_kolom_tree()
    except Exception:
        pass


def _on_app_configure(event):
    if event.widget is not app:
        return
    if _resize_debounce_job[0]:
        try:
            app.after_cancel(_resize_debounce_job[0])
        except Exception:
            pass
    _resize_debounce_job[0] = app.after(45, _terapkan_layout_responsif)


app.bind("<Configure>", _on_app_configure, add="+")

sorot_tombol_kategori("All")
perbarui_zebra_dan_status()
_panaskan_ikon_file_nemo()
_pantau_tema_siap[0] = True

if "--tray" not in sys.argv:
    app.update_idletasks()
    if not IS_WAYLAND and not IS_WINDOWS:
        try:
            app.attributes("-alpha", 0.0)
        except Exception:
            pass
        app.deiconify()
        app.update()
        try:
            app.attributes("-alpha", 1.0)
        except Exception:
            pass
    else:
        app.deiconify()

app.after(50, _seimbangkan_kolom_tree)
app.after(220, _panaskan_semua_jendela_di_ram)
if not IS_WINDOWS:
    app.after(900, lambda: threading.Thread(target=_periksa_tema_sekarang, daemon=True).start())
if not IS_APPIMAGE and not IS_WINDOWS:
    app.after(1500, lambda: _cek_perubahan_kode_async(ulang=True))
else:
    if IS_APPIMAGE:
        try:
            btn_tb_update.configure(state="normal")
        except Exception:
            pass
        if var_auto_check_app_update.get():
            app.after(3000, _auto_cek_update_appimage_startup)
    else:
        try:
            btn_tb_update.pack_forget()
            menu_tasks.entryconfig(5, state="disabled")
            menu_tasks.entryconfig(6, state="disabled")
        except Exception:
            pass
_mulai_pemantau_tema_instan()
app.after(200, _pantau_tema_sistem_berkala)

app.mainloop()
