import os
import sys
import json
import shutil
import socket
import secrets
import subprocess
import threading
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import fcntl
except ImportError:  # Windows tidak punya fcntl
    fcntl = None

from wdb_engine import (
    CONFIG_DIR, CONFIG_FILE, HISTORY_FILE, IS_WINDOWS,
    get_asset_path, set_identitas_browser, wdb_log
)

LOCK_FILE = os.path.join(CONFIG_DIR, "wdb.lock")
SESSION_TOKEN_FILE = os.path.join(CONFIG_DIR, "session.token")

tray_proc = None
_instance_lock_fp = None
_win_mutex_handle = None
_tray_icon = None
_session_token = secrets.token_urlsafe(24)


def _baca_token_sesi_aktif():
    try:
        if os.path.isfile(SESSION_TOKEN_FILE):
            with open(SESSION_TOKEN_FILE, "r", encoding="utf-8") as f:
                return f.read().strip()
    except Exception:
        pass
    return ""


def _simpan_token_sesi():
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp_p = SESSION_TOKEN_FILE + ".tmp"
    with open(tmp_p, "w", encoding="utf-8") as f:
        f.write(_session_token)
    try:
        os.chmod(tmp_p, 0o600)
    except Exception:
        pass
    os.replace(tmp_p, SESSION_TOKEN_FILE)


def _panggil_focus_instansi_lama():
    try:
        print("\n[WDB PRO] Sedang memanggil jendela aktif dari latar belakang...")
    except Exception:
        pass
    tok = _baca_token_sesi_aktif()
    hdrs = {"X-WDB-Token": tok} if tok else {}
    try:
        req = urllib.request.Request("http://127.0.0.1:6868/focus", headers=hdrs)
        urllib.request.urlopen(req, timeout=2)
    except Exception:
        pass


def _kunci_instansi_windows():
    """Mutex bernama milik sesi pengguna; otomatis dilepas Windows saat proses berakhir."""
    global _win_mutex_handle
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = k32.CreateMutexW(None, False, "Local\\WDBDownloaderSingleton")
    err = ctypes.get_last_error()
    if not handle:
        return False
    if err == 183:  # ERROR_ALREADY_EXISTS
        k32.CloseHandle(handle)
        return False
    _win_mutex_handle = handle
    return True


def cek_instansi_tunggal():
    """Mengunci instans tunggal (flock di Linux, mutex di Windows) & memfokuskan jendela lama jika sudah jalan"""
    global _instance_lock_fp
    os.makedirs(CONFIG_DIR, exist_ok=True)

    fp = None
    if IS_WINDOWS:
        if not _kunci_instansi_windows():
            _panggil_focus_instansi_lama()
            sys.exit(0)
    else:
        fp = open(LOCK_FILE, "a+", encoding="utf-8")
        try:
            fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fp.close()
            _panggil_focus_instansi_lama()
            sys.exit(0)

    # Pengaman transisi jika masih ada instansi versi lama yang mendengar di port 6868 tanpa lock file
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s_chk:
            s_chk.settimeout(0.3)
            if s_chk.connect_ex(('127.0.0.1', 6868)) == 0:
                if fp:
                    fp.close()
                _panggil_focus_instansi_lama()
                sys.exit(0)
    except Exception:
        pass

    _instance_lock_fp = fp
    try:
        if fp:
            fp.seek(0)
            fp.truncate()
            fp.write(str(os.getpid()))
            fp.flush()
        else:
            with open(LOCK_FILE, "w", encoding="utf-8") as f_lock:
                f_lock.write(str(os.getpid()))
    except Exception:
        pass

    try:
        _simpan_token_sesi()
    except Exception as e:
        wdb_log.warning("Gagal menyimpan session.token: %s", e)


def muat_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            wdb_log.warning("Gagal memuat config.json (pakai default): %s", e)
    return {}


