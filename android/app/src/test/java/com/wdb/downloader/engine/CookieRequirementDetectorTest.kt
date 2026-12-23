package com.wdb.downloader.engine

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CookieRequirementDetectorTest {

    @Test
    fun publicCdnTokenUrlIsOff() {
        val url = "https://cdn.example.com/v.mp4?t=abc&s=def&e=ghi"
        val r = CookieRequirementDetector.detect(url, "https://example.com/page")
        assertFalse(r.required)
        assertEquals("Auto: Mati (Tautan publik / token CDN mandiri)", r.reason)
    }

    @Test
    fun instagramWithSessionCookieIsOn() {
        val url = "https://www.instagram.com/reel/abc/"
        val r = CookieRequirementDetector.detect(url, cookies = "sessionid=xyz; csrftoken=abc")
        assertTrue(r.required)
    }

    @Test
    fun bilibiliWithSessionCookieIsOn() {
        val url = "https://www.bilibili.com/video/BV123"
        val r = CookieRequirementDetector.detect(url, cookies = "SESSDATA=abc; bili_jct=def")
        assertTrue(r.required)
    }

    @Test
    fun cfClearanceIsOn() {
        val url = "https://example.com/file.zip"
        val r = CookieRequirementDetector.detect(url, cookies = "cf_clearance=token")
        assertTrue(r.required)
    }

    @Test
    fun loginRequiredDomainWithoutCookieIsOffWithWarning() {
        val url = "https://www.facebook.com/video/123"
        val r = CookieRequirementDetector.detect(url)
        assertFalse(r.required)
        assertTrue(r.warning?.contains("login") == true || r.needsLogin)
    }

    @Test
    fun directLink403TurnsOnWhenCookiesAvailable() {
        val url = "https://cdn.example.com/file.zip"
        val r = CookieRequirementDetector.detect(url, cookies = "session=abc", httpStatus = 403)
        assertTrue(r.required)
        assertEquals("Auto: Aktif (Server menolak akses tanpa cookies - 403)", r.reason)
    }

    @Test
    fun youtubeWithoutAuthCookieIsOff() {
        val url = "https://www.youtube.com/watch?v=abc"
        val r = CookieRequirementDetector.detect(url, cookies = "PREF=123")
        assertFalse(r.required)
    }

    @Test
    fun youtubeWithAuthCookieIsOn() {
        val url = "https://www.youtube.com/watch?v=abc"
        val r = CookieRequirementDetector.detect(url, cookies = "SAPISID=abc; SID=def")
        assertTrue(r.required)
    }
}
