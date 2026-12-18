
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import wdb_engine as eng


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

    def test_youtube_pakai_native_ytdlp_dan_tls_default_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmd_yt, _ = self._rakit(tmp, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", fmt_idx=1, allow_insecure_tls=False)
            self.assertNotIn("aria2c", cmd_yt)
            self.assertIn("--http-chunk-size", cmd_yt)
            self.assertNotIn("--no-check-certificate", cmd_yt)

            cmd_yt_insec, _ = self._rakit(tmp, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", fmt_idx=1, allow_insecure_tls=True)
            self.assertIn("--no-check-certificate", cmd_yt_insec)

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