/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.data.entity

import androidx.room.Entity
import androidx.room.PrimaryKey

@Entity(tableName = "frequent_dirs")
data class FrequentDirEntity(
    @PrimaryKey
    val path: String,
    val count: Int = 1,
    val lastUsedAt: Long = System.currentTimeMillis()
)
