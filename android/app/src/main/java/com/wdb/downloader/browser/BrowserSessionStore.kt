/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

import android.content.Context

object BrowserSessionStore {
    private const val PREFS_NAME = "wdb_browser_session"
    private const val KEY_SESSION = "session_json"

    fun save(context: Context, activeIndex: Int, tabs: List<BrowserTabSnapshot>) {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        prefs.edit().putString(KEY_SESSION, BrowserSessionCodec.encode(activeIndex, tabs)).apply()
    }

    fun load(context: Context): Pair<Int, List<BrowserTabSnapshot>> {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        return BrowserSessionCodec.decode(prefs.getString(KEY_SESSION, null))
    }

    fun clear(context: Context) {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        prefs.edit().remove(KEY_SESSION).apply()
    }
}