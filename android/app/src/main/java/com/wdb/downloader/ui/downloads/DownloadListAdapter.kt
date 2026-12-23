/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.ui.downloads

import android.content.Context
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import androidx.core.content.ContextCompat
import androidx.recyclerview.widget.DiffUtil
import androidx.recyclerview.widget.ListAdapter
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.card.MaterialCardView
import com.wdb.downloader.R
import com.wdb.downloader.data.NemoViewMode
import com.wdb.downloader.data.entity.DownloadEntity
import com.wdb.downloader.data.entity.DownloadStatus
import com.wdb.downloader.databinding.ItemDownloadCompactBinding
import com.wdb.downloader.databinding.ItemDownloadIconBinding
import com.wdb.downloader.databinding.ItemDownloadListBinding
import com.wdb.downloader.engine.FileSanitizer

data class DownloadUiRow(
    val entity: DownloadEntity,
    val isSelected: Boolean
)

class DownloadListAdapter(
    private val onItemClick: (DownloadEntity) -> Unit,
    private val onItemLongClick: (DownloadEntity, View) -> Unit,
    private val onMoreClick: (DownloadEntity, View) -> Unit
) : ListAdapter<DownloadUiRow, RecyclerView.ViewHolder>(DIFF_CALLBACK) {

    var viewMode: NemoViewMode = NemoViewMode.LIST
        set(value) {
            if (field != value) {
                field = value
                notifyDataSetChanged()
            }
        }

    override fun getItemViewType(position: Int): Int = viewMode.id

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): RecyclerView.ViewHolder {
        val inflater = LayoutInflater.from(parent.context)
        return when (NemoViewMode.fromId(viewType)) {
            NemoViewMode.ICON -> IconViewHolder(
                ItemDownloadIconBinding.inflate(inflater, parent, false)
            )
            NemoViewMode.LIST -> ListViewHolder(
                ItemDownloadListBinding.inflate(inflater, parent, false)
            )
            NemoViewMode.COMPACT -> CompactViewHolder(
                ItemDownloadCompactBinding.inflate(inflater, parent, false)
            )
        }
    }

    override fun onBindViewHolder(holder: RecyclerView.ViewHolder, position: Int) {
        val row = getItem(position)
        when (holder) {
            is IconViewHolder -> holder.bind(row)
            is ListViewHolder -> holder.bind(row)
            is CompactViewHolder -> holder.bind(row)
        }
    }

    inner class IconViewHolder(private val b: ItemDownloadIconBinding) :
        RecyclerView.ViewHolder(b.root) {
        fun bind(row: DownloadUiRow) {
            val e = row.entity
            val ctx = b.root.context
            val cleanName = FileSanitizer.bersihkanIkonNama(e.name)
            b.tvIconEmoji.text = emojiForName(cleanName)
            b.tvTitle.text = cleanName
            b.progressBar.isIndeterminate = e.status == DownloadStatus.PREPARING || e.status == DownloadStatus.STARTING
            b.progressBar.progress = e.progress.toInt().coerceIn(0, 100)
            val statusTxt = formatStatusLabel(ctx, e)
            b.tvStatusMeta.text = if (e.status == DownloadStatus.DOWNLOADING) {
                "${e.progress.toInt()}% • ${e.speedText}"
            } else {
                statusTxt
            }
            b.tvStatusMeta.setTextColor(statusColor(ctx, e.status))
            applyCardSelection(b.cardRoot, row.isSelected)
            b.root.setOnClickListener { onItemClick(e) }
            b.root.setOnLongClickListener { onItemLongClick(e, b.root); true }
            b.btnMore.setOnClickListener { onMoreClick(e, b.btnMore) }
        }
    }

    inner class ListViewHolder(private val b: ItemDownloadListBinding) :
        RecyclerView.ViewHolder(b.root) {
        fun bind(row: DownloadUiRow) {
            val e = row.entity
            val ctx = b.root.context
            val cleanName = FileSanitizer.bersihkanIkonNama(e.name)
            b.tvIconEmoji.text = emojiForName(cleanName)
            b.tvTitle.text = cleanName
            val statusTxt = formatStatusLabel(ctx, e)
            b.tvStatusBadge.text = statusTxt
            b.tvStatusBadge.setTextColor(statusColor(ctx, e.status))

            val isIndet = e.status == DownloadStatus.PREPARING || e.status == DownloadStatus.STARTING
            b.progressBar.isIndeterminate = isIndet
            b.progressBar.progress = e.progress.toInt().coerceIn(0, 100)

            b.tvSize.text = e.sizeText.ifBlank { "-" }
            b.tvSpeed.text = if (e.status == DownloadStatus.DOWNLOADING) e.speedText else "-"
            b.tvPercent.text = "${e.progress.toInt()}%"
            b.tvDateAndPath.text = "${e.dateText}  •  ${e.targetDir}"

            applyCardSelection(b.cardRoot, row.isSelected)
            b.root.setOnClickListener { onItemClick(e) }
            b.root.setOnLongClickListener { onItemLongClick(e, b.root); true }
            b.btnMore.setOnClickListener { onMoreClick(e, b.btnMore) }
        }
    }

    inner class CompactViewHolder(private val b: ItemDownloadCompactBinding) :
        RecyclerView.ViewHolder(b.root) {
        fun bind(row: DownloadUiRow) {
            val e = row.entity
            val ctx = b.root.context
            val cleanName = FileSanitizer.bersihkanIkonNama(e.name)
            b.tvIconEmoji.text = emojiForName(cleanName)
            b.tvTitle.text = cleanName
            b.tvPercent.text = "${e.progress.toInt()}%"
            b.tvSpeed.text = if (e.status == DownloadStatus.DOWNLOADING) e.speedText else ""
            b.tvStatusBadge.text = formatStatusLabel(ctx, e)
            b.tvStatusBadge.setTextColor(statusColor(ctx, e.status))

            b.root.alpha = if (row.isSelected) 0.85f else 1f
            b.root.setOnClickListener { onItemClick(e) }
            b.root.setOnLongClickListener { onItemLongClick(e, b.root); true }
            b.btnMore.setOnClickListener { onMoreClick(e, b.btnMore) }
        }
    }

    private fun applyCardSelection(card: MaterialCardView, selected: Boolean) {
        card.strokeWidth = if (selected) 4 else 1
        if (selected) {
            card.strokeColor = ContextCompat.getColor(card.context, R.color.wdb_primary)
        } else {
            card.strokeColor = ContextCompat.getColor(card.context, R.color.wdb_outline)
        }
    }

    companion object {
        private val DIFF_CALLBACK = object : DiffUtil.ItemCallback<DownloadUiRow>() {
            override fun areItemsTheSame(oldItem: DownloadUiRow, newItem: DownloadUiRow): Boolean =
                oldItem.entity.id == newItem.entity.id

            override fun areContentsTheSame(oldItem: DownloadUiRow, newItem: DownloadUiRow): Boolean =
                oldItem == newItem
        }

        fun emojiForName(cleanName: String): String {
            val withIcon = FileSanitizer.beriIkonNama(cleanName)
            return withIcon.substringBefore(' ', "🌐")
        }

        fun formatStatusLabel(ctx: Context, e: DownloadEntity): String {
            return when (e.status) {
                DownloadStatus.QUEUED -> ctx.getString(R.string.st_queued)
                DownloadStatus.STARTING -> ctx.getString(R.string.st_starting)
                DownloadStatus.PREPARING -> e.prepStage.ifBlank { ctx.getString(R.string.st_preparing) }
                DownloadStatus.DOWNLOADING -> ctx.getString(R.string.st_downloading)
                DownloadStatus.ASSEMBLING -> ctx.getString(R.string.st_assembling)
                DownloadStatus.PAUSED -> ctx.getString(R.string.st_paused)
                DownloadStatus.COMPLETED -> ctx.getString(R.string.st_completed)
                DownloadStatus.FAILED -> {
                    val base = ctx.getString(R.string.st_failed)
                    if (e.errorSummary.isNotBlank()) "$base: ${e.errorSummary}" else base
                }
                DownloadStatus.CANCELED -> ctx.getString(R.string.st_canceled)
                else -> e.status
            }
        }

        fun statusColor(ctx: Context, status: String): Int {
            val resId = when (status) {
                DownloadStatus.COMPLETED -> R.color.wdb_status_done
                DownloadStatus.DOWNLOADING, DownloadStatus.STARTING, DownloadStatus.PREPARING, DownloadStatus.ASSEMBLING ->
                    R.color.wdb_status_downloading
                DownloadStatus.PAUSED -> R.color.wdb_status_paused
                DownloadStatus.FAILED, DownloadStatus.CANCELED -> R.color.wdb_status_failed
                else -> R.color.wdb_status_queued
            }
            return ContextCompat.getColor(ctx, resId)
        }
    }
}
