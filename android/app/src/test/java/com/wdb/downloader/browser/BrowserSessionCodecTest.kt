/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class BrowserSessionCodecTest {

    @Test
    fun roundTripsTabsAndActiveIndex() {
        val tabs = listOf(
            BrowserTabSnapshot("https://a.com", "A", false),
            BrowserTabSnapshot("https://b.com", "B", false)
        )
        val json = BrowserSessionCodec.encode(1, tabs)
        val (idx, loaded) = BrowserSessionCodec.decode(json)
        assertEquals(1, idx)
        assertEquals(2, loaded.size)
        assertEquals("https://b.com", loaded[1].url)
    }

    @Test
    fun emptySessionFallsBackToSearchEngine() {
        val (idx, loaded) = BrowserSessionCodec.decode(null)
        assertTrue(BrowserSessionCodec.fallbackToSearchEngine(loaded))
        assertEquals(0, loaded.size)
    }

    @Test
    fun clampsActiveIndex() {
        val tabs = listOf(BrowserTabSnapshot("https://a.com", "A", false))
        val (idx, _) = BrowserSessionCodec.decode(BrowserSessionCodec.encode(5, tabs))
        assertEquals(0, idx)
    }
}