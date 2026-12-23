/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.engine

import android.webkit.CookieManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.net.URI
import java.util.concurrent.TimeUnit

object CookieRequirementDetector {

    data class Result(
        val required: Boolean = false,
        val cookiesRequired: Boolean = required,
        val autoEnabled: Boolean = required,
        val reason: String = "",
        val status: String = reason,
        val message: String = reason,
        val warning: String? = null,
        val needsLogin: Boolean = false
    )

    private val LOGIN_DOMAINS = listOf(
        "instagram.com", "facebook.com", "fb.watch", "m.facebook.com",
        "threads.net", "threads.com", "x.com", "twitter.com",
        "bilibili.tv", "bilibili.com", "tiktok.com", "patreon.com",
        "reddit.com", "drive.google.com", "docs.google.com",
        "terabox.com", "terabox.app", "pixeldrain.com"
    )

    private val DIRECT_EXTS = listOf(
        ".mp4", ".mkv", ".webm", ".ts", ".avi", ".mov", ".flv",
        ".mp3", ".m4a", ".flac", ".wav", ".opus", ".ogg", ".aac",
        ".zip", ".rar", ".7z", ".tar", ".gz", ".iso", ".apk", ".exe",
        ".deb", ".pdf", ".m3u8", ".mpd"
    )

    fun extractHost(url: String): String {
        return runCatching { URI(url).host?.lowercase().orEmpty() }.getOrDefault("")
    }

    fun isLoginRequiredDomain(host: String): Boolean {
        val h = host.lowercase()
        return LOGIN_DOMAINS.any { d -> h == d || h.endsWith(".$d") }
    }

    fun hasCfClearance(cookieStr: String?): Boolean {
        return cookieNames(cookieStr).any { it.equals("cf_clearance", ignoreCase = true) }
    }

    fun hasYouTubeAuthCookies(cookieStr: String?): Boolean {
        val names = cookieNames(cookieStr).map { it.lowercase() }
        return listOf("sapisid", "sid", "login_info", "__secure-3psid").any { target ->
            names.any { it == target || it.contains(target) }
        }
    }

    fun hasAuthCookieNames(cookieStr: String?): Boolean {
        val names = cookieNames(cookieStr).map { it.lowercase() }
        return names.any { n ->
            n.contains("session") || n.contains("sess") || n == "sid" ||
                n.contains("auth") || n.contains("token") || n == "logged_in" ||
                n == "c_user" || n == "xs" || n == "phpsessid" ||
                n == "cf_clearance" || n == "sessdata" || n.contains("sapisid") ||
                n.contains("login_info") || n.contains("__secure-3psid")
        }
    }

    fun hasIndependentToken(url: String, referer: String = ""): Boolean {
        val uri = runCatching { URI(url) }.getOrNull() ?: return false
        val q = uri.query.orEmpty().lowercase()
        val tokenKeys = listOf("t=", "s=", "e=", "token=", "sig=", "expires=", "exp=")
        val count = tokenKeys.count { q.contains(it) }
        if (count >= 2) return true
        if (q.contains("token") || q.contains("sig") || q.contains("expires")) return true
        val host = uri.host.orEmpty().lowercase()
        val refHost = runCatching { URI(referer).host?.lowercase().orEmpty() }.getOrDefault("")
        if (referer.isNotBlank() && refHost.isNotBlank() && host != refHost &&
            (host.contains("cdn") || host.contains("media") || host.contains("video"))
        ) {
            return true
        }
        return false
    }

    fun isDirectLink(url: String): Boolean {
        val path = runCatching { URI(url).path.orEmpty().lowercase() }.getOrDefault("")
        return DIRECT_EXTS.any { path.endsWith(it) } || url.lowercase().contains(".m3u8")
    }

    fun cookieNames(cookieStr: String?): List<String> {
        return cookieStr.orEmpty().split(';').mapNotNull { part ->
            val name = part.trim().substringBefore('=').trim()
            if (name.isEmpty()) null else name
        }
    }

    private fun cookieString(
        url: String,
        cookieManager: CookieManager?,
        cookies: String?
    ): String {
        if (cookies != null) return cookies
        return runCatching { cookieManager?.getCookie(url).orEmpty() }.getOrDefault("")
    }

