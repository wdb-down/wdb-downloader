/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.browser

import com.google.gson.Gson
import com.google.gson.JsonParser
import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.URLDecoder
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/**
 * Optional local HTTP bridge server on `127.0.0.1:6868` for Firefox/Kiwi/Mises browser extensions.
 * Mirrors `wdb_server.py` security & anti-duplicate rules:
 * - Strict `Host` validation (`127.0.0.1` / `localhost`)
 * - `Origin` / `Referer` validation (`chrome-extension://` or `moz-extension://`)
 * - Constant-time `X-WDB-Token` verification for `/focus`
 * - Active-download-only anti-duplicate gate (does not block paused/completed history items)
 */
class LocalBridgeServer(
    private val port: Int = DEFAULT_PORT,
    val sessionToken: String = generateSessionToken(),
    private val isUrlActiveFn: (String) -> Boolean,
    private val onDownloadReq: (url: String, referer: String, filename: String, headers: Map<String, String>) -> Unit,
    private val onFocusReq: () -> Unit = {}
) {

    private var serverSocket: ServerSocket? = null
    private var executor: ExecutorService? = null

    @Volatile
    private var running = false

    val actualPort: Int
        get() = serverSocket?.localPort ?: port

    @Synchronized
    fun start(): Boolean {
        if (running) return true
        return runCatching {
            val ss = ServerSocket(port, 50, InetAddress.getByName("127.0.0.1"))
            serverSocket = ss
            running = true
            val exec = Executors.newCachedThreadPool()
            executor = exec
            Thread {
                while (running) {
                    val client = runCatching { ss.accept() }.getOrNull() ?: break
                    exec.submit { handleClient(client) }
                }
            }.apply {
                name = "WdbLocalBridge-$port"
                isDaemon = true
                start()
            }
            true
        }.getOrDefault(false)
    }

    @Synchronized
    fun stop() {
        running = false
        runCatching { serverSocket?.close() }
        serverSocket = null
        runCatching { executor?.shutdownNow() }
        executor = null
    }

    fun isRunning(): Boolean = running

    private fun handleClient(socket: Socket) {
        socket.use { sock ->
            sock.soTimeout = 5000
            val input = BufferedInputStream(sock.getInputStream())
            val output = sock.getOutputStream()

            val headerBytes = readUntilHeadersEnd(input) ?: return
            val headerText = headerBytes.toString(Charsets.ISO_8859_1)
            val lines = headerText.split("\r\n")
            if (lines.isEmpty()) return

            val reqParts = lines[0].split(" ")
            if (reqParts.size < 2) return
            val method = reqParts[0].uppercase()
            val rawTarget = reqParts[1]

            val headers = linkedMapOf<String, String>()
            for (i in 1 until lines.size) {
                val line = lines[i]
                if (line.isBlank()) break
                val colon = line.indexOf(':')
                if (colon > 0) {
                    val k = line.substring(0, colon).trim().lowercase()
                    val v = line.substring(colon + 1).trim()
                    headers[k] = v
                }
            }

            if (!isHostValid(headers["host"])) {
                sendResponse(output, 403, "Forbidden", emptyMap())
                return
            }

            val pathOnly = rawTarget.substringBefore('?')
            val queryStr = rawTarget.substringAfter('?', "")
            val origin = headers["origin"].orEmpty()
            val referer = headers["referer"].orEmpty()
            val corsHeaders = buildCorsHeaders(origin)

            if (method == "OPTIONS") {
                if (!isExtensionOriginValid(origin, referer)) {
                    sendResponse(output, 403, "Forbidden", emptyMap())
                    return
                }
                sendResponse(output, 204, "", corsHeaders)
                return
            }

            if (method == "POST" && pathOnly == "/download") {
                if (!isExtensionOriginValid(origin, referer)) {
                    sendResponse(output, 403, "Forbidden", emptyMap())
                    return
                }
                val contentLength = headers["content-length"]?.toIntOrNull() ?: 0
                if (contentLength <= 0 || contentLength > MAX_BODY_BYTES) {
                    sendResponse(output, 400, "Invalid payload size", corsHeaders)
                    return
                }
                val bodyBytes = readExactBytes(input, contentLength)
                val bodyStr = bodyBytes.toString(Charsets.UTF_8)
                val jsonObj = runCatching { JsonParser.parseString(bodyStr).asJsonObject }.getOrNull()
                if (jsonObj == null) {
                    sendResponse(output, 400, "Invalid JSON", corsHeaders)
                    return
                }
                val url = jsonObj.get("url")?.asString.orEmpty()
                val reqRef = jsonObj.get("referer")?.asString.orEmpty()
                val filename = jsonObj.get("filename")?.asString.orEmpty()
                val extraMap = linkedMapOf<String, String>()
                if (jsonObj.has("headers") && jsonObj.get("headers").isJsonObject) {
                    for ((hk, hv) in jsonObj.getAsJsonObject("headers").entrySet()) {
                        if (hv.isJsonPrimitive) {
                            extraMap[hk] = hv.asString
                        }
                    }
                }
                processDownload(output, url, reqRef, filename, extraMap, corsHeaders)
                return
            }

            if (method == "GET" && pathOnly == "/download") {
                if (!isExtensionOriginValid(origin, referer)) {
                    sendResponse(output, 403, "Forbidden", emptyMap())
                    return
                }
                val q = parseQuery(queryStr)
                val url = q["url"].orEmpty()
                val reqRef = q["referer"].orEmpty()
                val filename = q["filename"].orEmpty()
                processDownload(output, url, reqRef, filename, emptyMap(), corsHeaders)
                return
            }

            if (method == "GET" && pathOnly == "/focus") {
                if (!isLocalControlValid(origin, referer, headers["x-wdb-token"])) {
                    sendResponse(output, 403, "Forbidden", emptyMap())
                    return
                }
                onFocusReq()
                sendResponse(output, 200, "Focused!", emptyMap())
                return
            }

            sendResponse(output, 404, "Not Found", corsHeaders)
        }
    }

    private fun processDownload(
        output: OutputStream,
        url: String,
        referer: String,
        filename: String,
        rawHeaders: Map<String, String>,
        corsHeaders: Map<String, String>
    ) {
        val low = url.lowercase()
        if (!low.startsWith("http://") && !low.startsWith("https://")) {
            sendResponse(output, 400, "Invalid URL scheme", corsHeaders)
            return
        }
        if (url.length > 8192) {
            sendResponse(output, 414, "URL too long", corsHeaders)
            return
        }
        if (isUrlActiveFn(url)) {
            sendResponse(output, 200, "Sedang Diunduh!", corsHeaders)
            return
        }
        val cleanHdrs = sanitizeHeaders(rawHeaders)
        onDownloadReq(url, referer, filename, cleanHdrs)
        sendResponse(output, 200, "Menampilkan Konfirmasi Unduhan di WDB!", corsHeaders)
    }

    private fun isHostValid(hostHeader: String?): Boolean {
        val h = hostHeader?.trim()?.lowercase().orEmpty()
        if (h.isEmpty()) return true
        val p = actualPort
        return h in setOf("127.0.0.1:$p", "localhost:$p", "127.0.0.1", "localhost")
    }

    private fun isExtensionOriginValid(origin: String, referer: String): Boolean {
        if (origin.isNotEmpty() &&
            !origin.lowercase().startsWith("chrome-extension://") &&
            !origin.lowercase().startsWith("moz-extension://")
        ) {
            return false
        }
        if (referer.isNotEmpty() &&
            !referer.lowercase().startsWith("chrome-extension://") &&
            !referer.lowercase().startsWith("moz-extension://")
        ) {
            return false
        }
        return true
    }

    private fun isLocalControlValid(origin: String, referer: String, token: String?): Boolean {
        if (origin.isNotEmpty() || referer.isNotEmpty()) return false
        val tok = token?.trim().orEmpty()
        if (tok.isEmpty()) return false
        return MessageDigest.isEqual(
            tok.toByteArray(Charsets.UTF_8),
            sessionToken.toByteArray(Charsets.UTF_8)
        )
    }

    private fun buildCorsHeaders(origin: String): Map<String, String> {
        val low = origin.lowercase()
        if (!low.startsWith("chrome-extension://") && !low.startsWith("moz-extension://")) {
            return emptyMap()
        }
        return linkedMapOf(
            "Access-Control-Allow-Origin" to origin,
            "Vary" to "Origin",
            "Access-Control-Allow-Methods" to "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers" to "Content-Type"
        )
    }

    private fun sendResponse(
        output: OutputStream,
        code: Int,
        body: String,
        extraHeaders: Map<String, String>
    ) {
        val reason = when (code) {
            200 -> "OK"
            204 -> "No Content"
            400 -> "Bad Request"
            403 -> "Forbidden"
            404 -> "Not Found"
            414 -> "URI Too Long"
            else -> "Error"
        }
        val bodyBytes = body.toByteArray(Charsets.UTF_8)
        val sb = StringBuilder()
        sb.append("HTTP/1.1 $code $reason\r\n")
        sb.append("Content-Type: text/plain; charset=utf-8\r\n")
        sb.append("Content-Length: ${bodyBytes.size}\r\n")
        sb.append("Connection: close\r\n")
        for ((k, v) in extraHeaders) {
            sb.append("$k: $v\r\n")
        }
        sb.append("\r\n")
        output.write(sb.toString().toByteArray(Charsets.ISO_8859_1))
        if (bodyBytes.isNotEmpty()) {
            output.write(bodyBytes)
        }
        output.flush()
    }

    private fun readUntilHeadersEnd(input: BufferedInputStream): ByteArray? {
        val buf = ByteArrayOutputStream()
        var state = 0
        while (buf.size() < 32768) {
            val b = input.read()
            if (b == -1) return null
            buf.write(b)
            state = when {
                state == 0 && b == '\r'.code -> 1
                state == 1 && b == '\n'.code -> 2
                state == 2 && b == '\r'.code -> 3
                state == 3 && b == '\n'.code -> return buf.toByteArray()
                b == '\r'.code -> 1
                else -> 0
            }
        }
        return null
    }

    private fun readExactBytes(input: BufferedInputStream, length: Int): ByteArray {
        val out = ByteArray(length)
        var read = 0
        while (read < length) {
            val n = input.read(out, read, length - read)
            if (n <= 0) break
            read += n
        }
        return if (read == length) out else out.copyOf(read)
    }

    private fun parseQuery(query: String): Map<String, String> {
        val map = linkedMapOf<String, String>()
        if (query.isBlank()) return map
        for (pair in query.split('&')) {
            val eq = pair.indexOf('=')
            if (eq > 0) {
                val k = runCatching { URLDecoder.decode(pair.substring(0, eq), "UTF-8") }.getOrDefault("")
                val v = runCatching { URLDecoder.decode(pair.substring(eq + 1), "UTF-8") }.getOrDefault("")
                if (k.isNotEmpty()) map[k] = v
            }
        }
        return map
    }

    companion object {
        const val DEFAULT_PORT = 6868
        private const val MAX_BODY_BYTES = 262144
        private val BLOCKED_HEADERS = setOf("host", "content-length", "connection", "transfer-encoding")

        fun generateSessionToken(): String {
            val bytes = ByteArray(24)
            SecureRandom().nextBytes(bytes)
            return bytes.joinToString("") { "%02x".format(it) }
        }

        fun sanitizeHeaders(raw: Map<String, String>): Map<String, String> {
            val clean = linkedMapOf<String, String>()
            for ((k, v) in raw) {
                if (clean.size >= 30) break
                val kc = k.replace("\r", "").replace("\n", "").trim()
                val vc = v.replace("\r", "").replace("\n", "").trim()
                if (kc.isEmpty() || vc.isEmpty() || kc.lowercase() in BLOCKED_HEADERS) continue
                clean[kc] = vc
            }
            return clean
        }
    }
}
