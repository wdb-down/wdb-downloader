/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.engine

import android.content.Context
import com.wdb.downloader.WdbApplication
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

/**
 * Updates the `yt-dlp` binary into app-writable `filesDir` without root privileges,
 * verifying integrity against `SHA2-256SUMS` (ported from `_update_ytdlp_tanpa_api()` in `wdb_engine.py`).
 */
class YtDlpUpdater(
    private val client: OkHttpClient = OkHttpClient.Builder()
        .followRedirects(true)
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .build(),
    private val releasesBaseUrl: String = GITHUB_YTDLP_RELEASES_URL,
    private val minValidBinaryBytes: Long = 1024L * 1024L
) {

    data class UpdateResult(
        val success: Boolean,
        val message: String,
        val latestTag: String = "",
        val targetPath: String = ""
    )

    suspend fun updateToFilesDir(
        context: Context,
        currentVersion: String = "",
        isId: Boolean = true,
        onLog: (String) -> Unit = {}
    ): UpdateResult {
        WdbApplication.ensureRuntimeInitialized(context)
        val binDir = File(context.filesDir, "bin").apply { mkdirs() }
        val targetBin = File(binDir, "yt-dlp")
        val ytdlMirror = File(context.noBackupFilesDir, "youtubedl-android/yt-dlp/yt-dlp")
            .takeIf { it.parentFile?.exists() == true }
        return updateWithoutApi(
            targetBin = targetBin,
            currentVersion = currentVersion,
            assetName = "yt-dlp",
            mirrorBin = ytdlMirror,
            isId = isId,
            onLog = onLog
        )
    }

    suspend fun updateWithoutApi(
        targetBin: File,
        currentVersion: String = "",
        assetName: String = "yt-dlp",
        mirrorBin: File? = null,
        isId: Boolean = true,
        onLog: (String) -> Unit = {}
    ): UpdateResult = withContext(Dispatchers.IO) {
        try {
            targetBin.parentFile?.mkdirs()
            onLog("⚡ [WDB Fallback] Memeriksa versi yt-dlp terbaru lewat halaman rilis...\n")

            val latestReq = Request.Builder()
                .url("$releasesBaseUrl/latest")
                .header("User-Agent", USER_AGENT)
                .build()

            val finalUrl: String = client.newCall(latestReq).execute().use { resp ->
                if (!resp.isSuccessful) {
                    return@withContext UpdateResult(
                        success = false,
                        message = if (isId) {
                            "Gagal mengakses halaman rilis GitHub (HTTP ${resp.code})."
                        } else {
                            "Failed to reach GitHub releases page (HTTP ${resp.code})."
                        }
                    )
                }
                resp.request.url.toString()
            }

            val mTag = RELEASE_TAG_REGEX.find(finalUrl)
                ?: return@withContext UpdateResult(
                    success = false,
                    message = if (isId) {
                        "Gagal membaca tag versi terbaru dari halaman rilis GitHub."
                    } else {
                        "Failed to parse latest release tag from GitHub."
                    }
                )
            val latestTag = mTag.groupValues[1].trim()

            if (currentVersion.isNotBlank() && currentVersion.trim() == latestTag && targetBin.isFile) {
                onLog("✅ yt-dlp sudah versi terbaru ($latestTag).\n")
                return@withContext UpdateResult(
                    success = true,
                    message = if (isId) {
                        "Mesin yt-dlp sudah paling mutakhir ($latestTag)!"
                    } else {
                        "yt-dlp engine is already up to date ($latestTag)!"
                    },
                    latestTag = latestTag,
                    targetPath = targetBin.absolutePath
                )
            }

            val dlUrl = "$releasesBaseUrl/download/$latestTag/$assetName"
            onLog("⬇️ Mengunduh yt-dlp $latestTag ($assetName)...\n")

            val tmpFile = File.createTempFile("wdb_ytdlp_", ".tmp", targetBin.parentFile)
            try {
                val dlReq = Request.Builder()
                    .url(dlUrl)
                    .header("User-Agent", USER_AGENT)
                    .build()
                client.newCall(dlReq).execute().use { resp ->
                    if (!resp.isSuccessful) {
                        return@withContext UpdateResult(
                            success = false,
                            message = if (isId) {
                                "Gagal mengunduh yt-dlp $latestTag (HTTP ${resp.code})."
                            } else {
                                "Failed to download yt-dlp $latestTag (HTTP ${resp.code})."
                            }
                        )
                    }
                    val bodyStream = resp.body?.byteStream()
                        ?: return@withContext UpdateResult(
                            success = false,
                            message = if (isId) "Respons unduhan yt-dlp kosong." else "Empty yt-dlp download response."
                        )
                    tmpFile.outputStream().use { out ->
                        bodyStream.copyTo(out, bufferSize = 65536)
                    }
                }

                if (tmpFile.length() < minValidBinaryBytes) {
                    return@withContext UpdateResult(
                        success = false,
                        message = if (isId) {
                            "File unduhan yt-dlp tidak lengkap atau korup."
                        } else {
                            "Downloaded yt-dlp binary is incomplete or corrupted."
                        }
                    )
                }

                val sumsUrl = "$releasesBaseUrl/download/$latestTag/SHA2-256SUMS"
                onLog("🔐 Memverifikasi checksum SHA-256 dari SHA2-256SUMS...\n")
                val sumsText: String = runCatching {
                    val sumsReq = Request.Builder()
                        .url(sumsUrl)
                        .header("User-Agent", USER_AGENT)
                        .build()
                    client.newCall(sumsReq).execute().use { resp ->
                        if (!resp.isSuccessful) error("HTTP ${resp.code}")
                        resp.body?.string().orEmpty()
                    }
                }.getOrElse {
                    return@withContext UpdateResult(
                        success = false,
                        message = if (isId) {
                            "Gagal mengunduh berkas SHA2-256SUMS untuk verifikasi integritas yt-dlp."
                        } else {
                            "Failed to download SHA2-256SUMS for yt-dlp integrity verification."
                        }
                    )
                }

                val expectedSha = ambilSha256DariSums(sumsText, assetName)
                if (expectedSha.isEmpty()) {
                    return@withContext UpdateResult(
                        success = false,
                        message = if (isId) {
                            "Checksum untuk $assetName tidak ditemukan di SHA2-256SUMS."
                        } else {
                            "Checksum for $assetName not found in SHA2-256SUMS."
                        }
                    )
                }

                val actualSha = sha256File(tmpFile).lowercase()
                if (actualSha != expectedSha) {
                    return@withContext UpdateResult(
                        success = false,
                        message = if (isId) {
                            "Verifikasi SHA-256 yt-dlp GAGAL (file korup atau tidak asli). Pemasangan dibatalkan."
                        } else {
                            "yt-dlp SHA-256 verification FAILED (corrupted or tampered file). Installation aborted."
                        }
                    )
                }
                onLog("✅ Checksum SHA-256 cocok!\n")

                tmpFile.setExecutable(true, false)
                tmpFile.copyTo(targetBin, overwrite = true)
                targetBin.setExecutable(true, false)

                if (mirrorBin != null) {
                    runCatching {
                        mirrorBin.parentFile?.mkdirs()
                        targetBin.copyTo(mirrorBin, overwrite = true)
                        mirrorBin.setExecutable(true, false)
                    }
                }

                onLog("✅ yt-dlp berhasil diperbarui ke versi $latestTag!\n")
                UpdateResult(
                    success = true,
                    message = if (isId) {
                        "Mesin yt-dlp berhasil diperbarui ke $latestTag!"
                    } else {
                        "yt-dlp engine updated to $latestTag!"
                    },
                    latestTag = latestTag,
                    targetPath = targetBin.absolutePath
                )
            } finally {
                if (tmpFile.exists()) {
                    runCatching { tmpFile.delete() }
                }
            }
        } catch (e: Exception) {
            UpdateResult(
                success = false,
                message = e.message ?: "Unknown update error"
            )
        }
    }

    companion object {
        const val GITHUB_YTDLP_RELEASES_URL = "https://github.com/yt-dlp/yt-dlp/releases"
        private const val USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
        private val RELEASE_TAG_REGEX = Regex("/releases/tag/([^/?#]+)")
        private val SHA256_HEX_REGEX = Regex("^[0-9a-f]{64}$")
        private val WHITESPACE_SPLIT = Regex("\\s+")

        /**
         * Extracts the 64-character hex SHA-256 digest for [assetName] from `SHA2-256SUMS`.
         * Exact Kotlin port of `_ambil_sha256_dari_sums()` in `wdb_engine.py`.
         */
        fun ambilSha256DariSums(sumsText: String?, assetName: String?): String {
            val targetBn = File(assetName?.trim().orEmpty()).name
            if (sumsText.isNullOrBlank() || targetBn.isEmpty()) return ""
            for (rawLine in sumsText.lines()) {
                val trimmed = rawLine.trim()
                if (trimmed.isEmpty()) continue
                val parts = trimmed.split(WHITESPACE_SPLIT)
                if (parts.size >= 2) {
                    val digest = parts[0].trim().lowercase()
                    val fname = parts.last().trimStart('*').trim()
                    if (fname == targetBn && SHA256_HEX_REGEX.matches(digest)) {
                        return digest
                    }
                }
            }
            return ""
        }

        fun sha256File(file: File): String {
            val md = MessageDigest.getInstance("SHA-256")
            val buf = ByteArray(65536)
            file.inputStream().use { input ->
                while (true) {
                    val n = input.read(buf)
                    if (n <= 0) break
                    md.update(buf, 0, n)
                }
            }
            return md.digest().joinToString("") { "%02x".format(it) }
        }
    }
}
