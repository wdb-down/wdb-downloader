/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Bundle
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.WebStorage
import android.webkit.WebView
import java.util.concurrent.atomic.AtomicInteger

data class CapturedMediaItem(
    val url: String,
    val referer: String,
    val title: String,
    val kind: String,
    val headers: Map<String, String> = emptyMap(),
    val suggestedTitle: String = "",
    val streamType: String = "",
    val variantLabel: String = ""
)

data class DetectedEpisodeItem(
    val epNum: Int,
    val url: String,
    val filename: String
)

class BrowserTabState(
    val id: Int,
    val isIncognito: Boolean,
    var title: String = "New Tab",
    var url: String = DEFAULT_HOME_URL,
    var desktopMode: Boolean = false,
    var forceDark: Boolean = false,
    var backgroundPlay: Boolean = false,
    var blockedCount: Int = 0,
    var lastUsedAt: Long = System.currentTimeMillis(),
    var savedBundle: Bundle? = null,
    var thumbnail: Bitmap? = null,
    var webView: WebView? = null,
    val youtubeMedia: YouTubeCapturedMediaManager = YouTubeCapturedMediaManager(),
    val detectedEpisodes: MutableList<DetectedEpisodeItem> = mutableListOf(),
    var seriesTitle: String = ""
) {
    val capturedMedia: LinkedHashMap<String, CapturedMediaItem>
        get() = youtubeMedia.capturedMedia

    companion object {
        const val DEFAULT_HOME_URL = "https://duckduckgo.com/"
    }
}

/**
 * Manages browser tabs (Normal & Incognito) with automatic RAM hibernation:
 * at most [MAX_LIVE_WEBVIEWS] (3) WebViews stay alive simultaneously. Older inactive
 * tabs save their state via [WebView.saveState] + lightweight thumbnail and destroy their WebView.
 */
class BrowserTabManager {

    private val idSeq = AtomicInteger(1)
    private val tabs = mutableListOf<BrowserTabState>()
    var activeTabId: Int = -1
        private set

    fun getTabs(): List<BrowserTabState> = tabs.toList()

    fun getActiveTab(): BrowserTabState? = tabs.firstOrNull { it.id == activeTabId }

    fun getTab(tabId: Int): BrowserTabState? = tabs.firstOrNull { it.id == tabId }

    fun createTab(
        initialUrl: String = BrowserTabState.DEFAULT_HOME_URL,
        isIncognito: Boolean = false
    ): BrowserTabState {
        val tab = BrowserTabState(
            id = idSeq.getAndIncrement(),
            isIncognito = isIncognito,
            url = initialUrl
        )
        tabs.add(tab)
        activeTabId = tab.id
        return tab
    }

    fun switchTo(tabId: Int): BrowserTabState? {
        val tab = tabs.firstOrNull { it.id == tabId } ?: return null
        tab.lastUsedAt = System.currentTimeMillis()
        activeTabId = tab.id
        return tab
    }

    fun hibernateExcessWebViews(excludeTabId: Int) {
        val liveTabs = tabs.filter { it.webView != null && it.id != excludeTabId }
        val totalLive = liveTabs.size + if (tabs.any { it.id == excludeTabId && it.webView != null }) 1 else 0
        if (totalLive <= MAX_LIVE_WEBVIEWS) return

        val toHibernate = liveTabs.sortedBy { it.lastUsedAt }
        var remainingToHibernate = totalLive - MAX_LIVE_WEBVIEWS
        for (tab in toHibernate) {
            if (remainingToHibernate <= 0) break
            hibernateTab(tab)
            remainingToHibernate--
        }
    }

    fun hibernateTab(tab: BrowserTabState) {
        val wv = tab.webView ?: return
        runCatching {
            val bundle = Bundle()
            wv.saveState(bundle)
            tab.savedBundle = bundle
        }
        runCatching {
            if (wv.width > 0 && wv.height > 0) {
                val scale = 0.25f
                val bmp = Bitmap.createBitmap(
                    maxOf(64, (wv.width * scale).toInt()),
                    maxOf(64, (wv.height * scale).toInt()),
                    Bitmap.Config.RGB_565
                )
                val canvas = Canvas(bmp)
                canvas.scale(scale, scale)
                wv.draw(canvas)
                tab.thumbnail?.recycle()
                tab.thumbnail = bmp
            }
        }
        (wv.parent as? ViewGroup)?.removeView(wv)
        wv.stopLoading()
        wv.destroy()
        tab.webView = null
    }

    fun closeTab(tabId: Int): BrowserTabState? {
        val idx = tabs.indexOfFirst { it.id == tabId }
        if (idx < 0) return getActiveTab()
        val removed = tabs.removeAt(idx)
        val wasIncognito = removed.isIncognito

        removed.webView?.let { wv ->
            (wv.parent as? ViewGroup)?.removeView(wv)
            if (wasIncognito) {
                wv.clearHistory()
                wv.clearCache(true)
                wv.clearFormData()
            }
            wv.stopLoading()
            wv.destroy()
        }
        removed.thumbnail?.recycle()
        removed.thumbnail = null

        if (wasIncognito && tabs.none { it.isIncognito }) {
            runCatching {
                CookieManager.getInstance().removeSessionCookies(null)
                WebStorage.getInstance().deleteAllData()
            }
        }

        if (tabs.isEmpty()) {
            val fresh = createTab()
            return fresh
        }
        if (activeTabId == tabId) {
            val nextIdx = idx.coerceAtMost(tabs.lastIndex)
            activeTabId = tabs[nextIdx].id
        }
        return getActiveTab()
    }

    fun destroyAll() {
        for (tab in tabs) {
            tab.webView?.let { wv ->
                (wv.parent as? ViewGroup)?.removeView(wv)
                wv.destroy()
            }
            tab.thumbnail?.recycle()
        }
        tabs.clear()
    }

    companion object {
        const val MAX_LIVE_WEBVIEWS = 3
    }
}