    fun detect(
        url: String,
        referer: String = "",
        cookieManager: CookieManager? = null,
        cookies: String? = null,
        streamType: String? = null,
        isCapturedMedia: Boolean = false,
        capturedMedia: Boolean = isCapturedMedia,
        probeStatus: Int? = null,
        httpStatus: Int? = probeStatus
    ): Result {
        val host = extractHost(url)
        val cookieStr = cookieString(url, cookieManager, cookies)
        val refCookieStr = if (referer.isNotBlank()) {
            cookieString(referer, cookieManager, null)
        } else ""
        val allCookies = cookieStr + ";" + refCookieStr
        val captured = capturedMedia || isCapturedMedia ||
            (streamType?.contains("captured", ignoreCase = true) == true)

        val isYouTube = host.contains("youtube.com") || host.contains("youtu.be")
        if (isYouTube) {
            return if (hasYouTubeAuthCookies(allCookies)) {
                Result(required = true, reason = "Auto: Aktif (Sesi login / Cloudflare terdeteksi)")
            } else {
                Result(required = false, reason = "Auto: Mati (Tautan publik / token CDN mandiri)")
            }
        }

        val loginRequired = isLoginRequiredDomain(host)
        val hasAuth = hasAuthCookieNames(allCookies)
        val cf = hasCfClearance(allCookies) || hasCfClearance(cookieStr)

        if (captured) {
            val sameHost = referer.isNotBlank() && extractHost(referer) == host
            val token = hasIndependentToken(url, referer)
            if (token && !sameHost) {
                if (!(sameHost && (hasAuth || cf))) {
                    return Result(required = false, reason = "Auto: Mati (Tautan publik / token CDN mandiri)")
                }
            }
            if (sameHost && (hasAuth || cf)) {
                return Result(required = true, reason = "Auto: Aktif (Sesi login / Cloudflare terdeteksi)")
            }
        }

        val status = httpStatus ?: probeStatus
        if (status == 401 || status == 403) {
            if (hasAuth || cf || hasAuthCookieNames(allCookies)) {
                return Result(required = true, reason = "Auto: Aktif (Server menolak akses tanpa cookies - 403)")
            }
        }

        if (hasAuth && (loginRequired || cf)) {
            return Result(required = true, reason = "Auto: Aktif (Sesi login / Cloudflare terdeteksi)")
        }
        if (cf) {
            return Result(required = true, reason = "Auto: Aktif (Sesi login / Cloudflare terdeteksi)")
        }
        if (hasAuthCookieNames(cookieStr)) {
            return Result(required = true, reason = "Auto: Aktif (Sesi login / Cloudflare terdeteksi)")
        }

        if (loginRequired && !hasAuth) {
            return Result(
                required = false,
                reason = "Auto: Mati (Tautan publik / token CDN mandiri)",
                warning = "Info: Situs ini biasanya butuh login di peramban bawaan",
                needsLogin = true
            )
        }

        return Result(required = false, reason = "Auto: Mati (Tautan publik / token CDN mandiri)")
    }

    fun detect(
        url: String,
        referer: String,
        cookies: String
    ): Result = detect(url, referer, cookies = cookies)

    suspend fun detectAsync(
        url: String,
        referer: String = "",
        cookieManager: CookieManager? = null,
        cookies: String? = null,
        streamType: String? = null,
        isCapturedMedia: Boolean = false,
        capturedMedia: Boolean = isCapturedMedia,
        probe: Boolean = true,
        probeDirect: Boolean = probe,
        client: OkHttpClient? = null,
        timeoutMs: Long = 2000
    ): Result {
        val sync = detect(url, referer, cookieManager, cookies, streamType, isCapturedMedia, capturedMedia)
        if (sync.required) return sync
        if (!probeDirect || !probe) return sync
        if (!isDirectLink(url)) return sync

        val cookieStr = cookies ?: runCatching { cookieManager?.getCookie(url).orEmpty() }.getOrDefault("")
        val refCookieStr = if (referer.isNotBlank()) {
            runCatching { cookieManager?.getCookie(referer).orEmpty() }.getOrDefault("")
        } else ""
        val allCookies = cookieStr + ";" + refCookieStr
        val cookiesAvailable = hasAuthCookieNames(allCookies) || hasCfClearance(allCookies)

        val status = probeHttp(url, referer, client, timeoutMs)
        val effectiveStatus = when {
            status == 401 || status == 403 -> status
            status in 300..399 -> null
            else -> null
        }
        // redirect to login detection
        val redirectedToLogin = runCatching {
            // re-probe to get final url not available; use status only
            false
        }.getOrDefault(false)

        if ((status == 401 || status == 403 || redirectedToLogin) && cookiesAvailable) {
            return detect(url, referer, cookieManager, cookies, streamType, isCapturedMedia, capturedMedia, httpStatus = 403)
        }
        return sync
    }

    suspend fun detectAsync(
        url: String,
        referer: String,
        cookies: String
    ): Result = detectAsync(url, referer, cookies = cookies)

    private suspend fun probeHttp(
        url: String,
        referer: String,
        client: OkHttpClient?,
        timeoutMs: Long
    ): Int = withContext(Dispatchers.IO) {
        val c = client ?: OkHttpClient.Builder()
            .connectTimeout(timeoutMs, TimeUnit.MILLISECONDS)
            .readTimeout(timeoutMs, TimeUnit.MILLISECONDS)
            .followRedirects(true)
            .build()
        // HEAD
        var code = try {
            val req = Request.Builder().url(url).head().apply {
                if (referer.isNotBlank()) header("Referer", referer)
            }.build()
            c.newCall(req).execute().use { it.code }
        } catch (_: Exception) {
            -1
        }
        if (code == 405 || code == 501 || code < 0) {
            code = try {
                val req = Request.Builder().url(url).get().apply {
                    header("Range", "bytes=0-0")
                    if (referer.isNotBlank()) header("Referer", referer)
                }.build()
                c.newCall(req).execute().use { it.code }
            } catch (_: Exception) {
                -1
            }
        }
        code
    }

    // Convenience aliases
    fun detectRequirement(url: String, referer: String = "", cookieManager: CookieManager? = null, cookies: String? = null): Result =
        detect(url, referer, cookieManager, cookies)
    fun detectRequirement(url: String, referer: String, cookies: String): Result =
        detect(url, referer, cookies = cookies)
    fun analyze(url: String, referer: String = "", cookieManager: CookieManager? = null, cookies: String? = null): Result =
        detect(url, referer, cookieManager, cookies)
    fun requiresCookies(url: String, referer: String = "", cookieManager: CookieManager? = null, cookies: String? = null): Boolean =
        detect(url, referer, cookieManager, cookies).required
    fun isCookieRequired(url: String, referer: String = "", cookieManager: CookieManager? = null, cookies: String? = null): Boolean =
        requiresCookies(url, referer, cookieManager, cookies)
}
