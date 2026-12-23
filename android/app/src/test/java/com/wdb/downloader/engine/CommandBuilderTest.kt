/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.engine

import com.wdb.downloader.data.HistoryJsonCodec
import com.wdb.downloader.data.entity.HistoryEntity
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class CommandBuilderTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun aria2TlsDefaultOnAndClampConnectionsTo16() {
        val targetDir = tempFolder.newFolder("aria").absolutePath
        val safe = CommandBuilder.rakitPerintahUnduh(
            CommandBuilder.DownloadCommandConfig(
                url = "https://example.com/app.deb",
                targetDir = targetDir,
                fmtIdx = CommandBuilder.FMT_GENERAL_ARIA2,
                connVal = "32",
                extraHeaders = mapOf("Origin" to "https://example.com"),
                allowInsecureTls = false
            )
        )
        assertEquals(CommandBuilder.EngineMode.ARIA2_PURE, safe.mode)
        assertEquals("aria2c", safe.command[0])
        assertFalse(safe.command.contains("--check-certificate=false"))
        assertEquals("16", safe.command[safe.command.indexOf("-x") + 1])
        assertTrue(safe.command.contains("--header=Origin: https://example.com"))

        val insecure = CommandBuilder.rakitPerintahUnduh(
            CommandBuilder.DownloadCommandConfig(
                url = "https://example.com/app.deb",
                targetDir = targetDir,
                fmtIdx = CommandBuilder.FMT_GENERAL_ARIA2,
                allowInsecureTls = true
            )
        )
        assertTrue(insecure.command.contains("--check-certificate=false"))
    }

    @Test
    fun youtubeUsesNativeYtdlpWithAllMediaOptions() {
        val targetDir = tempFolder.newFolder("yt").absolutePath
        val cookies = File(tempFolder.root, "cookies.txt").apply { writeText("# Netscape") }

        val built = CommandBuilder.rakitPerintahUnduh(
            CommandBuilder.DownloadCommandConfig(
                url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                targetDir = targetDir,
                fmtIdx = CommandBuilder.FMT_MP4_1080P,
                cdcIdx = 3, // av01
                brwIdx = 5, // cookies.txt
                connVal = "8",
                fpsVal = "60",
                startTime = "00:00:10",
                endTime = "00:01:00",
                sponsorFlag = true,
                thumbFlag = true,
                subsFlag = true,
                cookiesFilePath = cookies.absolutePath,
                allowInsecureTls = false
            )
        )

        assertEquals(CommandBuilder.EngineMode.YTDLP, built.mode)
        assertFalse(built.command.contains("aria2c"))
        assertFalse(built.command.contains("--no-check-certificate"))
        assertTrue(built.command.contains("bestvideo[height<=1080][vcodec^=av01]+bestaudio/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best"))
        assertTrue(built.command.contains("--postprocessor-args"))
        assertTrue(built.command.contains("Video:-r 60"))
        assertTrue(built.command.contains("--download-sections"))
        assertTrue(built.command.contains("*00:00:10-00:01:00"))
        assertTrue(built.command.contains("--sponsorblock-remove"))
        assertTrue(built.command.contains("--embed-thumbnail"))
        assertTrue(built.command.contains("--embed-metadata"))
        assertTrue(built.command.contains("--write-auto-sub"))
        assertTrue(built.command.contains("id,en"))
        assertTrue(built.command.contains("--embed-subs"))
        assertTrue(built.command.contains("--cookies"))
        assertTrue(built.command.contains(cookies.absolutePath))
    }

    @Test
    fun protectedPresetUsesImpersonateAndHandoffRespectsTls() {
        val targetDir = tempFolder.newFolder("prot").absolutePath
        val built = CommandBuilder.rakitPerintahUnduh(
            CommandBuilder.DownloadCommandConfig(
                url = "https://cdn.example.com/protected/file",
                targetDir = targetDir,
                fmtIdx = CommandBuilder.FMT_PROTECTED_YTDLP,
                allowInsecureTls = true,
                globalSpeedLimit = "2M",
                autoSubfolder = true
            )
        )
        assertEquals(File(targetDir).absolutePath, built.effectiveTargetDir)
        assertTrue(built.command.contains("--impersonate"))
        assertTrue(built.command.contains("chrome"))
        assertTrue(built.command.contains("--no-check-certificates"))
        assertTrue(built.command.contains("--limit-rate"))
        assertTrue(built.command.contains("2M"))
        val dlArgs = built.command[built.command.indexOf("--downloader-args") + 1]
        assertTrue(dlArgs.contains("--check-certificate=false"))
        assertTrue(dlArgs.contains("--max-overall-download-limit=2M"))
    }

    @Test
    fun allTwelveFormatsAndFourCodecsBuildCorrectly() {
        val targetDir = tempFolder.newFolder("allfmt").absolutePath
        for (fmtIdx in 0..11) {
            val built = CommandBuilder.rakitPerintahUnduh(
                CommandBuilder.DownloadCommandConfig(
                    url = "https://www.youtube.com/watch?v=test123",
                    targetDir = targetDir,
                    fmtIdx = fmtIdx,
                    cdcIdx = fmtIdx % 4,
                    bitrateVal = "320K"
                )
            )
            assertTrue("Command empty for fmtIdx=$fmtIdx", built.command.isNotEmpty())
            when (fmtIdx) {
                CommandBuilder.FMT_AUDIO_MP3 -> assertTrue(built.command.contains("mp3"))
                CommandBuilder.FMT_AUDIO_M4A -> assertTrue(built.command.contains("m4a"))
                CommandBuilder.FMT_AUDIO_FLAC -> assertTrue(built.command.contains("flac"))
                CommandBuilder.FMT_AUDIO_WAV -> assertTrue(built.command.contains("wav"))
                CommandBuilder.FMT_AUDIO_OPUS -> assertTrue(built.command.contains("opus"))
            }
        }
    }

    @Test
    fun m4sRewriteAndAudioExtractExtensionAdjustment() {
        val targetDir = tempFolder.newFolder("m4s").absolutePath
        val m4sBuilt = CommandBuilder.rakitPerintahUnduh(
            CommandBuilder.DownloadCommandConfig(
                url = "https://cdn.example.com/v1/chunk-stream0-00001.m4s?sig=1",
                targetDir = targetDir,
                fmtIdx = CommandBuilder.FMT_MP4_1080P
            )
        )
        assertTrue(m4sBuilt.finalUrl.contains("/manifest.mpd?sig=1"))

        val audioBuilt = CommandBuilder.rakitPerintahUnduh(
            CommandBuilder.DownloadCommandConfig(
                url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                targetDir = targetDir,
                fmtIdx = CommandBuilder.FMT_AUDIO_MP3,
                customFilename = "lagu.mp4"
            )
        )
        assertEquals("lagu.%(ext)s", audioBuilt.command[audioBuilt.command.indexOf("-o") + 1])
    }

    @Test
    fun sanitizeCommandStripsCookieAndAuthorizationHeadersPermanently() {
        val targetDir = tempFolder.newFolder("sec").absolutePath
        val built = CommandBuilder.rakitPerintahUnduh(
            CommandBuilder.DownloadCommandConfig(
                url = "https://stream.example.com/video",
                targetDir = targetDir,
                fmtIdx = CommandBuilder.FMT_PROTECTED_YTDLP,
                extraHeaders = mapOf(
                    "Cookie" to "session=SECRET_COOKIE_TOKEN",
                    "Authorization" to "Bearer SECRET_JWT",
                    "Origin" to "https://stream.example.com",
                    "X-Custom-Header" to "allowed-value"
                )
            )
        )

        // Original command carries Cookie & Authorization
        assertTrue(built.command.any { it.contains("SECRET_COOKIE_TOKEN") })
        assertTrue(built.command.any { it.contains("SECRET_JWT") })

        // Sanitized command strips Cookie & Authorization while keeping Origin & X-Custom-Header
        val sanitized = CommandBuilder.sanitasiCmdRiwayat(built.command)
        assertFalse(sanitized.any { it.contains("SECRET_COOKIE_TOKEN") })
        assertFalse(sanitized.any { it.contains("SECRET_JWT") })
        assertFalse(sanitized.any { it.lowercase().startsWith("cookie:") || it.lowercase().startsWith("authorization:") })
        assertTrue(sanitized.any { it.contains("Origin: https://stream.example.com") })
        assertTrue(sanitized.any { it.contains("X-Custom-Header: allowed-value") })

        // Verify aria2 --header=Cookie: ... form is also stripped by HistoryJsonCodec
        val ariaCmd = listOf(
            "aria2c",
            "--header=Cookie: sid=topsecret",
            "--header=Authorization: Basic abc",
            "--header=X-Trace: 123",
            "https://example.com/file.zip"
        )
        val json = HistoryJsonCodec.exportToJsonString(
            listOf(
                HistoryEntity(
                    name = "file.zip",
                    progress = "100%",
                    size = "10 MiB",
                    status = "COMPLETED",
                    date = "2026-12-23 10:00",
                    path = targetDir,
                    url = "https://example.com/file.zip",
                    sanitizedCmdJson = HistoryJsonCodec.encodeCmd(ariaCmd)
                )
            )
        )
        assertFalse(json.contains("topsecret"))
        assertFalse(json.contains("Basic abc"))
        assertTrue(json.contains("X-Trace: 123"))
    }

    @Test
    fun speedLimitUpdateLocksAndRestoresConcurrentFragments() {
        val cmd = listOf(
            "yt-dlp", "--concurrent-fragments", "16",
            "--downloader", "aria2c",
            "--downloader-args", "aria2c:-x 16 -s 16",
            "https://example.com/v.m3u8"
        )
        val limited = CommandBuilder.perbaruiLimitPadaCmd(cmd, "1.5m", origConc = "16")
        assertEquals("1.5M", CommandBuilder.bacaLimitDariCmd(limited))
        assertEquals("1", limited[limited.indexOf("--concurrent-fragments") + 1])

        val unlimited = CommandBuilder.perbaruiLimitPadaCmd(limited, "", origConc = "16")
        assertEquals("", CommandBuilder.bacaLimitDariCmd(unlimited))
        assertEquals("16", unlimited[unlimited.indexOf("--concurrent-fragments") + 1])
    }
}
