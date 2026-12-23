/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.ui

import android.app.Application
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.net.Uri
import android.os.Build
import android.os.IBinder
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.wdb.downloader.WdbApplication
import com.wdb.downloader.browser.LocalBridgeServer
import com.wdb.downloader.data.AppPreferences
import com.wdb.downloader.data.HistoryJsonCodec
import com.wdb.downloader.data.NemoViewMode
import com.wdb.downloader.data.WdbDatabase
import com.wdb.downloader.data.WdbRepository
import com.wdb.downloader.data.entity.BookmarkEntity
import com.wdb.downloader.data.entity.BrowsingHistoryEntity
import com.wdb.downloader.data.entity.DownloadEntity
import com.wdb.downloader.data.entity.DownloadStatus
import com.wdb.downloader.data.entity.FrequentDirEntity
import com.wdb.downloader.engine.CommandBuilder
import com.wdb.downloader.engine.DownloadEngine
import com.wdb.downloader.engine.FileSanitizer
import com.wdb.downloader.engine.YtDlpUpdater
import com.wdb.downloader.service.DownloadForegroundService
import com.yausername.youtubedl_android.YoutubeDL
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.net.URI
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

enum class SidebarCategory {
    ALL,
    COMPRESSED,
    DOCUMENTS,
    MUSIC,
    PICTURES,
    VIDEOS,
    UNFINISHED,
    FINISHED
}

data class CategoryCounts(
    val all: Int = 0,
    val compressed: Int = 0,
    val documents: Int = 0,
    val music: Int = 0,
    val pictures: Int = 0,
    val videos: Int = 0,
    val unfinished: Int = 0,
    val finished: Int = 0
)

class WdbViewModel(application: Application) : AndroidViewModel(application) {

    val prefs = AppPreferences(application)
    val repository = WdbRepository(WdbDatabase.getInstance(application))
    private val ytDlpUpdater = YtDlpUpdater()

    private val _selectedCategory = MutableStateFlow(SidebarCategory.ALL)
    val selectedCategory: StateFlow<SidebarCategory> = _selectedCategory.asStateFlow()

    private val _viewMode = MutableStateFlow(prefs.nemoViewMode)
    val viewMode: StateFlow<NemoViewMode> = _viewMode.asStateFlow()

    private val _selectedIds = MutableStateFlow<Set<Long>>(emptySet())
    val selectedIds: StateFlow<Set<Long>> = _selectedIds.asStateFlow()

    private val _terminalLogs = MutableStateFlow<List<String>>(emptyList())
    val terminalLogs: StateFlow<List<String>> = _terminalLogs.asStateFlow()

    private val _connectionDetails = MutableStateFlow<Map<Long, List<String>>>(emptyMap())
    val connectionDetails: StateFlow<Map<Long, List<String>>> = _connectionDetails.asStateFlow()

    private val _globalLimitDisplay = MutableStateFlow(prefs.globalSpeedLimit)
    val globalLimitDisplay: StateFlow<String> = _globalLimitDisplay.asStateFlow()

    data class ExternalLinkCapture(
        val url: String,
        val referer: String = "",
        val filename: String = "",
        val headers: Map<String, String> = emptyMap()
    )

    private val _externalLinkCaptures = MutableSharedFlow<ExternalLinkCapture>(extraBufferCapacity = 16)
    val externalLinkCaptures: SharedFlow<ExternalLinkCapture> = _externalLinkCaptures.asSharedFlow()

    private var localBridgeServer: LocalBridgeServer? = null

    val allDownloads: StateFlow<List<DownloadEntity>> = repository.observeDownloads()
        .stateIn(viewModelScope, SharingStarted.Eagerly, emptyList())

    val frequentDirs: StateFlow<List<FrequentDirEntity>> = repository.observeFrequentDirs(40)
        .stateIn(viewModelScope, SharingStarted.Eagerly, emptyList())

    val bookmarks: StateFlow<List<BookmarkEntity>> = repository.observeBookmarks()
        .stateIn(viewModelScope, SharingStarted.Eagerly, emptyList())

