/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

/**
 * Pure helpers to detect, parse and normalize YouTube video pages into a clean canonical URL
 * suitable for yt-dlp. No Android dependencies.
 */
object YouTubeUrlNormalizer {

    private val VIDEO_ID_REGEX = Regex("[A-Za-z0-9_-]+")

    fun isYouTubeUrl(url: String?): Boolean {
        val low = url?.lowercase().orEmpty()
        return low.contains("youtube.com") || low.contains("youtu.be")
    }

    fun extractVideoId(url: String?): String? {
        if (url.isNullOrBlank()) return null
        if (!isYouTubeUrl(url)) return null
        val low = url.lowercase()

        // youtu.be/<id>
        Regex("youtu\\.be/([A-Za-z0-9_-]+)", RegexOption.IGNORE_CASE).find(url)?.let {
            return it.groupValues[1]
        }
        // /shorts/<id>
        Regex("youtube\\.com/shorts/([A-Za-z0-9_-]+)", RegexOption.IGNORE_CASE).find(url)?.let {
            return it.groupValues[1]
        }
        // /live/<id>
        Regex("youtube\\.com/live/([A-Za-z0-9_-]+)", RegexOption.IGNORE_CASE).find(url)?.let {
            return it.groupValues[1]
        }
        // /embed/<id>
        Regex("youtube\\.com/embed/([A-Za-z0-9_-]+)", RegexOption.IGNORE_CASE).find(url)?.let {
            return it.groupValues[1]
        }
        // watch?v=<id>
        Regex("[?&]v=([A-Za-z0-9_-]+)", RegexOption.IGNORE_CASE).find(url)?.let {
            return it.groupValues[1]
        }
        // /watch/<id> (rare)
        Regex("youtube\\.com/watch/([A-Za-z0-9_-]+)", RegexOption.IGNORE_CASE).find(url)?.let {
            return it.groupValues[1]
        }
        return null
    }

    fun isVideoPage(url: String?): Boolean = extractVideoId(url) != null

    fun isIgnoredPage(url: String?): Boolean {
        if (url.isNullOrBlank()) return true
        if (!isYouTubeUrl(url)) return false
        return !isVideoPage(url)
    }

    fun canonicalUrl(url: String?): String? {
        val id = extractVideoId(url) ?: return null
        val low = url!!.lowercase()
        return if (low.contains("/shorts/")) {
            "https://www.youtube.com/shorts/$id"
        } else {
            "https://www.youtube.com/watch?v=$id"
        }
    }
}

// Convenience aliases for discoverability by tests / callers.
object YouTubeUrlParser {
    fun isYouTubeUrl(url: String?) = YouTubeUrlNormalizer.isYouTubeUrl(url)
    fun extractVideoId(url: String?) = YouTubeUrlNormalizer.extractVideoId(url)
    fun isVideoPage(url: String?) = YouTubeUrlNormalizer.isVideoPage(url)
    fun isIgnoredPage(url: String?) = YouTubeUrlNormalizer.isIgnoredPage(url)
    fun canonicalUrl(url: String?) = YouTubeUrlNormalizer.canonicalUrl(url)
}

object YouTubeVideoIdExtractor {
    fun extract(url: String?) = YouTubeUrlNormalizer.extractVideoId(url)
}

object YouTubeCanonicalUrl {
    fun normalize(url: String?) = YouTubeUrlNormalizer.canonicalUrl(url)
}