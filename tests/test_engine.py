
import os
import sys
import json
import tempfile
import unittest
from unittest import mock

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import wdb_engine as eng
import wdb_server as srv


class TestSanitasiDanUrl(unittest.TestCase):
    def test_ikon_roundtrip(self):
        self.assertEqual(eng.beri_ikon_nama("clip.mp4"), "🎬 clip.mp4")
        self.assertEqual(eng.beri_ikon_nama("lagu.flac"), "🎵 lagu.flac")
        self.assertEqual(eng.beri_ikon_nama("arsip.deb"), "📦 arsip.deb")
        self.assertEqual(eng.beri_ikon_nama("buku.epub"), "📄 buku.epub")
        self.assertEqual(eng.beri_ikon_nama("foto.webp"), "🖼️ foto.webp")
        self.assertEqual(eng.bersihkan_ikon_nama("🎬 clip.mp4"), "clip.mp4")

    def test_sanitasi_nama_file_karakter_ilegal_dan_ekstensi_ganda(self):
        hasil = eng.sanitasi_nama_file("🎬 /tmp/path/video:test?.mp4.mp4")
        self.assertEqual(hasil, "video_test_.mp4")

    def test_sanitasi_nama_file_titik_awal_dan_batas_ext4(self):
        self.assertEqual(eng.sanitasi_nama_file("...hidden.zip.zip"), "hidden.zip")
        panjang = eng.sanitasi_nama_file("a" * 240 + ".mp4")
        self.assertTrue(panjang.endswith(".mp4"))
        self.assertLessEqual(len(panjang.encode("utf-8")), 180)

    def test_bersihkan_url_cloudflare(self):
        self.assertEqual(
            eng.bersihkan_url_cloudflare("https://example.com/a.zip?__cf_chl_tk=abc123&dl=1"),
            "https://example.com/a.zip?dl=1",
        )
        self.assertEqual(
            eng.bersihkan_url_cloudflare("https://example.com/a.zip?dl=1&__cf_chl_tk=xyz"),
            "https://example.com/a.zip?dl=1",
        )
        self.assertEqual(
            eng.bersihkan_url_cloudflare("https://example.com/a.zip?__cf_chl_tk=xyz"),
            "https://example.com/a.zip",
        )


class TestErrorDanTahapPersiapan(unittest.TestCase):
    def test_ringkas_pesan_error(self):
        self.assertEqual(eng.ringkas_pesan_error("HTTP Error 403: Forbidden", is_id=True), "HTTP 403 (Ditolak)")
        self.assertEqual(eng.ringkas_pesan_error("HTTP Error 403: Forbidden", is_id=False), "HTTP 403 (Forbidden)")
        self.assertEqual(eng.ringkas_pesan_error("errorCode=3 Resource not found", is_id=True), "HTTP 404 (Link Mati)")
        self.assertEqual(eng.ringkas_pesan_error("HTTP Error 429: Too Many Requests", is_id=False), "HTTP 429 (Rate Limit)")
        self.assertEqual(
            eng.ringkas_pesan_error("ERROR: [youtube] Sign in to confirm you’re not a bot", is_id=True),
            "Bot Check (Pakai Cookies)",
        )
        self.assertEqual(eng.ringkas_pesan_error("No space left on device", is_id=True), "Disk Penuh")
        self.assertEqual(eng.ringkas_pesan_error("SSL: CERTIFICATE_VERIFY_FAILED", is_id=False), "SSL Error")

    def test_deteksi_tahap_persiapan(self):
        self.assertIsNotNone(eng._deteksi_tahap_persiapan("Extracting cookies from brave", is_id=True))
        self.assertIsNotNone(eng._deteksi_tahap_persiapan("[youtube] abc: Downloading webpage", is_id=False))
        self.assertIsNotNone(eng._deteksi_tahap_persiapan("[youtube] Solving JS challenge", is_id=True))
        self.assertIsNone(eng._deteksi_tahap_persiapan("[download]  25.0% of 10.00MiB at 2.00MiB/s", is_id=True))


