/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

import android.content.Context
import android.webkit.WebResourceResponse
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.ByteArrayInputStream
import java.io.File
import java.net.URI
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit

/**
 * Brave-style per-site Shields & lightweight Adblock/Tracker filter engine.
 * Supports:
 * - Domain (`||domain.com^`) and substring (`/pagead/`) rules loaded from `assets/filters/` + updatable file
 * - Per-domain Shields ON/OFF toggle (e.g., to bypass Cloudflare Turnstile / captcha issues)
 * - Per-domain 3rd-party cookie blocking and HTTPS-Only upgrade checks
 * - 0-byte empty WebResourceResponse for blocked requests
 * - Lightweight cosmetic CSS injection on `onPageFinished`
 */
class AdblockEngine(
    private val client: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .build()
) {

    data class DomainShieldSettings(
        val shieldsEnabled: Boolean = true,
        val blockThirdPartyCookies: Boolean = true,
        val httpsOnly: Boolean = false
    )

    private val blockedDomains = HashSet<String>()
    private val blockedSubstrings = ArrayList<String>()
    private val domainShields = ConcurrentHashMap<String, DomainShieldSettings>()

    fun loadFromAssets(context: Context) {
        val customFile = File(context.filesDir, CUSTOM_FILTER_REL_PATH)
        val rawText = if (customFile.isFile && customFile.length() > 0L) {
            runCatching { customFile.readText(Charsets.UTF_8) }.getOrDefault("")
        } else {
            runCatching {
                context.assets.open(BUNDLED_FILTER_ASSET).bufferedReader().use { it.readText() }
            }.getOrDefault("")
        }
        loadRulesFromText(rawText)
    }

    @Synchronized
    fun loadRulesFromText(rawText: String) {
        blockedDomains.clear()
        blockedSubstrings.clear()
        for (rawLine in rawText.lines()) {
            val line = rawLine.trim()
            if (line.isEmpty() || line.startsWith("!") || line.startsWith("#") || line.startsWith("[")) {
                continue
            }
            if (line.startsWith("@@")) continue // exception rules not needed for lightweight list
            if (line.startsWith("||")) {
                val dom = line.removePrefix("||")
                    .substringBefore('^')
                    .substringBefore('/')
                    .substringBefore('$')
                    .trim()
                    .lowercase()
                if (dom.isNotEmpty() && dom.contains('.')) {
                    blockedDomains.add(dom)
                }
            } else {
                val pat = line.substringBefore('$').trim().lowercase()
                if (pat.length >= 4) {
                    blockedSubstrings.add(pat)
                }
            }
        }
    }

    suspend fun updateFiltersFromUrl(context: Context, filterUrl: String): Result<Int> =
        withContext(Dispatchers.IO) {
            runCatching {
                val req = Request.Builder().url(filterUrl).build()
                val text = client.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) error("HTTP ${resp.code}")
                    resp.body?.string().orEmpty()
                }
                if (text.isBlank()) error("Empty filter list")
                val dest = File(context.filesDir, CUSTOM_FILTER_REL_PATH)
                dest.parentFile?.mkdirs()
                dest.writeText(text, Charsets.UTF_8)
                loadRulesFromText(text)
                ruleCount()
            }
        }

    fun ruleCount(): Int = blockedDomains.size + blockedSubstrings.size

    fun getShieldsForUrl(url: String?): DomainShieldSettings {
        val host = extractHost(url)
        if (host.isEmpty()) return DomainShieldSettings()
        return domainShields[host] ?: DomainShieldSettings()
    }

    fun setShieldsForUrl(url: String?, settings: DomainShieldSettings) {
        val host = extractHost(url)
        if (host.isNotEmpty()) {
            domainShields[host] = settings
        }
    }

    fun isThirdPartyCookieBlocked(pageUrl: String?): Boolean {
        val s = getShieldsForUrl(pageUrl)
        return s.shieldsEnabled && s.blockThirdPartyCookies
    }

    fun maybeUpgradeHttps(url: String): String {
        val s = getShieldsForUrl(url)
        if (s.shieldsEnabled && s.httpsOnly && url.startsWith("http://", ignoreCase = true)) {
            return "https://" + url.substring(7)
        }
        return url
    }

    fun shouldBlock(pageUrl: String?, requestUrl: String?): Boolean {
        if (requestUrl.isNullOrBlank()) return false
        val shields = getShieldsForUrl(pageUrl)
        if (!shields.shieldsEnabled) return false

        val reqLow = requestUrl.lowercase()
        if (!reqLow.startsWith("http://") && !reqLow.startsWith("https://")) return false

        val reqHost = extractHost(requestUrl)
        val pageHost = extractHost(pageUrl)
        // Never block same-origin main document / primary host assets by domain list
        if (reqHost.isNotEmpty()) {
            if (isDomainOrSubdomainBlocked(reqHost) && !isSameRegistrableHost(reqHost, pageHost)) {
                return true
            }
        }

        return blockedSubstrings.any { reqLow.contains(it) }
    }

    private fun isDomainOrSubdomainBlocked(host: String): Boolean {
        var cur = host
        while (cur.contains('.')) {
            if (blockedDomains.contains(cur)) return true
            cur = cur.substringAfter('.')
        }
        return false
    }

    private fun isSameRegistrableHost(h1: String, h2: String): Boolean {
        if (h1.isEmpty() || h2.isEmpty()) return false
        return h1 == h2 || h1.endsWith(".$h2") || h2.endsWith(".$h1")
    }

    fun emptyBlockedResponse(): WebResourceResponse {
        return WebResourceResponse(
            "text/plain",
            "utf-8",
            ByteArrayInputStream(ByteArray(0))
        )
    }

    fun isSuspiciousRedirectOrPopup(currentPageUrl: String?, targetUrl: String?): Boolean {
        if (targetUrl.isNullOrBlank()) return false
        val reqHost = extractHost(targetUrl)
        if (reqHost.isNotEmpty() && isDomainOrSubdomainBlocked(reqHost)) return true
        val curHost = extractHost(currentPageUrl)
        if (curHost.isNotEmpty() && reqHost.isNotEmpty() && !isSameRegistrableHost(reqHost, curHost)) {
            val low = targetUrl.lowercase()
            if (SUSPICIOUS_POPUP_HINTS.any { low.contains(it) }) return true
        }
        return false
    }

    companion object {
        const val BUNDLED_FILTER_ASSET = "filters/default_adblock.txt"
        const val CUSTOM_FILTER_REL_PATH = "filters/custom_adblock.txt"

        private val SUSPICIOUS_POPUP_HINTS = listOf(
            "popunder", "clickunder", "doubleclick", "popads", "propeller",
            "adsterra", "exoclick", "betting", "casino", "/afu.php", "/redirect.php"
        )

        val COSMETIC_CSS_JS = """
            (function(){
              try {
                if (document.getElementById('__wdb_cosmetic_css')) return;
                var st = document.createElement('style');
                st.id = '__wdb_cosmetic_css';
                st.textContent = 'ins.adsbygoogle, [id^="div-gpt-ad"], .ad-banner, .adsbox, .ad-container, [class*="popunder"] { display: none !important; visibility: hidden !important; height: 0 !important; }';
                (document.head || document.documentElement).appendChild(st);
              } catch(e) {}
            })();
        """.trimIndent()

        fun extractHost(url: String?): String {
            if (url.isNullOrBlank()) return ""
            return runCatching {
                URI(url.trim()).host?.lowercase()?.removePrefix("www.").orEmpty()
            }.getOrDefault("")
        }
    }
}
