/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.data

import android.content.Context
import android.content.SharedPreferences
import com.wdb.downloader.engine.CommandBuilder
import com.wdb.downloader.engine.FileSanitizer

enum class NemoViewMode(val id: Int) {
    ICON(0),
    LIST(1),
    COMPACT(2);

    companion object {
        fun fromId(id: Int): NemoViewMode = entries.firstOrNull { it.id == id } ?: LIST
    }
}

class AppPreferences(context: Context) {

    private val prefs: SharedPreferences =
        context.getSharedPreferences("wdb_prefs", Context.MODE_PRIVATE)

    var languageCode: String
        get() = prefs.getString(KEY_LANGUAGE, "en") ?: "en"
        set(value) = prefs.edit().putString(KEY_LANGUAGE, value).apply()

    var saveLocation: String
        get() = prefs.getString(KEY_SAVE_LOC, FileSanitizer.DEFAULT_ANDROID_DOWNLOAD_DIR)
            ?: FileSanitizer.DEFAULT_ANDROID_DOWNLOAD_DIR
        set(value) = prefs.edit().putString(KEY_SAVE_LOC, value).apply()

    var autoSubfolder: Boolean
        get() = prefs.getBoolean(KEY_AUTO_SUBFOLDER, true)
        set(value) = prefs.edit().putBoolean(KEY_AUTO_SUBFOLDER, value).apply()

    var autoCategoryFolder: Boolean
        get() = prefs.getBoolean(KEY_AUTO_CATEGORY, true)
        set(value) = prefs.edit().putBoolean(KEY_AUTO_CATEGORY, value).apply()

    var allowInsecureTls: Boolean
        get() = prefs.getBoolean(KEY_INSECURE_TLS, false)
        set(value) = prefs.edit().putBoolean(KEY_INSECURE_TLS, value).apply()

    var notifyOnDone: Boolean
        get() = prefs.getBoolean(KEY_NOTIFY_DONE, true)
        set(value) = prefs.edit().putBoolean(KEY_NOTIFY_DONE, value).apply()

    var globalSpeedLimit: String
        get() = prefs.getString(KEY_GLOBAL_SPEED_LIMIT, "") ?: ""
        set(value) = prefs.edit().putString(KEY_GLOBAL_SPEED_LIMIT, value).apply()

    var formatIdx: Int
        get() = prefs.getInt(KEY_FMT_IDX, 0).coerceIn(0, 11)
        set(value) = prefs.edit().putInt(KEY_FMT_IDX, value).apply()

    var codecIdx: Int
        get() = prefs.getInt(KEY_CDC_IDX, 0).coerceIn(0, 3)
        set(value) = prefs.edit().putInt(KEY_CDC_IDX, value).apply()

    var bitrateIdx: Int
        get() = prefs.getInt(KEY_BIT_IDX, 2).coerceIn(0, CommandBuilder.BITRATE_VALS.lastIndex)
        set(value) = prefs.edit().putInt(KEY_BIT_IDX, value).apply()

    var fpsIdx: Int
        get() = prefs.getInt(KEY_FPS_IDX, 0).coerceIn(0, CommandBuilder.FPS_VALS.lastIndex)
        set(value) = prefs.edit().putInt(KEY_FPS_IDX, value).apply()

    var browserIdx: Int
        get() = prefs.getInt(KEY_BRW_IDX, 0).coerceIn(0, 5)
        set(value) = prefs.edit().putInt(KEY_BRW_IDX, value).apply()

    var connIdx: Int
        get() = prefs.getInt(KEY_CONN_IDX, 3).coerceIn(0, CommandBuilder.CONN_VALS.lastIndex)
        set(value) = prefs.edit().putInt(KEY_CONN_IDX, value).apply()

    var sponsorBlock: Boolean
        get() = prefs.getBoolean(KEY_SPONSOR, false)
        set(value) = prefs.edit().putBoolean(KEY_SPONSOR, value).apply()

    var embedThumb: Boolean
        get() = prefs.getBoolean(KEY_THUMB, true)
        set(value) = prefs.edit().putBoolean(KEY_THUMB, value).apply()

    var embedSubs: Boolean
        get() = prefs.getBoolean(KEY_SUBS, false)
        set(value) = prefs.edit().putBoolean(KEY_SUBS, value).apply()

    var showOptionsPanel: Boolean
        get() = prefs.getBoolean(KEY_SHOW_OPTIONS, false)
        set(value) = prefs.edit().putBoolean(KEY_SHOW_OPTIONS, value).apply()

