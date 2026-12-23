/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.data

import com.google.gson.Gson
import com.google.gson.GsonBuilder
import com.google.gson.reflect.TypeToken
import com.wdb.downloader.data.entity.HistoryEntity
import com.wdb.downloader.engine.CommandBuilder
import com.wdb.downloader.engine.FileSanitizer
import java.io.File

data class HistoryExportItem(
    val name: String = "",
    val progress: String = "0%",
    val size: String = "-",
    val status: String = "",
    val date: String = "",
    val path: String = "",
    val url: String = "",
    val cmd: List<String> = emptyList(),
    val error: String = ""
)

/**
 * Exports and imports desktop-compatible `history.json` arrays while stripping
 * sensitive `Cookie` and `Authorization` headers on both read and write.
 */
object HistoryJsonCodec {
    private val gson: Gson = GsonBuilder().setPrettyPrinting().create()
    private val listType = object : TypeToken<List<HistoryExportItem>>() {}.type
    private val cmdListType = object : TypeToken<List<String>>() {}.type

    fun encodeCmd(cmd: List<String>): String {
        val sanitized = CommandBuilder.sanitasiCmdRiwayat(cmd)
        return gson.toJson(sanitized)
    }

    fun decodeCmd(json: String?): List<String> {
        if (json.isNullOrBlank()) return emptyList()
        return runCatching {
            val raw: List<String> = gson.fromJson(json, cmdListType) ?: emptyList()
            CommandBuilder.sanitasiCmdRiwayat(raw)
        }.getOrDefault(emptyList())
    }

    fun exportToJsonString(entities: List<HistoryEntity>): String {
        val items = entities.map { e ->
            HistoryExportItem(
                name = FileSanitizer.bersihkanIkonNama(e.name),
                progress = e.progress,
                size = e.size,
                status = e.status,
                date = e.date,
                path = e.path,
                url = e.url,
                cmd = decodeCmd(e.sanitizedCmdJson),
                error = e.error
            )
        }
        return gson.toJson(items)
    }

    fun importFromJsonString(json: String): List<HistoryEntity> {
        if (json.isBlank()) return emptyList()
        val parsed: List<HistoryExportItem> = runCatching {
            gson.fromJson<List<HistoryExportItem>>(json, listType)
        }.getOrNull() ?: return emptyList()

        return parsed.map { item ->
            HistoryEntity(
                name = FileSanitizer.bersihkanIkonNama(item.name),
                progress = item.progress,
                size = item.size,
                status = item.status,
                date = item.date,
                path = item.path,
                url = item.url,
                sanitizedCmdJson = encodeCmd(item.cmd),
                error = item.error
            )
        }
    }

    fun exportToFile(entities: List<HistoryEntity>, file: File) {
        file.parentFile?.mkdirs()
        val tmp = File(file.parentFile, "${file.name}.tmp")
        tmp.writeText(exportToJsonString(entities), Charsets.UTF_8)
        if (!tmp.renameTo(file)) {
            file.writeText(tmp.readText(Charsets.UTF_8), Charsets.UTF_8)
            tmp.delete()
        }
    }

    fun importFromFile(file: File): List<HistoryEntity> {
        if (!file.isFile) return emptyList()
        return importFromJsonString(file.readText(Charsets.UTF_8))
    }
}
