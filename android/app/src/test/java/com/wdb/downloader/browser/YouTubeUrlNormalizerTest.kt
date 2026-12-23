/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class YouTubeUrlNormalizerTest {

    @Test
    fun extractsWatchVideoId() {
        assertEquals(
            "dQw4w9WgXcQ",
            YouTubeUrlNormalizer.extractVideoId("https://m.youtube.com/watch?v=dQw4w9WgXcQ&feature=share")
        )
        assertEquals(
            "dQw4w9WgXcQ",
            YouTubeUrlNormalizer.extractVideoId("https://www.youtube.com/watch?v=dQw4w9WgXcQ&pp=ygUH")
        )
    }

    @Test
    fun extractsShortsLiveYoutuBe() {
        assertEquals("abcDEF12345", YouTubeUrlNormalizer.extractVideoId("https://www.youtube.com/shorts/abcDEF12345"))
        assertEquals("abcDEF12345", YouTubeUrlNormalizer.extractVideoId("https://youtube.com/live/abcDEF12345"))
        assertEquals("abcDEF12345", YouTubeUrlNormalizer.extractVideoId("https://youtu.be/abcDEF12345?si=xyz"))
    }

    @Test
    fun normalizesCanonicalUrls() {
        assertEquals(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            YouTubeUrlNormalizer.canonicalUrl("https://m.youtube.com/watch?v=dQw4w9WgXcQ&si=abc&pp=xyz&feature=share")
        )
        assertEquals(
            "https://www.youtube.com/shorts/abcDEF12345",
            YouTubeUrlNormalizer.canonicalUrl("https://www.youtube.com/shorts/abcDEF12345?feature=share")
        )
    }

    @Test
    fun ignoresHomeAndResults() {
        assertFalse(YouTubeUrlNormalizer.isVideoPage("https://m.youtube.com/"))
        assertFalse(YouTubeUrlNormalizer.isVideoPage("https://m.youtube.com/results?search_query=foo"))
        assertTrue(YouTubeUrlNormalizer.isIgnoredPage("https://m.youtube.com/"))
        assertTrue(YouTubeUrlNormalizer.isIgnoredPage("https://www.youtube.com/results?search_query=foo"))
        assertNull(YouTubeUrlNormalizer.canonicalUrl("https://m.youtube.com/"))
        assertNull(YouTubeUrlNormalizer.canonicalUrl("https://m.youtube.com/results?search_query=foo"))
    }

    @Test
    fun aliasObjectsWork() {
        assertEquals("dQw4w9WgXcQ", YouTubeUrlParser.extractVideoId("https://youtu.be/dQw4w9WgXcQ"))
        assertEquals("dQw4w9WgXcQ", YouTubeVideoIdExtractor.extract("https://youtu.be/dQw4w9WgXcQ"))
        assertEquals(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            YouTubeCanonicalUrl.normalize("https://youtu.be/dQw4w9WgXcQ")
        )
    }
}