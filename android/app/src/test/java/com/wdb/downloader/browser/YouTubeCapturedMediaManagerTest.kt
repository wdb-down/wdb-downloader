/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class YouTubeCapturedMediaManagerTest {

    @Test
    fun registersCanonicalAndUpdatesTitleInPlace() {
        val mgr = YouTubeCapturedMediaManager()
        val url = "https://m.youtube.com/watch?v=abcDEF12345"
        mgr.onNavigatedToVideo("abcDEF12345", url, "Old Title - YouTube")
        assertEquals(1, mgr.capturedMedia.size)
        assertEquals("Old Title", mgr.capturedMedia.values.first().title)

        mgr.updateTitle("(2) New Title - YouTube")
        assertEquals(1, mgr.capturedMedia.size)
        assertEquals("New Title", mgr.capturedMedia.values.first().title)
        assertEquals("New Title", mgr.capturedMedia.values.first().suggestedTitle)
    }

    @Test
    fun clearsListOnVideoIdChange() {
        val mgr = YouTubeCapturedMediaManager()
        mgr.onNavigatedToVideo("aaa", "https://www.youtube.com/watch?v=aaa", "Video A")
        assertEquals(1, mgr.capturedMedia.size)

        mgr.onNavigatedToVideo("bbb", "https://www.youtube.com/watch?v=bbb", "Video B")
        assertEquals(1, mgr.capturedMedia.size)
        assertTrue(mgr.capturedMedia.keys.first().contains("bbb"))
    }

    @Test
    fun clearsListWhenNavigatingAway() {
        val mgr = YouTubeCapturedMediaManager()
        mgr.onNavigatedToVideo("aaa", "https://www.youtube.com/watch?v=aaa", "Video A")
        mgr.onNavigatedAwayFromYouTube()
        assertEquals(0, mgr.capturedMedia.size)
        assertEquals(null, mgr.currentVideoId)
    }

    @Test
    fun suppressesGoogleVideoChunksWhenCanonicalActive() {
        val mgr = YouTubeCapturedMediaManager()
        mgr.onNavigatedToVideo("aaa", "https://www.youtube.com/watch?v=aaa", "Video A")

        val chunk = CapturedMediaItem(
            url = "https://rr1---sn.googlevideo.com/videoplayback?id=xxx&range=0-1",
            referer = "https://www.youtube.com/watch?v=aaa",
            title = "chunk",
            kind = "stream",
            suggestedTitle = "chunk"
        )
        assertFalse(mgr.registerNetworkMedia(chunk))
        assertEquals(1, mgr.capturedMedia.size)
        assertTrue(mgr.shouldSuppressNetworkMedia(chunk.url))
    }

    @Test
    fun doesNotSuppressWhenNoCanonical() {
        val mgr = YouTubeCapturedMediaManager()
        val chunk = CapturedMediaItem(
            url = "https://rr1---sn.googlevideo.com/videoplayback?id=xxx",
            referer = "https://example.com",
            title = "chunk",
            kind = "stream",
            suggestedTitle = "chunk"
        )
        assertTrue(mgr.registerNetworkMedia(chunk))
        assertEquals(1, mgr.capturedMedia.size)
    }
}