    var nemoViewMode: NemoViewMode
        get() = NemoViewMode.fromId(prefs.getInt(KEY_NEMO_VIEW_MODE, NemoViewMode.LIST.id))
        set(value) = prefs.edit().putInt(KEY_NEMO_VIEW_MODE, value.id).apply()

    var maxConcurrent: Int
        get() = prefs.getInt(KEY_MAX_CONCURRENT, 2).coerceIn(1, 3)
        set(value) = prefs.edit().putInt(KEY_MAX_CONCURRENT, value.coerceIn(1, 3)).apply()

    var localBridgeServerEnabled: Boolean
        get() = prefs.getBoolean(KEY_LOCAL_BRIDGE_ENABLED, false)
        set(value) = prefs.edit().putBoolean(KEY_LOCAL_BRIDGE_ENABLED, value).apply()

    var adblockFilterUrl: String
        get() = prefs.getString(KEY_ADBLOCK_FILTER_URL, DEFAULT_ADBLOCK_FILTER_URL) ?: DEFAULT_ADBLOCK_FILTER_URL
        set(value) = prefs.edit().putString(KEY_ADBLOCK_FILTER_URL, value).apply()

    var autoCheckAppUpdates: Boolean
        get() = prefs.getBoolean(KEY_AUTO_CHECK_APP_UPDATES, true)
        set(value) = prefs.edit().putBoolean(KEY_AUTO_CHECK_APP_UPDATES, value).apply()

    companion object {
        private const val KEY_LANGUAGE = "language_code"
        private const val KEY_SAVE_LOC = "save_location"
        private const val KEY_AUTO_SUBFOLDER = "auto_subfolder"
        private const val KEY_AUTO_CATEGORY = "auto_category"
        private const val KEY_INSECURE_TLS = "allow_insecure_tls"
        private const val KEY_NOTIFY_DONE = "notify_on_done"
        private const val KEY_GLOBAL_SPEED_LIMIT = "global_speed_limit"
        private const val KEY_FMT_IDX = "fmt_idx"
        private const val KEY_CDC_IDX = "cdc_idx"
        private const val KEY_BIT_IDX = "bit_idx"
        private const val KEY_FPS_IDX = "fps_idx"
        private const val KEY_BRW_IDX = "brw_idx"
        private const val KEY_CONN_IDX = "conn_idx"
        private const val KEY_SPONSOR = "sponsor_block"
        private const val KEY_THUMB = "embed_thumb"
        private const val KEY_SUBS = "embed_subs"
        private const val KEY_SHOW_OPTIONS = "show_options_panel"
        private const val KEY_NEMO_VIEW_MODE = "nemo_view_mode"
        private const val KEY_MAX_CONCURRENT = "max_concurrent"
        private const val KEY_LOCAL_BRIDGE_ENABLED = "local_bridge_enabled"
        private const val KEY_ADBLOCK_FILTER_URL = "adblock_filter_url"
        private const val KEY_AUTO_CHECK_APP_UPDATES = "auto_check_app_updates"
        const val DEFAULT_ADBLOCK_FILTER_URL = "https://pgl.yoyo.org/adservers/serverlist.php?hostformat=adblockplus&showintro=0"

        /**
         * Normalizes user-entered speed limits (`500`, `500K`, `2M`, `1.5MB/s`) into
         * desktop-compatible `yt-dlp`/`aria2c` strings (`500K`, `2M`), or `""` for unlimited,
         * or `null` when invalid. Matches `_normalisasi_limit_kecepatan()`.
         */
        fun normalizeSpeedLimit(raw: String?): String? {
            var s = raw.orEmpty().replace(Regex("\\s+"), "").trim().uppercase()
            s = s.replace(Regex("B?/S$"), "")
            if (s.isEmpty() || s in setOf("0", "0K", "0M", "UNLIMITED", "NONE")) {
                return ""
            }
            val m = Regex("^([0-9]+(?:\\.[0-9]+)?)([KM])?$").matchEntire(s) ?: return null
            val valD = m.groupValues[1].toDoubleOrNull() ?: return null
            val unit = m.groupValues[2].ifEmpty { "K" }
            if (valD <= 0.0) return ""
            return if (unit == "M") {
                if (valD % 1.0 == 0.0) {
                    "${maxOf(1, valD.toInt())}M"
                } else {
                    "${maxOf(16, Math.round(valD * 1024).toInt())}K"
                }
            } else {
                "${maxOf(16, Math.round(valD).toInt())}K"
            }
        }
    }
}
