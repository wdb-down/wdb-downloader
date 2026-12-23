/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.atomic.AtomicBoolean

class LocalBridgeServerTest {

    private val client = OkHttpClient()
    private val captured = CopyOnWriteArrayList<String>()
    private val activeGate = AtomicBoolean(false)
    private lateinit var server: LocalBridgeServer

    @Before
    fun setUp() {
        server = LocalBridgeServer(
            port = 0,
            isUrlActiveFn = { activeGate.get() },
            onDownloadReq = { url, _, _, _ -> captured.add(url) }
        )
        assertTrue(server.start())
    }

    @After
    fun tearDown() {
        server.stop()
    }

    @Test
    fun enforcesExtensionOriginAndActiveDuplicateGateAndToken() {
        val base = "http://127.0.0.1:${server.actualPort}"
        val jsonType = "application/json; charset=utf-8".toMediaType()
        val body = """{"url":"https://example.com/video.mp4","referer":"https://example.com/","headers":{"X-Test":"1"}}"""

        // 1. Reject web page Origin
        val evilReq = Request.Builder()
            .url("$base/download")
            .header("Origin", "https://evil.example")
            .post(body.toRequestBody(jsonType))
            .build()
        client.newCall(evilReq).execute().use { resp ->
            assertEquals(403, resp.code)
        }

        // 2. Allow moz-extension:// Origin
        val extReq = Request.Builder()
            .url("$base/download")
            .header("Origin", "moz-extension://abcdef-1234")
            .post(body.toRequestBody(jsonType))
            .build()
        client.newCall(extReq).execute().use { resp ->
            assertEquals(200, resp.code)
            assertEquals("moz-extension://abcdef-1234", resp.header("Access-Control-Allow-Origin"))
        }
        assertEquals(1, captured.size)

        // 3. Anti-duplicate gate only blocks active downloads
        activeGate.set(true)
        client.newCall(extReq).execute().use { resp ->
            assertEquals(200, resp.code)
            assertEquals("Sedang Diunduh!", resp.body?.string())
        }
        assertEquals(1, captured.size)

        // 4. /focus rejects missing token and accepts valid token
        client.newCall(Request.Builder().url("$base/focus").build()).execute().use { resp ->
            assertEquals(403, resp.code)
        }
        client.newCall(
            Request.Builder()
                .url("$base/focus")
                .header("X-WDB-Token", server.sessionToken)
                .build()
        ).execute().use { resp ->
            assertEquals(200, resp.code)
        }
    }
}
