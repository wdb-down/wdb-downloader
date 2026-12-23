/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

/**
 * Cleans raw YouTube titles into a human-readable title, rejecting generic "YouTube" / empty.
 */
object YouTubeTitleCleaner {

    fun clean(raw: String?): String? {
        var t = raw?.trim().orEmpty()
        if (t.isEmpty()) return null
        // Remove notification count prefix like "(3) ".
        t = t.replace(Regex("^\\(\\d+\\)\\s*"), "").trim()
        // Remove trailing " - YouTube" suffix.
        t = t.replace(Regex("\\s*[-–—]\\s*YouTube\\s*$", RegexOption.IGNORE_CASE), "").trim()
        if (t.isEmpty()) return null
        if (t.equals("YouTube", ignoreCase = true)) return null
        return t
    }
}

// Aliases for discoverability.
object YouTubeTitleSanitizer {
    fun clean(raw: String?) = YouTubeTitleCleaner.clean(raw)
}

object YouTubeTitleExtractor {
    fun clean(raw: String?) = YouTubeTitleCleaner.clean(raw)
}