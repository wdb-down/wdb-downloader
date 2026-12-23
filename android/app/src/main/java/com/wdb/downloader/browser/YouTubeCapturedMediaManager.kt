/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

/**
 * Manages the captured-media list for a single browser tab with YouTube SPA awareness:
 * - clears old items when videoId changes
 * - registers/updates the canonical YouTube URL in place (no duplicates)
 * - suppresses raw googlevideo.com/videoplayback chunks when canonical is active
 */
class YouTubeCapturedMediaManager {

    var currentVideoId: String? = null
        private set
    var canonicalUrl: String? = null
        private set

    val capturedMedia: LinkedHashMap<String, CapturedMediaItem> = linkedMapOf()

    fun onNavigatedToVideo(videoId: String, pageUrl: String, title: String?): Boolean {
        val canonical = YouTubeUrlNormalizer.canonicalUrl(pageUrl) ?: return false
        if (videoId != currentVideoId) {
            capturedMedia.clear()
            currentVideoId = videoId
        }
        canonicalUrl = canonical
        val cleanTitle = YouTubeTitleCleaner.clean(title)
            ?: YouTubeTitleCleaner.clean(currentVideoId?.let { null })
        val resolvedTitle = cleanTitle ?: "YouTube Video"
        val existing = capturedMedia[canonical]
        if (existing == null) {
            capturedMedia[canonical] = CapturedMediaItem(
                url = canonical,
                referer = pageUrl,
                title = resolvedTitle,
                kind = "youtube",
                headers = emptyMap(),
                suggestedTitle = resolvedTitle,
                streamType = "YOUTUBE",
                variantLabel = "yt-dlp"
            )
        } else {
            capturedMedia[canonical] = existing.copy(
                title = resolvedTitle,
                suggestedTitle = resolvedTitle
            )
        }
        return true
    }

    fun onNavigatedAwayFromYouTube() {
        if (currentVideoId != null) {
            capturedMedia.clear()
            currentVideoId = null
            canonicalUrl = null
        }
    }

    fun updateTitle(title: String?) {
        val clean = YouTubeTitleCleaner.clean(title) ?: return
        val url = canonicalUrl ?: return
        val existing = capturedMedia[url] ?: return
        capturedMedia[url] = existing.copy(
            title = clean,
            suggestedTitle = clean
        )
    }

    fun shouldSuppressNetworkMedia(url: String): Boolean {
        val cu = canonicalUrl ?: return false
        val low = url.lowercase()
        return low.contains("googlevideo.com") && low.contains("videoplayback")
    }

    fun registerNetworkMedia(item: CapturedMediaItem): Boolean {
        if (shouldSuppressNetworkMedia(item.url)) return false
        capturedMedia[item.url] = item
        return true
    }
}