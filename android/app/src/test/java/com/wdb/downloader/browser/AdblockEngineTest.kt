/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class AdblockEngineTest {

    private lateinit var engine: AdblockEngine

    @Before
    fun setUp() {
        engine = AdblockEngine()
        engine.loadRulesFromText(
            """
            ! comment
            ||doubleclick.net^
            ||googlesyndication.com^
            ||popads.net^
            /pagead/
            /popunder.js
            """.trimIndent()
        )
    }

    @Test
    fun blocksAdDomainsAndPatternsWhenShieldsEnabled() {
        val page = "https://news.example.com/article/123"
        assertTrue(engine.shouldBlock(page, "https://ad.doubleclick.net/pixel.js"))
        assertTrue(engine.shouldBlock(page, "https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js"))
        assertTrue(engine.shouldBlock(page, "https://cdn.example.org/assets/popunder.js"))
        assertFalse(engine.shouldBlock(page, "https://cdn.example.com/video/stream.m3u8"))
        assertFalse(engine.shouldBlock(page, "https://news.example.com/main.css"))
    }

    @Test
    fun bypassesBlockingWhenShieldsDisabledPerDomain() {
        val page = "https://protected.example.com/login"
        val adReq = "https://ad.doubleclick.net/script.js"

        assertTrue(engine.shouldBlock(page, adReq))

        engine.setShieldsForUrl(
            page,
            AdblockEngine.DomainShieldSettings(
                shieldsEnabled = false,
                blockThirdPartyCookies = false,
                httpsOnly = false
            )
        )

        assertFalse(engine.shouldBlock(page, adReq))
        assertFalse(engine.shouldBlock("https://www.protected.example.com/cf", adReq))
        assertFalse(engine.isThirdPartyCookieBlocked(page))
        // Unrelated domain still has Shields ON
        assertTrue(engine.shouldBlock("https://other.example.org/", adReq))
    }

    @Test
    fun httpsOnlyUpgradesHttpWhenEnabled() {
        val url = "http://legacy.example.com/page"
        assertEquals(url, engine.maybeUpgradeHttps(url))

        engine.setShieldsForUrl(
            url,
            AdblockEngine.DomainShieldSettings(shieldsEnabled = true, blockThirdPartyCookies = true, httpsOnly = true)
        )
        assertEquals("https://legacy.example.com/page", engine.maybeUpgradeHttps(url))
    }

    @Test
    fun detectsSuspiciousPopupRedirects() {
        val page = "https://stream.example.com/watch/1"
        assertTrue(engine.isSuspiciousRedirectOrPopup(page, "https://serve.popads.net/pop"))
        assertTrue(engine.isSuspiciousRedirectOrPopup(page, "https://unknown-tracker.org/afu.php?id=1"))
        assertFalse(engine.isSuspiciousRedirectOrPopup(page, "https://stream.example.com/watch/2"))
    }
}
