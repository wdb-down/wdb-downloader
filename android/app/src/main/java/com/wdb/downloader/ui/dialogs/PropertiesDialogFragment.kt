/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.ui.dialogs

import android.app.Dialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.os.Bundle
import android.widget.Toast
import androidx.core.os.bundleOf
import androidx.fragment.app.DialogFragment
import androidx.fragment.app.activityViewModels
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.wdb.downloader.R
import com.wdb.downloader.data.HistoryJsonCodec
import com.wdb.downloader.data.entity.DownloadStatus
import com.wdb.downloader.databinding.DialogPropertiesBinding
import com.wdb.downloader.engine.CommandBuilder
import com.wdb.downloader.engine.DownloadEngine
import com.wdb.downloader.engine.FileSanitizer
import com.wdb.downloader.ui.StoragePathHelper
import com.wdb.downloader.ui.WdbViewModel
import com.wdb.downloader.ui.downloads.DownloadListAdapter
import java.io.File

class PropertiesDialogFragment : DialogFragment() {

    private var _binding: DialogPropertiesBinding? = null
    private val binding get() = _binding!!
    private val viewModel: WdbViewModel by activityViewModels()

    override fun onCreateDialog(savedInstanceState: Bundle?): Dialog {
        _binding = DialogPropertiesBinding.inflate(layoutInflater)
        val downloadId = arguments?.getLong(ARG_DOWNLOAD_ID, -1L) ?: -1L
        val entity = viewModel.allDownloads.value.firstOrNull { it.id == downloadId }

        if (entity != null) {
            val cleanName = FileSanitizer.bersihkanIkonNama(entity.name)
            binding.tvPropsIcon.text = DownloadListAdapter.emojiForName(cleanName)
            binding.tvPropsTitle.text = cleanName
            binding.tvPropsStatusBadge.text = DownloadListAdapter.formatStatusLabel(requireContext(), entity)
            binding.tvPropsStatusBadge.setTextColor(DownloadListAdapter.statusColor(requireContext(), entity.status))
            binding.tvPropsSizeBadge.text = entity.sizeText.takeIf { it.isNotBlank() && it != "-" }
                ?: getString(R.string.props_unknown_size)
            binding.tvPropsDate.text = "🕒 ${entity.dateText}"

            binding.etPropsName.setText(cleanName)
            binding.etPropsUrl.setText(entity.url)
            binding.etPropsLocation.setText(entity.targetDir)

            val cmdList = HistoryJsonCodec.decodeCmd(entity.sanitizedCommandJson)
            val engineName = cmdList.firstOrNull()?.let { File(it).name } ?: "yt-dlp / aria2c"
            val connStr = when {
                cmdList.contains("--concurrent-fragments") -> {
                    val i = cmdList.indexOf("--concurrent-fragments")
                    cmdList.getOrNull(i + 1) ?: entity.origConcFrags
                }
                cmdList.contains("-x") -> {
                    val i = cmdList.indexOf("-x")
                    cmdList.getOrNull(i + 1) ?: entity.origConcFrags
                }
                else -> entity.origConcFrags
            }
            val limRaw = entity.speedLimit.ifBlank { CommandBuilder.bacaLimitDariCmd(cmdList) }
            val limLabel = if (limRaw.isBlank()) getString(R.string.limit_unlimited) else "${limRaw}B/s"
            val baseMeta = getString(
                R.string.props_meta_format,
                engineName,
                "${entity.progress.toInt()}%",
                connStr,
                limLabel
            )
            val isId = viewModel.prefs.languageCode == "id"
            val errSummary = entity.errorSummary.ifBlank {
                DownloadEngine.ringkasPesanError(entity.errorText, isId)
            }
            binding.tvPropsEngineMeta.text = if (entity.status == DownloadStatus.FAILED && errSummary.isNotBlank()) {
                "$baseMeta  •  ⚠️ $errSummary"
            } else {
                baseMeta
            }

            val resolvedFile = entity.filePath.ifBlank {
                File(entity.targetDir, cleanName).absolutePath
            }
            binding.btnPropsOpenFile.isEnabled = File(resolvedFile).isFile

            binding.btnPropsCopyName.setOnClickListener { copyText(cleanName) }
            binding.btnPropsCopyUrl.setOnClickListener { copyText(entity.url) }
            binding.btnPropsCopyLocation.setOnClickListener { copyText(entity.targetDir) }

            binding.btnPropsOpenFile.setOnClickListener { StoragePathHelper.openFile(requireContext(), resolvedFile) }
            binding.btnPropsOpenFolder.setOnClickListener { StoragePathHelper.openFolder(requireContext(), entity.targetDir) }
            binding.btnPropsOpenUrl.setOnClickListener { StoragePathHelper.openUrl(requireContext(), entity.url) }
        }

        return MaterialAlertDialogBuilder(requireContext())
            .setTitle(R.string.props_title)
            .setView(binding.root)
            .setPositiveButton(R.string.btn_close, null)
            .create()
    }

    private fun copyText(text: String) {
        val cm = requireContext().getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("WDB", text))
        Toast.makeText(requireContext(), R.string.msg_copied, Toast.LENGTH_SHORT).show()
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }

    companion object {
        private const val ARG_DOWNLOAD_ID = "arg_download_id"

        fun newInstance(downloadId: Long): PropertiesDialogFragment =
            PropertiesDialogFragment().apply {
                arguments = bundleOf(ARG_DOWNLOAD_ID to downloadId)
            }
    }
}
