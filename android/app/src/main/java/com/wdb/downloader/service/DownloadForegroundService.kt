/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.MediaScannerConnection
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.wifi.WifiManager
import android.os.Binder
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.webkit.MimeTypeMap
import androidx.core.app.NotificationCompat
import androidx.core.content.FileProvider
import androidx.lifecycle.LifecycleService
import androidx.lifecycle.lifecycleScope
import com.wdb.downloader.MainActivity
import com.wdb.downloader.R
import com.wdb.downloader.WdbApplication
import com.wdb.downloader.data.AppPreferences
import com.wdb.downloader.data.HistoryJsonCodec
import com.wdb.downloader.data.WdbDatabase
import com.wdb.downloader.data.WdbRepository
import com.wdb.downloader.data.entity.DownloadEntity
import com.wdb.downloader.data.entity.DownloadStatus
import com.wdb.downloader.data.entity.HistoryEntity
import com.wdb.downloader.engine.CommandBuilder
import com.wdb.downloader.engine.DownloadEngine
import com.wdb.downloader.engine.FileSanitizer
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger

class DownloadForegroundService : LifecycleService() {

    inner class LocalBinder : Binder() {
        fun getService(): DownloadForegroundService = this@DownloadForegroundService
    }

    private val binder = LocalBinder()
    private lateinit var repository: WdbRepository
    private val engine = DownloadEngine()

    private val activeJobs = ConcurrentHashMap<Long, Job>()
    private val activeConfigs = ConcurrentHashMap<Long, CommandBuilder.BuiltCommand>()
    private val queueMutex = Mutex()
    private val maxConcurrent = AtomicInteger(DEFAULT_CONCURRENT)

    private var wakeLock: PowerManager.WakeLock? = null
    private var wifiLock: WifiManager.WifiLock? = null
    private var connectivityManager: ConnectivityManager? = null
    private var networkCallback: ConnectivityManager.NetworkCallback? = null

    @Volatile
    private var isNetworkOnline: Boolean = true
    private var lastProgressNotifMs: Long = 0L
    @Volatile
    private var lastProgressDbUpdateMs: Long = 0L

    private val _logEvents = MutableSharedFlow<Pair<Long, String>>(extraBufferCapacity = 128)
    val logEvents: SharedFlow<Pair<Long, String>> = _logEvents

    private val _terminalLogs = MutableStateFlow<List<String>>(emptyList())
    val terminalLogs: StateFlow<List<String>> = _terminalLogs.asStateFlow()

    private val _connectionDetails = MutableStateFlow<Map<Long, List<String>>>(emptyMap())
    val connectionDetails: StateFlow<Map<Long, List<String>>> = _connectionDetails.asStateFlow()

    fun appendTerminalLog(line: String) {
        val clean = line.trimEnd('\r', '\n')
        if (clean.isEmpty()) return
        val next = (_terminalLogs.value + clean).takeLast(400)
        _terminalLogs.value = next
    }

    fun clearTerminalLogs() {
        _terminalLogs.value = emptyList()
    }

    override fun onCreate() {
        super.onCreate()
        repository = WdbRepository(WdbDatabase.getInstance(applicationContext))
        maxConcurrent.set(AppPreferences(applicationContext).maxConcurrent)
        createNotificationChannels()
        registerNetworkCallback()
    }

