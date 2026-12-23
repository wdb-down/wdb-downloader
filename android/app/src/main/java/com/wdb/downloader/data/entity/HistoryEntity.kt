/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.data.entity

import androidx.room.Entity
import androidx.room.PrimaryKey

@Entity(tableName = "history")
data class HistoryEntity(
    @PrimaryKey(autoGenerate = true)
    val id: Long = 0L,
    val name: String,
    val progress: String,
    val size: String,
    val status: String,
    val date: String,
    val path: String,
    val url: String,
    val sanitizedCmdJson: String = "[]",
    val error: String = "",
    val timestamp: Long = System.currentTimeMillis()
)