class TestPartDanPembersihanDisk(unittest.TestCase):
    def test_pindai_part_direktori(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir = eng.dapatkan_folder_part(tmp)
            os.makedirs(pdir, exist_ok=True)
            with open(os.path.join(pdir, "film.mp4.part"), "wb") as f:
                f.write(b"x" * 5000)
            with open(os.path.join(pdir, "film.mp4.part-Frag1"), "wb") as f:
                f.write(b"y" * 200000)
            with open(os.path.join(pdir, "film.mp4.part-Frag2.part"), "wb") as f:
                f.write(b"z" * 100000)

            seen = {}
            ref = [4 * 1024 * 1024]
            induk, active = eng.pindai_part_direktori(tmp, "film.mp4", seen, ref)

            self.assertEqual(induk, 5000)
            self.assertEqual(active[1], (200000, False))
            self.assertEqual(active[2], (100000, True))
            self.assertEqual(seen[1], 200000)
            self.assertEqual(seen[2], 100000)

    def test_hapus_file_dan_part_tidak_sentuh_file_lain(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir = eng.dapatkan_folder_part(tmp)
            os.makedirs(pdir, exist_ok=True)
            files_target = [
                os.path.join(tmp, "film.mp4"),
                os.path.join(tmp, "film.mp4.ytdl"),
                os.path.join(pdir, "film.mp4.part"),
                os.path.join(pdir, "film.mp4.part-Frag1.part"),
            ]
            for fp in files_target:
                with open(fp, "wb") as f:
                    f.write(b"data")

            file_aman = os.path.join(tmp, "dokumen_lain.txt")
            with open(file_aman, "wb") as f:
                f.write(b"keep")

            terhapus = eng.hapus_file_dan_part_di_disk(tmp, "🎬 film.mp4")
            self.assertEqual(terhapus, 4)
            self.assertTrue(os.path.isfile(file_aman))
            self.assertFalse(os.path.exists(pdir))


class TestRakitPerintahUnduh(unittest.TestCase):
    def setUp(self):
        eng.set_identitas_browser(
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
            '"Brave";v="131", "Chromium";v="131"',
        )

    def _rakit(self, tmp, url, fmt_idx=10, custom_filename="", conn_val="16", extra_headers=None, allow_insecure_tls=False):
        return eng.rakit_perintah_unduh(
            url=url,
            target_dir=tmp,
            custom_filename=custom_filename,
            fmt_idx=fmt_idx,
            cdc_idx=0,
            brw_idx=0,
            conn_val=conn_val,
            bitrate_val="192K",
            fps_val="Default",
            ref_val="",
            start_time="",
            end_time="",
            sponsor_flag=False,
            thumb_flag=False,
            subs_flag=False,
            global_speed_limit="",
            extra_headers=extra_headers,
            allow_insecure_tls=allow_insecure_tls,
        )

    def test_aria2_tls_default_on_dan_clamp_koneksi(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmd_safe, _ = self._rakit(
                tmp, "https://example.com/app.deb", fmt_idx=10, conn_val="32",
                extra_headers={"Origin": "https://example.com"}, allow_insecure_tls=False
            )
            self.assertEqual(cmd_safe[0], "aria2c")
            self.assertNotIn("--check-certificate=false", cmd_safe)
            self.assertEqual(cmd_safe[cmd_safe.index("-x") + 1], "16")
            self.assertIn("--header=Origin: https://example.com", cmd_safe)

            cmd_insec, _ = self._rakit(
                tmp, "https://example.com/app.deb", fmt_idx=10, allow_insecure_tls=True
            )
            self.assertIn("--check-certificate=false", cmd_insec)

    def test_youtube_pakai_aria2_aman_tanpa_paksa_player_client(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("shutil.which", side_effect=lambda r: "/usr/bin/node" if r == "node" else None):
                cmd_yt, _ = self._rakit(
                    tmp, "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    fmt_idx=1, conn_val="32", allow_insecure_tls=False
                )
            self.assertNotIn("youtube:player_client=default", cmd_yt)
            self.assertNotIn("--downloader", cmd_yt)
            self.assertNotIn("aria2c", cmd_yt)
            self.assertIn("--http-chunk-size", cmd_yt)
            self.assertEqual(cmd_yt[cmd_yt.index("--http-chunk-size") + 1], "2M")
            self.assertIn("--js-runtimes", cmd_yt)
            self.assertEqual(cmd_yt[cmd_yt.index("--js-runtimes") + 1], "node")
            self.assertNotIn("--no-check-certificate", cmd_yt)

            cmd_yt_insec, _ = self._rakit(
                tmp, "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                fmt_idx=1, conn_val="16", allow_insecure_tls=True
            )
            self.assertIn("--no-check-certificate", cmd_yt_insec)
            self.assertNotIn("--downloader", cmd_yt_insec)
            self.assertIn("--http-chunk-size", cmd_yt_insec)
            self.assertEqual(cmd_yt_insec[cmd_yt_insec.index("--http-chunk-size") + 1], "2M")

            with mock.patch("shutil.which", side_effect=lambda r: "/usr/bin/node" if r == "node" else None):
                cmd_yt_prot, _ = self._rakit(
                    tmp, "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    fmt_idx=11, conn_val="32", allow_insecure_tls=False
                )
            self.assertNotIn("youtube:player_client=default", cmd_yt_prot)
            self.assertNotIn("--downloader", cmd_yt_prot)
            self.assertNotIn("aria2c", cmd_yt_prot)
            self.assertIn("--js-runtimes", cmd_yt_prot)
            self.assertEqual(cmd_yt_prot[cmd_yt_prot.index("--js-runtimes") + 1], "node")
            self.assertIn("--http-chunk-size", cmd_yt_prot)
            self.assertEqual(cmd_yt_prot[cmd_yt_prot.index("--http-chunk-size") + 1], "2M")

    def test_youtube_smart_fallback_pakai_http_chunk_size_10m(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmd_yt, url_yt = self._rakit(
                tmp, "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                fmt_idx=1, conn_val="16"
            )
            idx_hcs = cmd_yt.index("--http-chunk-size")
            cmd_yt = cmd_yt[:idx_hcs] + cmd_yt[idx_hcs + 2:]
            cmd_yt = cmd_yt[:-1] + ["--downloader", "aria2c", "--downloader-args", "aria2c:-x 8", cmd_yt[-1]]
            proc_fail = mock.MagicMock()
            proc_fail.stdout = ["ERROR: aria2c exited with status 503\n"]
            proc_fail.returncode = 1
            proc_ok = mock.MagicMock()
            proc_ok.stdout = []
            proc_ok.returncode = 0

            task_data = {"t1": {"cmd": cmd_yt, "url": url_yt, "dir": tmp, "error": ""}}
            active_tasks = {}
            cb = {
                "ui_call": lambda fn: fn(),
                "append_log": lambda *_a, **_k: None,
                "get_is_id": lambda: True,
                "get_initial_name": lambda *_a: "video.mp4",
                "set_prep_stage": lambda *_a, **_k: None,
                "set_tree_col": lambda *_a, **_k: None,
                "kunci_mode_menyatukan": lambda *_a, **_k: None,
                "reset_stream_ui": lambda *_a, **_k: None,
                "update_judul_popup": lambda *_a, **_k: None,
                "update_ui_unduh": lambda *_a, **_k: None,
                "on_canceled": lambda *_a, **_k: None,
                "on_done": lambda *_a, **_k: None,
                "on_failed": lambda *_a, **_k: None,
                "on_finally": lambda *_a, **_k: None,
            }
            with mock.patch("subprocess.Popen", side_effect=[proc_fail, proc_ok]) as p_popen:
                eng.jalankan_tugas_unduhan("t1", cmd_yt, tmp, url_yt, False, active_tasks, task_data, cb)

            self.assertEqual(p_popen.call_count, 2)
            cmd_fb = p_popen.call_args_list[1][0][0]
            self.assertNotIn("--downloader", cmd_fb)
            self.assertIn("--http-chunk-size", cmd_fb)
            self.assertEqual(cmd_fb[cmd_fb.index("--http-chunk-size") + 1], "10M")
            self.assertIn("--impersonate", cmd_fb)

    def test_non_youtube_video_handoff_aria2_hormati_tls(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmd_safe, _ = self._rakit(tmp, "https://stream.example.com/watch/123", fmt_idx=1, allow_insecure_tls=False)
            self.assertIn("--downloader", cmd_safe)
            dl_args = cmd_safe[cmd_safe.index("--downloader-args") + 1]
            self.assertNotIn("--check-certificate=false", dl_args)

            cmd_insec, _ = self._rakit(tmp, "https://stream.example.com/watch/123", fmt_idx=1, allow_insecure_tls=True)
            dl_args_insec = cmd_insec[cmd_insec.index("--downloader-args") + 1]
            self.assertIn("--check-certificate=false", dl_args_insec)

    def test_m4s_rewrite_dan_audio_extract_ext(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, final_url = self._rakit(tmp, "https://cdn.example.com/v1/chunk-stream0-00001.m4s?sig=1", fmt_idx=1)
            self.assertIn("/manifest.mpd?sig=1", final_url)

            cmd_mp3, _ = self._rakit(tmp, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", fmt_idx=5, custom_filename="lagu.mp4")
            self.assertEqual(cmd_mp3[cmd_mp3.index("-o") + 1], "lagu.%(ext)s")


class TestUpdateYtdlp(unittest.TestCase):
    def test_insufficient_permissions_memicu_fallback_pkexec(self):
        fake_proc = mock.MagicMock()
        fake_proc.stdout = ["ERROR: Insufficient permissions to write to /usr/local/bin/yt-dlp\n"]
        fake_proc.returncode = 1
        fake_run = mock.MagicMock(returncode=0, stdout="Updated yt-dlp\n")
        done = []

        with mock.patch.object(eng, "cari_biner", return_value="/usr/local/bin/yt-dlp"), \
             mock.patch.object(eng, "env_subprocess_bersih", return_value={}), \
             mock.patch.object(eng, "kwargs_popen_latar", return_value={}), \
             mock.patch.object(eng, "IS_WINDOWS", False), \
             mock.patch("shutil.which", return_value="/usr/bin/pkexec"), \
             mock.patch("os.path.isfile", return_value=True), \
             mock.patch("subprocess.Popen", return_value=fake_proc) as p_popen, \
             mock.patch("subprocess.run", return_value=fake_run) as p_run:
            eng.jalankan_update_ytdlp(
                lambda *_a, **_k: None,
                lambda ok, msg: done.append((ok, msg)),
                is_id=True,
            )

        self.assertEqual(p_popen.call_args[0][0][1], "-U")
        self.assertEqual(p_run.call_count, 1)
        self.assertEqual(p_run.call_args[0][0][:2], ["/usr/bin/pkexec", "/usr/local/bin/yt-dlp"])
        self.assertEqual(done[-1][0], True)

    def test_appimage_mount_readonly_tanpa_pkexec_ke_folder_pengguna(self):
        mount_bin = "/tmp/.mount_WDBabc123/usr/bin/yt-dlp"
        done = []
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(eng, "IS_WINDOWS", False), \
                 mock.patch.object(eng, "IS_APPIMAGE", True), \
                 mock.patch.object(eng, "CONFIG_DIR", tmp), \
                 mock.patch.object(eng, "_BIN_DIR_CACHE", [None]), \
                 mock.patch.dict(os.environ, {"APPDIR": "/tmp/.mount_WDBabc123"}, clear=False), \
                 mock.patch.object(eng, "cari_biner", return_value="yt-dlp"), \
                 mock.patch("shutil.which", return_value=mount_bin), \
                 mock.patch("os.path.isfile", side_effect=lambda p: p == mount_bin), \
                 mock.patch.object(eng, "_update_ytdlp_tanpa_api", return_value=(True, "ok")) as p_update, \
                 mock.patch("subprocess.Popen") as p_popen, \
                 mock.patch("subprocess.run") as p_run:
                eng.jalankan_update_ytdlp(
                    lambda *_a, **_k: None,
                    lambda ok, msg: done.append((ok, msg)),
                    is_id=True,
                )

        expected_target = os.path.join(tmp, "bin", "yt-dlp")
        self.assertEqual(p_update.call_count, 1)
        self.assertEqual(p_update.call_args[0][0], expected_target)
        self.assertEqual(p_update.call_args[1].get("cur_ver_bin"), mount_bin)
        p_popen.assert_not_called()
        p_run.assert_not_called()
        self.assertEqual(done[-1][0], True)

    def test_env_subprocess_bersih_menaruh_bin_dir_di_awal_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = os.path.join(tmp, "bin")
            os.makedirs(bin_dir, exist_ok=True)
            mount_dir = "/tmp/.mount_WDBabc123/usr/bin"
            with mock.patch.object(eng, "IS_WINDOWS", False), \
                 mock.patch.object(eng, "CONFIG_DIR", tmp), \
                 mock.patch.object(eng, "_BIN_DIR_CACHE", [None]), \
                 mock.patch.dict(os.environ, {"PATH": mount_dir + os.pathsep + "/usr/bin"}, clear=True):
                env = eng.env_subprocess_bersih()

        bagian = env["PATH"].split(os.pathsep)
        self.assertEqual(bagian[0], bin_dir)
        self.assertIn(mount_dir, bagian)


if __name__ == "__main__":
    unittest.main()

class TestDeteksiKebutuhanCookies(unittest.TestCase):
    def test_cdn_token_mandiri(self):
        r = eng.deteksi_kebutuhan_cookies("https://cdn.example.com/v.mp4?Signature=abc&Expires=123")
        self.assertFalse(r["butuh_cookies"])
        self.assertFalse(r.perlu_probe)
        self.assertEqual(r["tingkat"], "none")

    def test_cdn_host_langsung(self):
        r = eng.deteksi_kebutuhan_cookies("https://rr1.googlevideo.com/videoplayback?id=1")
        self.assertFalse(r["butuh_cookies"])
        self.assertFalse(r.perlu_probe)

    def test_domain_wajib_login(self):
        for url in ("https://www.instagram.com/p/abc", "https://x.com/user/status/1", "https://www.patreon.com/posts/1"):
            r = eng.deteksi_kebutuhan_cookies(url)
            self.assertTrue(r["butuh_cookies"])
            self.assertFalse(r.perlu_probe)

    def test_hint_cloudflare(self):
        r = eng.deteksi_kebutuhan_cookies("https://example.com/file.zip", hints={"has_cf_cookie": True})
        self.assertTrue(r["butuh_cookies"])
        self.assertFalse(r.perlu_probe)

    def test_hint_session(self):
        r = eng.deteksi_kebutuhan_cookies("https://example.com/file.zip", headers={"Cookie": "sessionid=abc"})
        self.assertTrue(r["butuh_cookies"])
        self.assertFalse(r.perlu_probe)

    def test_url_umum_ambigu(self):
        r = eng.deteksi_kebutuhan_cookies("https://example.com/download/file")
        self.assertFalse(r["butuh_cookies"]) if r["butuh_cookies"] is not None else True
        self.assertTrue(r.perlu_probe)

    def test_probe_403(self):
        class FakeResp:
            status = 403
            headers = {}
            def geturl(self):
                return "https://example.com/file"
            def read(self, n):
                return b""
        with mock.patch("urllib.request.urlopen", side_effect=__import__("urllib.error", fromlist=["HTTPError"]).HTTPError("u", 403, "Forbidden", {}, None)):
            # patch geturl/read on exception not available; instead monkeypatch helper by patching urlopen to raise HTTPError with geturl
            pass
        # Simpler: patch eng.probe by monkeypatching urllib.request.urlopen to return 403 via HTTPError
        import urllib.error
        err = urllib.error.HTTPError("https://example.com/file", 403, "Forbidden", {}, None)
        err.geturl = lambda: "https://example.com/file"
        err.read = lambda n=4096: b""
        with mock.patch("urllib.request.urlopen", return_value=None) if False else mock.patch("urllib.request.urlopen", side_effect=err):
            r = eng.probe_kebutuhan_cookies_async("https://example.com/file")
        self.assertTrue(r["butuh_cookies"])

    def test_probe_206(self):
        class Resp:
            status = 206
            headers = {"Content-Type": "application/octet-stream"}
            def geturl(self):
                return "https://example.com/file"
            def read(self, n):
                return b""
        with mock.patch("urllib.request.urlopen", return_value=Resp()):
            # urlopen used as context manager
            pass
        # Use context manager support
        class CM:
            def __init__(self, r):
                self.r = r
            def __enter__(self):
                return self.r
            def __exit__(self, *a):
                return False
        with mock.patch("urllib.request.urlopen", return_value=CM(Resp())):
            r = eng.probe_kebutuhan_cookies_async("https://example.com/file")
        self.assertFalse(r["butuh_cookies"])

    def test_auto_retry_once(self):
        # simulate yt-dlp command failing with bot check, source cookies available
        import tempfile, os
        with tempfile.TemporaryDirectory() as tmp:
            cf = os.path.join(tmp, "cookies.txt")
            with open(cf, "w") as f:
                f.write("# Netscape\n")
            with mock.patch.object(eng, "CONFIG_DIR", tmp), \
                 mock.patch.object(eng, "pilih_sumber_cookies_otomatis", return_value=cf):
                # patch subprocess.Popen to fail once then succeed
                fake_fail = mock.MagicMock()
                fake_fail.stdout = ["ERROR: Sign in to confirm you're not a bot\n"]
                fake_fail.returncode = 1
                fake_fail.wait = lambda: None
                fake_ok = mock.MagicMock()
                fake_ok.stdout = []
                fake_ok.returncode = 0
                fake_ok.wait = lambda: None
                # Popen returns fail first call, ok second
                with mock.patch("subprocess.Popen", side_effect=[fake_fail, fake_ok]) as pp:
                    cb = {
                        'get_is_id': lambda: False,
                        'get_initial_name': lambda iid: "file.mp4",
                        'ui_call': lambda fn: fn(),
                        'set_prep_stage': lambda *a, **k: None,
                        'append_log': lambda *a, **k: None,
                        'set_tree_col': lambda *a, **k: None,
                        'reset_stream_ui': lambda *a, **k: None,
                        'update_ui_unduh': lambda *a, **k: None,
                        'kunci_mode_menyatukan': lambda *a, **k: None,
                        'update_judul_popup': lambda *a, **k: None,
                        'on_done': lambda *a, **k: None,
                        'on_failed': lambda *a, **k: None,
                        'on_canceled': lambda *a, **k: None,
                        'on_finally': lambda: None,
                    }
                    eng.jalankan_tugas_unduhan("item1", ["yt-dlp", "https://example.com/v"], tmp, "https://example.com/v", False, {}, {}, cb)
                self.assertEqual(pp.call_count, 2)


class TestAppImageUpdater(unittest.TestCase):
    def test_parse_versi_dan_lebih_baru(self):
        self.assertEqual(eng.parse_versi("v1.0.2"), (1, 0, 2))
        self.assertEqual(eng.parse_versi("1.10.0"), (1, 10, 0))
        self.assertTrue(eng.is_versi_lebih_baru("v1.0.3", "1.0.2"))
        self.assertTrue(eng.is_versi_lebih_baru("1.10.0", "1.9.0"))
        self.assertFalse(eng.is_versi_lebih_baru("1.0.2", "1.0.2"))
        self.assertFalse(eng.is_versi_lebih_baru("1.0.1", "1.0.2"))

    def test_cek_update_appimage_skip_draft_prerelease_apk(self):
        releases = [
            {"draft": False, "prerelease": True, "tag_name": "v1.0.3", "assets": [
                {"name": "WDB-Downloader-x86_64.AppImage", "browser_download_url": "http://x/app", "size": 10}
            ], "html_url": "u", "body": "n"},
            {"draft": True, "prerelease": False, "tag_name": "v1.0.4", "assets": [
                {"name": "WDB-Downloader-x86_64.AppImage", "browser_download_url": "http://x/app2", "size": 10}
            ], "html_url": "u", "body": "n"},
            {"draft": False, "prerelease": False, "tag_name": "v1.0.5", "assets": [
                {"name": "app-release.apk", "browser_download_url": "http://x/apk", "size": 10}
            ], "html_url": "u", "body": "n"},
            {"draft": False, "prerelease": False, "tag_name": "v1.0.6", "assets": [
                {"name": "WDB-Downloader-x86_64.AppImage", "browser_download_url": "http://x/app3", "size": 10},
                {"name": "SHA256SUMS.txt", "browser_download_url": "http://x/sums", "size": 10}
            ], "html_url": "u", "body": "notes"},
        ]

        class CM:
            def __init__(self, data):
                self.data = data
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def read(self):
                return json.dumps(self.data).encode()

        # patch urlopen to return releases
        import json as _json
        fake = CM(releases)
        with mock.patch("urllib.request.urlopen", return_value=fake):
            info = eng.cek_update_appimage(versi_lokal="1.0.2")
        self.assertEqual(info["status"], "update_available")
        self.assertEqual(info["tag_name"], "v1.0.6")
        self.assertEqual(info["asset_name"], "WDB-Downloader-x86_64.AppImage")
        self.assertEqual(info["sha256_url"], "http://x/sums")

    def test_cek_update_rate_limit(self):
        import urllib.error
        err = urllib.error.HTTPError("u", 403, "Forbidden", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=err):
            info = eng.cek_update_appimage(versi_lokal="1.0.2")
        self.assertEqual(info["status"], "rate_limited")

    def test_parse_sha256sums_dan_verifikasi(self):
        teks = "abc123  other.zip\\ndef456  target.AppImage\\n"
        # valid 64 hex
        valid = "a" * 64
        teks2 = "{}  target.AppImage\n".format(valid)
        self.assertEqual(eng.parse_sha256sums(teks2, "target.AppImage"), valid)
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "f.bin")
            with open(p, "wb") as f:
                f.write(b"hello")
            import hashlib
            h = hashlib.sha256(b"hello").hexdigest()
            self.assertTrue(eng.verifikasi_sha256_file(p, h))
            self.assertTrue(eng.verifikasi_sha256_file(p, h.upper()))
            self.assertFalse(eng.verifikasi_sha256_file(p, "b" * 64))

    def test_unduh_dan_pasang_appimage_installed(self):
        import hashlib
        content = b"NEWDATA"
        h = hashlib.sha256(content).hexdigest()
        sums = "{}  app.AppImage\\n".format(h)
        # mock urlopen: first download app bytes, second sums
        class Resp:
            def __init__(self, data, headers=None):
                self.data = data
                self.pos = 0
                self.headers = headers or {}
            def read(self, n=-1):
                if n == -1:
                    chunk = self.data[self.pos:]
                    self.pos = len(self.data)
                    return chunk
                chunk = self.data[self.pos:self.pos+n]
                self.pos += len(chunk)
                return chunk
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def geturl(self):
                return ""
        app_resp = Resp(content, {"Content-Length": str(len(content))})
        sums_resp = Resp(sums.encode(), {"Content-Length": str(len(sums))})

        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "WDB.AppImage")
            with open(target, "wb") as f:
                f.write(b"OLD")
            os.chmod(target, 0o644)
            with mock.patch.dict(os.environ, {"APPIMAGE": target}):
                # urlopen side_effect order: download app, download sums
                with mock.patch("urllib.request.urlopen", side_effect=[app_resp, sums_resp]):
                    info = {"asset_name": "app.AppImage", "download_url": "http://x/app", "sha256_url": "http://x/sums", "asset_size": len(content)}
                    res = eng.unduh_dan_pasang_appimage(info)
            self.assertEqual(res["status"], "installed")
            with open(target, "rb") as f:
                self.assertEqual(f.read(), content)
            import stat
            self.assertTrue(os.stat(target).st_mode & 0o111)

    def test_unduh_dan_pasang_appimage_hash_mismatch(self):
        content = b"NEWDATA"
        bad_hash = "b" * 64
        sums = "{}  app.AppImage\n".format(bad_hash)
        class Resp:
            def __init__(self, data, headers=None):
                self.data = data
                self.pos = 0
                self.headers = headers or {}
            def read(self, n=-1):
                if n == -1:
                    chunk = self.data[self.pos:]
                    self.pos = len(self.data)
                    return chunk
                chunk = self.data[self.pos:self.pos+n]
                self.pos += len(chunk)
                return chunk
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
        app_resp = Resp(content, {"Content-Length": str(len(content))})
        sums_resp = Resp(sums.encode(), {"Content-Length": str(len(sums))})
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "WDB.AppImage")
            with open(target, "wb") as f:
                f.write(b"OLD")
            with mock.patch.dict(os.environ, {"APPIMAGE": target}):
                with mock.patch("urllib.request.urlopen", side_effect=[app_resp, sums_resp]):
                    info = {"asset_name": "app.AppImage", "download_url": "http://x/app", "sha256_url": "http://x/sums", "asset_size": len(content)}
                    res = eng.unduh_dan_pasang_appimage(info)
            self.assertEqual(res["status"], "error")
            with open(target, "rb") as f:
                self.assertEqual(f.read(), b"OLD")
            self.assertFalse(os.path.exists(os.path.join(tmp, ".WDB-Downloader.update.part")))

    def test_unduh_dan_pasang_appimage_readonly(self):
        content = b"NEWDATA"
        class Resp:
            def __init__(self, data, headers=None):
                self.data = data
                self.pos = 0
                self.headers = headers or {}
            def read(self, n=-1):
                if n == -1:
                    chunk = self.data[self.pos:]
                    self.pos = len(self.data)
                    return chunk
                chunk = self.data[self.pos:self.pos+n]
                self.pos += len(chunk)
                return chunk
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
        app_resp = Resp(content, {"Content-Length": str(len(content))})
        with tempfile.TemporaryDirectory() as tmp:
            target_dir = os.path.join(tmp, "ro")
            os.makedirs(target_dir, exist_ok=True)
            target = os.path.join(target_dir, "WDB.AppImage")
            with open(target, "wb") as f:
                f.write(b"OLD")
            # make parent read-only
            os.chmod(target_dir, 0o555)
            dl_dir = os.path.join(tmp, "Downloads")
            with mock.patch.dict(os.environ, {"APPIMAGE": target, "HOME": tmp}):
                with mock.patch("urllib.request.urlopen", return_value=app_resp):
                    info = {"asset_name": "app.AppImage", "download_url": "http://x/app", "sha256_url": "", "asset_size": len(content)}
                    res = eng.unduh_dan_pasang_appimage(info)
            os.chmod(target_dir, 0o755)
            self.assertEqual(res["status"], "downloaded_only")
            self.assertTrue(os.path.isfile(res["target_path"]))

    def test_siapkan_env_relaunch_appimage(self):
        with mock.patch.dict(os.environ, {
            "APPDIR": "/tmp/mount", "APPIMAGE": "/tmp/x.AppImage", "OWD": "/",
            "ARGV0": "x", "LD_LIBRARY_PATH": "/lib", "LD_PRELOAD": "y",
            "PYTHONHOME": "/py", "PYTHONPATH": "/pp", "_MEIPASS": "/m",
            "NUITKA_ONEFILE_PARENT": "z",
        }, clear=False):
            env = eng.siapkan_env_relaunch_appimage()
        for k in ("APPDIR", "LD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH"):
            self.assertNotIn(k, env)


class TestServerHints(unittest.TestCase):
    def test_prioritas_browser_hint_brave(self):
        data = {
            "url": "https://example.com/file.zip",
            "browser_hint": "brave",
            "has_cf_cookie": True,
            "has_session_cookie": True,
            "cookies": "secret=raw",
            "cookie": "raw2",
            "hints": {"browser_hint": "brave"},
        }
        hints = srv.ekstrak_hints_ekstensi(data, ua_hdr="Mozilla/5.0 Chrome", origin_hdr="chrome-extension://x")
        self.assertEqual(hints["browser_hint"], "brave")
        self.assertTrue(hints["has_cf_cookie"])
        self.assertTrue(hints["has_session_cookie"])
        # field cookie mentah dibuang
        self.assertNotIn("cookies", hints)
        self.assertNotIn("cookie", hints)
        self.assertNotIn("cookies", data)
        self.assertNotIn("cookie", data)

    def test_teruskan_ke_deteksi(self):
        data = {"browser_hint": "brave", "has_cf_cookie": True, "has_session_cookie": True}
        hints = srv.ekstrak_hints_ekstensi(data)
        r = eng.deteksi_kebutuhan_cookies("https://example.com/file.zip", hints=hints)
        self.assertTrue(r["butuh_cookies"])

    def test_fallback_ua_jika_tidak_eksplisit(self):
        data = {}
        hints = srv.ekstrak_hints_ekstensi(data, ua_hdr="Mozilla/5.0 Firefox/120", origin_hdr="")
        self.assertEqual(hints["browser_hint"], "firefox")
        self.assertFalse(hints["has_cf_cookie"])
        self.assertFalse(hints["has_session_cookie"])


class TestMultiDialogKonfirmasi(unittest.TestCase):
    def test_dua_url_berbeda_menghasilkan_dua_dialog_cascade(self):
        reg = eng.RegistryDialogKonfirmasiDownload()
        d1, created1 = reg.buka_atau_fokus("https://site-a.example/video")
        d2, created2 = reg.buka_atau_fokus("https://site-b.example/file.zip")
        self.assertTrue(created1)
        self.assertTrue(created2)
        self.assertIsNot(d1, d2)
        self.assertNotEqual(d1["posisi"], d2["posisi"])
        self.assertEqual(len(reg.daftar_aktif()), 2)

    def test_url_sama_mengembalikan_dialog_yang_sama(self):
        reg = eng.RegistryDialogKonfirmasiDownload()
        d1, _ = reg.buka_atau_fokus("https://site-a.example/video")
        d2, created = reg.buka_atau_fokus("https://site-a.example/video")
        self.assertFalse(created)
        self.assertIs(d2, d1)

    def test_tutup_pertama_hanya_hapus_pertama(self):
        reg = eng.RegistryDialogKonfirmasiDownload()
        d1, _ = reg.buka_atau_fokus("https://site-a.example/video")
        d2, _ = reg.buka_atau_fokus("https://site-b.example/file.zip")
        reg.tutup(entry=d1)
        aktif = reg.daftar_aktif()
        self.assertNotIn(d1, aktif)
        self.assertIn(d2, aktif)
        self.assertEqual(len(aktif), 1)

    def test_state_isolasi_antar_dialog(self):
        reg = eng.RegistryDialogKonfirmasiDownload()
        d1, _ = reg.buka_atau_fokus("https://site-a.example/video", state={"user_overridden": False})
        d2, _ = reg.buka_atau_fokus("https://site-b.example/file.zip", state={"user_overridden": False})
        d2["state"]["user_overridden"] = True
        self.assertFalse(d1["state"].get("user_overridden"))
        self.assertTrue(d2["state"].get("user_overridden"))


class TestBrowserTerpasangCache(unittest.TestCase):
    def setUp(self):
        eng._reset_browser_terpasang_cache()

    def tearDown(self):
        eng._reset_browser_terpasang_cache()

    def test_cache_tidak_mengulang_scan_dalam_ttl(self):
        with mock.patch("wdb_engine.shutil.which", return_value=None) as mocked:
            self.assertFalse(eng._browser_terpasang("chrome"))
            panggilan_pertama = mocked.call_count
            self.assertFalse(eng._browser_terpasang("chrome"))
            self.assertEqual(mocked.call_count, panggilan_pertama)

    def test_reset_cache_memaksa_scan_ulang(self):
        with mock.patch("wdb_engine.shutil.which", return_value=None) as mocked:
            eng._browser_terpasang("chrome")
            sebelum_reset = mocked.call_count
            eng._reset_browser_terpasang_cache()
            eng._browser_terpasang("chrome")
            self.assertGreater(mocked.call_count, sebelum_reset)


class TestRegistryStandbyMultiDialog(unittest.TestCase):
    def test_url_sama_fokus_tanpa_membuat_dialog_baru(self):
        reg = eng.RegistryDialogKonfirmasiDownload()
        d1, _ = reg.buka_atau_fokus("https://site-a.example/video")
        d2, created = reg.buka_atau_fokus("https://site-a.example/video")
        self.assertFalse(created)
        self.assertIs(d1, d2)
        self.assertEqual(reg.jumlah_aktif(), 1)

    def test_dua_dialog_independen_tetap_terisolasi(self):
        reg = eng.RegistryDialogKonfirmasiDownload()
        d1, _ = reg.buka_atau_fokus("https://a.example/x", state={"user_overridden": False})
        d2, _ = reg.buka_atau_fokus("https://b.example/y", state={"user_overridden": False})
        d1["state"]["user_overridden"] = True
        self.assertTrue(d1["state"].get("user_overridden"))
        self.assertFalse(d2["state"].get("user_overridden"))


class TestPoolRecycleDialog(unittest.TestCase):
    def test_ambil_tiga_instance_unik(self):
        pool = eng.PoolRecycleDialog(
            factory=lambda: {"state": {}, "user_overridden": False, "url": ""},
            max_size=4,
        )
        a = pool.acquire()
        b = pool.acquire()
        c = pool.acquire()
        self.assertIsNot(a, b)
        self.assertIsNot(a, c)
        self.assertIsNot(b, c)

    def test_kembalikan_reset_dan_reuse(self):
        pool = eng.PoolRecycleDialog(
            factory=lambda: {"state": {}, "user_overridden": False, "url": ""},
            max_size=4,
        )
        inst = pool.acquire()
        inst["user_overridden"] = True
        inst["url"] = "https://example.com/x"
        inst["state"]["user_overridden"] = True
        pool.release(inst)
        self.assertFalse(inst["user_overridden"])
        self.assertEqual(inst["url"], "")
        self.assertFalse(inst["state"].get("user_overridden", False))
        nxt = pool.acquire()
        self.assertIs(nxt, inst)

    def test_batas_kapasitas_pool(self):
        class Fake:
            def __init__(self):
                self.destroyed = False
            def destroy(self):
                self.destroyed = True

        pool = eng.PoolRecycleDialog(factory=Fake, max_size=2)
        insts = [pool.acquire() for _ in range(5)]
        for inst in insts:
            pool.release(inst)
        self.assertEqual(len(pool), 2)
        destroyed = [i for i in insts if i.destroyed]
        self.assertEqual(len(destroyed), 3)

    def test_destroy_all_mengosongkan_pool(self):
        pool = eng.PoolRecycleDialog(factory=lambda: {"x": 1}, max_size=2)
        inst = pool.acquire()
        pool.release(inst)
        self.assertEqual(len(pool), 1)
        pool.destroy_all()
        self.assertEqual(len(pool), 0)