    override fun onBind(intent: Intent): IBinder {
        super.onBind(intent)
        return binder
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        super.onStartCommand(intent, flags, startId)
        ensureForegroundStarted()

        when (intent?.action) {
            ACTION_ENQUEUE -> {
                val id = intent.getLongExtra(EXTRA_DOWNLOAD_ID, -1L)
                if (id > 0L) {
                    lifecycleScope.launch {
                        repository.updateStatus(id, DownloadStatus.QUEUED, pausedByNet = false)
                        pumpQueue()
                    }
                }
            }
            ACTION_PAUSE -> {
                val id = intent.getLongExtra(EXTRA_DOWNLOAD_ID, -1L)
                if (id > 0L) {
                    lifecycleScope.launch { pauseDownload(id, byNetwork = false) }
                }
            }
            ACTION_RESUME -> {
                val id = intent.getLongExtra(EXTRA_DOWNLOAD_ID, -1L)
                if (id > 0L) {
                    lifecycleScope.launch { resumeDownload(id) }
                }
            }
            ACTION_CANCEL -> {
                val id = intent.getLongExtra(EXTRA_DOWNLOAD_ID, -1L)
                val deleteFiles = intent.getBooleanExtra(EXTRA_DELETE_FILES, false)
                if (id > 0L) {
                    lifecycleScope.launch { cancelDownload(id, deleteFiles) }
                }
            }
            ACTION_STOP_ALL -> {
                lifecycleScope.launch { stopAllDownloads() }
            }
            ACTION_SET_SPEED_LIMIT -> {
                val id = intent.getLongExtra(EXTRA_DOWNLOAD_ID, -1L)
                val limit = intent.getStringExtra(EXTRA_SPEED_LIMIT).orEmpty()
                if (id > 0L) {
                    lifecycleScope.launch { applySpeedLimitOnTheFly(id, limit) }
                }
            }
            ACTION_APPLY_GLOBAL_LIMIT -> {
                val limit = intent.getStringExtra(EXTRA_SPEED_LIMIT).orEmpty()
                lifecycleScope.launch { applyGlobalSpeedLimitToActive(limit) }
            }
            ACTION_SET_MAX_CONCURRENT -> {
                val count = intent.getIntExtra(EXTRA_MAX_CONCURRENT, DEFAULT_CONCURRENT)
                    .coerceIn(MIN_CONCURRENT, MAX_CONCURRENT)
                maxConcurrent.set(count)
                lifecycleScope.launch { pumpQueue() }
            }
        }
        return START_NOT_STICKY
    }

    fun setMaxConcurrent(count: Int) {
        maxConcurrent.set(count.coerceIn(MIN_CONCURRENT, MAX_CONCURRENT))
        lifecycleScope.launch { pumpQueue() }
    }