    val browsingHistory: StateFlow<List<BrowsingHistoryEntity>> = repository.observeBrowsingHistory()
        .stateIn(viewModelScope, SharingStarted.Eagerly, emptyList())

    val categoryCounts: StateFlow<CategoryCounts> = allDownloads
        .combine(MutableStateFlow(Unit)) { list, _ ->
            var cmp = 0
            var doc = 0
            var mus = 0
            var pic = 0
            var vid = 0
            var unf = 0
            var fin = 0
            for (item in list) {
                when (item.category) {
                    "Compressed" -> cmp++
                    "Documents" -> doc++
                    "Music" -> mus++
                    "Pictures" -> pic++
                    "Videos" -> vid++
                }
                if (item.status == DownloadStatus.COMPLETED) fin++ else unf++
            }
            CategoryCounts(
                all = list.size,
                compressed = cmp,
                documents = doc,
                music = mus,
                pictures = pic,
                videos = vid,
                unfinished = unf,
                finished = fin
            )
        }
        .stateIn(viewModelScope, SharingStarted.Eagerly, CategoryCounts())

    val filteredDownloads: StateFlow<List<DownloadEntity>> =
        combine(allDownloads, _selectedCategory) { list, cat ->
            when (cat) {
                SidebarCategory.ALL -> list
                SidebarCategory.COMPRESSED -> list.filter { it.category == "Compressed" }
                SidebarCategory.DOCUMENTS -> list.filter { it.category == "Documents" }
                SidebarCategory.MUSIC -> list.filter { it.category == "Music" }
                SidebarCategory.PICTURES -> list.filter { it.category == "Pictures" }
                SidebarCategory.VIDEOS -> list.filter { it.category == "Videos" }
                SidebarCategory.UNFINISHED -> list.filter { it.status != DownloadStatus.COMPLETED }
                SidebarCategory.FINISHED -> list.filter { it.status == DownloadStatus.COMPLETED }
            }
        }.stateIn(viewModelScope, SharingStarted.Eagerly, emptyList())

    private var serviceBinder: DownloadForegroundService? = null
    private var serviceBound = false

