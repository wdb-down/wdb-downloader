/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.data

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase
import com.wdb.downloader.data.dao.BookmarkDao
import com.wdb.downloader.data.dao.BrowsingHistoryDao
import com.wdb.downloader.data.dao.DownloadDao
import com.wdb.downloader.data.dao.FrequentDirDao
import com.wdb.downloader.data.dao.HistoryDao
import com.wdb.downloader.data.entity.BookmarkEntity
import com.wdb.downloader.data.entity.BrowsingHistoryEntity
import com.wdb.downloader.data.entity.DownloadEntity
import com.wdb.downloader.data.entity.FrequentDirEntity
import com.wdb.downloader.data.entity.HistoryEntity

@Database(
    entities = [
        DownloadEntity::class,
        FrequentDirEntity::class,
        BookmarkEntity::class,
        HistoryEntity::class,
        BrowsingHistoryEntity::class
    ],
    version = 2,
    exportSchema = true
)
abstract class WdbDatabase : RoomDatabase() {
    abstract fun downloadDao(): DownloadDao
    abstract fun frequentDirDao(): FrequentDirDao
    abstract fun bookmarkDao(): BookmarkDao
    abstract fun historyDao(): HistoryDao
    abstract fun browsingHistoryDao(): BrowsingHistoryDao

    companion object {
        @Volatile
        private var INSTANCE: WdbDatabase? = null

        private val MIGRATION_1_2 = object : Migration(1, 2) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL(
                    "CREATE TABLE IF NOT EXISTS `browsing_history` (" +
                        "`id` INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, " +
                        "`title` TEXT NOT NULL, " +
                        "`url` TEXT NOT NULL, " +
                        "`visitedAt` INTEGER NOT NULL)"
                )
            }
        }

        fun getInstance(context: Context): WdbDatabase {
            return INSTANCE ?: synchronized(this) {
                INSTANCE ?: Room.databaseBuilder(
                    context.applicationContext,
                    WdbDatabase::class.java,
                    "wdb_downloader.db"
                ).addMigrations(MIGRATION_1_2).build().also { INSTANCE = it }
            }
        }
    }
}
