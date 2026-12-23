/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

import com.google.gson.Gson
import com.google.gson.annotations.SerializedName

data class BrowserTabSnapshot(
    val url: String = BrowserTabState.DEFAULT_HOME_URL,
    val title: String = "New Tab",
    val incognito: Boolean = false
)

data class BrowserSessionData(
    @SerializedName("activeIndex") val activeIndex: Int = 0,
    @SerializedName("tabs") val tabs: List<BrowserTabSnapshot> = emptyList()
)

object BrowserSessionCodec {
    private val gson = Gson()

    fun encode(activeIndex: Int, tabs: List<BrowserTabSnapshot>): String {
        val safeIndex = if (tabs.isEmpty()) 0 else activeIndex.coerceIn(0, tabs.lastIndex)
        return gson.toJson(BrowserSessionData(safeIndex, tabs))
    }

    fun decode(json: String?): Pair<Int, List<BrowserTabSnapshot>> {
        if (json.isNullOrBlank()) return 0 to emptyList()
        return runCatching {
            val data = gson.fromJson(json, BrowserSessionData::class.java)
            val tabs = data?.tabs ?: emptyList()
            val idx = if (tabs.isEmpty()) 0 else (data?.activeIndex ?: 0).coerceIn(0, tabs.lastIndex)
            idx to tabs
        }.getOrDefault(0 to emptyList())
    }

    fun fallbackToSearchEngine(tabs: List<BrowserTabSnapshot>): Boolean = tabs.isEmpty()
}