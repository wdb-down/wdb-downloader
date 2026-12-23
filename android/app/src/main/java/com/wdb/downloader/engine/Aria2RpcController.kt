/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.engine

import android.content.Context
import com.google.gson.Gson
import com.google.gson.JsonArray
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.File
import java.security.SecureRandom
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong

/**
 * Controls a local `aria2c` daemon via JSON-RPC (`--enable-rpc --rpc-listen-port=6800 --rpc-secret=<random_token>`),
 * enabling instant pause/resume, on-the-fly speed limit updates (`aria2.changeOption`),
 * and per-connection progress monitoring without dropping active downloads.
 */
class Aria2RpcController(
    private val listenPort: Int = DEFAULT_RPC_PORT,
    private val rpcSecret: String = generateRandomSecret(),
    private val client: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(10, TimeUnit.SECONDS)
        .build()
) {

    data class Aria2Status(
        val gid: String,
        val status: String, // active, waiting, paused, error, complete, removed
        val totalLength: Long,
        val completedLength: Long,
        val downloadSpeed: Long,
        val connections: Int,
        val errorCode: String,
        val errorMessage: String,
        val filePaths: List<String>
    ) {
        val progressPercent: Float
            get() = if (totalLength > 0L) {
                ((completedLength.toDouble() / totalLength.toDouble()) * 100.0).toFloat().coerceIn(0f, 100f)
            } else 0f
    }

    data class Aria2ServerConnection(
        val uri: String,
        val currentUri: String,
        val downloadSpeed: Long
    )

    private val gson = Gson()
    private val idSeq = AtomicLong(1L)
    private var process: Process? = null
    private val jsonMediaType = "application/json; charset=utf-8".toMediaType()

    val rpcUrl: String
        get() = "http://127.0.0.1:$listenPort/jsonrpc"

    @Synchronized
    fun isRunning(): Boolean {
        return process?.let { proc ->
            try {
                proc.exitValue()
                false
            } catch (_: IllegalThreadStateException) {
                true
            }
        } ?: false
    }

    suspend fun ensureStarted(context: Context): Boolean = withContext(Dispatchers.IO) {
        if (isRunning() && pingVersion()) return@withContext true

        val nativeLibDir = context.applicationInfo.nativeLibraryDir
        val ariaBin = File(nativeLibDir, "libaria2c.so")
        if (!ariaBin.exists()) {
            return@withContext false
        }

        val packagesRoot = File(context.noBackupFilesDir, "youtubedl-android/packages")
        val ariaLibDir = File(packagesRoot, "aria2c/usr/lib")
        val certFile = File(packagesRoot, "python/usr/etc/tls/cert.pem")

        val cmd = listOf(
            ariaBin.absolutePath,
            "--enable-rpc",
            "--rpc-listen-all=false",
            "--rpc-listen-port=$listenPort",
            "--rpc-secret=$rpcSecret",
            "--continue=true",
            "--file-allocation=none",
            "--disk-cache=64M",
            "--summary-interval=1",
            "--show-console-readout=false",
            "--enable-color=false",
            "--quiet=true"
        )

        val pb = ProcessBuilder(cmd).redirectErrorStream(true)
        val env = pb.environment()
        val ldParts = listOfNotNull(
            ariaLibDir.takeIf { it.isDirectory }?.absolutePath,
            nativeLibDir.takeIf { it.isNotBlank() },
            env["LD_LIBRARY_PATH"]?.takeIf { it.isNotBlank() }
        )
        env["LD_LIBRARY_PATH"] = ldParts.joinToString(File.pathSeparator)
        if (certFile.isFile) {
            env["SSL_CERT_FILE"] = certFile.absolutePath
        }

        synchronized(this@Aria2RpcController) {
            stopProcessOnly()
            process = pb.start()
        }

        repeat(25) {
            if (pingVersion()) return@withContext true
            delay(120L)
        }
        false
    }

    fun pingVersion(): Boolean {
        return runCatching {
            val res = callRpc("aria2.getVersion", emptyList())
            res?.isJsonObject == true && res.asJsonObject.has("version")
        }.getOrDefault(false)
    }

    suspend fun addUri(urls: List<String>, options: Map<String, Any>): String? =
        withContext(Dispatchers.IO) {
            val result = callRpc("aria2.addUri", listOf(urls, options))
            result?.takeIf { it.isJsonPrimitive }?.asString
        }

    suspend fun pause(gid: String, force: Boolean = true): Boolean =
        withContext(Dispatchers.IO) {
            val method = if (force) "aria2.forcePause" else "aria2.pause"
            callRpc(method, listOf(gid)) != null
        }

    suspend fun unpause(gid: String): Boolean =
        withContext(Dispatchers.IO) {
            callRpc("aria2.unpause", listOf(gid)) != null
        }

    suspend fun remove(gid: String): Boolean =
        withContext(Dispatchers.IO) {
            val removed = callRpc("aria2.forceRemove", listOf(gid)) != null
            callRpc("aria2.removeDownloadResult", listOf(gid))
            removed
        }

    /**
     * Dynamically updates download speed limit on-the-fly (`aria2.changeOption`).
     * Pass empty string or `"0"` for unlimited speed.
     */
    suspend fun changeSpeedLimit(gid: String, maxDownloadLimit: String): Boolean =
        withContext(Dispatchers.IO) {
            val normalized = normalizeSpeedLimitForAria2(maxDownloadLimit)
            val opts = mapOf("max-download-limit" to normalized)
            val res = callRpc("aria2.changeOption", listOf(gid, opts))
            res != null
        }

    suspend fun changeGlobalSpeedLimit(maxOverallLimit: String): Boolean =
        withContext(Dispatchers.IO) {
            val normalized = normalizeSpeedLimitForAria2(maxOverallLimit)
            val opts = mapOf("max-overall-download-limit" to normalized)
            callRpc("aria2.changeGlobalOption", listOf(opts)) != null
        }

    suspend fun tellStatus(gid: String): Aria2Status? = withContext(Dispatchers.IO) {
        val keys = listOf(
            "gid", "status", "totalLength", "completedLength",
            "downloadSpeed", "connections", "errorCode", "errorMessage", "files"
        )
        val elem = callRpc("aria2.tellStatus", listOf(gid, keys)) ?: return@withContext null
        if (!elem.isJsonObject) return@withContext null
        val obj = elem.asJsonObject
        val files = mutableListOf<String>()
        if (obj.has("files") && obj.get("files").isJsonArray) {
            for (f in obj.getAsJsonArray("files")) {
                if (f.isJsonObject) {
                    val p = f.asJsonObject.get("path")?.asString.orEmpty()
                    if (p.isNotEmpty()) files += p
                }
            }
        }
        Aria2Status(
            gid = obj.get("gid")?.asString ?: gid,
            status = obj.get("status")?.asString.orEmpty(),
            totalLength = obj.get("totalLength")?.asString?.toLongOrNull() ?: 0L,
            completedLength = obj.get("completedLength")?.asString?.toLongOrNull() ?: 0L,
            downloadSpeed = obj.get("downloadSpeed")?.asString?.toLongOrNull() ?: 0L,
            connections = obj.get("connections")?.asString?.toIntOrNull() ?: 0,
            errorCode = obj.get("errorCode")?.asString.orEmpty(),
            errorMessage = obj.get("errorMessage")?.asString.orEmpty(),
            filePaths = files
        )
    }

    suspend fun getServers(gid: String): List<Aria2ServerConnection> = withContext(Dispatchers.IO) {
        val elem = callRpc("aria2.getServers", listOf(gid)) ?: return@withContext emptyList()
        if (!elem.isJsonArray) return@withContext emptyList()
        val out = mutableListOf<Aria2ServerConnection>()
        for (fileEntry in elem.asJsonArray) {
            if (!fileEntry.isJsonObject) continue
            val servers = fileEntry.asJsonObject.getAsJsonArray("servers") ?: continue
            for (s in servers) {
                if (!s.isJsonObject) continue
                val so = s.asJsonObject
                out += Aria2ServerConnection(
                    uri = so.get("uri")?.asString.orEmpty(),
                    currentUri = so.get("currentUri")?.asString.orEmpty(),
                    downloadSpeed = so.get("downloadSpeed")?.asString?.toLongOrNull() ?: 0L
                )
            }
        }
        out
    }

    fun shutdown() {
        runCatching { callRpc("aria2.forceShutdown", emptyList()) }
        stopProcessOnly()
    }

    @Synchronized
    private fun stopProcessOnly() {
        runCatching { process?.destroy() }
        process = null
    }

    private fun callRpc(method: String, params: List<Any>): com.google.gson.JsonElement? {
        val fullParams = ArrayList<Any>(params.size + 1)
        fullParams.add("token:$rpcSecret")
        fullParams.addAll(params)

        val payload = mapOf(
            "jsonrpc" to "2.0",
            "id" to idSeq.getAndIncrement().toString(),
            "method" to method,
            "params" to fullParams
        )
        val body = gson.toJson(payload).toRequestBody(jsonMediaType)
        val req = Request.Builder()
            .url(rpcUrl)
            .post(body)
            .build()

        client.newCall(req).execute().use { resp ->
            val raw = resp.body?.string().orEmpty()
            if (!resp.isSuccessful || raw.isBlank()) return null
            val root = JsonParser.parseString(raw).asJsonObject
            if (root.has("error") && !root.get("error").isJsonNull) {
                return null
            }
            return root.get("result")
        }
    }

    companion object {
        const val DEFAULT_RPC_PORT = 6800

        fun generateRandomSecret(): String {
            val bytes = ByteArray(24)
            SecureRandom().nextBytes(bytes)
            return bytes.joinToString("") { "%02x".format(it) }
        }

        fun normalizeSpeedLimitForAria2(limit: String?): String {
            val clean = limit?.trim()?.uppercase().orEmpty()
            if (clean.isEmpty() || clean == "0" || clean == "UNLIMITED") return "0"
            return clean
        }

        /**
         * Converts CLI flags generated by [CommandBuilder] for `aria2c` into an `aria2.addUri`
         * RPC options map so RPC downloads carry identical headers, connections, cookies, and TLS rules.
         */
        fun cliArgsToRpcOptions(cmdArgs: List<String>): Pair<String, Map<String, Any>> {
            val options = linkedMapOf<String, Any>()
            val headers = mutableListOf<String>()
            var url = ""
            var i = 1 // skip binary at index 0
            while (i < cmdArgs.size) {
                val arg = cmdArgs[i]
                when {
                    arg == "-x" && i + 1 < cmdArgs.size -> {
                        options["max-connection-per-server"] = cmdArgs[++i]
                    }
                    arg == "-s" && i + 1 < cmdArgs.size -> {
                        options["split"] = cmdArgs[++i]
                    }
                    arg == "-k" && i + 1 < cmdArgs.size -> {
                        options["min-split-size"] = cmdArgs[++i]
                    }
                    arg == "-j" && i + 1 < cmdArgs.size -> {
                        i++ // global concurrent param; not per-URI
                    }
                    arg == "--split" && i + 1 < cmdArgs.size -> {
                        options["split"] = cmdArgs[++i]
                    }
                    arg == "-U" && i + 1 < cmdArgs.size -> {
                        options["user-agent"] = cmdArgs[++i]
                    }
                    arg == "-o" && i + 1 < cmdArgs.size -> {
                        options["out"] = cmdArgs[++i]
                    }
                    arg == "-d" && i + 1 < cmdArgs.size -> {
                        options["dir"] = cmdArgs[++i]
                    }
                    arg.startsWith("--min-split-size=") ->
                        options["min-split-size"] = arg.substringAfter('=')
                    arg.startsWith("--max-connection-per-server=") ->
                        options["max-connection-per-server"] = arg.substringAfter('=')
                    arg.startsWith("--continue=") ->
                        options["continue"] = arg.substringAfter('=')
                    arg.startsWith("--check-certificate=") ->
                        options["check-certificate"] = arg.substringAfter('=')
                    arg.startsWith("--referer=") ->
                        options["referer"] = arg.substringAfter('=')
                    arg.startsWith("--load-cookies=") ->
                        options["load-cookies"] = arg.substringAfter('=')
                    arg.startsWith("--max-overall-download-limit=") ->
                        options["max-download-limit"] = arg.substringAfter('=')
                    arg.startsWith("--timeout=") ->
                        options["timeout"] = arg.substringAfter('=')
                    arg.startsWith("--max-tries=") ->
                        options["max-tries"] = arg.substringAfter('=')
                    arg.startsWith("--retry-wait=") ->
                        options["retry-wait"] = arg.substringAfter('=')
                    arg.startsWith("--header=") ->
                        headers += arg.substringAfter('=')
                    arg == "--content-disposition" ->
                        options["content-disposition-default-utf8"] = "true"
                    arg.startsWith("http://") || arg.startsWith("https://") ->
                        url = arg
                }
                i++
            }
            if (headers.isNotEmpty()) {
                options["header"] = JsonArray().apply { headers.forEach { add(it) } }.let { headers }
            }
            options.putIfAbsent("file-allocation", "none")
            options.putIfAbsent("continue", "true")
            return url to options
        }
    }
}
