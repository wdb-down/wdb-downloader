/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.engine

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class DownloadEngineTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun ringkasPesanErrorCoversAllDesktopCases() {
        assertEquals("HTTP 403 (Ditolak)", DownloadEngine.ringkasPesanError("HTTP Error 403: Forbidden", isId = true))
        assertEquals("HTTP 403 (Forbidden)", DownloadEngine.ringkasPesanError("HTTP Error 403: Forbidden", isId = false))
        assertEquals("HTTP 404 (Link Mati)", DownloadEngine.ringkasPesanError("errorCode=3 Resource not found", isId = true))
        assertEquals("HTTP 410 (Not Found)", DownloadEngine.ringkasPesanError("HTTP Error 410: Gone", isId = false))
        assertEquals("HTTP 401 (Auth Required)", DownloadEngine.ringkasPesanError("status=401", isId = false))
        assertEquals("HTTP 429 (Rate Limit)", DownloadEngine.ringkasPesanError("HTTP Error 429: Too Many Requests", isId = false))
        assertEquals("HTTP 502 (Server Error)", DownloadEngine.ringkasPesanError("HTTP Error 502: Bad Gateway", isId = true))
        assertEquals(
            "Bot Check (Pakai Cookies)",
            DownloadEngine.ringkasPesanError("ERROR: [youtube] Sign in to confirm you’re not a bot", isId = true)
        )
        assertEquals("Disk Penuh", DownloadEngine.ringkasPesanError("No space left on device", isId = true))
        assertEquals("SSL Error", DownloadEngine.ringkasPesanError("SSL: CERTIFICATE_VERIFY_FAILED", isId = false))
        assertEquals("DNS / Offline", DownloadEngine.ringkasPesanError("Could not resolve host", isId = false))
        assertEquals("Timeout", DownloadEngine.ringkasPesanError("Connection timed out", isId = true))
        assertEquals("Unsupported URL", DownloadEngine.ringkasPesanError("Unsupported URL: https://x", isId = false))
    }

    @Test
    fun deteksiTahapPersiapanAndLogParserDetectAllStages() {
        assertNotNull(DownloadEngine.deteksiTahapPersiapan("Extracting cookies from brave", isId = true))
        assertNotNull(DownloadEngine.deteksiTahapPersiapan("[youtube] abc: Downloading webpage", isId = false))
        assertNotNull(DownloadEngine.deteksiTahapPersiapan("[youtube] Solving JS challenge", isId = true))
        assertNotNull(DownloadEngine.deteksiTahapPersiapan("[youtube] Downloading android API JSON", isId = false))
        assertNotNull(DownloadEngine.deteksiTahapPersiapan("[info] abc: Downloading 1 format(s): 137+140", isId = false))
        assertNull(DownloadEngine.deteksiTahapPersiapan("[download]  25.0% of 10.00MiB at 2.00MiB/s", isId = true))

        val dir = tempFolder.newFolder("parse")
        val parts = File(dir, ".wdb_parts").apply { mkdirs() }
        val state = DownloadEngine.LogParserState(isVideoMergeCmd = true)

        val destEvent = DownloadEngine.parseYtDlpLine(
            "[download] Destination: ${dir.absolutePath}/video.f137.mp4",
            state, dir.absolutePath, parts.absolutePath, isId = false
        )
        assertEquals(DownloadEngine.Stage.DOWNLOADING_VIDEO, destEvent?.stage)
        assertEquals("video.f137.mp4", destEvent?.resolvedFilename)

        val progEvent = DownloadEngine.parseYtDlpLine(
            "[download]  42.5% of 100.00MiB at  4.50MiB/s ETA 00:12",
            state, dir.absolutePath, parts.absolutePath, isId = false
        )
        assertEquals(42.5f, progEvent?.percent)
        assertEquals("4.50MiB/s", progEvent?.speedText)

        val mergeEvent = DownloadEngine.parseYtDlpLine(
            "[Merger] Merging formats into \"${dir.absolutePath}/video.mp4\"",
            state, dir.absolutePath, parts.absolutePath, isId = false
        )
        assertEquals(DownloadEngine.Stage.ASSEMBLING, mergeEvent?.stage)
        assertEquals(100f, mergeEvent?.percent)
        assertEquals("video.mp4", mergeEvent?.resolvedFilename)
    }

    @Test
    fun smartFallbackCleansAria2StubAndBuildsImpersonateCommand() {
        val targetDir = tempFolder.newFolder("fb").absolutePath
        val partsDir = FileSanitizer.dapatkanFolderPart(targetDir)
        File(partsDir).mkdirs()

        val stub = File(partsDir, "file.zip").apply { writeBytes(ByteArray(0)) }
        val ctrl = File(partsDir, "file.zip.aria2").apply { writeText("ctrl") }

        val ariaCmd = listOf(
            "aria2c", "-x", "16", "-s", "16",
            "-U", "CustomUA/1.0",
            "--referer=https://example.com/",
            "--header=Cookie: a=1",
            "--header=Origin: https://example.com",
            "--max-overall-download-limit=2M",
            "-o", "file.zip",
            "-d", partsDir,
            "https://example.com/file.zip"
        )

        val fb = DownloadEngine.buildFallbackYtDlpCommand(
            originalCmd = ariaCmd,
            targetDir = targetDir,
            partsDir = partsDir,
            targetUrl = "https://example.com/file.zip"
        )!!

        assertFalse(stub.exists())
        assertFalse(ctrl.exists())
        assertTrue(fb.contains("--impersonate"))
        assertTrue(fb.contains("chrome"))
        assertTrue(fb.contains("--referer"))
        assertTrue(fb.contains("https://example.com/"))
        assertTrue(fb.contains("--limit-rate"))
        assertTrue(fb.contains("2M"))
        assertTrue(fb.contains("--add-header"))
        assertTrue(fb.contains("Cookie: a=1"))
        assertEquals("https://example.com/file.zip", fb.last())
    }

    @Test
    fun permanentErrorClassificationMatchesDesktop() {
        assertTrue(DownloadEngine.isPermanentError("HTTP Error 404: Not Found"))
        assertTrue(DownloadEngine.isPermanentError("Unsupported URL: https://x"))
        assertTrue(DownloadEngine.isPermanentError("Sign in to confirm you're not a bot"))
        assertTrue(DownloadEngine.isPermanentError("No space left on device"))
        assertFalse(DownloadEngine.isPermanentError("HTTP Error 403: Forbidden"))
        assertFalse(DownloadEngine.isPermanentError("Connection timed out"))
    }
}
