/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.engine

import java.io.File
import java.nio.charset.StandardCharsets

/**
 * Utility for filename sanitization, Cloudflare token cleanup, file-type icon prefixes,
 * default category directory mapping, and `.wdb_parts` staging directory management.
 * Ported faithfully from `wdb_engine.py` and `wdb-downloader.py`.
 */
object FileSanitizer {

    const val PARTS_SUBDIR_NAME = ".wdb_parts"
    const val DEFAULT_ANDROID_DOWNLOAD_DIR = "/storage/emulated/0/Download"

    val DEFAULT_CATEGORY_FOLDERS = listOf(
        "Compressed",
        "Documents",
        "Music",
        "Pictures",
        "Videos"
    )

    const val CAT_COMPRESSED = 0
    const val CAT_DOCUMENTS = 1
    const val CAT_MUSIC = 2
    const val CAT_PICTURES = 3
    const val CAT_VIDEOS = 4
    const val CAT_GENERAL = 5
    const val CAT_CUSTOM = 6

    private val ICON_PREFIX_REGEX = Regex("^(?:🎬|🎵|📄|📦|🖼️|🌐)\\s+")
    private val CONTROL_CHARS_REGEX = Regex("[\\x00-\\x1f\\x7f]+")
    private val ILLEGAL_CHARS_REGEX = Regex("[\\\\/:*?\"<>|]+")
    private val WHITESPACE_REGEX = Regex("\\s+")
    private val DOUBLE_EXT_REGEX = Regex(
        "(\\.(?:mp4|mkv|webm|ts|avi|mov|flv|mp3|m4a|flac|wav|opus|ogg|aac|zip|rar|7z|tar|gz|iso|pdf|epub|apk|exe|deb|jpg|jpeg|png|webp))\\1+$",
        RegexOption.IGNORE_CASE
    )
    private val CF_TOKEN_REGEX = Regex("[?&]__cf_chl_tk=[^&]*")

    private val VIDEO_EXTS = setOf(".mp4", ".mkv", ".webm", ".ts", ".avi", ".mov", ".flv")
    private val AUDIO_EXTS = setOf(".mp3", ".m4a", ".flac", ".wav", ".opus", ".ogg", ".aac")
    private val ARCHIVE_EXTS = setOf(".zip", ".rar", ".7z", ".tar", ".gz", ".iso", ".apk", ".exe", ".deb", ".appimage")
    private val DOC_EXTS = setOf(".pdf", ".doc", ".docx", ".txt", ".epub", ".rtf", ".xls", ".xlsx", ".ppt", ".csv")
    private val IMAGE_EXTS = setOf(".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg")

    fun dapatkanFolderPart(targetDir: String): String {
        return File(targetDir, PARTS_SUBDIR_NAME).path
    }

    fun hapusFolderPartJikaKosong(targetDir: String?): Boolean {
        if (targetDir.isNullOrBlank()) return false
        val pDir = File(dapatkanFolderPart(targetDir))
        return try {
            if (pDir.isDirectory && (pDir.list()?.isEmpty() == true)) {
                pDir.delete()
            } else {
                false
            }
        } catch (_: Exception) {
            false
        }
    }

    fun beriIkonNama(nama: String): String {
        val bersih = bersihkanIkonNama(nama)
        val nLow = bersih.lowercase()
        return when {
            VIDEO_EXTS.any { nLow.endsWith(it) } -> "🎬 $bersih"
            AUDIO_EXTS.any { nLow.endsWith(it) } -> "🎵 $bersih"
            ARCHIVE_EXTS.any { nLow.endsWith(it) } -> "📦 $bersih"
            DOC_EXTS.any { nLow.endsWith(it) } -> "📄 $bersih"
            IMAGE_EXTS.any { nLow.endsWith(it) } -> "🖼️ $bersih"
            else -> "🌐 $bersih"
        }
    }

    fun bersihkanIkonNama(nama: String): String {
        return ICON_PREFIX_REGEX.replace(nama, "")
    }

