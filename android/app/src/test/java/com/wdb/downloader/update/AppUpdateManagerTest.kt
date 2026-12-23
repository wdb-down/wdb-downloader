/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.update

import kotlinx.coroutines.test.runTest
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import okio.Buffer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.security.MessageDigest

class AppUpdateManagerTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    private lateinit var server: MockWebServer

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun semverAndAbiSelectionWorkCorrectly() {
        assertTrue(AppUpdateManager.isNewerVersion("1.0.0", "v1.0.2"))
        assertTrue(AppUpdateManager.isNewerVersion("1.0.2", "1.1.0"))
        assertFalse(AppUpdateManager.isNewerVersion("1.0.2", "v1.0.2"))
        assertFalse(AppUpdateManager.isNewerVersion("1.1.0", "v1.0.9"))

        assertEquals("arm64-v8a", AppUpdateManager.selectPreferredAbi(arrayOf("arm64-v8a", "armeabi-v7a")))
        assertEquals("armeabi-v7a", AppUpdateManager.selectPreferredAbi(arrayOf("armeabi-v7a")))
    }

    @Test
    fun checksUpdateSelectsMatchingAbiAndVerifiesSha256() = runTest {
        val arm64Bytes = "APK_ARM64_BINARY_PAYLOAD".toByteArray() + ByteArray(512) { 0x11 }
        val arm32Bytes = "APK_ARM32_BINARY_PAYLOAD".toByteArray() + ByteArray(512) { 0x22 }
        val arm64Sha = sha256(arm64Bytes)
        val arm32Sha = sha256(arm32Bytes)
        val tag = "v1.0.2"

        val expandedHtml = """
            <ul>
              <li><a href="/wdb-down/wdb-downloader/releases/download/$tag/wdb-downloader-arm64-v8a-v1.0.2-release.apk">arm64</a></li>
              <li><a href="/wdb-down/wdb-downloader/releases/download/$tag/wdb-downloader-armeabi-v7a-v1.0.2-release.apk">arm32</a></li>
              <li><a href="/wdb-down/wdb-downloader/releases/download/$tag/SHA256SUMS.txt">sums</a></li>
            </ul>
        """.trimIndent()

        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                return when (request.path) {
                    "/wdb-down/wdb-downloader/releases/latest" -> MockResponse()
                        .setResponseCode(302)
                        .addHeader("Location", server.url("/wdb-down/wdb-downloader/releases/tag/$tag").toString())
                    "/wdb-down/wdb-downloader/releases/tag/$tag" -> MockResponse().setResponseCode(200).setBody("ok")
                    "/wdb-down/wdb-downloader/releases/expanded_assets/$tag" -> MockResponse()
                        .setResponseCode(200)
                        .setBody(expandedHtml)
                    "/wdb-down/wdb-downloader/releases/download/$tag/wdb-downloader-arm64-v8a-v1.0.2-release.apk" ->
                        MockResponse().setResponseCode(200).setBody(Buffer().write(arm64Bytes))
                    "/wdb-down/wdb-downloader/releases/download/$tag/wdb-downloader-armeabi-v7a-v1.0.2-release.apk" ->
                        MockResponse().setResponseCode(200).setBody(Buffer().write(arm32Bytes))
                    "/wdb-down/wdb-downloader/releases/download/$tag/SHA256SUMS.txt" ->
                        MockResponse().setResponseCode(200).setBody(
                            "$arm64Sha  wdb-downloader-arm64-v8a-v1.0.2-release.apk\n" +
                                "$arm32Sha  wdb-downloader-armeabi-v7a-v1.0.2-release.apk\n"
                        )
                    else -> MockResponse().setResponseCode(404)
                }
            }
        }

        val mgr = AppUpdateManager(
            client = OkHttpClient.Builder().followRedirects(true).build(),
            releasesBaseUrl = server.url("/wdb-down/wdb-downloader/releases").toString(),
            apiLatestUrl = server.url("/api/latest").toString(),
            apiReleasesUrl = server.url("/api/releases").toString()
        )

        val checkArm64 = mgr.checkForUpdate(currentVersion = "1.0.0", supportedAbis = arrayOf("arm64-v8a"))
        assertTrue(checkArm64.hasUpdate)
        assertEquals(tag, checkArm64.latestVersion)
        assertEquals("wdb-downloader-arm64-v8a-v1.0.2-release.apk", checkArm64.apkAsset?.name)
        assertNotNull(checkArm64.sha256SumsUrl)

        val checkArm32 = mgr.checkForUpdate(currentVersion = "1.0.0", supportedAbis = arrayOf("armeabi-v7a"))
        assertTrue(checkArm32.hasUpdate)
        assertEquals("wdb-downloader-armeabi-v7a-v1.0.2-release.apk", checkArm32.apkAsset?.name)
    }

    @Test
    fun mixedReleasesSkipPcOnlyReleaseAndSelectAndroidApk() = runTest {
        val apkBytes = "APK_ARM64_BINARY_PAYLOAD".toByteArray() + ByteArray(64) { 0x33 }
        val apkSha = sha256(apkBytes)
        val pcRelease = """
            {
              "tag_name": "v1.0.3",
              "draft": false,
              "prerelease": false,
              "assets": [
                { "name": "WDB-Downloader-x86_64.AppImage", "browser_download_url": "http://example.com/appimage" }
              ]
            }
        """.trimIndent()
        val androidRelease = """
            {
              "tag_name": "android-v1.0.0",
              "draft": false,
              "prerelease": false,
              "assets": [
                { "name": "wdb-downloader-arm64-v8a-v1.0.0-release.apk", "browser_download_url": "http://example.com/arm64.apk" },
                { "name": "SHA256SUMS.txt", "browser_download_url": "http://example.com/sums" }
              ]
            }
        """.trimIndent()
        val json = "[$pcRelease,$androidRelease]"

        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.path?.substringBefore("?").orEmpty()
                return when {
                    path.startsWith("/releases") -> MockResponse().setResponseCode(200).setBody(json)
                    path == "/files/arm64.apk" -> MockResponse().setResponseCode(200).setBody(Buffer().write(apkBytes))
                    path == "/files/sums" -> MockResponse().setResponseCode(200).setBody("$apkSha  wdb-downloader-arm64-v8a-v1.0.0-release.apk\n")
                    else -> MockResponse().setResponseCode(404)
                }
            }
        }

        val mgr = AppUpdateManager(
            client = OkHttpClient.Builder().followRedirects(true).build(),
            releasesBaseUrl = server.url("/wdb-down/wdb-downloader/releases").toString(),
            apiReleasesUrl = server.url("/releases?per_page=10").toString()
        )

        val check = mgr.checkForUpdate(currentVersion = "0.9.0", supportedAbis = arrayOf("arm64-v8a"))
        assertTrue(check.hasUpdate)
        assertEquals("android-v1.0.0", check.latestVersion)
        assertEquals("wdb-downloader-arm64-v8a-v1.0.0-release.apk", check.apkAsset?.name)
        assertNotNull(check.sha256SumsUrl)
    }


    private fun sha256(bytes: ByteArray): String {
        return MessageDigest.getInstance("SHA-256")
            .digest(bytes)
            .joinToString("") { "%02x".format(it) }
    }
}

