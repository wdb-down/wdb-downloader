/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.update

import android.content.Context
import android.content.Intent
import android.os.Build
import android.provider.Settings
import androidx.core.content.FileProvider
import com.google.gson.JsonParser
import com.wdb.downloader.BuildConfig
import com.wdb.downloader.engine.YtDlpUpdater
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.util.concurrent.TimeUnit

/**
 * Checks for APK updates from GitHub Releases (`wdb-down/wdb-downloader`),
 * selects the APK matching the device ABI (`arm64-v8a` or `armeabi-v7a`),
 * verifies its SHA-256 against `SHA256SUMS.txt` when available,
 * and launches installation via `FileProvider` + `ACTION_INSTALL_PACKAGE`.
 */
class AppUpdateManager(
    private val client: OkHttpClient = OkHttpClient.Builder()
        .followRedirects(true)
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .build(),
    private val releasesBaseUrl: String = GITHUB_RELEASES_BASE_URL,
    private val apiLatestUrl: String = GITHUB_API_LATEST_URL,
    private val apiReleasesUrl: String = GITHUB_API_RELEASES_URL,
    private val apiReleasesListUrl: String = apiReleasesUrl,
    private val releasesListUrl: String = apiReleasesListUrl,
    private val releasesUrl: String = releasesListUrl
) {

    private val releasesListEndpoint: String =
        if (releasesUrl != GITHUB_API_RELEASES_URL) releasesUrl
        else if (releasesListUrl != GITHUB_API_RELEASES_URL) releasesListUrl
        else if (apiReleasesListUrl != GITHUB_API_RELEASES_URL) apiReleasesListUrl
        else if (apiReleasesUrl != GITHUB_API_RELEASES_URL) apiReleasesUrl
        else apiReleasesUrl

    data class ReleaseAsset(
        val name: String,
        val downloadUrl: String
    )

    private data class ReleaseInfo(
        val tag: String,
        val assets: List<ReleaseAsset>
    )

    data class UpdateCheckResult(
        val hasUpdate: Boolean,
        val currentVersion: String,
        val latestVersion: String,
        val apkAsset: ReleaseAsset? = null,
        val sha256SumsUrl: String? = null,
        val errorMessage: String? = null
    )

    data class DownloadInstallResult(
        val success: Boolean,
        val apkFile: File? = null,
        val errorMessage: String? = null
    )

    suspend fun checkForUpdate(
        currentVersion: String = BuildConfig.VERSION_NAME,
        supportedAbis: Array<String> = Build.SUPPORTED_ABIS
    ): UpdateCheckResult = withContext(Dispatchers.IO) {
        try {
            val preferredAbi = selectPreferredAbi(supportedAbis)
            val release = resolveUpdateRelease(preferredAbi)
                ?: return@withContext UpdateCheckResult(
                    hasUpdate = false,
                    currentVersion = currentVersion,
                    latestVersion = "",
                    errorMessage = "Unable to resolve latest release tag"
                )

            val tag = release.tag
            if (!isNewerVersion(currentVersion, tag)) {
                return@withContext UpdateCheckResult(
                    hasUpdate = false,
                    currentVersion = currentVersion,
                    latestVersion = tag
                )
            }

            val assets = release.assets.ifEmpty { fetchReleaseAssets(tag) }
            val apkAsset = selectApkAssetForAbi(assets, preferredAbi, tag)
            val sumsAsset = assets.firstOrNull {
                it.name.equals("SHA256SUMS.txt", ignoreCase = true) ||
                    it.name.equals("SHA2-256SUMS", ignoreCase = true)
            }

            UpdateCheckResult(
                hasUpdate = apkAsset != null,
                currentVersion = currentVersion,
                latestVersion = tag,
                apkAsset = apkAsset,
                sha256SumsUrl = sumsAsset?.downloadUrl
            )
        } catch (e: Exception) {
            UpdateCheckResult(
                hasUpdate = false,
                currentVersion = currentVersion,
                latestVersion = "",
                errorMessage = e.message ?: "Update check failed"
            )
        }
    }

    suspend fun downloadAndVerifyApk(
        context: Context,
        checkResult: UpdateCheckResult
    ): DownloadInstallResult = withContext(Dispatchers.IO) {
        val asset = checkResult.apkAsset
            ?: return@withContext DownloadInstallResult(false, errorMessage = "No matching APK asset found")

        val updatesDir = File(context.cacheDir, "updates").apply { mkdirs() }
        val tmpFile = File(updatesDir, "${asset.name}.tmp")
        val targetFile = File(updatesDir, asset.name)

        try {
            val req = Request.Builder().url(asset.downloadUrl).header("User-Agent", USER_AGENT).build()
            client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) {
                    return@withContext DownloadInstallResult(false, errorMessage = "HTTP ${resp.code}")
                }
                val stream = resp.body?.byteStream()
                    ?: return@withContext DownloadInstallResult(false, errorMessage = "Empty APK response")
                tmpFile.outputStream().use { out -> stream.copyTo(out, bufferSize = 65536) }
            }

            val sumsUrl = checkResult.sha256SumsUrl
            if (!sumsUrl.isNullOrBlank()) {
                val sumsReq = Request.Builder().url(sumsUrl).header("User-Agent", USER_AGENT).build()
                val sumsText = runCatching {
                    client.newCall(sumsReq).execute().use { r ->
                        if (r.isSuccessful) r.body?.string().orEmpty() else ""
                    }
                }.getOrDefault("")

                if (sumsText.isNotBlank()) {
                    val expectedSha = YtDlpUpdater.ambilSha256DariSums(sumsText, asset.name)
                    if (expectedSha.isEmpty()) {
                        return@withContext DownloadInstallResult(
                            false,
                            errorMessage = "Checksum entry missing for ${asset.name}"
                        )
                    }
                    val actualSha = YtDlpUpdater.sha256File(tmpFile).lowercase()
                    if (actualSha != expectedSha) {
                        return@withContext DownloadInstallResult(
                            false,
                            errorMessage = "SHA-256 verification failed"
                        )
                    }
                }
            }

            if (targetFile.exists()) targetFile.delete()
            if (!tmpFile.renameTo(targetFile)) {
                tmpFile.copyTo(targetFile, overwrite = true)
            }
            DownloadInstallResult(success = true, apkFile = targetFile)
        } catch (e: Exception) {
            DownloadInstallResult(false, errorMessage = e.message ?: "Download failed")
        } finally {
            if (tmpFile.exists()) runCatching { tmpFile.delete() }
        }
    }

    fun triggerApkInstall(context: Context, apkFile: File): Boolean {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !context.packageManager.canRequestPackageInstalls()) {
            val permIntent = Intent(
                Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                android.net.Uri.parse("package:${context.packageName}")
            ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(permIntent)
            return false
        }
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", apkFile)
        @Suppress("DEPRECATION")
        val installIntent = Intent(Intent.ACTION_INSTALL_PACKAGE).apply {
            data = uri
            flags = Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK
            putExtra(Intent.EXTRA_NOT_UNKNOWN_SOURCE, true)
        }
        return runCatching {
            context.startActivity(installIntent)
            true
        }.getOrElse {
            val fallback = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                flags = Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK
            }
            runCatching {
                context.startActivity(fallback)
                true
            }.getOrDefault(false)
        }
    }

    private fun resolveUpdateRelease(preferredAbi: String): ReleaseInfo? {
        val releases = fetchReleasesFromList()
        for (rel in releases) {
            if (selectApkAssetForAbi(rel.assets, preferredAbi, rel.tag) != null) {
                return rel
            }
        }
        // Safe fallback when the releases list API is unavailable or rate-limited.
        val tag = resolveLatestTagViaWebRedirect() ?: resolveLatestTagViaApi() ?: return null
        val assets = fetchReleaseAssets(tag)
        if (selectApkAssetForAbi(assets, preferredAbi, tag) == null && releases.isNotEmpty()) {
            // Do not jump to a release without a matching APK if we already
            // enumerated releases; keep the newest APK-bearing release if any.
            val apkRelease = releases.firstOrNull {
                it.assets.any { a -> a.name.endsWith(".apk", ignoreCase = true) }
            }
            if (apkRelease != null) return apkRelease
        }
        return ReleaseInfo(tag, assets)
    }

    private fun fetchReleasesFromList(): List<ReleaseInfo> {
        return runCatching {
            val req = Request.Builder()
                .url(releasesListEndpoint)
                .header("User-Agent", USER_AGENT)
                .header("Accept", "application/vnd.github+json")
                .build()
            client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@use emptyList()
                val body = resp.body?.string().orEmpty()
                if (body.isBlank()) return@use emptyList()
                val arr = JsonParser.parseString(body).asJsonArray
                arr.mapNotNull { elem ->
                    if (!elem.isJsonObject) return@mapNotNull null
                    val o = elem.asJsonObject
                    val draft = o.get("draft")?.asBoolean ?: false
                    val prerelease = o.get("prerelease")?.asBoolean ?: false
                    if (draft || prerelease) return@mapNotNull null
                    val tag = o.get("tag_name")?.asString?.trim().orEmpty()
                    if (tag.isEmpty()) return@mapNotNull null
                    val assetsArr = o.getAsJsonArray("assets")
                    val assets = assetsArr?.mapNotNull { a ->
                        if (!a.isJsonObject) return@mapNotNull null
                        val ao = a.asJsonObject
                        val nm = ao.get("name")?.asString.orEmpty()
                        val dl = ao.get("browser_download_url")?.asString.orEmpty()
                        if (nm.isNotEmpty() && dl.isNotEmpty()) ReleaseAsset(nm, dl) else null
                    } ?: emptyList()
                    ReleaseInfo(tag, assets)
                }
            }
        }.getOrDefault(emptyList())
    }

    private fun resolveLatestTagViaWebRedirect(): String? {
        return runCatching {
            val req = Request.Builder()
                .url("$releasesBaseUrl/latest")
                .header("User-Agent", USER_AGENT)
                .build()
            client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@use null
                val finalUrl = resp.request.url.toString()
                RELEASE_TAG_REGEX.find(finalUrl)?.groupValues?.get(1)?.trim()
            }
        }.getOrNull()
    }

    private fun resolveLatestTagViaApi(): String? {
        return runCatching {
            val req = Request.Builder()
                .url(apiLatestUrl)
                .header("User-Agent", USER_AGENT)
                .header("Accept", "application/vnd.github+json")
                .build()
            client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@use null
                val body = resp.body?.string().orEmpty()
                val obj = JsonParser.parseString(body).asJsonObject
                obj.get("tag_name")?.asString?.trim()
            }
        }.getOrNull()
    }

    private fun fetchReleaseAssets(tag: String): List<ReleaseAsset> {
        val fromExpanded = runCatching {
            val expandedUrl = "$releasesBaseUrl/expanded_assets/$tag"
            val req = Request.Builder().url(expandedUrl).header("User-Agent", USER_AGENT).build()
            client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@use emptyList()
                val html = resp.body?.string().orEmpty()
                parseAssetsFromExpandedHtml(html, tag)
            }
        }.getOrDefault(emptyList())
        if (fromExpanded.isNotEmpty()) return fromExpanded

        return runCatching {
            val req = Request.Builder()
                .url(apiLatestUrl)
                .header("User-Agent", USER_AGENT)
                .header("Accept", "application/vnd.github+json")
                .build()
            client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@use emptyList()
                val obj = JsonParser.parseString(resp.body?.string().orEmpty()).asJsonObject
                val arr = obj.getAsJsonArray("assets") ?: return@use emptyList()
                arr.mapNotNull { elem ->
                    if (!elem.isJsonObject) return@mapNotNull null
                    val ao = elem.asJsonObject
                    val nm = ao.get("name")?.asString.orEmpty()
                    val dl = ao.get("browser_download_url")?.asString.orEmpty()
                    if (nm.isNotEmpty() && dl.isNotEmpty()) ReleaseAsset(nm, dl) else null
                }
            }
        }.getOrDefault(emptyList())
    }

    private fun parseAssetsFromExpandedHtml(html: String, tag: String): List<ReleaseAsset> {
        val out = mutableListOf<ReleaseAsset>()
        val seen = hashSetOf<String>()
        val regex = Regex("href=[\"']([^\"']*/releases/download/[^\"']+)[\"']", RegexOption.IGNORE_CASE)
        val baseOrigin = releasesBaseUrl.substringBefore("/wdb-down/")
        for (m in regex.findAll(html)) {
            val href = m.groupValues[1]
            val fullUrl = when {
                href.startsWith("http://") || href.startsWith("https://") -> href
                href.startsWith("/") -> "$baseOrigin$href"
                else -> "$releasesBaseUrl/download/$tag/$href"
            }
            val name = fullUrl.substringAfterLast('/').substringBefore('?')
            if (name.isNotEmpty() && seen.add(name)) {
                out += ReleaseAsset(name = name, downloadUrl = fullUrl)
            }
        }
        return out
    }

    companion object {
        const val GITHUB_RELEASES_BASE_URL = "https://github.com/wdb-down/wdb-downloader/releases"
        const val GITHUB_API_LATEST_URL = "https://api.github.com/repos/wdb-down/wdb-downloader/releases/latest"
        const val GITHUB_API_RELEASES_URL = "https://api.github.com/repos/wdb-down/wdb-downloader/releases?per_page=10"
        private const val USER_AGENT = "WDB-Downloader-Android"
        private val RELEASE_TAG_REGEX = Regex("/releases/tag/([^/?#]+)")

        fun selectPreferredAbi(supportedAbis: Array<String>): String {
            for (abi in supportedAbis) {
                if (abi.equals("arm64-v8a", ignoreCase = true)) return "arm64-v8a"
                if (abi.equals("armeabi-v7a", ignoreCase = true)) return "armeabi-v7a"
            }
            return "arm64-v8a"
        }

        fun selectApkAssetForAbi(
            assets: List<ReleaseAsset>,
            abi: String,
            tag: String
        ): ReleaseAsset? {
            val apkAssets = assets.filter { it.name.endsWith(".apk", ignoreCase = true) }
            val exact = apkAssets.firstOrNull { it.name.contains(abi, ignoreCase = true) }
            if (exact != null) return exact
            if (apkAssets.isNotEmpty()) {
                return apkAssets.firstOrNull { it.name.contains("universal", ignoreCase = true) }
                    ?: apkAssets.first()
            }
            return null
        }

        fun isNewerVersion(current: String, latest: String): Boolean {
            val curParts = parseSemver(current)
            val latParts = parseSemver(latest)
            val maxLen = maxOf(curParts.size, latParts.size)
            for (i in 0 until maxLen) {
                val c = curParts.getOrElse(i) { 0 }
                val l = latParts.getOrElse(i) { 0 }
                if (l > c) return true
                if (l < c) return false
            }
            return false
        }

        private fun parseSemver(raw: String): List<Int> {
            val clean = raw.trim().replace(Regex("^[^0-9]*"), "")
                .substringBefore('-')
                .substringBefore('+')
            return clean.split('.').mapNotNull { it.toIntOrNull() }
        }
    }
}