def _tulis_json_atomik(path_file, payload, mode=None):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp_path = f"{path_file}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    if mode is not None:
        try:
            os.chmod(tmp_path, mode)
        except OSError as e:
            wdb_log.warning("Gagal mengatur izin file %s: %s", tmp_path, e)
    os.replace(tmp_path, path_file)


def simpan_config(data):
    try:
        _tulis_json_atomik(CONFIG_FILE, data)
    except Exception as e:
        wdb_log.warning("Gagal menyimpan config.json: %s", e)


def muat_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            wdb_log.warning("Gagal memuat history.json: %s", e)
    return []


def simpan_history(riwayat_baru):
    try:
        _tulis_json_atomik(HISTORY_FILE, riwayat_baru, mode=0o600)
    except Exception as e:
        wdb_log.warning("Gagal menyimpan history.json: %s", e)


def matikan_agen_tray():
    global tray_proc, _tray_icon
    if _tray_icon is not None:
        try:
            _tray_icon.stop()
        except Exception:
            pass
        _tray_icon = None
    if tray_proc:
        try:
            if tray_proc.poll() is None:
                tray_proc.terminate()
            try:
                tray_proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                try:
                    tray_proc.kill()
                    tray_proc.wait(timeout=1.0)
                except Exception:
                    pass
        except Exception:
            pass
    tray_proc = None


