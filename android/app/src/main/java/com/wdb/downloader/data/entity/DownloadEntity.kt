/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.data.entity

import androidx.room.Entity
import androidx.room.PrimaryKey

object DownloadStatus {
    const val QUEUED = "QUEUED"
    const val STARTING = "STARTING"
    const val PREPARING = "PREPARING"
    const val DOWNLOADING = "DOWNLOADING"
    const val ASSEMBLING = "ASSEMBLING"
    const val PAUSED = "PAUSED"
    const val COMPLETED = "COMPLETED"
    const val FAILED = "FAILED"
    const val CANCELED = "CANCELED"
}

@Entity(tableName = "downloads")
data class DownloadEntity(
    @PrimaryKey(autoGenerate = true)
    val id: Long = 0L,
    val name: String,
    val url: String,
    val targetDir: String,
    val filePath: String = "",
    val progress: Float = 0f,
    val sizeText: String = "-",
    val speedText: String = "-",
    val downloadedBytes: Long = 0L,
    val totalBytes: Long = 0L,
    val status: String = DownloadStatus.QUEUED,
    val prepStage: String = "",
    val dateText: String = "",
    val createdAt: Long = System.currentTimeMillis(),
    val updatedAt: Long = System.currentTimeMillis(),
    val sanitizedCommandJson: String = "[]",
    val errorText: String = "",
    val errorSummary: String = "",
    val speedLimit: String = "",
    val origConcFrags: String = "16",
    val formatIdx: Int = 0,
    val codecIdx: Int = 0,
    val browserIdx: Int = 0,
    val autoSubfolder: Boolean = false,
    val isPausedByNetwork: Boolean = false,
    val category: String = "General"
)
