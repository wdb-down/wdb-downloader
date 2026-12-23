/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

/**
 * Cleans raw page titles into safe, human-readable media filenames for captured streams.
 */
object MediaTitleSanitizer {

    private val PREFIXES = listOf(
        "Nonton ", "Streaming ", "Download ", "Film ", "Watch ", "Nonton Film "
    )

    private val SUFFIX_PHRASES = listOf(
        "Sub Indo", "Subtitle Indonesia", "Full Movie", "Full HD", "HD", "4K"
    )

    private val SEPARATORS = listOf(" - ", " | ", " — ", " – ", " :: ")

    private val ILLEGAL_CHARS = Regex("[\\\\/:*?\"<>|\\r\\n\\t]")

    private val GENERIC_TITLES = setOf("loading", "untitled", "new tab", "")

    fun clean(rawTitle: String?, fallbackUrl: String): String {
        var title = rawTitle?.trim().orEmpty()

        val generic = isGeneric(title, fallbackUrl)
        if (generic) {
            title = filenameFromUrl(fallbackUrl)
        }

        // Cut site-name suffix after common separators.
        for (sep in SEPARATORS) {
            val idx = title.lowercase().indexOf(sep.lowercase())
            if (idx >= 0) {
                title = title.substring(0, idx)
            }
        }

        // Remove common prefixes / suffix phrases (case-insensitive), repeatedly.
        var changed = true
        while (changed) {
            changed = false
            val trimmed = title.trim()
            for (p in PREFIXES) {
                if (trimmed.startsWith(p, ignoreCase = true)) {
                    title = trimmed.substring(p.length).trimStart()
                    changed = true
                    break
                }
            }
            if (changed) continue
            val t2 = title.trim()
            for (s in SUFFIX_PHRASES) {
                if (t2.endsWith(s, ignoreCase = true)) {
                    title = t2.substring(0, t2.length - s.length).trimEnd()
                    changed = true
                    break
                }
            }
        }

        // Remove illegal file-system characters and collapse whitespace.
        title = ILLEGAL_CHARS.replace(title, " ")
        title = title.replace(Regex("\\s{2,}"), " ").trim().trimEnd('.', ' ')
        if (title.length > 100) {
            title = title.substring(0, 100).trim().trimEnd('.', ' ')
        }

        if (title.isEmpty() || isGeneric(title, fallbackUrl)) {
            val fb = filenameFromUrl(fallbackUrl)
            if (fb.isNotEmpty()) title = fb
        }
        if (title.isEmpty()) title = "media"
        return title
    }

    private fun isGeneric(title: String, fallbackUrl: String): Boolean {
        if (title.isEmpty()) return true
        if (title.lowercase() in GENERIC_TITLES) return true
        if (title == fallbackUrl) return true
        // Looks like a bare domain.
        if (Regex("^[a-zA-Z0-9][a-zA-Z0-9.-]*\\.[a-zA-Z]{2,}$").matches(title)) return true
        return false
    }

    fun filenameFromUrl(url: String): String {
        if (url.isBlank()) return ""
        val noQuery = url.substringBefore('?').substringBefore('#')
        val last = noQuery.substringAfterLast('/')
        val decoded = runCatching { java.net.URLDecoder.decode(last, "UTF-8") }.getOrDefault(last)
        return decoded.trim()
    }
}