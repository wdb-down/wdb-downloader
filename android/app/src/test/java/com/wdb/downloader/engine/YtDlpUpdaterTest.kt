/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.engine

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
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.security.MessageDigest

class YtDlpUpdaterTest {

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
    fun ambilSha256DariSumsParsesValidAndIgnoresInvalid() {
        val validHash = "a".repeat(64)
        val sums = """
            $validHash  yt-dlp
            ${"b".repeat(64)}  *yt-dlp_linux
            short_hash  yt-dlp_bad
        """.trimIndent()

        assertEquals(validHash, YtDlpUpdater.ambilSha256DariSums(sums, "yt-dlp"))
        assertEquals("b".repeat(64), YtDlpUpdater.ambilSha256DariSums(sums, "yt-dlp_linux"))
        assertEquals("", YtDlpUpdater.ambilSha256DariSums(sums, "yt-dlp_bad"))
        assertEquals("", YtDlpUpdater.ambilSha256DariSums(sums, "nonexistent"))
    }

    @Test
    fun updateWithoutApiVerifiesSha256AndInstallsToWritableTarget() = runTest {
        val fakeBinBytes = "#!/usr/bin/env python3\n# yt-dlp test binary\n".toByteArray() + ByteArray(2048) { 0x41 }
        val expectedSha = MessageDigest.getInstance("SHA-256")
            .digest(fakeBinBytes)
            .joinToString("") { "%02x".format(it) }
        val tag = "2026.12.23"

        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                return when (request.path) {
                    "/releases/latest" -> MockResponse()
                        .setResponseCode(302)
                        .addHeader("Location", server.url("/releases/tag/$tag").toString())
                    "/releases/tag/$tag" -> MockResponse().setResponseCode(200).setBody("ok")
                    "/releases/download/$tag/yt-dlp" -> MockResponse()
                        .setResponseCode(200)
                        .setBody(Buffer().write(fakeBinBytes))
                    "/releases/download/$tag/SHA2-256SUMS" -> MockResponse()
                        .setResponseCode(200)
                        .setBody("$expectedSha  yt-dlp\n")
                    else -> MockResponse().setResponseCode(404)
                }
            }
        }

        val updater = YtDlpUpdater(
            client = OkHttpClient.Builder().followRedirects(true).build(),
            releasesBaseUrl = server.url("/releases").toString(),
            minValidBinaryBytes = 1024L
        )
        val binDir = tempFolder.newFolder("files", "bin")
        val targetBin = File(binDir, "yt-dlp")
        val mirrorBin = File(tempFolder.root, "mirror/yt-dlp")

        val res = updater.updateWithoutApi(
            targetBin = targetBin,
            currentVersion = "2026.01.01",
            assetName = "yt-dlp",
            mirrorBin = mirrorBin,
            isId = true
        )

        assertTrue(res.success)
        assertEquals(tag, res.latestTag)
        assertTrue(targetBin.isFile)
        assertTrue(mirrorBin.isFile)
        assertEquals(expectedSha, YtDlpUpdater.sha256File(targetBin))
    }

    @Test
    fun updateWithoutApiAbortsOnSha256Mismatch() = runTest {
        val fakeBinBytes = ByteArray(2048) { 0x5A }
        val wrongSha = "0".repeat(64)
        val tag = "2026.12.23"

        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                return when (request.path) {
                    "/releases/latest" -> MockResponse()
                        .setResponseCode(302)
                        .addHeader("Location", server.url("/releases/tag/$tag").toString())
                    "/releases/tag/$tag" -> MockResponse().setResponseCode(200).setBody("ok")
                    "/releases/download/$tag/yt-dlp" -> MockResponse()
                        .setResponseCode(200)
                        .setBody(Buffer().write(fakeBinBytes))
                    "/releases/download/$tag/SHA2-256SUMS" -> MockResponse()
                        .setResponseCode(200)
                        .setBody("$wrongSha  yt-dlp\n")
                    else -> MockResponse().setResponseCode(404)
                }
            }
        }

        val updater = YtDlpUpdater(
            client = OkHttpClient.Builder().followRedirects(true).build(),
            releasesBaseUrl = server.url("/releases").toString(),
            minValidBinaryBytes = 1024L
        )
        val binDir = tempFolder.newFolder("files_bad", "bin")
        val targetBin = File(binDir, "yt-dlp")

        val res = updater.updateWithoutApi(
            targetBin = targetBin,
            assetName = "yt-dlp",
            isId = true
        )

        assertFalse(res.success)
        assertTrue(res.message.contains("SHA-256"))
        assertFalse(targetBin.exists())
    }
}
