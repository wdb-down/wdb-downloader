/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.data.dao

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import androidx.room.Update
import com.wdb.downloader.data.entity.BookmarkEntity
import com.wdb.downloader.data.entity.BrowsingHistoryEntity
import com.wdb.downloader.data.entity.DownloadEntity
import com.wdb.downloader.data.entity.FrequentDirEntity
import com.wdb.downloader.data.entity.HistoryEntity
import kotlinx.coroutines.flow.Flow

@Dao
interface DownloadDao {
    @Query("SELECT * FROM downloads ORDER BY id DESC")
    fun observeAll(): Flow<List<DownloadEntity>>

    @Query("SELECT * FROM downloads ORDER BY id DESC")
    suspend fun getAllOnce(): List<DownloadEntity>

    @Query("SELECT * FROM downloads WHERE id = :id")
    suspend fun getById(id: Long): DownloadEntity?

    @Query("SELECT * FROM downloads WHERE status IN (:statuses) ORDER BY id ASC")
    suspend fun getByStatuses(statuses: List<String>): List<DownloadEntity>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(entity: DownloadEntity): Long

    @Update
    suspend fun update(entity: DownloadEntity)

    @Query("DELETE FROM downloads WHERE id = :id")
    suspend fun deleteById(id: Long)

    @Query("DELETE FROM downloads WHERE status = :completedStatus")
    suspend fun deleteCompleted(completedStatus: String)

    @Query(
        "UPDATE downloads SET progress = :progress, sizeText = :sizeText, speedText = :speedText, " +
            "downloadedBytes = :downloadedBytes, totalBytes = :totalBytes, status = :status, " +
            "prepStage = :prepStage, updatedAt = :updatedAt WHERE id = :id"
    )
    suspend fun updateProgress(
        id: Long,
        progress: Float,
        sizeText: String,
        speedText: String,
        downloadedBytes: Long,
        totalBytes: Long,
        status: String,
        prepStage: String,
        updatedAt: Long = System.currentTimeMillis()
    )

    @Query(
        "UPDATE downloads SET status = :status, isPausedByNetwork = :pausedByNet, " +
            "errorText = :errorText, errorSummary = :errorSummary, updatedAt = :updatedAt WHERE id = :id"
    )
    suspend fun updateStatus(
        id: Long,
        status: String,
        pausedByNet: Boolean,
        errorText: String,
        errorSummary: String,
        updatedAt: Long = System.currentTimeMillis()
    )
}

@Dao
interface FrequentDirDao {
    @Query("SELECT * FROM frequent_dirs ORDER BY count DESC, lastUsedAt DESC LIMIT :limit")
    fun observeTop(limit: Int = 40): Flow<List<FrequentDirEntity>>

    @Query("SELECT * FROM frequent_dirs ORDER BY count DESC, lastUsedAt DESC LIMIT :limit")
    suspend fun getTopOnce(limit: Int = 40): List<FrequentDirEntity>

    @Query("SELECT * FROM frequent_dirs WHERE path = :path")
    suspend fun getByPath(path: String): FrequentDirEntity?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(entity: FrequentDirEntity)

    @Query("SELECT COUNT(*) FROM frequent_dirs")
    suspend fun countAll(): Int

    @Query("DELETE FROM frequent_dirs WHERE path = (SELECT path FROM frequent_dirs ORDER BY lastUsedAt ASC LIMIT 1)")
    suspend fun deleteOldest()
}

@Dao
interface BookmarkDao {
    @Query("SELECT * FROM bookmarks ORDER BY createdAt DESC")
    fun observeAll(): Flow<List<BookmarkEntity>>

    @Query("SELECT * FROM bookmarks ORDER BY createdAt DESC")
    suspend fun getAllOnce(): List<BookmarkEntity>

    @Query("SELECT * FROM bookmarks WHERE url = :url LIMIT 1")
    suspend fun findByUrl(url: String): BookmarkEntity?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(entity: BookmarkEntity): Long

    @Query("DELETE FROM bookmarks WHERE id = :id")
    suspend fun deleteById(id: Long)
}

@Dao
interface HistoryDao {
    @Query("SELECT * FROM history ORDER BY id DESC")
    fun observeAll(): Flow<List<HistoryEntity>>

    @Query("SELECT * FROM history ORDER BY id DESC")
    suspend fun getAllOnce(): List<HistoryEntity>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(entity: HistoryEntity): Long

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertAll(entities: List<HistoryEntity>)

    @Query("DELETE FROM history WHERE id = :id")
    suspend fun deleteById(id: Long)

    @Query("DELETE FROM history")
    suspend fun clearAll()
}

@Dao
interface BrowsingHistoryDao {
    @Query("SELECT * FROM browsing_history ORDER BY visitedAt DESC LIMIT 300")
    fun observeAll(): Flow<List<BrowsingHistoryEntity>>

    @Query("SELECT * FROM browsing_history WHERE title LIKE '%' || :query || '%' OR url LIKE '%' || :query || '%' ORDER BY visitedAt DESC LIMIT 200")
    suspend fun search(query: String): List<BrowsingHistoryEntity>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(entity: BrowsingHistoryEntity): Long

    @Query("DELETE FROM browsing_history WHERE id = :id")
    suspend fun deleteById(id: Long)

    @Query("DELETE FROM browsing_history")
    suspend fun clearAll()
}