    private val serviceConn = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, service: IBinder?) {
            val b = (service as? DownloadForegroundService.LocalBinder)?.getService() ?: return
            serviceBinder = b
            serviceBound = true
            viewModelScope.launch {
                b.terminalLogs.collect { _terminalLogs.value = it }
            }
            viewModelScope.launch {
                b.connectionDetails.collect { _connectionDetails.value = it }
            }
        }

        override fun onServiceDisconnected(name: ComponentName?) {
            serviceBinder = null
            serviceBound = false
        }
    }

    init {
        FileSanitizer.siapkanFolderKategoriDefault()
        val bindIntent = Intent(application, DownloadForegroundService::class.java)
        runCatching { application.bindService(bindIntent, serviceConn, Context.BIND_AUTO_CREATE) }
        if (prefs.localBridgeServerEnabled) {
            setLocalBridgeEnabled(true)
        }
    }

    override fun onCleared() {
        localBridgeServer?.stop()
        if (serviceBound) {
            runCatching { getApplication<Application>().unbindService(serviceConn) }
            serviceBound = false
        }
        super.onCleared()
    }

    fun setLocalBridgeEnabled(enabled: Boolean): Boolean {
        prefs.localBridgeServerEnabled = enabled
        if (enabled) {
            if (localBridgeServer == null) {
                localBridgeServer = LocalBridgeServer(
                    isUrlActiveFn = { url -> isUrlCurrentlyActive(url) },
                    onDownloadReq = { url, ref, fn, hdrs ->
                        _externalLinkCaptures.tryEmit(ExternalLinkCapture(url, ref, fn, hdrs))
                    }
                )
            }
            val started = localBridgeServer?.start() == true
            if (started) {
                appendLog("[LocalBridge] Listening on http://127.0.0.1:6868")
            }
            return started
        } else {
            localBridgeServer?.stop()
            localBridgeServer = null
            appendLog("[LocalBridge] Stopped")
            return false
        }
    }

    fun selectCategory(cat: SidebarCategory) {
        _selectedCategory.value = cat
    }

    fun setViewMode(mode: NemoViewMode) {
        prefs.nemoViewMode = mode
        _viewMode.value = mode
    }

    fun toggleItemSelection(id: Long) {
        val cur = _selectedIds.value.toMutableSet()
        if (!cur.add(id)) cur.remove(id)
        _selectedIds.value = cur
    }

    fun setSingleSelection(id: Long) {
        _selectedIds.value = setOf(id)
    }

    fun clearSelection() {
        _selectedIds.value = emptySet()
    }

    fun appendLog(line: String) {
        val srv = serviceBinder
        if (srv != null) {
            srv.appendTerminalLog(line)
        } else {
            val clean = line.trimEnd('\r', '\n')
            if (clean.isNotEmpty()) {
                _terminalLogs.value = (_terminalLogs.value + clean).takeLast(400)
            }
        }
    }

    fun clearLogs() {
        serviceBinder?.clearTerminalLogs()
        _terminalLogs.value = emptyList()
    }

    data class EnqueueParams(
        val rawUrl: String,
        val targetDir: String,
        val customFilename: String = "",
        val fmtIdx: Int = prefsDefaultFmt(),
        val cdcIdx: Int = 0,
        val brwIdx: Int = 0,
        val connVal: String = "16",
        val bitrateVal: String = "192K",
        val fpsVal: String = "Default",
        val refVal: String = "",
        val startTime: String = "",
        val endTime: String = "",
        val sponsorFlag: Boolean = false,
        val thumbFlag: Boolean = true,
        val subsFlag: Boolean = false,
        val autoSubfolder: Boolean = true,
        val startNow: Boolean = true,
        val extraHeaders: Map<String, String> = emptyMap(),
        val cookiesFilePathOverride: String = "",
        val userAgentOverride: String = ""
    ) {
        companion object {
            private fun prefsDefaultFmt() = 0
        }
    }

    fun cookiesFile(): File = File(getApplication<Application>().filesDir, "cookies.txt")

    fun enqueueDownload(params: EnqueueParams, onEnqueued: (Long) -> Unit = {}) {
        viewModelScope.launch {
            val ctx = getApplication<Application>()
            val cleanUrl = FileSanitizer.bersihkanUrlCloudflare(params.rawUrl.trim())
            if (!cleanUrl.lowercase().startsWith("http://") && !cleanUrl.lowercase().startsWith("https://")) {
                return@launch
            }

            val baseDir = FileSanitizer.normalisasiPath(params.targetDir)
                .ifEmpty { FileSanitizer.DEFAULT_ANDROID_DOWNLOAD_DIR }
            repository.recordFrequentDir(baseDir)

            val customFn = FileSanitizer.sanitasiNamaFile(params.customFilename)
            val guessedName = customFn.ifEmpty {
                val urlPath = runCatching { URI(cleanUrl).path.orEmpty() }.getOrDefault("")
                val baseName = File(urlPath).name
                FileSanitizer.sanitasiNamaFile(Uri.decode(baseName)).ifEmpty { cleanUrl }
            }

            val ytdlpOverride = File(ctx.filesDir, "bin/yt-dlp")
            val cFile = cookiesFile()
            val resolvedCookiePath = when {
                params.cookiesFilePathOverride.isNotBlank() && File(params.cookiesFilePathOverride).isFile ->
                    params.cookiesFilePathOverride
                cFile.isFile -> cFile.absolutePath
                else -> ""
            }
            val effectiveBrwIdx = if (params.cookiesFilePathOverride.isNotBlank() && resolvedCookiePath.isNotEmpty() && params.brwIdx == 0) {
                5
            } else {
                params.brwIdx
            }
            val built = CommandBuilder.rakitPerintahUnduh(
                CommandBuilder.DownloadCommandConfig(
                    url = cleanUrl,
                    targetDir = baseDir,
                    customFilename = customFn,
                    fmtIdx = params.fmtIdx,
                    cdcIdx = params.cdcIdx,
                    brwIdx = effectiveBrwIdx,
                    connVal = params.connVal,
                    bitrateVal = params.bitrateVal,
                    fpsVal = params.fpsVal,
                    refVal = params.refVal,
                    startTime = params.startTime,
                    endTime = params.endTime,
                    sponsorFlag = params.sponsorFlag,
                    thumbFlag = params.thumbFlag,
                    subsFlag = params.subsFlag,
                    globalSpeedLimit = prefs.globalSpeedLimit,
                    extraHeaders = params.extraHeaders,
                    allowInsecureTls = prefs.allowInsecureTls,
                    autoSubfolder = params.autoSubfolder,
                    cookiesFilePath = resolvedCookiePath,
                    ytdlpBin = if (ytdlpOverride.isFile) ytdlpOverride.absolutePath else "yt-dlp",
                    userAgent = params.userAgentOverride.ifBlank { CommandBuilder.DEFAULT_UA }
                )
            )

            val catIdx = FileSanitizer.deteksiIdxKategoriFolder(
                url = built.finalUrl,
                filename = guessedName,
                fmtIdx = built.effectiveFmtIdx
            )
            val catName = when (catIdx) {
                FileSanitizer.CAT_COMPRESSED -> "Compressed"
                FileSanitizer.CAT_DOCUMENTS -> "Documents"
                FileSanitizer.CAT_MUSIC -> "Music"
                FileSanitizer.CAT_PICTURES -> "Pictures"
                FileSanitizer.CAT_VIDEOS -> "Videos"
                else -> "General"
            }

            val dateNow = SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.US).format(Date())
            val entity = DownloadEntity(
                name = guessedName,
                url = built.finalUrl,
                targetDir = built.effectiveTargetDir,
                status = if (params.startNow) DownloadStatus.QUEUED else DownloadStatus.PAUSED,
                dateText = dateNow,
                sanitizedCommandJson = HistoryJsonCodec.encodeCmd(built.command),
                speedLimit = prefs.globalSpeedLimit,
                origConcFrags = params.connVal,
                formatIdx = built.effectiveFmtIdx,
                codecIdx = params.cdcIdx,
                browserIdx = effectiveBrwIdx,
                autoSubfolder = params.autoSubfolder,
                category = catName
            )
            val id = repository.insertDownload(entity)
            if (params.startNow) {
                sendServiceIntent(DownloadForegroundService.createEnqueueIntent(ctx, id))
            }
            onEnqueued(id)
        }
    }

    fun enqueueBatch(
        urlsText: String,
        targetDir: String,
        concurrent: Int,
        startNow: Boolean,
        onDone: (Int) -> Unit
    ) {
        val urls = urlsText.lines()
            .map { it.trim() }
            .filter { it.isNotEmpty() && !it.startsWith("#") }
            .filter { it.lowercase().startsWith("http://") || it.lowercase().startsWith("https://") }
            .distinct()

        if (urls.isEmpty()) {
            onDone(0)
            return
        }

        val clamped = concurrent.coerceIn(1, 3)
        prefs.maxConcurrent = clamped
        sendServiceIntent(
            Intent(getApplication(), DownloadForegroundService::class.java).apply {
                action = DownloadForegroundService.ACTION_SET_MAX_CONCURRENT
                putExtra(DownloadForegroundService.EXTRA_MAX_CONCURRENT, clamped)
            }
        )

        viewModelScope.launch {
            for (u in urls) {
                val autoFmt = detectPresetIdxForUrl(u, prefs.formatIdx)
                val effectiveDir = targetDir
                enqueueDownload(
                    EnqueueParams(
                        rawUrl = u,
                        targetDir = effectiveDir,
                        fmtIdx = autoFmt,
                        cdcIdx = prefs.codecIdx,
                        brwIdx = prefs.browserIdx,
                        connVal = CommandBuilder.CONN_VALS[prefs.connIdx],
                        bitrateVal = CommandBuilder.BITRATE_VALS[prefs.bitrateIdx],
                        fpsVal = CommandBuilder.FPS_VALS[prefs.fpsIdx],
                        sponsorFlag = prefs.sponsorBlock,
                        thumbFlag = prefs.embedThumb,
                        subsFlag = prefs.embedSubs,
                        autoSubfolder = prefs.autoSubfolder,
                        startNow = startNow
                    )
                )
            }
            onDone(urls.size)
        }
    }

    fun pauseOrResume(entity: DownloadEntity) {
        val ctx = getApplication<Application>()
        val isActive = entity.status in setOf(
            DownloadStatus.QUEUED,
            DownloadStatus.STARTING,
            DownloadStatus.PREPARING,
            DownloadStatus.DOWNLOADING,
            DownloadStatus.ASSEMBLING
        )
        val intent = Intent(ctx, DownloadForegroundService::class.java).apply {
            action = if (isActive) DownloadForegroundService.ACTION_PAUSE else DownloadForegroundService.ACTION_RESUME
            putExtra(DownloadForegroundService.EXTRA_DOWNLOAD_ID, entity.id)
        }
        sendServiceIntent(intent)
    }

    fun stopDownload(id: Long) {
        sendServiceIntent(
            Intent(getApplication(), DownloadForegroundService::class.java).apply {
                action = DownloadForegroundService.ACTION_CANCEL
                putExtra(DownloadForegroundService.EXTRA_DOWNLOAD_ID, id)
                putExtra(DownloadForegroundService.EXTRA_DELETE_FILES, false)
            }
        )
    }

    fun stopAllDownloads() {
        sendServiceIntent(
            Intent(getApplication(), DownloadForegroundService::class.java).apply {
                action = DownloadForegroundService.ACTION_STOP_ALL
            }
        )
    }

    fun removeFromList(ids: Collection<Long>) {
        viewModelScope.launch {
            for (id in ids) {
                stopDownload(id)
                repository.deleteDownload(id)
            }
            clearSelection()
        }
    }

    fun deleteFromDisk(entities: List<DownloadEntity>) {
        viewModelScope.launch(Dispatchers.IO) {
            for (entity in entities) {
                stopDownload(entity.id)
                DownloadEngine.hapusFileDanPartDiDisk(entity.targetDir, entity.name)
                repository.deleteDownload(entity.id)
            }
            clearSelection()
        }
    }

    fun clearCompleted() {
        viewModelScope.launch {
            repository.clearCompletedDownloads()
            clearSelection()
        }
    }

    fun redownload(entity: DownloadEntity) {
        viewModelScope.launch {
            repository.updateDownload(
                entity.copy(
                    progress = 0f,
                    speedText = "-",
                    downloadedBytes = 0L,
                    status = DownloadStatus.QUEUED,
                    errorText = "",
                    errorSummary = "",
                    updatedAt = System.currentTimeMillis()
                )
            )
            sendServiceIntent(DownloadForegroundService.createEnqueueIntent(getApplication(), entity.id))
        }
    }

    fun updateUrlAndResume(entity: DownloadEntity, rawNewUrl: String) {
        val cleanUrl = FileSanitizer.bersihkanUrlCloudflare(rawNewUrl.trim())
        if (!cleanUrl.lowercase().startsWith("http://") && !cleanUrl.lowercase().startsWith("https://")) {
            return
        }
        viewModelScope.launch {
            val cmdList = HistoryJsonCodec.decodeCmd(entity.sanitizedCommandJson).toMutableList()
            if (cmdList.isNotEmpty()) {
                val isAria2 = File(cmdList[0]).name.lowercase().startsWith("aria2")
                if (isAria2 && !cmdList.contains("-o")) {
                    val namaLama = FileSanitizer.bersihkanIkonNama(entity.name).trim()
                    if (namaLama.isNotEmpty() && !namaLama.lowercase().startsWith("http")) {
                        cmdList.add(cmdList.size - 1, "-o")
                        cmdList.add(cmdList.size - 1, File(namaLama).name)
                    }
                }
                cmdList[cmdList.lastIndex] = cleanUrl
            }
            repository.updateDownload(
                entity.copy(
                    url = cleanUrl,
                    sanitizedCommandJson = HistoryJsonCodec.encodeCmd(cmdList),
                    status = DownloadStatus.QUEUED,
                    errorText = "",
                    errorSummary = "",
                    updatedAt = System.currentTimeMillis()
                )
            )
            sendServiceIntent(DownloadForegroundService.createEnqueueIntent(getApplication(), entity.id))
        }
    }

    suspend fun renamePhysicalFile(entity: DownloadEntity, newNameWithoutExt: String): Result<String> =
        withContext(Dispatchers.IO) {
            val oldClean = FileSanitizer.bersihkanIkonNama(entity.name)
            val oldFile = if (entity.filePath.isNotBlank() && File(entity.filePath).isFile) {
                File(entity.filePath)
            } else {
                File(entity.targetDir, oldClean)
            }
            if (!oldFile.isFile) {
                return@withContext Result.failure(IllegalStateException("File missing"))
            }
            val ext = oldFile.extension.let { if (it.isNotEmpty()) ".$it" else "" }
            val newSanitized = FileSanitizer.sanitasiNamaFile(newNameWithoutExt.trim() + ext)
            if (newSanitized.isEmpty() || newSanitized == oldFile.name) {
                return@withContext Result.success(oldFile.name)
            }
            val destFile = File(oldFile.parentFile, newSanitized)
            if (!oldFile.renameTo(destFile)) {
                return@withContext Result.failure(IllegalStateException("Rename rejected by filesystem"))
            }
            repository.updateDownload(
                entity.copy(
                    name = newSanitized,
                    filePath = destFile.absolutePath,
                    updatedAt = System.currentTimeMillis()
                )
            )
            Result.success(newSanitized)
        }

    fun applyTaskSpeedLimit(downloadId: Long, limitNormalized: String, alsoGlobal: Boolean) {
        if (alsoGlobal) {
            prefs.globalSpeedLimit = limitNormalized
            _globalLimitDisplay.value = limitNormalized
        }
        sendServiceIntent(
            Intent(getApplication(), DownloadForegroundService::class.java).apply {
                action = DownloadForegroundService.ACTION_SET_SPEED_LIMIT
                putExtra(DownloadForegroundService.EXTRA_DOWNLOAD_ID, downloadId)
                putExtra(DownloadForegroundService.EXTRA_SPEED_LIMIT, limitNormalized)
            }
        )
    }

    fun applyGlobalSpeedLimit(limitNormalized: String) {
        prefs.globalSpeedLimit = limitNormalized
        _globalLimitDisplay.value = limitNormalized
        sendServiceIntent(
            Intent(getApplication(), DownloadForegroundService::class.java).apply {
                action = DownloadForegroundService.ACTION_APPLY_GLOBAL_LIMIT
                putExtra(DownloadForegroundService.EXTRA_SPEED_LIMIT, limitNormalized)
            }
        )
    }

    fun importCookiesFile(uri: Uri, onResult: (Boolean, Long) -> Unit) {
        viewModelScope.launch(Dispatchers.IO) {
            val res = runCatching {
                val dest = cookiesFile()
                getApplication<Application>().contentResolver.openInputStream(uri)?.use { input ->
                    dest.outputStream().use { out -> input.copyTo(out) }
                } ?: error("Cannot open URI")
                dest.length()
            }
            withContext(Dispatchers.Main) {
                res.onSuccess { len -> onResult(true, len) }
                    .onFailure { onResult(false, 0L) }
            }
        }
    }

    fun updateYtDlpEngine(onResult: (YtDlpUpdater.UpdateResult) -> Unit) {
        viewModelScope.launch {
            val ctx = getApplication<Application>()
            WdbApplication.ensureRuntimeInitialized(ctx)
            val curVer = runCatching { YoutubeDL.getInstance().version(ctx).orEmpty() }.getOrDefault("")
            val isId = prefs.languageCode == "id"
            val result = ytDlpUpdater.updateToFilesDir(ctx, currentVersion = curVer, isId = isId) { log ->
                appendLog(log)
            }
            onResult(result)
        }
    }

    fun exportHistoryToUri(uri: Uri, onResult: (Boolean) -> Unit) {
        viewModelScope.launch(Dispatchers.IO) {
            val ok = runCatching {
                val tmp = File(getApplication<Application>().cacheDir, "history_export.json")
                repository.exportHistoryJson(tmp)
                getApplication<Application>().contentResolver.openOutputStream(uri)?.use { out ->
                    tmp.inputStream().use { it.copyTo(out) }
                } ?: error("Cannot write URI")
                tmp.delete()
                true
            }.getOrDefault(false)
            withContext(Dispatchers.Main) { onResult(ok) }
        }
    }

    fun importHistoryFromUri(uri: Uri, onResult: (Int) -> Unit) {
        viewModelScope.launch(Dispatchers.IO) {
            val count = runCatching {
                val tmp = File(getApplication<Application>().cacheDir, "history_import.json")
                getApplication<Application>().contentResolver.openInputStream(uri)?.use { input ->
                    tmp.outputStream().use { input.copyTo(it) }
                } ?: error("Cannot read URI")
                val imported = repository.importHistoryJson(tmp)
                tmp.delete()
                imported
            }.getOrDefault(0)
            withContext(Dispatchers.Main) { onResult(count) }
        }
    }

    fun isUrlCurrentlyActive(rawUrl: String): Boolean {
        val clean = FileSanitizer.bersihkanUrlCloudflare(rawUrl.trim())
        return allDownloads.value.any { item ->
            item.url == clean && item.status in setOf(
                DownloadStatus.QUEUED,
                DownloadStatus.STARTING,
                DownloadStatus.PREPARING,
                DownloadStatus.DOWNLOADING,
                DownloadStatus.ASSEMBLING
            )
        }
    }

    fun addBookmark(title: String, url: String) {
        viewModelScope.launch { repository.addBookmark(title, url) }
    }

    fun deleteBookmark(id: Long) {
        viewModelScope.launch { repository.deleteBookmark(id) }
    }

    fun recordBrowsingVisit(title: String, url: String) {
        viewModelScope.launch { repository.recordBrowsingVisit(title, url) }
    }

    fun deleteBrowsingHistory(id: Long) {
        viewModelScope.launch { repository.deleteBrowsingHistoryItem(id) }
    }

    fun clearBrowsingHistory() {
        viewModelScope.launch { repository.clearBrowsingHistory() }
    }

    private fun sendServiceIntent(intent: Intent) {
        val ctx = getApplication<Application>()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            ctx.startForegroundService(intent)
        } else {
            ctx.startService(intent)
        }
    }

    companion object {
        private val FILE_EXT_HINTS = listOf(
            ".pdf", ".zip", ".rar", ".iso", ".exe", ".apk", ".tar", ".gz", ".7z", ".doc", "filename=", ".epub"
        )

        fun detectPresetIdxForUrl(url: String, fallbackIdx: Int): Int {
            val low = url.lowercase()
            val isYoutube = low.contains("youtube.com") || low.contains("youtu.be")
            val isTiktokCdn = listOf(
                "tiktok.com/video/tos", "tiktokcdn", "byteoversea", "ibytedtos", "mime_type=video_"
            ).any { low.contains(it) }
            if (isTiktokCdn) return CommandBuilder.FMT_PROTECTED_YTDLP
            if (!isYoutube && FILE_EXT_HINTS.any { low.contains(it) }) {
                return if (low.contains("z-library") || low.contains("romsforever") || low.contains("__cf_chl_tk=")) {
                    CommandBuilder.FMT_PROTECTED_YTDLP
                } else {
                    CommandBuilder.FMT_GENERAL_ARIA2
                }
            }
            return fallbackIdx
        }
    }
}