    fun sanitasiNamaFile(nama: String?, maxBytes: Int = 180): String {
        if (nama.isNullOrBlank()) return ""
        var bersih = bersihkanIkonNama(nama).trim()
        // Match Python os.path.basename on POSIX
        val slashIdx = bersih.lastIndexOf('/')
        if (slashIdx >= 0) {
            bersih = bersih.substring(slashIdx + 1)
        }
        bersih = CONTROL_CHARS_REGEX.replace(bersih, "")
        bersih = ILLEGAL_CHARS_REGEX.replace(bersih, "_")
        bersih = WHITESPACE_REGEX.replace(bersih, " ")
            .trimStart('.')
            .trimEnd('.', ' ')
            .trim()
        bersih = DOUBLE_EXT_REGEX.replace(bersih, "$1")
        if (bersih.isEmpty()) return ""

        val dotIdx = bersih.lastIndexOf('.')
        var stem: String
        var ext: String
        if (dotIdx > 0) {
            stem = bersih.substring(0, dotIdx)
            ext = bersih.substring(dotIdx)
        } else {
            stem = bersih
            ext = ""
        }

        if (ext.toByteArray(StandardCharsets.UTF_8).size > 20) {
            stem = bersih
            ext = ""
        }

        val extBytes = ext.toByteArray(StandardCharsets.UTF_8).size
        val limitStem = maxOf(32, maxBytes - extBytes)
        if (stem.toByteArray(StandardCharsets.UTF_8).size > limitStem) {
            stem = truncateUtf8ByBytes(stem, limitStem).trimEnd('.', ' ')
        }
        return "$stem$ext".trim()
    }

    private fun truncateUtf8ByBytes(input: String, maxBytes: Int): String {
        if (maxBytes <= 0) return ""
        val sb = StringBuilder()
        var currentBytes = 0
        var i = 0
        while (i < input.length) {
            val cp = input.codePointAt(i)
            val charStr = String(Character.toChars(cp))
            val charBytes = charStr.toByteArray(StandardCharsets.UTF_8).size
            if (currentBytes + charBytes > maxBytes) break
            sb.append(charStr)
            currentBytes += charBytes
            i += Character.charCount(cp)
        }
        return sb.toString()
    }

    fun bersihkanUrlCloudflare(url: String): String {
        if (!url.contains("__cf_chl_tk=")) return url
        var cleaned = CF_TOKEN_REGEX.replace(url, "")
        if (!cleaned.contains('?') && cleaned.contains('&')) {
            cleaned = cleaned.replaceFirst('&', '?')
        }
        return cleaned.trimEnd('?', '&')
    }

    fun siapkanFolderKategoriDefault(baseDownloadDir: String = DEFAULT_ANDROID_DOWNLOAD_DIR): List<String> {
        val base = File(baseDownloadDir)
        runCatching { base.mkdirs() }
        return listOf(normalisasiPath(base.path))
    }

    fun dapatkanSetFolderDefault(baseDownloadDir: String = DEFAULT_ANDROID_DOWNLOAD_DIR): Set<String> {
        val baseNorm = normalisasiPath(baseDownloadDir)
        val set = linkedSetOf(baseNorm)
        for (sub in DEFAULT_CATEGORY_FOLDERS) {
            set.add(normalisasiPath(File(baseNorm, sub).path))
        }
        return set
    }

    fun deteksiIdxKategoriFolder(
        url: String = "",
        filename: String = "",
        fmtIdx: Int? = null
    ): Int {
        if (fmtIdx != null) {
            if (fmtIdx in 5..9) return CAT_MUSIC
            if (fmtIdx in 0..4) return CAT_VIDEOS
        }
        val teks = "${filename.trim()} ${url.trim()}".lowercase()
        return when {
            ARCHIVE_EXTS.any { teks.contains(it) } -> CAT_COMPRESSED
            DOC_EXTS.any { teks.contains(it) } -> CAT_DOCUMENTS
            AUDIO_EXTS.any { teks.contains(it) } -> CAT_MUSIC
            IMAGE_EXTS.any { teks.contains(it) } -> CAT_PICTURES
            VIDEO_EXTS.any { teks.contains(it) } ||
                listOf(".m3u8", ".mpd", "youtu", "tiktok", "instagram", "facebook", "fb.watch")
                    .any { teks.contains(it) } -> CAT_VIDEOS
            else -> CAT_GENERAL
        }
    }

