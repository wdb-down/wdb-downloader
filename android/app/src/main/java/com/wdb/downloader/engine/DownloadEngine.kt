/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.engine

import android.content.Context
import com.wdb.downloader.WdbApplication
import com.yausername.youtubedl_android.YoutubeDL
import com.yausername.youtubedl_android.YoutubeDLRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.withContext
import java.io.File
import java.util.concurrent.ConcurrentHashMap

/**
 * Core download execution engine mirroring `wdb_engine.py`:
 * - Preparation stage parsing (Reading cookies, Solving JS, Fetching page/stream, Selecting format)
 * - Download progress & Merging/Assembly detection
 * - `ringkasPesanError()` concise error summary
 * - Smart Auto-Fallback from aria2c -> pure `yt-dlp --impersonate chrome` (cleaning 0-byte/.aria2 stubs)
 * - Clean disk deletion (`hapusFileDanPartDiDisk()`)
 */
class DownloadEngine(
    private val aria2RpcController: Aria2RpcController = Aria2RpcController()
) {

    data class PrepStage(
        val shortLabel: String,
        val longLabel: String
    )

    data class ProgressUpdate(
        val percent: Float,
        val sizeText: String,
        val speedText: String,
        val downloadedBytes: Long,
        val totalBytes: Long,
        val stage: Stage,
        val prepStage: PrepStage? = null,
        val resolvedFilename: String? = null,
        val connectionsDetail: List<String> = emptyList()
    )

    enum class Stage {
        PREPARING,
        DOWNLOADING_VIDEO,
        DOWNLOADING_AUDIO,
        DOWNLOADING_FILE,
        ASSEMBLING
    }

    data class ExecutionResult(
        val success: Boolean,
        val canceled: Boolean = false,
        val finalFilePath: String = "",
        val finalFilename: String = "",
        val errorText: String = "",
        val errorSummary: String = "",
        val usedFallback: Boolean = false,
        val sanitizedCommand: List<String> = emptyList()
    )

    interface Listener {
        fun onProgress(update: ProgressUpdate)
        fun onLog(line: String)
        fun onFallbackTriggered(newSanitizedCommand: List<String>, message: String)
    }

    private val activeAria2Gids = ConcurrentHashMap<String, String>()
    private val canceledIds = ConcurrentHashMap.newKeySet<String>()

    suspend fun execute(
        context: Context,
        taskId: String,
        built: CommandBuilder.BuiltCommand,
        initialFilename: String,
        isId: Boolean = true,
        listener: Listener
    ): ExecutionResult = withContext(Dispatchers.IO) {
        WdbApplication.ensureRuntimeInitialized(context)
        canceledIds.remove(taskId)
        File(built.effectiveTargetDir).mkdirs()
        File(built.partsDir).mkdirs()

        val initialCommand = built.command
        var sanitizedCmd = CommandBuilder.sanitasiCmdRiwayat(initialCommand)

        if (built.mode == CommandBuilder.EngineMode.ARIA2_PURE) {
            val ariaResult = executeViaAria2Rpc(
                context = context,
                taskId = taskId,
                built = built,
                initialFilename = initialFilename,
                isId = isId,
                listener = listener
            )
            if (ariaResult.success || ariaResult.canceled) {
                return@withContext ariaResult.copy(sanitizedCommand = sanitizedCmd)
            }
            if (isAuthOrBotError(ariaResult.errorText)) {
                val cookieFile = File(context.filesDir, "cookies.txt")
                if (cookieFile.isFile && !initialCommand.any { it.contains("cookies", ignoreCase = true) }) {
                    val newCmd = initialCommand.toMutableList()
                    newCmd.add(newCmd.size - 1, "--load-cookies=${cookieFile.absolutePath}")
                    val newBuilt = built.copy(command = newCmd)
                    val retryRes = executeViaAria2Rpc(
                        context = context,
                        taskId = taskId,
                        built = newBuilt,
                        initialFilename = initialFilename,
                        isId = isId,
                        listener = listener
                    )
                    if (retryRes.success || retryRes.canceled) {
                        return@withContext retryRes.copy(sanitizedCommand = sanitizedCmd)
                    }
                }
            }
            if (!isPermanentError(ariaResult.errorText)) {
                val fallbackCmd = buildFallbackYtDlpCommand(
                    originalCmd = initialCommand,
                    targetDir = built.effectiveTargetDir,
                    partsDir = built.partsDir,
                    targetUrl = built.finalUrl,
                    ytdlpBin = "yt-dlp"
                )
                if (fallbackCmd != null) {
                    sanitizedCmd = CommandBuilder.sanitasiCmdRiwayat(fallbackCmd)
                    val msg = "\n⚡ [WDB Smart Fallback] Server menolak multi-koneksi aria2c. Beralih otomatis ke mesin penyamar yt-dlp murni...\n"
                    listener.onLog(msg)
                    listener.onFallbackTriggered(sanitizedCmd, msg)
                    val fbRes = executeViaYtDlp(
                        taskId = taskId,
                        cmdArgs = fallbackCmd,
                        targetDir = built.effectiveTargetDir,
                        partsDir = built.partsDir,
                        initialFilename = initialFilename,
                        targetUrl = built.finalUrl,
                        isId = isId,
                        listener = listener
                    )
                    return@withContext fbRes.copy(
                        usedFallback = true,
                        sanitizedCommand = sanitizedCmd
                    )
                }
            }
            cleanupZeroByteAria2Stubs(initialCommand, built.partsDir)
            FileSanitizer.hapusFolderPartJikaKosong(built.effectiveTargetDir)
            return@withContext ariaResult.copy(sanitizedCommand = sanitizedCmd)
        } else {
            val ytRes = executeViaYtDlp(
                taskId = taskId,
                cmdArgs = initialCommand,
                targetDir = built.effectiveTargetDir,
                partsDir = built.partsDir,
                initialFilename = initialFilename,
                targetUrl = built.finalUrl,
                isId = isId,
                listener = listener
            )
            if (!ytRes.success && !ytRes.canceled && isAuthOrBotError(ytRes.errorText)) {
                val cookieFile = File(context.filesDir, "cookies.txt")
                if (cookieFile.isFile && !initialCommand.any { it.contains("--cookies") }) {
                    val newCmd = initialCommand.toMutableList()
                    newCmd.add(newCmd.size - 1, cookieFile.absolutePath)
                    newCmd.add(newCmd.size - 1, "--cookies")
                    val retryRes = executeViaYtDlp(
                        taskId = taskId,
                        cmdArgs = newCmd,
                        targetDir = built.effectiveTargetDir,
                        partsDir = built.partsDir,
                        initialFilename = initialFilename,
                        targetUrl = built.finalUrl,
                        isId = isId,
                        listener = listener
                    )
                    if (retryRes.success || retryRes.canceled) {
                        return@withContext retryRes.copy(
                            usedFallback = false,
                            sanitizedCommand = sanitizedCmd
                        )
                    }
                }
            }
            if (!ytRes.success && !ytRes.canceled && !isPermanentError(ytRes.errorText) &&
                initialCommand.contains("--downloader")
            ) {
                val fallbackCmd = buildFallbackYtDlpCommand(
                    originalCmd = initialCommand,
                    targetDir = built.effectiveTargetDir,
                    partsDir = built.partsDir,
                    targetUrl = built.finalUrl,
                    ytdlpBin = initialCommand.firstOrNull() ?: "yt-dlp"
                )
                if (fallbackCmd != null) {
                    sanitizedCmd = CommandBuilder.sanitasiCmdRiwayat(fallbackCmd)
                    val msg = "\n⚡ [WDB Smart Fallback] Server menolak multi-koneksi aria2c. Beralih otomatis ke mesin penyamar yt-dlp murni...\n"
                    listener.onLog(msg)
                    listener.onFallbackTriggered(sanitizedCmd, msg)
                    val fbRes = executeViaYtDlp(
                        taskId = taskId,
                        cmdArgs = fallbackCmd,
                        targetDir = built.effectiveTargetDir,
                        partsDir = built.partsDir,
                        initialFilename = initialFilename,
                        targetUrl = built.finalUrl,
                        isId = isId,
                        listener = listener
                    )
                    return@withContext fbRes.copy(
                        usedFallback = true,
                        sanitizedCommand = sanitizedCmd
                    )
                }
            }
            return@withContext ytRes.copy(sanitizedCommand = sanitizedCmd)
        }
    }

    suspend fun pauseTask(taskId: String): Boolean {
        val gid = activeAria2Gids[taskId] ?: return false
        return aria2RpcController.pause(gid, force = true)
    }

    suspend fun resumeTask(taskId: String): Boolean {
        val gid = activeAria2Gids[taskId] ?: return false
        return aria2RpcController.unpause(gid)
    }

    suspend fun updateSpeedLimitOnTheFly(taskId: String, limit: String): Boolean {
        val gid = activeAria2Gids[taskId] ?: return false
        return aria2RpcController.changeSpeedLimit(gid, limit)
    }

    suspend fun cancelTask(taskId: String) {
        canceledIds.add(taskId)
        val gid = activeAria2Gids.remove(taskId)
        if (gid != null) {
            aria2RpcController.remove(gid)
        }
        runCatching { YoutubeDL.getInstance().destroyProcessById(taskId) }
    }

    fun shutdownRpc() {
        aria2RpcController.shutdown()
    }

    private suspend fun executeViaAria2Rpc(
        context: Context,
        taskId: String,
        built: CommandBuilder.BuiltCommand,
        initialFilename: String,
        isId: Boolean,
        listener: Listener
    ): ExecutionResult {
        listener.onProgress(
            ProgressUpdate(
                percent = 0f,
                sizeText = "-",
                speedText = "-",
                downloadedBytes = 0L,
                totalBytes = 0L,
                stage = Stage.PREPARING,
                prepStage = PrepStage(
                    shortLabel = if (isId) "Menghubungkan..." else "Connecting...",
                    longLabel = if (isId) "Menghubungkan ke server..." else "Connecting to server..."
                )
            )
        )

        if (!aria2RpcController.ensureStarted(context)) {
            return ExecutionResult(
                success = false,
                errorText = "Failed to start local aria2c RPC daemon",
                errorSummary = if (isId) "Gagal memulai aria2c RPC" else "aria2c RPC failed"
            )
        }

        val (url, options) = Aria2RpcController.cliArgsToRpcOptions(built.command)
        val gid = aria2RpcController.addUri(listOf(url.ifEmpty { built.finalUrl }), options)
            ?: return ExecutionResult(
                success = false,
                errorText = "aria2.addUri returned null",
                errorSummary = if (isId) "Gagal menambahkan tugas aria2" else "aria2 addUri failed"
            )

        activeAria2Gids[taskId] = gid
        var finalName = FileSanitizer.bersihkanIkonNama(initialFilename)
        var completedPath = ""

        try {
            while (currentCoroutineContext().isActive) {
                if (canceledIds.contains(taskId)) {
                    aria2RpcController.remove(gid)
                    return ExecutionResult(success = false, canceled = true)
                }

                val st = aria2RpcController.tellStatus(gid)
                if (st == null) {
                    delay(400L)
                    continue
                }

                val firstPath = st.filePaths.firstOrNull().orEmpty()
                if (firstPath.isNotEmpty()) {
                    completedPath = firstPath
                    val base = File(firstPath).name
                    if (base.isNotEmpty()) {
                        finalName = base
                    }
                }

                when (st.status) {
                    "complete" -> {
                        val moved = moveAria2CompletedFile(
                            srcMove = completedPath,
                            targetDir = built.effectiveTargetDir,
                            partsDir = built.partsDir,
                            fallbackName = finalName
                        )
                        val resolvedFile = File(moved)
                        val resolvedName = resolvedFile.name.ifEmpty { finalName }
                        listener.onProgress(
                            ProgressUpdate(
                                percent = 100f,
                                sizeText = FileSanitizer.fmtUkuranBytes(st.totalLength),
                                speedText = "-",
                                downloadedBytes = st.totalLength,
                                totalBytes = st.totalLength,
                                stage = Stage.DOWNLOADING_FILE,
                                resolvedFilename = resolvedName
                            )
                        )
                        return ExecutionResult(
                            success = true,
                            finalFilePath = moved,
                            finalFilename = resolvedName
                        )
                    }
                    "error" -> {
                        val errMsg = buildString {
                            if (st.errorCode.isNotEmpty()) append("errorCode=${st.errorCode} ")
                            append(st.errorMessage.ifEmpty { "aria2 error" })
                        }
                        return ExecutionResult(
                            success = false,
                            errorText = errMsg,
                            errorSummary = ringkasPesanError(errMsg, isId)
                        )
                    }
                    "removed" -> {
                        return ExecutionResult(success = false, canceled = true)
                    }
                    else -> {
                        val speedStr = if (st.downloadSpeed > 0L) {
                            "${FileSanitizer.fmtUkuranBytes(st.downloadSpeed)}/s"
                        } else {
                            "0 B/s"
                        }
                        val sizeStr = if (st.totalLength > 0L) {
                            "${FileSanitizer.fmtUkuranBytes(st.completedLength)} / ${FileSanitizer.fmtUkuranBytes(st.totalLength)}"
                        } else if (st.completedLength > 0L) {
                            FileSanitizer.fmtUkuranBytes(st.completedLength)
                        } else {
                            "-"
                        }
                        val servers = runCatching { aria2RpcController.getServers(gid) }.getOrDefault(emptyList())
                        val connDetails = if (servers.isNotEmpty()) {
                            servers.mapIndexed { idx, srv ->
                                val spd = if (srv.downloadSpeed > 0L) {
                                    "${FileSanitizer.fmtUkuranBytes(srv.downloadSpeed)}/s"
                                } else {
                                    "0 B/s"
                                }
                                "#${idx + 1} ${srv.currentUri.ifEmpty { srv.uri }} • $spd"
                            }
                        } else if (st.connections > 0) {
                            listOf("${st.connections} active connection(s) • $speedStr")
                        } else {
                            emptyList()
                        }
                        listener.onProgress(
                            ProgressUpdate(
                                percent = st.progressPercent,
                                sizeText = sizeStr,
                                speedText = speedStr,
                                downloadedBytes = st.completedLength,
                                totalBytes = st.totalLength,
                                stage = Stage.DOWNLOADING_FILE,
                                resolvedFilename = finalName.takeIf { it.isNotEmpty() },
                                connectionsDetail = connDetails
                            )
                        )
                    }
                }
                delay(500L)
            }
            return ExecutionResult(success = false, canceled = true)
        } finally {
            activeAria2Gids.remove(taskId)
        }
    }

    private fun executeViaYtDlp(
        taskId: String,
        cmdArgs: List<String>,
        targetDir: String,
        partsDir: String,
        initialFilename: String,
        targetUrl: String,
        isId: Boolean,
        listener: Listener
    ): ExecutionResult {
        val state = LogParserState(
            namaFileFinal = FileSanitizer.bersihkanIkonNama(initialFilename),
            isM3u8Task = listOf(".m3u8", ".mpd", ".ts", ".m4s", "master.txt")
                .any { targetUrl.lowercase().contains(it) },
            isAudioOnlyCmd = cmdArgs.contains("-x") || cmdArgs.contains("--extract-audio"),
            isVideoMergeCmd = cmdArgs.contains("--merge-output-format")
        )
        state.streamStage = when {
            state.isAudioOnlyCmd -> "Audio"
            state.isVideoMergeCmd -> "Video"
            else -> ""
        }

        listener.onProgress(
            ProgressUpdate(
                percent = 0f,
                sizeText = "-",
                speedText = "-",
                downloadedBytes = 0L,
                totalBytes = 0L,
                stage = Stage.PREPARING,
                prepStage = PrepStage(
                    shortLabel = if (isId) "Menyiapkan..." else "Preparing...",
                    longLabel = if (isId) "Menyiapkan ekstraksi media..." else "Preparing media extraction..."
                )
            )
        )

        val request = buildYoutubeDlRequestFromArgs(cmdArgs, targetUrl)
        return try {
            val response = YoutubeDL.getInstance().execute(request, taskId) { progress, _, line ->
                if (!line.isNullOrBlank()) {
                    val event = parseYtDlpLine(line, state, targetDir, partsDir, isId)
                    if (event != null) {
                        listener.onProgress(event)
                    }
                    val trim = line.trim()
                    if (!(trim.contains("[download]") && trim.contains("%")) && !trim.startsWith("[#")) {
                        listener.onLog(line)
                    }
                } else if (progress >= 0f && progress > state.maxPctReached) {
                    state.maxPctReached = progress
                }
            }

            if (canceledIds.contains(taskId)) {
                ExecutionResult(success = false, canceled = true)
            } else if (response.exitCode == 0) {
                FileSanitizer.hapusFolderPartJikaKosong(targetDir)
                val resolvedPath = if (state.namaFileFinal.isNotBlank()) {
                    File(targetDir, state.namaFileFinal).absolutePath
                } else {
                    ""
                }
                ExecutionResult(
                    success = true,
                    finalFilePath = resolvedPath,
                    finalFilename = state.namaFileFinal
                )
            } else {
                val errAll = (state.errorBuffer.toString() + "\n" + response.err).trim()
                FileSanitizer.hapusFolderPartJikaKosong(targetDir)
                ExecutionResult(
                    success = false,
                    errorText = errAll,
                    errorSummary = ringkasPesanError(errAll, isId)
                )
            }
        } catch (e: YoutubeDL.CanceledException) {
            ExecutionResult(success = false, canceled = true)
        } catch (e: Exception) {
            if (canceledIds.contains(taskId)) {
                ExecutionResult(success = false, canceled = true)
            } else {
                val errAll = (state.errorBuffer.toString() + "\n" + (e.message ?: "")).trim()
                ExecutionResult(
                    success = false,
                    errorText = errAll,
                    errorSummary = ringkasPesanError(errAll, isId).ifEmpty { e.message.orEmpty() }
                )
            }
        }
    }

    private fun buildYoutubeDlRequestFromArgs(cmdArgs: List<String>, fallbackUrl: String): YoutubeDLRequest {
        val url = cmdArgs.lastOrNull { it.startsWith("http://") || it.startsWith("https://") } ?: fallbackUrl
        val req = YoutubeDLRequest(url)
        if (cmdArgs.size >= 3) {
            val middle = cmdArgs.subList(1, cmdArgs.size - 1)
            if (middle.isNotEmpty()) {
                req.addCommands(middle)
            }
        }
        return req
    }

    class LogParserState(
        var namaFileFinal: String = "",
        var isM3u8Task: Boolean = false,
        var isAudioOnlyCmd: Boolean = false,
        var isVideoMergeCmd: Boolean = false,
        var streamStage: String = "",
        var totalFrags: Int = 0,
        var doneFrags: Int = 0,
        var sedangMenyatukan: Boolean = false,
        var maxPctReached: Float = 0f,
        var maxIndukDisk: Long = 0L,
        var destCount: Int = 0,
        var lastPrepShort: String = "",
        val errorBuffer: StringBuilder = StringBuilder()
    )

    companion object {
        fun isAuthOrBotError(errText: String?): Boolean {
            val low = errText?.lowercase().orEmpty()
            return low.contains("http error 401") || low.contains("http error 403") ||
                low.contains("sign in to confirm") || low.contains("login required") ||
                low.contains("use --cookies") || low.contains("bot check")
        }

        private val HTTP_ERR_REGEX = Regex("(?:http error\\s+|status=)(\\d{3})\\b", RegexOption.IGNORE_CASE)
        private val TOTAL_FRAGS_REGEX = Regex("Total fragments:\\s*(\\d+)")
        private val YTDLP_SPEED_REGEX = Regex("at\\s+([0-9.]+[A-Za-z]+/s)")
        private val YTDLP_SIZE_REGEX = Regex("of\\s+~?([0-9.]+[A-Za-z]+)")
        private val YTDLP_FRAG_REGEX = Regex("\\(frag\\s+(\\d+)/(\\d+)\\)")
        private val ARIA_SPEED_REGEX = Regex("DL:([0-9.]+[A-Za-z]+)")
        private val ARIA_SIZE_REGEX = Regex("\\s([0-9.]+[A-Za-z]+)/([0-9.]+[A-Za-z]+)\\(")
        private val ARIA_PCT_REGEX = Regex("\\((\\d+)%\\)")
        private val PCT_NUM_REGEX = Regex("([0-9.]+)\\s*%")
        private val MOVE_TO_REGEX = Regex("\\bto\\s+\"([^\"]+)\"")
        private val MERGE_INTO_REGEX = Regex("into\\s+\"([^\"]+)\"", RegexOption.IGNORE_CASE)
        private val PART_FRAG_INDEX_REGEX = Regex("\\.f\\d+\\.")

        private val AUDIO_EXTS = setOf(".m4a", ".mp3", ".opus", ".flac", ".wav", ".aac", ".ogg")
        private val VIDEO_EXTS = setOf(".mp4", ".mkv", ".webm", ".ts", ".avi", ".mov")

        fun ringkasPesanError(errText: String?, isId: Boolean = false): String {
            val txt = errText?.trim().orEmpty()
            if (txt.isEmpty()) return ""
            val low = txt.lowercase()

            val mHttp = HTTP_ERR_REGEX.find(low)
            if (mHttp != null) {
                val code = mHttp.groupValues[1]
                return when {
                    code == "403" -> if (isId) "HTTP 403 (Ditolak)" else "HTTP 403 (Forbidden)"
                    code == "404" || code == "410" -> if (isId) "HTTP $code (Link Mati)" else "HTTP $code (Not Found)"
                    code == "401" -> if (isId) "HTTP 401 (Butuh Login)" else "HTTP 401 (Auth Required)"
                    code == "429" -> if (isId) "HTTP 429 (Limit Server)" else "HTTP 429 (Rate Limit)"
                    code.startsWith("5") -> "HTTP $code (Server Error)"
                    else -> "HTTP $code"
                }
            }

            if (low.contains("errorcode=3") || low.contains("resource not found")) {
                return if (isId) "HTTP 404 (Link Mati)" else "HTTP 404 (Not Found)"
            }
            if (low.contains("unsupported url")) {
                return if (isId) "URL Tidak Didukung" else "Unsupported URL"
            }
            if (low.contains("timed out") || low.contains("timeout")) {
                return "Timeout"
            }
            if (low.contains("no space left on device")) {
                return if (isId) "Disk Penuh" else "Disk Full"
            }
            if (listOf("sign in to confirm", "not a bot", "confirm you’re not a bot", "confirm you're not a bot")
                    .any { low.contains(it) }
            ) {
                return if (isId) "Bot Check (Pakai Cookies)" else "Bot Check (Use Cookies)"
            }
            if (listOf("could not resolve", "nameresolutionerror", "getaddrinfo failed", "failed to resolve")
                    .any { low.contains(it) }
            ) {
                return "DNS / Offline"
            }
            if (listOf("ssl", "certificate", "handshake").any { low.contains(it) }) {
                return "SSL Error"
            }
            return ""
        }

        fun deteksiTahapPersiapan(line: String?, isId: Boolean = false): PrepStage? {
            val low = line?.lowercase().orEmpty()
            if (low.isEmpty() || low.contains("[download]") || low.startsWith("[#")) return null

            if (low.contains("extracting cookies from")) {
                return if (isId) PrepStage("Membaca cookies...", "Membaca cookies browser...")
                else PrepStage("Reading cookies...", "Reading browser cookies...")
            }
            if (low.contains("extracted") && low.contains("cookies from")) {
                return if (isId) PrepStage("Cookies siap...", "Cookies dimuat, menghubungi server...")
                else PrepStage("Cookies loaded...", "Cookies loaded, contacting server...")
            }
            if (listOf("solving js", "js challenge", "nsig", "downloading player ").any { low.contains(it) }) {
                return if (isId) PrepStage("Verifikasi JS...", "Memecahkan signature JS YouTube...")
                else PrepStage("Solving JS...", "Solving YouTube JS challenge...")
            }
            if (low.contains("downloading webpage")) {
                return if (low.contains("[generic]")) {
                    if (isId) PrepStage("Cek halaman...", "Mengambil info berkas dari halaman...")
                    else PrepStage("Fetching page...", "Fetching file info from webpage...")
                } else {
                    if (isId) PrepStage("Ambil halaman...", "Mengambil halaman & metadata...")
                    else PrepStage("Fetching page...", "Fetching webpage & metadata...")
                }
            }
            if (low.contains("downloading") && listOf(
                    "api json", "client config", "m3u8 information", "mpd",
                    "initial data", "tv ", "android ", "ios ", "web ", "visionos"
                ).any { low.contains(it) }
            ) {
                return if (isId) PrepStage("Ambil info stream...", "Mengambil info API & daftar stream...")
                else PrepStage("Fetching stream...", "Fetching player API & stream info...")
            }
            if (low.contains("[info]") && low.contains("format")) {
                return if (isId) PrepStage("Memilih format...", "Memilih kualitas terbaik & menyiapkan stream...")
                else PrepStage("Selecting format...", "Selecting best quality & preparing stream...")
            }
            if (low.contains("extracting url:")) {
                return if (isId) PrepStage("Analisis URL...", "Menganalisis tautan target...")
                else PrepStage("Analyzing URL...", "Analyzing target URL...")
            }
            return null
        }

        fun parseYtDlpLine(
            rawLine: String,
            state: LogParserState,
            targetDir: String,
            partsDir: String,
            isId: Boolean
        ): ProgressUpdate? {
            val bClean = rawLine.trim()
            if (bClean.isEmpty()) return null

            if (listOf(
                    "ERROR:", "[ERROR]", "Exception:", "(ERR)",
                    "HTTP Error", "The response status is not successful",
                    "errorCode=", "No space left on device"
                ).any { bClean.contains(it) }
            ) {
                state.errorBuffer.append(bClean).append('\n')
            }

            if (state.destCount == 0 && !state.sedangMenyatukan) {
                val prep = deteksiTahapPersiapan(bClean, isId)
                if (prep != null && prep.shortLabel != state.lastPrepShort) {
                    state.lastPrepShort = prep.shortLabel
                    return ProgressUpdate(
                        percent = state.maxPctReached,
                        sizeText = "-",
                        speedText = "-",
                        downloadedBytes = state.maxIndukDisk,
                        totalBytes = 0L,
                        stage = Stage.PREPARING,
                        prepStage = prep
                    )
                }
            }

            if (listOf("[hlsnative]", "[dashsegments]", ".part-Frag", "(frag ").any { bClean.contains(it) }) {
                state.isM3u8Task = true
                if (!state.isAudioOnlyCmd) state.streamStage = "Video"
                TOTAL_FRAGS_REGEX.find(bClean)?.let { m ->
                    state.totalFrags = m.groupValues[1].toIntOrNull() ?: state.totalFrags
                }
            }

            if (bClean.contains("[download] Destination:")) {
                state.destCount += 1
                state.maxPctReached = 0f
                val fullPath = bClean.substringAfter("Destination:").trim()
                val fn = File(fullPath).name
                if (fn.isNotEmpty()) {
                    state.namaFileFinal = fn
                }
                val dotIdx = fn.lastIndexOf('.')
                val extNow = if (dotIdx >= 0) fn.substring(dotIdx).lowercase() else ""
                state.streamStage = when {
                    state.isAudioOnlyCmd || extNow in AUDIO_EXTS || (state.destCount >= 2 && state.isVideoMergeCmd) -> "Audio"
                    extNow in VIDEO_EXTS || state.isVideoMergeCmd -> "Video"
                    else -> ""
                }
                val stg = when (state.streamStage) {
                    "Video" -> Stage.DOWNLOADING_VIDEO
                    "Audio" -> Stage.DOWNLOADING_AUDIO
                    else -> Stage.DOWNLOADING_FILE
                }
                return ProgressUpdate(
                    percent = 0f,
                    sizeText = "-",
                    speedText = "-",
                    downloadedBytes = 0L,
                    totalBytes = 0L,
                    stage = stg,
                    resolvedFilename = state.namaFileFinal
                )
            }

            if (bClean.contains("[Merger] Merging formats into")) {
                state.sedangMenyatukan = true
                state.maxPctReached = 100f
                val m = MERGE_INTO_REGEX.find(bClean)
                val fullPath = m?.groupValues?.get(1) ?: bClean.substringAfter("into ").trim()
                val fn = File(fullPath).name
                if (fn.isNotEmpty()) state.namaFileFinal = fn
                return ProgressUpdate(
                    percent = 100f,
                    sizeText = "",
                    speedText = "-",
                    downloadedBytes = state.maxIndukDisk,
                    totalBytes = state.maxIndukDisk,
                    stage = Stage.ASSEMBLING,
                    resolvedFilename = state.namaFileFinal
                )
            }

            if (bClean.contains("[Fixup") && bClean.contains("Fixing")) {
                state.sedangMenyatukan = true
                state.maxPctReached = 100f
                val afterFix = bClean.substringAfter("Fixing")
                val fullPath = if (afterFix.contains('"')) afterFix.substringAfter('"').substringBefore('"') else afterFix.trim()
                val fn = File(fullPath).name
                if (fn.isNotEmpty()) state.namaFileFinal = fn
                return ProgressUpdate(
                    percent = 100f,
                    sizeText = "",
                    speedText = "-",
                    downloadedBytes = state.maxIndukDisk,
                    totalBytes = state.maxIndukDisk,
                    stage = Stage.ASSEMBLING,
                    resolvedFilename = state.namaFileFinal
                )
            }

            if (bClean.contains("[MoveFiles] Moving file")) {
                state.sedangMenyatukan = true
                state.maxPctReached = 100f
                MOVE_TO_REGEX.find(bClean)?.let { m ->
                    val fn = File(m.groupValues[1]).name
                    if (fn.isNotEmpty()) state.namaFileFinal = fn
                }
                return ProgressUpdate(
                    percent = 100f,
                    sizeText = "",
                    speedText = "-",
                    downloadedBytes = state.maxIndukDisk,
                    totalBytes = state.maxIndukDisk,
                    stage = Stage.ASSEMBLING,
                    resolvedFilename = state.namaFileFinal
                )
            }

            if (listOf("[ExtractAudio]", "[ModifyChapters]", "[EmbedThumbnail]", "[Metadata]", "Deleting original file")
                    .any { bClean.contains(it) }
            ) {
                state.sedangMenyatukan = true
                state.maxPctReached = 100f
                return ProgressUpdate(
                    percent = 100f,
                    sizeText = "",
                    speedText = "-",
                    downloadedBytes = state.maxIndukDisk,
                    totalBytes = state.maxIndukDisk,
                    stage = Stage.ASSEMBLING,
                    resolvedFilename = state.namaFileFinal.takeIf { it.isNotEmpty() }
                )
            }

            var speedStr = ""
            var sizeStr = ""
            var progStr = ""

            if (bClean.contains("Download complete:") && !bClean.contains(".part-Frag")) {
                val cand = bClean.substringAfter("Download complete:").trim()
                if (cand.isNotEmpty()) {
                    state.namaFileFinal = File(cand).name
                }
            }

            if (bClean.contains("Download complete:") && bClean.contains(".part-Frag")) {
                state.doneFrags += 1
                if (state.totalFrags == 0) {
                    for (scanDir in listOf(partsDir, targetDir)) {
                        val d = File(scanDir)
                        if (!d.isDirectory) continue
                        val urlsFile = d.listFiles()?.firstOrNull { it.name.endsWith(".frag.urls") }
                        if (urlsFile != null) {
                            state.totalFrags = runCatching {
                                urlsFile.readLines().count { it.startsWith("http") }
                            }.getOrDefault(0)
                            if (state.totalFrags > 0) break
                        }
                    }
                }
                if (state.totalFrags > 0) {
                    val pctF = minOf(100.0, (state.doneFrags.toDouble() / state.totalFrags.toDouble()) * 100.0)
                    progStr = String.format(java.util.Locale.US, "%.1f%%", pctF)
                    sizeStr = "Frag ${state.doneFrags}/${state.totalFrags}"
                    if (state.doneFrags >= state.totalFrags) {
                        state.sedangMenyatukan = true
                    }
                }
            } else if (bClean.contains("[download]") && bClean.contains("%")) {
                YTDLP_SPEED_REGEX.find(bClean)?.let { speedStr = it.groupValues[1] }
                val realIndukSz = bacaUkuranIndukPart(targetDir, state.namaFileFinal)
                if (realIndukSz > state.maxIndukDisk) state.maxIndukDisk = realIndukSz
                val isApprox = bClean.contains("of ~")
                if (state.maxIndukDisk > 0L && (isApprox || state.isM3u8Task || bClean.lowercase().contains("frag "))) {
                    sizeStr = FileSanitizer.fmtUkuranBytes(state.maxIndukDisk)
                } else {
                    YTDLP_SIZE_REGEX.find(bClean)?.let { m ->
                        val totalSz = m.groupValues[1]
                        sizeStr = if (state.maxIndukDisk > 0L) {
                            "${FileSanitizer.fmtUkuranBytes(state.maxIndukDisk)} / $totalSz"
                        } else {
                            totalSz
                        }
                    }
                }
                progStr = bClean.substringBefore("of").replace("[download]", "").trim()
                val mFr = YTDLP_FRAG_REGEX.find(bClean)
                if (mFr != null) {
                    val cur = mFr.groupValues[1].toIntOrNull() ?: 0
                    val tot = mFr.groupValues[2].toIntOrNull() ?: 0
                    if (tot > 0 && cur >= tot && progStr.contains("100")) {
                        state.sedangMenyatukan = true
                    }
                }
            } else if (bClean.startsWith("[#")) {
                ARIA_SPEED_REGEX.find(bClean)?.let { speedStr = "${it.groupValues[1]}/s" }
                if (!state.isM3u8Task) {
                    ARIA_SIZE_REGEX.find(bClean)?.let { sizeStr = "${it.groupValues[1]} / ${it.groupValues[2]}" }
                    ARIA_PCT_REGEX.find(bClean)?.let { progStr = "${it.groupValues[1]}%" }
                }
            }

            if (progStr.contains("%")) {
                PCT_NUM_REGEX.find(progStr)?.let { m ->
                    val parsed = m.groupValues[1].toFloatOrNull()
                    if (parsed != null && parsed > state.maxPctReached) {
                        state.maxPctReached = parsed.coerceAtMost(100f)
                    }
                }
            }

            if (state.sedangMenyatukan) {
                return ProgressUpdate(
                    percent = 100f,
                    sizeText = sizeStr,
                    speedText = "-",
                    downloadedBytes = state.maxIndukDisk,
                    totalBytes = state.maxIndukDisk,
                    stage = Stage.ASSEMBLING,
                    resolvedFilename = state.namaFileFinal.takeIf { it.isNotEmpty() }
                )
            }

            if (speedStr.isNotEmpty() || sizeStr.isNotEmpty() || progStr.contains("%")) {
                val stg = when (state.streamStage) {
                    "Video" -> Stage.DOWNLOADING_VIDEO
                    "Audio" -> Stage.DOWNLOADING_AUDIO
                    else -> Stage.DOWNLOADING_FILE
                }
                return ProgressUpdate(
                    percent = state.maxPctReached,
                    sizeText = sizeStr.ifEmpty { "-" },
                    speedText = speedStr.ifEmpty { "-" },
                    downloadedBytes = state.maxIndukDisk,
                    totalBytes = 0L,
                    stage = stg,
                    resolvedFilename = state.namaFileFinal.takeIf { it.isNotEmpty() }
                )
            }
            return null
        }

        fun isPermanentError(errText: String?): Boolean {
            val errLow = errText?.lowercase().orEmpty()
            val isBotCheck = listOf(
                "sign in to confirm", "not a bot",
                "confirm you’re not a bot", "confirm you're not a bot"
            ).any { errLow.contains(it) }
            val isSslVerify = listOf(
                "certificate verify failed", "self-signed certificate",
                "unable to get local issuer certificate", "ssl/tls handshake failure"
            ).any { errLow.contains(it) }
            return isBotCheck ||
                isSslVerify ||
                errLow.contains("unsupported url:") ||
                errLow.contains("expecting value:") ||
                errLow.contains("status=404") ||
                errLow.contains("status=410") ||
                errLow.contains("http error 404") ||
                errLow.contains("http error 410") ||
                errLow.contains("errorcode=3") ||
                errLow.contains("no space left on device")
        }

        fun buildFallbackYtDlpCommand(
            originalCmd: List<String>,
            targetDir: String,
            partsDir: String,
            targetUrl: String,
            ytdlpBin: String = "yt-dlp"
        ): List<String>? {
            if (originalCmd.isEmpty()) return null
            val isAria2Pure = File(originalCmd[0]).name.lowercase().startsWith("aria2")

            if (originalCmd.contains("--downloader")) {
                val cmdFb = mutableListOf<String>()
                var skipNext = false
                for (arg in originalCmd) {
                    if (skipNext) {
                        skipNext = false
                        continue
                    }
                    if (arg == "--downloader" || arg == "--downloader-args") {
                        skipNext = true
                        continue
                    }
                    cmdFb += arg
                }
                if (!cmdFb.contains("--impersonate")) {
                    cmdFb.add(1, "--impersonate")
                    cmdFb.add(2, "chrome")
                }
                return cmdFb
            }

            if (isAria2Pure) {
                val cmdFb = mutableListOf(
                    ytdlpBin, "--no-overwrites", "--continue", "--newline",
                    "--impersonate", "chrome",
                    "--socket-timeout", "15",
                    "--retries", "infinite",
                    "-P", "home:$targetDir",
                    "-P", "temp:$partsDir"
                )
                if (originalCmd.contains("--check-certificate=false")) {
                    cmdFb.add(5, "--no-check-certificates")
                }
                var outName = ""
                var idx = 0
                while (idx < originalCmd.size) {
                    val a = originalCmd[idx]
                    when {
                        a.startsWith("--referer=") ->
                            cmdFb += listOf("--referer", a.substringAfter('='))
                        a == "-U" && idx + 1 < originalCmd.size -> {
                            cmdFb += listOf("--user-agent", originalCmd[++idx])
                        }
                        a.startsWith("--header=") -> {
                            val hLine = a.substringAfter('=')
                            val hName = hLine.substringBefore(':').trim().lowercase()
                            if (hName in setOf("cookie", "origin", "authorization") || hName.startsWith("x-")) {
                                cmdFb += listOf("--add-header", hLine)
                            }
                        }
                        a.startsWith("--max-overall-download-limit=") ->
                            cmdFb += listOf("--limit-rate", a.substringAfter('='))
                        a.startsWith("--load-cookies=") ->
                            cmdFb += listOf("--cookies", a.substringAfter('='))
                        a == "-o" && idx + 1 < originalCmd.size -> {
                            outName = originalCmd[++idx]
                        }
                    }
                    idx++
                }

                if (outName.isNotEmpty()) {
                    val pStub = File(partsDir, outName)
                    val pCtrl = File(pStub.absolutePath + ".aria2")
                    if (pCtrl.isFile || (pStub.isFile && pStub.length() == 0L)) {
                        runCatching { if (pStub.isFile) pStub.delete() }
                        runCatching { if (pCtrl.isFile) pCtrl.delete() }
                    }
                    cmdFb += listOf("-o", outName)
                } else {
                    cmdFb += listOf("-o", "%(title)s.%(ext)s")
                }
                cmdFb += targetUrl
                return cmdFb
            }
            return null
        }

        fun cleanupZeroByteAria2Stubs(cmd: List<String>, partsDir: String) {
            val dir = File(partsDir)
            if (!dir.isDirectory) return
            var outName = ""
            for (i in cmd.indices) {
                if (cmd[i] == "-o" && i + 1 < cmd.size) {
                    outName = cmd[i + 1]
                    break
                }
            }
            if (outName.isNotEmpty()) {
                val pStub = File(dir, outName)
                val pCtrl = File(pStub.absolutePath + ".aria2")
                if (pStub.isFile && pStub.length() == 0L) {
                    runCatching { pStub.delete() }
                    runCatching { if (pCtrl.isFile) pCtrl.delete() }
                }
            }
        }

        fun moveAria2CompletedFile(
            srcMove: String,
            targetDir: String,
            partsDir: String,
            fallbackName: String = ""
        ): String {
            var resolvedSrc = if (srcMove.isNotEmpty() && File(srcMove).isFile) File(srcMove) else null
            if (resolvedSrc == null && fallbackName.isNotEmpty()) {
                val cand = File(partsDir, fallbackName)
                if (cand.isFile) resolvedSrc = cand
            }
            if (resolvedSrc == null) return ""

            val partsCanonical = File(partsDir).canonicalFile
            val srcParentCanonical = resolvedSrc.parentFile?.canonicalFile
            if (srcParentCanonical != partsCanonical) {
                return resolvedSrc.absolutePath
            }

            var finalBn = FileSanitizer.sanitasiNamaFile(resolvedSrc.name).ifEmpty { resolvedSrc.name }
            var destFile = File(targetDir, finalBn)
            if (destFile.exists()) {
                val dotIdx = finalBn.lastIndexOf('.')
                val stem = if (dotIdx > 0) finalBn.substring(0, dotIdx) else finalBn
                val ext = if (dotIdx > 0) finalBn.substring(dotIdx) else ""
                var idxDup = 1
                while (File(targetDir, "$stem ($idxDup)$ext").exists()) {
                    idxDup++
                }
                finalBn = "$stem ($idxDup)$ext"
                destFile = File(targetDir, finalBn)
            }

            File(targetDir).mkdirs()
            if (!resolvedSrc.renameTo(destFile)) {
                resolvedSrc.copyTo(destFile, overwrite = false)
                resolvedSrc.delete()
            }
            val ctrlFile = File(resolvedSrc.absolutePath + ".aria2")
            if (ctrlFile.isFile) {
                runCatching { ctrlFile.delete() }
            }
            FileSanitizer.hapusFolderPartJikaKosong(targetDir)
            return destFile.absolutePath
        }

        fun bacaUkuranIndukPart(targetDir: String?, titleHint: String = ""): Long {
            if (targetDir.isNullOrBlank()) return 0L
            val root = File(targetDir)
            if (!root.exists()) return 0L

            val hintName = titleHint.trim()
            val dotIdx = hintName.lastIndexOf('.')
            val stem = if (dotIdx > 0) hintName.substring(0, dotIdx) else hintName
            val prefix = stem.take(15).lowercase()

            var bestSize = 0L
            for (scanDir in listOf(File(FileSanitizer.dapatkanFolderPart(targetDir)), root)) {
                if (!scanDir.isDirectory) continue
                val files = scanDir.listFiles() ?: continue
                for (entry in files) {
                    if (!entry.isFile) continue
                    val nmLow = entry.name.lowercase()
                    if (nmLow.endsWith(".ytdl") || nmLow.endsWith(".aria2") || nmLow.endsWith(".urls")) continue
                    if (nmLow.contains("frag")) continue
                    if (nmLow.contains(".part")) {
                        if (prefix.isNotEmpty() && !nmLow.startsWith(prefix)) continue
                        val sz = entry.length()
                        if (sz > bestSize) bestSize = sz
                    }
                }
            }
            return bestSize
        }

        /**
         * Removes downloaded file and all temporary `.part`, `.part-Frag*`, `.temp.*`,
         * `.ytdl`, `.aria2`, `.frag`, `.frag.urls` files from both [targetDir] and `.wdb_parts`,
         * then cleans up empty `.wdb_parts`. Mirrors `hapus_file_dan_part_di_disk()`.
         */
        fun hapusFileDanPartDiDisk(
            targetDir: String?,
            namaFile: String?,
            extraNames: List<String> = emptyList()
        ): Int {
            if (targetDir.isNullOrBlank()) return 0
            val rootDir = File(targetDir)
            if (!rootDir.exists()) return 0

            val semuaNama = buildList {
                if (!namaFile.isNullOrBlank()) add(namaFile)
                addAll(extraNames)
            }
            val kandidat = mutableListOf<Pair<String, String>>()
            val seenLow = hashSetOf<String>()

            for (rawNm in semuaNama) {
                var bersih = File(FileSanitizer.bersihkanIkonNama(rawNm).trim()).name
                if (bersih.isEmpty()) continue
                val lowCheck = bersih.lowercase()
                if (lowCheck.startsWith("http:") || lowCheck.startsWith("https:")) continue
                if (bersih.contains("%(")) continue
                if (lowCheck.endsWith(".part")) {
                    bersih = bersih.dropLast(5)
                }
                val low = bersih.lowercase()
                if (low.isNotEmpty() && seenLow.add(low)) {
                    val dotIdx = bersih.lastIndexOf('.')
                    val stem = (if (dotIdx > 0) bersih.substring(0, dotIdx) else bersih).lowercase()
                    kandidat += low to stem
                }
            }

            if (kandidat.isEmpty()) return 0

            fun cocokHapus(nmLow: String, isPartsDir: Boolean): Boolean {
                for ((cLow, sLow) in kandidat) {
                    if (nmLow == cLow || nmLow.startsWith("$cLow.")) return true
                    if (sLow.length >= 4 && nmLow.startsWith("$sLow.")) {
                        if (isPartsDir) return true
                        if (nmLow.contains(".part") ||
                            nmLow.contains(".temp.") ||
                            nmLow.endsWith(".ytdl") ||
                            nmLow.endsWith(".aria2") ||
                            nmLow.endsWith(".frag") ||
                            nmLow.endsWith(".frag.urls") ||
                            PART_FRAG_INDEX_REGEX.containsMatchIn(nmLow)
                        ) {
                            return true
                        }
                    }
                }
                return false
            }

            var terhapus = 0
            val partsDir = File(FileSanitizer.dapatkanFolderPart(targetDir))
            for ((scanDir, isPdir) in listOf(partsDir to true, rootDir to false)) {
                if (!scanDir.isDirectory) continue
                val entries = scanDir.listFiles() ?: continue
                for (entry in entries) {
                    if (!entry.isFile) continue
                    if (cocokHapus(entry.name.lowercase(), isPdir)) {
                        if (runCatching { entry.delete() }.getOrDefault(false)) {
                            terhapus++
                        }
                    }
                }
            }
            FileSanitizer.hapusFolderPartJikaKosong(targetDir)
            return terhapus
        }
    }
}
