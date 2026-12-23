/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.ui

import com.wdb.downloader.data.AppPreferences
import com.wdb.downloader.engine.CommandBuilder
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class UiHelpersTest {

    @Test
    fun normalizeSpeedLimitMatchesDesktop() {
        assertEquals("", AppPreferences.normalizeSpeedLimit(""))
        assertEquals("", AppPreferences.normalizeSpeedLimit("0"))
        assertEquals("", AppPreferences.normalizeSpeedLimit("unlimited"))
        assertEquals("500K", AppPreferences.normalizeSpeedLimit("500"))
        assertEquals("500K", AppPreferences.normalizeSpeedLimit("500 KB/s"))
        assertEquals("2M", AppPreferences.normalizeSpeedLimit("2m"))
        assertEquals("1536K", AppPreferences.normalizeSpeedLimit("1.5 MB/s"))
        assertEquals("16K", AppPreferences.normalizeSpeedLimit("5K"))
        assertNull(AppPreferences.normalizeSpeedLimit("abc"))
    }

    @Test
    fun folderRecommendationsIncludeFrequentAndDefaultCategories() {
        val recs = StoragePathHelper.buildFolderRecommendations(
            query = "",
            currentPath = "/storage/emulated/0/Download/Videos",
            frequentPaths = listOf("/storage/emulated/0/Movies/Anime" to 5)
        )
        assertTrue(recs.contains("/storage/emulated/0/Movies/Anime"))
        assertTrue(recs.contains("/storage/emulated/0/Download/Videos"))
        assertTrue(recs.contains("/storage/emulated/0/Download/Compressed"))
    }

    @Test
    fun detectPresetIdxForUrlAutoDetectsFilesAndMedia() {
        assertEquals(
            CommandBuilder.FMT_GENERAL_ARIA2,
            WdbViewModel.detectPresetIdxForUrl("https://example.com/archive.zip", CommandBuilder.FMT_BEST_4K_8K)
        )
        assertEquals(
            CommandBuilder.FMT_PROTECTED_YTDLP,
            WdbViewModel.detectPresetIdxForUrl("https://romsforever.co/dl/game.zip", CommandBuilder.FMT_BEST_4K_8K)
        )
        assertEquals(
            CommandBuilder.FMT_BEST_4K_8K,
            WdbViewModel.detectPresetIdxForUrl("https://www.youtube.com/watch?v=dQw4w9WgXcQ", CommandBuilder.FMT_BEST_4K_8K)
        )
    }
}