    fun pathDariIdxKategori(
        catIdx: Int,
        baseDownloadDir: String = DEFAULT_ANDROID_DOWNLOAD_DIR,
        createIfMissing: Boolean = true
    ): String {
        val target = File(baseDownloadDir)
        if (createIfMissing) {
            runCatching { target.mkdirs() }
        }
        return normalisasiPath(target.path)
    }

    fun idxKategoriDariPath(
        pathDir: String,
        baseDownloadDir: String = DEFAULT_ANDROID_DOWNLOAD_DIR
    ): Int {
        val p = normalisasiPath(pathDir)
        val baseNorm = normalisasiPath(baseDownloadDir)
        if (p == baseNorm) return CAT_GENERAL
        DEFAULT_CATEGORY_FOLDERS.forEachIndexed { idx, sub ->
            if (p == normalisasiPath(File(baseNorm, sub).path)) {
                return idx
            }
        }
        return CAT_CUSTOM
    }

    fun dapatkanFolderKategoriDefault(
        url: String = "",
        filename: String = "",
        fmtIdx: Int? = null,
        baseDownloadDir: String = DEFAULT_ANDROID_DOWNLOAD_DIR,
        createIfMissing: Boolean = true
    ): String {
        val target = File(baseDownloadDir)
        if (createIfMissing) {
            runCatching { target.mkdirs() }
        }
        return normalisasiPath(target.path)
    }

    fun normalisasiPath(rawPath: String?): String {
        if (rawPath.isNullOrBlank()) return ""
        val trimmed = rawPath.trim()
        val isAbsolute = trimmed.startsWith("/")
        val segments = ArrayList<String>()
        for (part in trimmed.split('/')) {
            when {
                part.isEmpty() || part == "." -> continue
                part == ".." -> {
                    if (segments.isNotEmpty() && segments.last() != "..") {
                        segments.removeAt(segments.lastIndex)
                    } else if (!isAbsolute) {
                        segments.add("..")
                    }
                }
                else -> segments.add(part)
            }
        }
        val joined = segments.joinToString("/")
        return when {
            isAbsolute -> "/$joined"
            joined.isEmpty() -> "."
            else -> joined
        }
    }

    fun stripAutoSubfolderAngka(pathDir: String?): String {
        val p = normalisasiPath(pathDir)
        if (p.isEmpty()) return ""
        val f = File(p)
        val bn = f.name
        val parent = f.parent ?: return p
        if (bn.isNotEmpty() && bn.all { it.isDigit() } && parent != p && parent != "/") {
            return parent
        }
        return p
    }

    /**
     * Allocates the next numbered auto-subfolder (`/1`, `/2`, ...) under [baseDir],
     * matching desktop `mulai_unduh()` behavior.
     */
    fun resolveAutoSubfolder(baseDir: String, create: Boolean = true): String {
        val base = File(baseDir)
        if (create) runCatching { base.mkdirs() }
        return normalisasiPath(base.path)
    }

    fun fmtUkuranBytes(bytes: Long): String {
        return when {
            bytes < 1024L -> "$bytes B"
            bytes < 1024L * 1024L -> String.format(java.util.Locale.US, "%.1f KiB", bytes / 1024.0)
            bytes < 1024L * 1024L * 1024L -> String.format(java.util.Locale.US, "%.1f MiB", bytes / (1024.0 * 1024.0))
            else -> String.format(java.util.Locale.US, "%.2f GiB", bytes / (1024.0 * 1024.0 * 1024.0))
        }
    }
}
