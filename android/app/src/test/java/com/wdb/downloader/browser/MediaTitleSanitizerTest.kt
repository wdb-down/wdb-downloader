/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MediaTitleSanitizerTest {

    @Test
    fun cleansStreamingTitle() {
        assertEquals(
            "Sister (2026)",
            MediaTitleSanitizer.clean("Nonton Film Sister (2026) Sub Indo - Layarkaca21", "https://cdn.example.com/master.m3u8")
        )
    }

    @Test
    fun removesIllegalCharsAndLimitsLength() {
        val longTitle = "A".repeat(150)
        val result = MediaTitleSanitizer.clean("Nonton $longTitle", "https://cdn.example.com/v.mp4")
        assertTrue(result.length <= 100)
        assertEquals("A".repeat(100), result)
    }

    @Test
    fun fallsBackToFilenameFromUrl() {
        assertEquals(
            "master.m3u8",
            MediaTitleSanitizer.clean("", "https://cdn.example.com/path/master.m3u8")
        )
        assertEquals(
            "master.m3u8",
            MediaTitleSanitizer.clean("Loading", "https://cdn.example.com/path/master.m3u8")
        )
    }

    @Test
    fun handlesGenericDomainTitle() {
        assertEquals(
            "video.mp4",
            MediaTitleSanitizer.clean("example.com", "https://cdn.example.com/video.mp4")
        )
    }
}