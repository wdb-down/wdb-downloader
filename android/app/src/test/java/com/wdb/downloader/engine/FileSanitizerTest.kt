/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.engine

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class FileSanitizerTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun ikonRoundtripMatchesDesktop() {
        assertEquals("🎬 clip.mp4", FileSanitizer.beriIkonNama("clip.mp4"))
        assertEquals("🎵 lagu.flac", FileSanitizer.beriIkonNama("lagu.flac"))
        assertEquals("📦 arsip.deb", FileSanitizer.beriIkonNama("arsip.deb"))
        assertEquals("📄 buku.epub", FileSanitizer.beriIkonNama("buku.epub"))
        assertEquals("🖼️ foto.webp", FileSanitizer.beriIkonNama("foto.webp"))
        assertEquals("🌐 unknown.bin", FileSanitizer.beriIkonNama("unknown.bin"))
        assertEquals("clip.mp4", FileSanitizer.bersihkanIkonNama("🎬 clip.mp4"))
    }

    @Test
    fun sanitasiNamaFileCleansIllegalCharsAndDoubleExt() {
        val result = FileSanitizer.sanitasiNamaFile("🎬 /tmp/path/video:test?.mp4.mp4")
        assertEquals("video_test_.mp4", result)
    }

    @Test
    fun sanitasiNamaFileLeadingDotsAndUtf8ByteLimit() {
        assertEquals("hidden.zip", FileSanitizer.sanitasiNamaFile("...hidden.zip.zip"))

        val longAscii = FileSanitizer.sanitasiNamaFile("a".repeat(240) + ".mp4")
        assertTrue(longAscii.endsWith(".mp4"))
        assertTrue(longAscii.toByteArray(Charsets.UTF_8).size <= 180)

        val longEmoji = FileSanitizer.sanitasiNamaFile("🔥".repeat(80) + ".mp4")
        assertTrue(longEmoji.endsWith(".mp4"))
        assertTrue(longEmoji.toByteArray(Charsets.UTF_8).size <= 180)
    }

    @Test
    fun bersihkanUrlCloudflareRemovesTokenCleanly() {
        assertEquals(
            "https://example.com/a.zip?dl=1",
            FileSanitizer.bersihkanUrlCloudflare("https://example.com/a.zip?__cf_chl_tk=abc123&dl=1")
        )
        assertEquals(
            "https://example.com/a.zip?dl=1",
            FileSanitizer.bersihkanUrlCloudflare("https://example.com/a.zip?dl=1&__cf_chl_tk=xyz")
        )
        assertEquals(
            "https://example.com/a.zip",
            FileSanitizer.bersihkanUrlCloudflare("https://example.com/a.zip?__cf_chl_tk=xyz")
        )
    }

    @Test
    fun categoryFolderMappingAndAutoSubfolderWork() {
        val base = tempFolder.newFolder("Download").absolutePath
        val created = FileSanitizer.siapkanFolderKategoriDefault(base)
        assertEquals(1, created.size)
        assertEquals(File(base).absolutePath, created[0])

        assertEquals(
            base,
            FileSanitizer.dapatkanFolderKategoriDefault(
                url = "https://www.youtube.com/watch?v=abc",
                fmtIdx = CommandBuilder.FMT_MP4_1080P,
                baseDownloadDir = base
            )
        )
        assertEquals(
            base,
            FileSanitizer.dapatkanFolderKategoriDefault(
                url = "https://example.com/track.flac",
                fmtIdx = CommandBuilder.FMT_AUDIO_FLAC,
                baseDownloadDir = base
            )
        )
        assertEquals(
            base,
            FileSanitizer.dapatkanFolderKategoriDefault(
                url = "https://example.com/app.apk",
                baseDownloadDir = base
            )
        )

        val sub1 = FileSanitizer.resolveAutoSubfolder(File(base, "Videos").absolutePath, create = true)
        val sub2 = FileSanitizer.resolveAutoSubfolder(File(base, "Videos").absolutePath, create = true)
        assertEquals(File(base, "Videos").absolutePath, sub1)
        assertEquals(File(base, "Videos").absolutePath, sub2)
        assertEquals(File(base, "Videos").absolutePath, FileSanitizer.stripAutoSubfolderAngka(sub2))
    }

    @Test
    fun flatDownloadDirectoryDoesNotCreateSubfolders() {
        val base = tempFolder.newFolder("Flat").absolutePath
        val built = CommandBuilder.rakitPerintahUnduh(
            CommandBuilder.DownloadCommandConfig(
                url = "https://cdn.example.com/video.mp4",
                targetDir = base,
                fmtIdx = CommandBuilder.FMT_PROTECTED_YTDLP,
                autoSubfolder = true
            )
        )
        assertEquals(base, built.effectiveTargetDir)
        assertFalse(File(base, "1").exists())
    }

    @Test
    fun hapusFileDanPartDiDiskCleansPartsWithoutTouchingOtherFiles() {
        val target = tempFolder.newFolder("dl")
        val pDir = File(FileSanitizer.dapatkanFolderPart(target.absolutePath)).apply { mkdirs() }

        File(target, "film.mp4").writeText("data")
        File(target, "film.mp4.ytdl").writeText("data")
        File(pDir, "film.mp4.part").writeText("data")
        File(pDir, "film.mp4.part-Frag1.part").writeText("data")
        val safeFile = File(target, "dokumen_lain.txt").apply { writeText("keep") }

        val deleted = DownloadEngine.hapusFileDanPartDiDisk(target.absolutePath, "🎬 film.mp4")
        assertEquals(4, deleted)
        assertTrue(safeFile.isFile)
        assertFalse(pDir.exists())
    }
}
