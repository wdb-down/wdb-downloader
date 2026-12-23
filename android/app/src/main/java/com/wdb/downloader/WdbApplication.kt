/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader

import android.app.Application
import android.content.Context
import android.util.Log
import androidx.appcompat.app.AppCompatDelegate
import androidx.core.os.LocaleListCompat
import com.google.android.material.color.DynamicColors
import com.wdb.downloader.data.AppPreferences
import com.yausername.aria2c.Aria2c
import com.yausername.ffmpeg.FFmpeg
import com.yausername.youtubedl_android.YoutubeDL
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class WdbApplication : Application() {

    override fun onCreate() {
        super.onCreate()
        DynamicColors.applyToActivitiesIfAvailable(this)

        val prefs = AppPreferences(this)
        val langTag = if (prefs.languageCode == "id") "in" else "en"
        AppCompatDelegate.setApplicationLocales(LocaleListCompat.forLanguageTags(langTag))

        startRuntimeInitAsync(applicationContext)
    }

    companion object {
        private const val TAG = "WdbApplication"
        private val initScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        @Volatile
        private var runtimeInitDeferred: CompletableDeferred<Boolean>? = null
        private val initLock = Any()

        fun startRuntimeInitAsync(context: Context): CompletableDeferred<Boolean> {
            val appCtx = context.applicationContext ?: context
            val deferred = synchronized(initLock) {
                val existing = runtimeInitDeferred
                if (existing != null) return existing
                CompletableDeferred<Boolean>().also { created ->
                    runtimeInitDeferred = created
                    initScope.launch {
                        val ok = initializeNativeRuntimes(appCtx)
                        created.complete(ok)
                    }
                }
            }
            return deferred
        }

        suspend fun ensureRuntimeInitialized(context: Context): Boolean {
            return startRuntimeInitAsync(context).await()
        }

        private fun initializeNativeRuntimes(appCtx: Context): Boolean {
            var allOk = true
            for ((name, action) in listOf(
                "YoutubeDL" to { YoutubeDL.getInstance().init(appCtx) },
                "FFmpeg" to { FFmpeg.getInstance().init(appCtx) },
                "Aria2c" to { Aria2c.getInstance().init(appCtx) }
            )) {
                try {
                    action()
                    logWdb(appCtx, "INFO", "$name initialized successfully")
                } catch (t: Throwable) {
                    allOk = false
                    logWdb(appCtx, "ERROR", "Failed to initialize $name: ${t.javaClass.simpleName}: ${t.message}", t)
                }
            }
            return allOk
        }

        fun logWdb(context: Context, level: String, message: String, throwable: Throwable? = null) {
            if (level == "ERROR") {
                Log.e(TAG, message, throwable)
            } else {
                Log.i(TAG, message)
            }
            runCatching {
                val logDir = File(context.filesDir, "logs").apply { mkdirs() }
                val logFile = File(logDir, "wdb.log")
                if (logFile.length() > 1024L * 1024L) {
                    val backup = File(logDir, "wdb.log.1")
                    if (backup.exists()) backup.delete()
                    logFile.renameTo(backup)
                }
                val ts = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).format(Date())
                val line = buildString {
                    append(ts).append(" [").append(level).append("] ").append(message).append('\n')
                    if (throwable != null) {
                        append(Log.getStackTraceString(throwable)).append('\n')
                    }
                }
                logFile.appendText(line, Charsets.UTF_8)
            }
        }
    }
}
