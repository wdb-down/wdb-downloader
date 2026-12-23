/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class YouTubeTitleCleanerTest {

    @Test
    fun cleansNotificationPrefixAndYouTubeSuffix() {
        assertEquals(
            "NOVELISTS - Ravage (Official Video)",
            YouTubeTitleCleaner.clean("(3) NOVELISTS - Ravage (Official Video) - YouTube")
        )
    }

    @Test
    fun rejectsYouTubeAndEmpty() {
        assertNull(YouTubeTitleCleaner.clean(""))
        assertNull(YouTubeTitleCleaner.clean("YouTube"))
        assertNull(YouTubeTitleCleaner.clean("  youtube  "))
    }

    @Test
    fun aliasObjectsWork() {
        assertEquals(
            "NOVELISTS - Ravage (Official Video)",
            YouTubeTitleSanitizer.clean("(3) NOVELISTS - Ravage (Official Video) - YouTube")
        )
        assertEquals(
            "NOVELISTS - Ravage (Official Video)",
            YouTubeTitleExtractor.clean("(3) NOVELISTS - Ravage (Official Video) - YouTube")
        )
    }
}