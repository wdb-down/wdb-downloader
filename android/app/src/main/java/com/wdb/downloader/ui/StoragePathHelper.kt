/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.ui

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Environment
import android.provider.DocumentsContract
import android.webkit.MimeTypeMap
import android.widget.Toast
import androidx.core.content.FileProvider
import com.wdb.downloader.R
import com.wdb.downloader.engine.FileSanitizer
import java.io.File

object StoragePathHelper {

    /**
     * Resolves an Android SAF tree URI (`content://com.android.externalstorage.documents/tree/primary:Download/...`)
     * into a real POSIX path under `/storage/emulated/0/...` for native `yt-dlp`/`aria2c` writes.
     */
    fun resolveTreeUriToPath(uri: Uri): String? {
        return runCatching {
            val docId = DocumentsContract.getTreeDocumentId(uri)
            val parts = docId.split(":", limit = 2)
            val vol = parts.getOrNull(0).orEmpty()
            val rel = parts.getOrNull(1).orEmpty().trim('/')
            val root = if (vol.equals("primary", ignoreCase = true)) {
                Environment.getExternalStorageDirectory().absolutePath
            } else if (vol.isNotEmpty()) {
                "/storage/$vol"
            } else {
                FileSanitizer.DEFAULT_ANDROID_DOWNLOAD_DIR
            }
            if (rel.isEmpty()) root else File(root, rel).absolutePath
        }.getOrNull()
    }

    fun buildFolderRecommendations(
        query: String,
        currentPath: String,
        frequentPaths: List<Pair<String, Int>>
    ): List<String> {
        val q = query.trim().lowercase()
        val defBase = FileSanitizer.normalisasiPath(FileSanitizer.DEFAULT_ANDROID_DOWNLOAD_DIR)
        val defCats = FileSanitizer.DEFAULT_CATEGORY_FOLDERS.map {
            FileSanitizer.normalisasiPath(File(defBase, it).path)
        }
        val defAll = listOf(defBase) + defCats
        val defSet = defAll.toSet()

        val result = linkedSetOf<String>()
        var freqAddedWhenEmpty = 0
        for ((p, _) in frequentPaths) {
            val norm = FileSanitizer.normalisasiPath(p)
            if (norm.isEmpty()) continue
            if (q.isEmpty()) {
                if (norm !in defSet && freqAddedWhenEmpty >= 4) continue
                result.add(norm)
                if (norm !in defSet) freqAddedWhenEmpty++
            } else if (norm.lowercase().contains(q)) {
                result.add(norm)
            }
        }
        val curNorm = FileSanitizer.normalisasiPath(currentPath)
        if (curNorm.isNotEmpty() && (q.isEmpty() || curNorm.lowercase().contains(q))) {
            result.add(curNorm)
        }
        for (d in defAll) {
            if (q.isEmpty() || d.lowercase().contains(q)) {
                result.add(d)
            }
        }
        return result.take(10)
    }

    fun openFile(context: Context, filePath: String) {
        val file = File(filePath)
        if (!file.isFile) {
            Toast.makeText(context, R.string.msg_file_missing, Toast.LENGTH_SHORT).show()
            return
        }
        runCatching {
            val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", file)
            val mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(file.extension.lowercase()) ?: "*/*"
            val intent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, mime)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
        }.onFailure {
            Toast.makeText(context, R.string.msg_no_open_app, Toast.LENGTH_SHORT).show()
        }
    }

    fun openFolder(context: Context, folderPath: String) {
        val dir = File(folderPath)
        if (!dir.isDirectory) {
            Toast.makeText(context, R.string.msg_file_missing, Toast.LENGTH_SHORT).show()
            return
        }
        runCatching {
            val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", dir)
            val intent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "resource/folder")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
        }.onFailure {
            runCatching {
                val fallback = Intent(android.app.DownloadManager.ACTION_VIEW_DOWNLOADS).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                context.startActivity(fallback)
            }.onFailure {
                Toast.makeText(context, R.string.msg_no_open_app, Toast.LENGTH_SHORT).show()
            }
        }
    }

    fun openUrl(context: Context, url: String) {
        runCatching {
            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
        }.onFailure {
            Toast.makeText(context, R.string.msg_no_open_app, Toast.LENGTH_SHORT).show()
        }
    }
}
