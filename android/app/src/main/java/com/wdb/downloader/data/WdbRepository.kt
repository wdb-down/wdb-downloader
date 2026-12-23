/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.data

import com.wdb.downloader.data.entity.BookmarkEntity
import com.wdb.downloader.data.entity.BrowsingHistoryEntity
import com.wdb.downloader.data.entity.DownloadEntity
import com.wdb.downloader.data.entity.FrequentDirEntity
import com.wdb.downloader.data.entity.HistoryEntity
import com.wdb.downloader.engine.FileSanitizer
import kotlinx.coroutines.flow.Flow
import java.io.File

class WdbRepository(private val db: WdbDatabase) {

    private val downloadDao = db.downloadDao()
    private val frequentDirDao = db.frequentDirDao()
    private val bookmarkDao = db.bookmarkDao()
    private val historyDao = db.historyDao()
    private val browsingHistoryDao = db.browsingHistoryDao()

    fun observeDownloads(): Flow<List<DownloadEntity>> = downloadDao.observeAll()
    suspend fun getDownloadById(id: Long): DownloadEntity? = downloadDao.getById(id)
    suspend fun getDownloadsByStatuses(statuses: List<String>): List<DownloadEntity> =
        downloadDao.getByStatuses(statuses)

    suspend fun insertDownload(entity: DownloadEntity): Long = downloadDao.insert(entity)
    suspend fun updateDownload(entity: DownloadEntity) = downloadDao.update(entity)
    suspend fun deleteDownload(id: Long) = downloadDao.deleteById(id)
    suspend fun clearCompletedDownloads() = downloadDao.deleteCompleted(com.wdb.downloader.data.entity.DownloadStatus.COMPLETED)

    suspend fun updateProgress(
        id: Long,
        progress: Float,
        sizeText: String,
        speedText: String,
        downloadedBytes: Long,
        totalBytes: Long,
        status: String,
        prepStage: String
    ) = downloadDao.updateProgress(
        id = id,
        progress = progress,
        sizeText = sizeText,
        speedText = speedText,
        downloadedBytes = downloadedBytes,
        totalBytes = totalBytes,
        status = status,
        prepStage = prepStage
    )

    suspend fun updateStatus(
        id: Long,
        status: String,
        pausedByNet: Boolean = false,
        errorText: String = "",
        errorSummary: String = ""
    ) = downloadDao.updateStatus(
        id = id,
        status = status,
        pausedByNet = pausedByNet,
        errorText = errorText,
        errorSummary = errorSummary
    )

    fun observeFrequentDirs(limit: Int = 40): Flow<List<FrequentDirEntity>> =
        frequentDirDao.observeTop(limit)

    suspend fun recordFrequentDir(rawPath: String) {
        val norm = FileSanitizer.stripAutoSubfolderAngka(rawPath)
        if (norm.isEmpty()) return
        val existing = frequentDirDao.getByPath(norm)
        val now = System.currentTimeMillis()
        if (existing != null) {
            frequentDirDao.upsert(existing.copy(count = existing.count + 1, lastUsedAt = now))
        } else {
            frequentDirDao.upsert(FrequentDirEntity(path = norm, count = 1, lastUsedAt = now))
            if (frequentDirDao.countAll() > 100) {
                frequentDirDao.deleteOldest()
            }
        }
    }

    fun observeBookmarks(): Flow<List<BookmarkEntity>> = bookmarkDao.observeAll()
    suspend fun addBookmark(title: String, url: String, faviconUrl: String = ""): Long {
        val existing = bookmarkDao.findByUrl(url)
        if (existing != null) return existing.id
        return bookmarkDao.insert(BookmarkEntity(title = title, url = url, faviconUrl = faviconUrl))
    }

    suspend fun deleteBookmark(id: Long) = bookmarkDao.deleteById(id)

    fun observeBrowsingHistory(): Flow<List<BrowsingHistoryEntity>> = browsingHistoryDao.observeAll()
    suspend fun searchBrowsingHistory(query: String): List<BrowsingHistoryEntity> =
        if (query.isBlank()) browsingHistoryDao.search("") else browsingHistoryDao.search(query.trim())

    suspend fun recordBrowsingVisit(title: String, url: String) {
        if (url.isBlank() || url == "about:blank") return
        browsingHistoryDao.insert(BrowsingHistoryEntity(title = title.ifBlank { url }, url = url))
    }

    suspend fun deleteBrowsingHistoryItem(id: Long) = browsingHistoryDao.deleteById(id)
    suspend fun clearBrowsingHistory() = browsingHistoryDao.clearAll()

    fun observeHistory(): Flow<List<HistoryEntity>> = historyDao.observeAll()

    suspend fun recordHistory(entity: HistoryEntity): Long {
        val safe = entity.copy(
            name = FileSanitizer.bersihkanIkonNama(entity.name),
            sanitizedCmdJson = HistoryJsonCodec.encodeCmd(HistoryJsonCodec.decodeCmd(entity.sanitizedCmdJson))
        )
        return historyDao.insert(safe)
    }

    suspend fun exportHistoryJson(file: File) {
        val all = historyDao.getAllOnce()
        HistoryJsonCodec.exportToFile(all, file)
    }

    suspend fun importHistoryJson(file: File): Int {
        val imported = HistoryJsonCodec.importFromFile(file)
        if (imported.isEmpty()) return 0
        historyDao.insertAll(imported)
        val counts = mutableMapOf<String, Int>()
        for (item in imported) {
            val dir = FileSanitizer.stripAutoSubfolderAngka(item.path)
            if (dir.isNotEmpty()) {
                counts[dir] = (counts[dir] ?: 0) + 1
            }
        }
        for ((dir, cnt) in counts) {
            val prev = frequentDirDao.getByPath(dir)
            if (prev == null || cnt > prev.count) {
                frequentDirDao.upsert(FrequentDirEntity(path = dir, count = cnt, lastUsedAt = prev?.lastUsedAt ?: 0L))
            }
        }
        return imported.size
    }
}