def jalankan_agen_tray():
    global tray_proc, _tray_icon
    if IS_WINDOWS:
        if _tray_icon is not None:
            return True
        try:
            import pystray
            from PIL import Image

            src_icon = get_asset_path("icon.png")
            if not os.path.isfile(src_icon):
                src_icon = os.path.join(CONFIG_DIR, "icon.png")

            def panggil_wdb_windows(endpoint):
                try:
                    req = urllib.request.Request(
                        f"http://127.0.0.1:6868/{endpoint}",
                        headers={"X-WDB-Token": _session_token}
                    )
                    urllib.request.urlopen(req, timeout=2)
                except Exception:
                    pass

            def on_show(icon, item):
                panggil_wdb_windows("focus")

            def on_quit(icon, item):
                panggil_wdb_windows("quit")
                icon.stop()

            with Image.open(src_icon) as img_src:
                image = img_src.convert("RGBA").copy()
            menu = pystray.Menu(
                pystray.MenuItem("Buka WDB Pro", on_show, default=True),
                pystray.MenuItem("Keluar Total", on_quit)
            )
            icon = pystray.Icon("wdb_tray", image, "WDB Download Manager Pro", menu)
            icon.run_detached()
            _tray_icon = icon
            return True
        except Exception as e:
            wdb_log.warning("Gagal menjalankan system tray Windows: %s", e)
            _tray_icon = None
            return False

    if tray_proc and tray_proc.poll() is None:
        return True

    os.makedirs(CONFIG_DIR, exist_ok=True)
    tray_script = os.path.join(CONFIG_DIR, "wdb_tray_agent.py")

    src_icon = get_asset_path("icon.png")
    icon_path = os.path.join(CONFIG_DIR, "icon.png")
    try:
        if os.path.exists(src_icon):
            shutil.copyfile(src_icon, icon_path)
        elif os.path.exists("/usr/share/pixmaps/wdb-downloader.png"):
            icon_path = "/usr/share/pixmaps/wdb-downloader.png"
    except Exception:
        icon_path = src_icon

    kode_agen = f"""
import os
import sys
import urllib.request

ICON_PATH = {repr(icon_path)}
SESSION_TOKEN = {repr(_session_token)}

def panggil_wdb(endpoint):
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:6868/{{endpoint}}",
            headers={{"X-WDB-Token": SESSION_TOKEN}}
        )
        urllib.request.urlopen(req, timeout=2)
    except Exception:
        pass

def coba_qt():
    try:
        from PyQt6.QtWidgets import QApplication, QSystemTrayIcon, QMenu
        from PyQt6.QtGui import QIcon, QAction
        is_qt6 = True
    except ImportError:
        from PyQt5.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QAction
        from PyQt5.QtGui import QIcon
        is_qt6 = False

    app_qt = QApplication(sys.argv)
    if not QSystemTrayIcon.isSystemTrayAvailable():
        raise RuntimeError("System tray belum siap")
        
    tray = QSystemTrayIcon(QIcon(ICON_PATH), app_qt)
    tray.setToolTip("WDB Download Manager Pro")
    menu = QMenu()
    
    act_show = QAction("Buka WDB Pro", menu)
    act_quit = QAction("Keluar Total", menu)
    
    def buka():
        panggil_wdb("focus")
        app_qt.quit()
        
    def keluar():
        panggil_wdb("quit")
        app_qt.quit()
        
    act_show.triggered.connect(buka)
    act_quit.triggered.connect(keluar)
    menu.addAction(act_show)
    menu.addSeparator()
    menu.addAction(act_quit)
    tray.setContextMenu(menu)
    
    def saat_diklik(reason):
        trigger_val = QSystemTrayIcon.ActivationReason.Trigger if is_qt6 else QSystemTrayIcon.Trigger
        double_val = QSystemTrayIcon.ActivationReason.DoubleClick if is_qt6 else QSystemTrayIcon.DoubleClick
        if reason in (trigger_val, double_val):
            buka()
            
    tray.activated.connect(saat_diklik)
    tray.show()
    sys.exit(app_qt.exec() if is_qt6 else app_qt.exec_())

def coba_gtk():
    import gi
    gi.require_version('Gtk', '3.0')
    from gi.repository import Gtk

    de = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    
    def buka(*args):
        panggil_wdb("focus")
        Gtk.main_quit()
        
    def keluar(*args):
        panggil_wdb("quit")
        Gtk.main_quit()

    menu = Gtk.Menu()
    item_show = Gtk.MenuItem(label="Buka WDB Pro")
    item_show.connect("activate", buka)
    menu.append(item_show)
    menu.append(Gtk.SeparatorMenuItem())
    item_quit = Gtk.MenuItem(label="Keluar Total")
    item_quit.connect("activate", keluar)
    menu.append(item_quit)
    menu.show_all()

    is_wayland = (
        os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
        or bool(os.environ.get("WAYLAND_DISPLAY"))
    )
    if not is_wayland and ("XFCE" in de or "CINNAMON" in de or "MATE" in de or "LXDE" in de):
        status_icon = Gtk.StatusIcon()
        status_icon.set_from_file(ICON_PATH)
        status_icon.set_tooltip_text("WDB Download Manager Pro")
        status_icon.connect("activate", buka)
        status_icon.connect("popup-menu", lambda icon, btn, time: menu.popup(None, None, Gtk.StatusIcon.position_menu, icon, btn, time))
        status_icon.set_visible(True)
        Gtk.main()
        sys.exit(0)

    try:
        gi.require_version('AyatanaAppIndicator3', '0.1')
        from gi.repository import AyatanaAppIndicator3 as AppIndicator
    except ValueError:
        gi.require_version('AppIndicator3', '0.1')
        from gi.repository import AppIndicator3 as AppIndicator

    ind = AppIndicator.Indicator.new("wdb-downloader-pro", ICON_PATH, AppIndicator.IndicatorCategory.APPLICATION_STATUS)
    ind.set_status(AppIndicator.IndicatorStatus.ACTIVE)
    ind.set_menu(menu)
    Gtk.main()
    sys.exit(0)

def coba_pystray():
    import pystray
    from PIL import Image
    def on_show(icon, item):
        panggil_wdb("focus")
        icon.stop()
    def on_quit(icon, item):
        panggil_wdb("quit")
        icon.stop()
    image = Image.open(ICON_PATH)
    menu = pystray.Menu(
        pystray.MenuItem("Buka WDB Pro", on_show, default=True),
        pystray.MenuItem("Keluar Total", on_quit)
    )
    icon = pystray.Icon("wdb_tray", image, "WDB Download Manager Pro", menu)
    icon.run()

if __name__ == "__main__":
    for mesin in (coba_qt, coba_gtk, coba_pystray):
        try:
            mesin()
            break
        except SystemExit:
            break
        except Exception:
            continue
    else:
        panggil_wdb("focus")
        sys.exit(1)
"""
    with open(tray_script, "w", encoding="utf-8") as f:
        f.write(kode_agen.strip())
    try:
        os.chmod(tray_script, 0o600)
    except Exception:
        pass

    clean_env = os.environ.copy()
    if "LD_LIBRARY_PATH_ORIG" in clean_env:
        clean_env["LD_LIBRARY_PATH"] = clean_env["LD_LIBRARY_PATH_ORIG"]
    else:
        clean_env.pop("LD_LIBRARY_PATH", None)
    clean_env.pop("PYTHONPATH", None)
    clean_env.pop("PYTHONHOME", None)

    host_py = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else shutil.which("python3")
    if host_py:
        try:
            tray_proc = subprocess.Popen(
                [host_py, tray_script],
                env=clean_env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as e:
            wdb_log.warning("Gagal menjalankan agen system tray: %s", e)
            tray_proc = None
    return tray_proc is not None


def ekstrak_hints_ekstensi(data, ua_hdr="", origin_hdr=""):
    """Ekstrak hint non-sensitif dari payload ekstensi; prioritaskan field eksplisit.

    Tidak pernah membaca/mencatat nilai cookie mentah. Hanya boolean flag dan
    nama browser standar yang diteruskan.
    """
    hints = {}
    if isinstance(data, dict):
        if isinstance(data.get('hints'), dict):
            hints.update(data.get('hints'))
        for k in ('browser_hint', 'has_cf_cookie', 'has_session_cookie', 'cookie_names'):
            if k in data:
                hints[k] = data.get(k)

    # buang field sensitif (cookie mentah) jika ada
    for bad in ('cookies', 'cookie', 'Cookie', 'authorization', 'Authorization', 'raw_cookie', 'rawCookie'):
        hints.pop(bad, None)
        if isinstance(data, dict):
            data.pop(bad, None)

    # browser_hint standar: prioritaskan eksplisit dari payload
    _STD_BROWSER = {"brave", "chrome", "chromium", "firefox", "edge", "opera", "vivaldi"}
    bh = ""
    if isinstance(hints.get('browser_hint'), str) and hints.get('browser_hint').strip().lower() in _STD_BROWSER:
        bh = hints.get('browser_hint').strip().lower()
    if not bh:
        low = ((ua_hdr or "") + " " + (origin_hdr or "")).lower()
        if 'brave' in low:
            bh = 'brave'
        elif 'firefox' in low:
            bh = 'firefox'
        elif 'edg' in low or 'edge' in low:
            bh = 'edge'
        elif 'opr' in low or 'opera' in low:
            bh = 'opera'
        elif 'vivaldi' in low:
            bh = 'vivaldi'
        elif 'chromium' in low:
            bh = 'chromium'
        elif 'chrome' in low:
            bh = 'chrome'
    hints['browser_hint'] = bh

    # normalisasi boolean cf/session dari cookie_names bila ada (hanya nama)
    cn = hints.get('cookie_names')
    if isinstance(cn, (list, tuple, set)):
        cf = any('cf_clearance' in str(n).lower() or '__cf_bm' in str(n).lower() for n in cn)
        ses = any(any(k in str(n).lower() for k in ('session', 'sess', 'auth', 'token', 'c_user', 'sessdata', 'sid')) for n in cn)
        if 'has_cf_cookie' not in hints or hints.get('has_cf_cookie') is None:
            hints['has_cf_cookie'] = cf
        if 'has_session_cookie' not in hints or hints.get('has_session_cookie') is None:
            hints['has_session_cookie'] = ses
    # pastikan boolean
    hints['has_cf_cookie'] = bool(hints.get('has_cf_cookie', False))
    hints['has_session_cookie'] = bool(hints.get('has_session_cookie', False))
    # pastikan tidak ada field sensitif tersisa
    for bad in ('cookies', 'cookie', 'Cookie', 'authorization', 'Authorization'):
        hints.pop(bad, None)
    return hints


def mulai_server_ekstensi(on_download_req, on_focus_req, on_quit_req, is_url_active_fn):
    def _bersihkan_headers(raw_hdrs):
        clean = {}
        if not isinstance(raw_hdrs, dict):
            return clean
        blocked = {"host", "content-length", "connection", "transfer-encoding"}
        for k, v in raw_hdrs.items():
            if len(clean) >= 30:
                break
            if not isinstance(k, str) or not isinstance(v, str):
                continue
            k_c = k.replace("\r", "").replace("\n", "").strip()
            v_c = v.replace("\r", "").replace("\n", "").strip()
            if not k_c or not v_c or k_c.lower() in blocked:
                continue
            clean[k_c] = v_c
        return clean

    class _WDBThreadingHTTPServer(ThreadingHTTPServer):
        allow_reuse_address = True

    class EkstensiRequestHandler(BaseHTTPRequestHandler):
        def _host_valid(self):
            host = (self.headers.get('Host') or '').strip().lower()
            return (not host) or host in ('127.0.0.1:6868', 'localhost:6868', '127.0.0.1', 'localhost')

        def _origin_ekstensi_valid(self):
            """Hanya izinkan request dari ekstensi browser (chrome-extension:// / moz-extension://) atau klien lokal"""
            origin = (self.headers.get('Origin') or '').strip()
            referer = (self.headers.get('Referer') or '').strip()
            if origin and not origin.lower().startswith(('chrome-extension://', 'moz-extension://')):
                return False
            if referer and not referer.lower().startswith(('chrome-extension://', 'moz-extension://')):
                return False
            return True

        def _kontrol_lokal_valid(self):
            """Validasi ketat untuk endpoint sensitif (/focus, /quit): bebas Origin/Referer web & wajib header X-WDB-Token"""
            if self.headers.get('Origin') or self.headers.get('Referer'):
                return False
            tok = (self.headers.get('X-WDB-Token') or '').strip()
            return bool(tok) and secrets.compare_digest(tok, _session_token)

        def _kirim_cors(self):
            origin = (self.headers.get('Origin') or '').strip()
            if origin.lower().startswith(('chrome-extension://', 'moz-extension://')):
                self.send_header('Access-Control-Allow-Origin', origin)
                self.send_header('Vary', 'Origin')
                self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
                self.send_header('Access-Control-Allow-Headers', 'Content-Type')

        def _tolak_403(self, pesan=b"Forbidden"):
            wdb_log.warning(
                "Request ditolak (403) path=%s host=%s origin=%s",
                self.path.split("?", 1)[0],
                self.headers.get("Host", ""),
                self.headers.get("Origin", ""),
            )
            self.send_response(403)
            self.end_headers()
            self.wfile.write(pesan)

        def _proses_download_req(self, url, referer="", filename="", extra_headers=None, hints=None):
            if not isinstance(url, str) or not url.lower().startswith(("http://", "https://")):
                self.send_response(400)
                self._kirim_cors()
                self.end_headers()
                self.wfile.write(b"Invalid URL scheme")
                return
            if len(url) > 8192:
                self.send_response(414)
                self._kirim_cors()
                self.end_headers()
                self.wfile.write(b"URL too long")
                return

            if is_url_active_fn(url):
                self.send_response(200)
                self._kirim_cors()
                self.end_headers()
                self.wfile.write(b"Sedang Diunduh!")
                return

            clean_hdrs = _bersihkan_headers(extra_headers)
            on_download_req(url, referer or "", filename or "", clean_hdrs, hints or {})
            self.send_response(200)
            self._kirim_cors()
            self.end_headers()
            self.wfile.write(b"Menampilkan Konfirmasi Unduhan di WDB!")

        def do_OPTIONS(self):
            if not self._host_valid() or not self._origin_ekstensi_valid():
                self._tolak_403()
                return
            self.send_response(204)
            self._kirim_cors()
            self.end_headers()

        def do_POST(self):
            if not self._host_valid() or not self._origin_ekstensi_valid():
                self._tolak_403()
                return

            ua_hdr = self.headers.get('User-Agent', '')
            ch_hdr = self.headers.get('sec-ch-ua', '')
            set_identitas_browser(ua_hdr, ch_hdr)

            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == '/download':
                try:
                    content_len = int(self.headers.get('Content-Length', '0'))
                except ValueError:
                    content_len = 0
                if content_len <= 0 or content_len > 262144:
                    self.send_response(400)
                    self._kirim_cors()
                    self.end_headers()
                    self.wfile.write(b"Invalid payload size")
                    return
                try:
                    raw_body = self.rfile.read(content_len)
                    data = json.loads(raw_body.decode('utf-8', errors='replace'))
                except Exception:
                    self.send_response(400)
                    self._kirim_cors()
                    self.end_headers()
                    self.wfile.write(b"Invalid JSON")
                    return

                url = data.get('url', '')
                referer = data.get('referer', '')
                filename = data.get('filename', '')
                headers_dict = data.get('headers', {})

                ua_hdr = self.headers.get('User-Agent', '')
                origin_hdr = self.headers.get('Origin', '') or self.headers.get('Referer', '')
                hints = ekstrak_hints_ekstensi(data, ua_hdr, origin_hdr)

                self._proses_download_req(url, referer, filename, headers_dict, hints)
                return

            self.send_response(404)
            self._kirim_cors()
            self.end_headers()

        def do_GET(self):
            if not self._host_valid():
                self._tolak_403()
                return

            ua_hdr = self.headers.get('User-Agent', '')
            ch_hdr = self.headers.get('sec-ch-ua', '')
            set_identitas_browser(ua_hdr, ch_hdr)

            parsed = urllib.parse.urlparse(self.path)
            query = urllib.parse.parse_qs(parsed.query)
            if parsed.path == '/download':
                if not self._origin_ekstensi_valid():
                    self._tolak_403()
                    return
                if 'url' in query:
                    url = query['url'][0]
                    referer = query['referer'][0] if 'referer' in query else ""
                    filename = query['filename'][0] if 'filename' in query else ""
                    ua_hdr = self.headers.get('User-Agent', '')
                    low = ua_hdr.lower()
                    bh = ''
                    if 'brave' in low:
                        bh = 'brave'
                    elif 'firefox' in low:
                        bh = 'firefox'
                    elif 'edg' in low or 'edge' in low:
                        bh = 'edge'
                    elif 'chrome' in low:
                        bh = 'chrome'
                    elif 'chromium' in low:
                        bh = 'chromium'
                    self._proses_download_req(url, referer, filename, {}, {'browser_hint': bh})
                    return
            elif parsed.path == '/focus':
                if not self._kontrol_lokal_valid():
                    self._tolak_403()
                    return
                on_focus_req()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"Focused!")
                return
            elif parsed.path == '/quit':
                if not self._kontrol_lokal_valid():
                    self._tolak_403()
                    return
                on_quit_req()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"Quitting!")
                return
            self.send_response(404)
            self.end_headers()

        def address_string(self):
            # Hindari reverse-DNS lookup (socket.getfqdn) yang bisa memperlambat respons.
            return self.client_address[0] if self.client_address else "-"

        def log_message(self, format, *args):
            pass

    def _serve():
        try:
            _WDBThreadingHTTPServer(('127.0.0.1', 6868), EkstensiRequestHandler).serve_forever()
        except Exception:
            wdb_log.exception("Server lokal 127.0.0.1:6868 gagal berjalan")

    threading.Thread(target=_serve, daemon=True).start()