    private fun ensureForegroundStarted() {
        val notif = buildProgressNotification(
            activeCount = activeJobs.size,
            title = getString(R.string.app_name),
            contentText = "Menyiapkan antrean unduhan...",
            progress = 0,
            indeterminate = true
        )
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIF_ID_PROGRESS,
                notif,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
            )
        } else {
            startForeground(NOTIF_ID_PROGRESS, notif)
        }
    }

    private suspend fun pumpQueue() {
        queueMutex.withLock {
            if (!isNetworkOnline) return
            val slotsFree = maxConcurrent.get() - activeJobs.size
            if (slotsFree <= 0) return

            val queued = repository.getDownloadsByStatuses(listOf(DownloadStatus.QUEUED))
            if (queued.isEmpty() && activeJobs.isEmpty()) {
                releaseLocks()
                stopSelfIfIdle()
                return
            }

            acquireLocks()
            for (entity in queued.take(slotsFree)) {
                if (activeJobs.containsKey(entity.id)) continue
                launchDownloadJob(entity)
            }
        }
    }

    private fun launchDownloadJob(entity: DownloadEntity) {
        val job = lifecycleScope.launch {
            val taskKey = entity.id.toString()
            try {
                val runtimeReady = WdbApplication.ensureRuntimeInitialized(applicationContext)
                if (!runtimeReady) {
                    appendTerminalLog("[WDB] Runtime init warning; attempting execution anyway")
                }
                repository.recordFrequentDir(entity.targetDir)
                val built = buildCommandForEntity(entity)
                activeConfigs[entity.id] = built

                val sanitizedJson = HistoryJsonCodec.encodeCmd(built.command)
                repository.updateDownload(
                    entity.copy(
                        targetDir = built.effectiveTargetDir,
                        url = built.finalUrl,
                        status = DownloadStatus.STARTING,
                        sanitizedCommandJson = sanitizedJson,
                        isPausedByNetwork = false,
                        updatedAt = System.currentTimeMillis()
                    )
                )

                val isId = AppPreferences(applicationContext).languageCode == "id"
                val result = engine.execute(
                    context = applicationContext,
                    taskId = taskKey,
                    built = built,
                    initialFilename = entity.name,
                    isId = isId,
                    listener = object : DownloadEngine.Listener {
                        override fun onProgress(update: DownloadEngine.ProgressUpdate) {
                            if (update.connectionsDetail.isNotEmpty()) {
                                _connectionDetails.value = _connectionDetails.value + (entity.id to update.connectionsDetail)
                            } else if (update.sizeText.startsWith("Frag ")) {
                                _connectionDetails.value = _connectionDetails.value + (entity.id to listOf(update.sizeText))
                            }
                            lifecycleScope.launch {
                                val statusStr = when (update.stage) {
                                    DownloadEngine.Stage.PREPARING -> DownloadStatus.PREPARING
                                    DownloadEngine.Stage.ASSEMBLING -> DownloadStatus.ASSEMBLING
                                    else -> DownloadStatus.DOWNLOADING
                                }
                                val current = repository.getDownloadById(entity.id) ?: return@launch
                                if (current.status == DownloadStatus.PAUSED || current.status == DownloadStatus.CANCELED) {
                                    return@launch
                                }
                                val newName = update.resolvedFilename?.takeIf { it.isNotBlank() } ?: current.name
                                val nowMs = System.currentTimeMillis()
                                val finalStatus = update.percent >= 100f || update.stage == DownloadEngine.Stage.ASSEMBLING
                                val shouldUpdateDb = finalStatus || (nowMs - lastProgressDbUpdateMs >= 450L)
                                if (newName != current.name) {
                                    repository.updateDownload(current.copy(name = newName))
                                }
                                if (shouldUpdateDb) {
                                    lastProgressDbUpdateMs = nowMs
                                    repository.updateProgress(
                                        id = entity.id,
                                        progress = update.percent,
                                        sizeText = update.sizeText,
                                        speedText = update.speedText,
                                        downloadedBytes = update.downloadedBytes,
                                        totalBytes = update.totalBytes,
                                        status = statusStr,
                                        prepStage = update.prepStage?.longLabel.orEmpty()
                                    )
                                }
                                updateProgressNotificationThrottled(
                                    title = FileSanitizer.bersihkanIkonNama(newName),
                                    content = if (update.prepStage != null) {
                                        update.prepStage.longLabel
                                    } else {
                                        "${update.percent.toInt()}% • ${update.sizeText} • ${update.speedText}"
                                    },
                                    progress = update.percent.toInt()
                                )
                            }
                        }

                        override fun onLog(line: String) {
                            _logEvents.tryEmit(entity.id to line)
                            appendTerminalLog("[#${entity.id}] $line")
                        }

                        override fun onFallbackTriggered(newSanitizedCommand: List<String>, message: String) {
                            _logEvents.tryEmit(entity.id to message)
                            appendTerminalLog("[#${entity.id}] $message")
                            lifecycleScope.launch {
                                val current = repository.getDownloadById(entity.id) ?: return@launch
                                repository.updateDownload(
                                    current.copy(
                                        sanitizedCommandJson = HistoryJsonCodec.encodeCmd(newSanitizedCommand),
                                        updatedAt = System.currentTimeMillis()
                                    )
                                )
                            }
                        }
                    }
                )

                val latest = repository.getDownloadById(entity.id) ?: entity
                if (result.canceled) {
                    if (latest.status != DownloadStatus.PAUSED) {
                        repository.updateStatus(entity.id, DownloadStatus.CANCELED)
                    }
                } else if (result.success) {
                    val finalName = result.finalFilename.ifEmpty { latest.name }
                    val finalPath = result.finalFilePath.ifEmpty {
                        File(built.effectiveTargetDir, FileSanitizer.bersihkanIkonNama(finalName)).absolutePath
                    }
                    repository.updateDownload(
                        latest.copy(
                            name = finalName,
                            filePath = finalPath,
                            progress = 100f,
                            speedText = "-",
                            status = DownloadStatus.COMPLETED,
                            prepStage = "",
                            errorText = "",
                            errorSummary = "",
                            isPausedByNetwork = false,
                            updatedAt = System.currentTimeMillis()
                        )
                    )
                    repository.recordHistory(
                        HistoryEntity(
                            name = finalName,
                            progress = "100%",
                            size = latest.sizeText,
                            status = DownloadStatus.COMPLETED,
                            date = latest.dateText.ifEmpty {
                                SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.US).format(Date())
                            },
                            path = built.effectiveTargetDir,
                            url = built.finalUrl,
                            sanitizedCmdJson = HistoryJsonCodec.encodeCmd(result.sanitizedCommand),
                            error = ""
                        )
                    )
                    if (AppPreferences(applicationContext).notifyOnDone) {
                        scanMediaAndNotifyCompleted(entity.id, finalName, finalPath, built.effectiveTargetDir)
                    } else if (finalPath.isNotEmpty() && File(finalPath).exists()) {
                        MediaScannerConnection.scanFile(applicationContext, arrayOf(finalPath), null, null)
                    }
                } else {
                    if (latest.status != DownloadStatus.PAUSED) {
                        repository.updateStatus(
                            id = entity.id,
                            status = DownloadStatus.FAILED,
                            pausedByNet = false,
                            errorText = result.errorText,
                            errorSummary = result.errorSummary
                        )
                    }
                }
            } finally {
                activeJobs.remove(entity.id)
                activeConfigs.remove(entity.id)
                pumpQueue()
            }
        }
        activeJobs[entity.id] = job
    }

    private fun buildCommandForEntity(entity: DownloadEntity): CommandBuilder.BuiltCommand {
        val savedCmd = HistoryJsonCodec.decodeCmd(entity.sanitizedCommandJson)
        if (savedCmd.isNotEmpty()) {
            val isAria2 = File(savedCmd[0]).name.lowercase().startsWith("aria2")
            val updatedCmd = if (entity.speedLimit.isNotBlank()) {
                CommandBuilder.perbaruiLimitPadaCmd(savedCmd, entity.speedLimit, entity.origConcFrags)
            } else {
                savedCmd
            }
            return CommandBuilder.BuiltCommand(
                mode = if (isAria2) CommandBuilder.EngineMode.ARIA2_PURE else CommandBuilder.EngineMode.YTDLP,
                command = updatedCmd,
                finalUrl = entity.url,
                effectiveTargetDir = entity.targetDir,
                partsDir = FileSanitizer.dapatkanFolderPart(entity.targetDir),
                effectiveFmtIdx = entity.formatIdx
            )
        }
        val cookiesFile = File(filesDir, "cookies.txt")
        val ytdlpOverride = File(filesDir, "bin/yt-dlp")
        return CommandBuilder.rakitPerintahUnduh(
            CommandBuilder.DownloadCommandConfig(
                url = entity.url,
                targetDir = entity.targetDir,
                customFilename = entity.name,
                fmtIdx = entity.formatIdx,
                cdcIdx = entity.codecIdx,
                brwIdx = entity.browserIdx,
                connVal = entity.origConcFrags.ifEmpty { "16" },
                globalSpeedLimit = entity.speedLimit,
                autoSubfolder = entity.autoSubfolder,
                cookiesFilePath = if (cookiesFile.isFile) cookiesFile.absolutePath else "",
                ytdlpBin = if (ytdlpOverride.isFile) ytdlpOverride.absolutePath else "yt-dlp"
            )
        )
    }

    private suspend fun pauseDownload(id: Long, byNetwork: Boolean) {
        val taskKey = id.toString()
        val pausedRpc = engine.pauseTask(taskKey)
        if (!pausedRpc) {
            // yt-dlp tasks are cleanly stopped and restarted with --continue on resume
            engine.cancelTask(taskKey)
            activeJobs[id]?.cancel()
            activeJobs.remove(id)
        }
        repository.updateStatus(
            id = id,
            status = DownloadStatus.PAUSED,
            pausedByNet = byNetwork
        )
        if (activeJobs.isEmpty()) {
            releaseLocks()
        }
    }

    private suspend fun resumeDownload(id: Long) {
        val entity = repository.getDownloadById(id) ?: return
        val resumedRpc = engine.resumeTask(id.toString())
        if (resumedRpc) {
            repository.updateStatus(id, DownloadStatus.DOWNLOADING, pausedByNet = false)
            acquireLocks()
        } else {
            repository.updateStatus(id, DownloadStatus.QUEUED, pausedByNet = false)
            pumpQueue()
        }
    }

    private suspend fun cancelDownload(id: Long, deleteFiles: Boolean) {
        val entity = repository.getDownloadById(id)
        engine.cancelTask(id.toString())
        activeJobs[id]?.cancel()
        activeJobs.remove(id)
        repository.updateStatus(id, DownloadStatus.CANCELED)
        if (deleteFiles && entity != null) {
            DownloadEngine.hapusFileDanPartDiDisk(entity.targetDir, entity.name)
        }
        pumpQueue()
    }

    private suspend fun stopAllDownloads() {
        val activeIds = activeJobs.keys().toList()
        for (id in activeIds) {
            engine.cancelTask(id.toString())
            activeJobs[id]?.cancel()
            activeJobs.remove(id)
            repository.updateStatus(id, DownloadStatus.CANCELED)
        }
        val queued = repository.getDownloadsByStatuses(
            listOf(DownloadStatus.QUEUED, DownloadStatus.STARTING, DownloadStatus.PREPARING, DownloadStatus.DOWNLOADING)
        )
        for (q in queued) {
            repository.updateStatus(q.id, DownloadStatus.CANCELED)
        }
        releaseLocks()
        stopSelfIfIdle()
    }

    private suspend fun applyGlobalSpeedLimitToActive(limit: String) {
        val targets = repository.getDownloadsByStatuses(
            listOf(DownloadStatus.QUEUED, DownloadStatus.STARTING, DownloadStatus.PREPARING, DownloadStatus.DOWNLOADING)
        )
        for (t in targets) {
            applySpeedLimitOnTheFly(t.id, limit)
        }
    }

    private suspend fun applySpeedLimitOnTheFly(id: Long, limit: String) {
        val entity = repository.getDownloadById(id) ?: return
        val updatedCmd = CommandBuilder.perbaruiLimitPadaCmd(
            HistoryJsonCodec.decodeCmd(entity.sanitizedCommandJson),
            limit,
            entity.origConcFrags
        )
        repository.updateDownload(
            entity.copy(
                speedLimit = limit,
                sanitizedCommandJson = HistoryJsonCodec.encodeCmd(updatedCmd),
                updatedAt = System.currentTimeMillis()
            )
        )
        val appliedRpc = engine.updateSpeedLimitOnTheFly(id.toString(), limit)
        if (!appliedRpc && activeJobs.containsKey(id)) {
            // Clean restart for yt-dlp tasks so the new --limit-rate takes effect immediately
            engine.cancelTask(id.toString())
            activeJobs[id]?.cancel()
            activeJobs.remove(id)
            repository.updateStatus(id, DownloadStatus.QUEUED, pausedByNet = false)
            pumpQueue()
        }
    }

    private fun registerNetworkCallback() {
        val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return
        connectivityManager = cm
        isNetworkOnline = checkCurrentlyOnline(cm)

        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                if (!isNetworkOnline) {
                    isNetworkOnline = true
                    lifecycleScope.launch {
                        val netPaused = repository.getDownloadsByStatuses(listOf(DownloadStatus.PAUSED))
                            .filter { it.isPausedByNetwork }
                        for (item in netPaused) {
                            resumeDownload(item.id)
                        }
                    }
                }
            }

            override fun onLost(network: Network) {
                val stillOnline = checkCurrentlyOnline(cm)
                if (!stillOnline && isNetworkOnline) {
                    isNetworkOnline = false
                    lifecycleScope.launch {
                        val activeIds = activeJobs.keys().toList()
                        for (id in activeIds) {
                            pauseDownload(id, byNetwork = true)
                        }
                    }
                }
            }
        }
        networkCallback = callback
        val req = NetworkRequest.Builder()
            .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .build()
        runCatching { cm.registerNetworkCallback(req, callback) }
    }

    private fun checkCurrentlyOnline(cm: ConnectivityManager): Boolean {
        val activeNet = cm.activeNetwork ?: return false
        val caps = cm.getNetworkCapabilities(activeNet) ?: return false
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
    }

    private fun acquireLocks() {
        if (wakeLock == null) {
            val pm = getSystemService(Context.POWER_SERVICE) as? PowerManager
            wakeLock = pm?.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "WDBDownloader::DownloadWakeLock")
                ?.apply { setReferenceCounted(false) }
        }
        if (wakeLock?.isHeld == false) {
            runCatching { wakeLock?.acquire(60 * 60 * 1000L) }
        }

        if (wifiLock == null) {
            val wm = applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
            val mode = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                WifiManager.WIFI_MODE_FULL_LOW_LATENCY
            } else {
                @Suppress("DEPRECATION")
                WifiManager.WIFI_MODE_FULL_HIGH_PERF
            }
            wifiLock = wm?.createWifiLock(mode, "WDBDownloader::WifiLock")
                ?.apply { setReferenceCounted(false) }
        }
        if (wifiLock?.isHeld == false) {
            runCatching { wifiLock?.acquire() }
        }
    }

    private fun releaseLocks() {
        runCatching {
            if (wakeLock?.isHeld == true) wakeLock?.release()
        }
        runCatching {
            if (wifiLock?.isHeld == true) wifiLock?.release()
        }
    }

    private fun stopSelfIfIdle() {
        if (activeJobs.isEmpty()) {
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
        }
    }

    private fun createNotificationChannels() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(
            NotificationChannel(
                CHANNEL_PROGRESS,
                getString(R.string.notif_channel_progress),
                NotificationManager.IMPORTANCE_LOW
            )
        )
        nm.createNotificationChannel(
            NotificationChannel(
                CHANNEL_COMPLETED,
                getString(R.string.notif_channel_completed),
                NotificationManager.IMPORTANCE_DEFAULT
            )
        )
    }

    private fun updateProgressNotificationThrottled(title: String, content: String, progress: Int) {
        val now = System.currentTimeMillis()
        if (now - lastProgressNotifMs < 500L) return
        lastProgressNotifMs = now

        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val notif = buildProgressNotification(
            activeCount = activeJobs.size.coerceAtLeast(1),
            title = title,
            contentText = content,
            progress = progress.coerceIn(0, 100),
            indeterminate = progress <= 0
        )
        nm.notify(NOTIF_ID_PROGRESS, notif)
    }

    private fun buildProgressNotification(
        activeCount: Int,
        title: String,
        contentText: String,
        progress: Int,
        indeterminate: Boolean
    ): Notification {
        val openAppIntent = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        return NotificationCompat.Builder(this, CHANNEL_PROGRESS)
            .setSmallIcon(R.drawable.ic_stat_wdb)
            .setContentTitle("[$activeCount aktif] $title")
            .setContentText(contentText)
            .setProgress(100, progress, indeterminate)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setContentIntent(openAppIntent)
            .build()
    }

    private fun scanMediaAndNotifyCompleted(
        downloadId: Long,
        filename: String,
        filePath: String,
        folderPath: String
    ) {
        if (filePath.isNotEmpty() && File(filePath).exists()) {
            MediaScannerConnection.scanFile(applicationContext, arrayOf(filePath), null, null)
        }

        val cleanName = FileSanitizer.bersihkanIkonNama(filename)
        val openFilePending = buildOpenFilePendingIntent(downloadId, filePath)
        val openFolderPending = buildOpenFolderPendingIntent(downloadId, folderPath)

        val builder = NotificationCompat.Builder(this, CHANNEL_COMPLETED)
            .setSmallIcon(R.drawable.ic_stat_wdb)
            .setContentTitle(cleanName)
            .setContentText("Unduhan selesai")
            .setAutoCancel(true)
            .setContentIntent(openFilePending)
            .addAction(
                android.R.drawable.ic_menu_view,
                getString(R.string.action_open_file),
                openFilePending
            )
            .addAction(
                android.R.drawable.ic_menu_more,
                getString(R.string.action_open_folder),
                openFolderPending
            )

        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.notify((NOTIF_ID_COMPLETED_BASE + (downloadId % 10000L)).toInt(), builder.build())
    }

    private fun buildOpenFilePendingIntent(downloadId: Long, filePath: String): PendingIntent {
        val file = File(filePath)
        val intent = if (file.exists()) {
            val uri = FileProvider.getUriForFile(
                this,
                "${packageName}.fileprovider",
                file
            )
            val ext = file.extension.lowercase()
            val mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext) ?: "*/*"
            Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, mime)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
            }
        } else {
            Intent(this, MainActivity::class.java)
        }
        return PendingIntent.getActivity(
            this,
            (downloadId.toInt() * 2) + 100,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
    }

    private fun buildOpenFolderPendingIntent(downloadId: Long, folderPath: String): PendingIntent {
        val dir = File(folderPath)
        val intent = if (dir.exists()) {
            val uri = FileProvider.getUriForFile(
                this,
                "${packageName}.fileprovider",
                dir
            )
            Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "resource/folder")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
            }
        } else {
            Intent(this, MainActivity::class.java)
        }
        return PendingIntent.getActivity(
            this,
            (downloadId.toInt() * 2) + 101,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
    }

    override fun onDestroy() {
        networkCallback?.let { cb ->
            runCatching { connectivityManager?.unregisterNetworkCallback(cb) }
        }
        engine.shutdownRpc()
        releaseLocks()
        super.onDestroy()
    }

    companion object {
        const val CHANNEL_PROGRESS = "wdb_download_progress"
        const val CHANNEL_COMPLETED = "wdb_download_completed"
        private const val NOTIF_ID_PROGRESS = 1001
        private const val NOTIF_ID_COMPLETED_BASE = 2000

        const val MIN_CONCURRENT = 1
        const val MAX_CONCURRENT = 3
        const val DEFAULT_CONCURRENT = 2

        const val ACTION_ENQUEUE = "com.wdb.downloader.action.ENQUEUE"
        const val ACTION_PAUSE = "com.wdb.downloader.action.PAUSE"
        const val ACTION_RESUME = "com.wdb.downloader.action.RESUME"
        const val ACTION_CANCEL = "com.wdb.downloader.action.CANCEL"
        const val ACTION_STOP_ALL = "com.wdb.downloader.action.STOP_ALL"
        const val ACTION_SET_SPEED_LIMIT = "com.wdb.downloader.action.SET_SPEED_LIMIT"
        const val ACTION_APPLY_GLOBAL_LIMIT = "com.wdb.downloader.action.APPLY_GLOBAL_LIMIT"
        const val ACTION_SET_MAX_CONCURRENT = "com.wdb.downloader.action.SET_MAX_CONCURRENT"

        const val EXTRA_DOWNLOAD_ID = "extra_download_id"
        const val EXTRA_DELETE_FILES = "extra_delete_files"
        const val EXTRA_SPEED_LIMIT = "extra_speed_limit"
        const val EXTRA_MAX_CONCURRENT = "extra_max_concurrent"

        fun createEnqueueIntent(context: Context, downloadId: Long): Intent =
            Intent(context, DownloadForegroundService::class.java).apply {
                action = ACTION_ENQUEUE
                putExtra(EXTRA_DOWNLOAD_ID, downloadId)
            }
    }
}
