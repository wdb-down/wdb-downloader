/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class WebViewCookieBridgeTest {

    @Test
    fun expandParentDomainUrlsCoversSubdomainsAndRoot() {
        val expanded = WebViewCookieBridge.expandParentDomainUrls("https://cdn.sub.example.com/video.mp4")
        assertEquals(
            listOf(
                "https://cdn.sub.example.com/",
                "https://sub.example.com/",
                "https://example.com/"
            ),
            expanded
        )
    }

    @Test
    fun buildNetscapeCookiesTextProducesValidNetscapeFormat() {
        val txt = WebViewCookieBridge.buildNetscapeCookiesText(
            domainCookies = mapOf(
                "https://example.com/watch" to "cf_clearance=abc123; session_id=xyz=99",
                ".cdn.example.com" to "token=tok_456"
            ),
            isSecureDefault = true,
            expiryEpochSeconds = 1893456000L
        )

        assertTrue(txt.startsWith("# Netscape HTTP Cookie File"))
        val dataLines = txt.lines().filter { it.isNotBlank() && !it.startsWith("#") }
        assertEquals(3, dataLines.size)

        val firstCols = dataLines[0].split('\t')
        assertEquals(7, firstCols.size)
        assertEquals(".example.com", firstCols[0])
        assertEquals("TRUE", firstCols[1])
        assertEquals("/", firstCols[2])
        assertEquals("TRUE", firstCols[3])
        assertEquals("1893456000", firstCols[4])
        assertEquals("cf_clearance", firstCols[5])
        assertEquals("abc123", firstCols[6])

        assertTrue(dataLines[1].endsWith("\tsession_id\txyz=99"))
        assertTrue(dataLines[2].startsWith(".cdn.example.com\tTRUE\t/\tTRUE\t1893456000\ttoken\ttok_456"))
    }
}
