/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.ui.dialogs

import android.app.Dialog
import android.content.ClipboardManager
import android.content.Context
import android.os.Bundle
import android.widget.ArrayAdapter
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.fragment.app.DialogFragment
import androidx.fragment.app.activityViewModels
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.wdb.downloader.R
import com.wdb.downloader.databinding.DialogBatchDownloadBinding
import com.wdb.downloader.engine.FileSanitizer
import com.wdb.downloader.ui.StoragePathHelper
import com.wdb.downloader.ui.WdbViewModel

class BatchDownloadDialogFragment : DialogFragment() {

    private var _binding: DialogBatchDownloadBinding? = null
    private val binding get() = _binding!!
    private val viewModel: WdbViewModel by activityViewModels()

    private val loadTxtLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri ->
        if (uri != null) {
            runCatching {
                requireContext().contentResolver.openInputStream(uri)?.bufferedReader()?.use { it.readText() }
            }.getOrNull()?.let { txt ->
                val cur = binding.etBatchUrls.text?.toString().orEmpty()
                binding.etBatchUrls.setText(if (cur.isBlank()) txt else "$cur\n$txt")
            }
        }
    }

    private val browseLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocumentTree()
    ) { uri ->
        if (uri != null) {
            StoragePathHelper.resolveTreeUriToPath(uri)?.let { path ->
                binding.actvBatchFolder.setText(path, false)
            }
        }
    }

    override fun onCreateDialog(savedInstanceState: Bundle?): Dialog {
        _binding = DialogBatchDownloadBinding.inflate(layoutInflater)

        val freq = viewModel.frequentDirs.value.map { it.path to it.count }
        val initDir = viewModel.prefs.saveLocation.ifBlank { FileSanitizer.DEFAULT_ANDROID_DOWNLOAD_DIR }
        val recs = StoragePathHelper.buildFolderRecommendations("", initDir, freq)
        binding.actvBatchFolder.setAdapter(
            ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, recs)
        )
        binding.actvBatchFolder.setText(initDir, false)

        val concOptions = listOf("1", "2", "3")
        binding.actvBatchConcurrent.setAdapter(
            ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, concOptions)
        )
        binding.actvBatchConcurrent.setText(viewModel.prefs.maxConcurrent.toString(), false)

        binding.btnBatchLoadTxt.setOnClickListener {
            loadTxtLauncher.launch(arrayOf("text/plain", "*/*"))
        }
        binding.btnBatchPaste.setOnClickListener {
            val cm = requireContext().getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            val clipText = cm.primaryClip?.getItemAt(0)?.text?.toString().orEmpty()
            if (clipText.isNotBlank()) {
                val cur = binding.etBatchUrls.text?.toString().orEmpty()
                binding.etBatchUrls.setText(if (cur.isBlank()) clipText else "$cur\n$clipText")
            }
        }
        binding.btnBatchClear.setOnClickListener {
            binding.etBatchUrls.setText("")
        }
        binding.btnBatchBrowse.setOnClickListener {
            browseLauncher.launch(null)
        }

        return MaterialAlertDialogBuilder(requireContext())
            .setTitle(R.string.batch_title)
            .setView(binding.root)
            .setPositiveButton(R.string.batch_enqueue_btn) { _, _ ->
                val urlsText = binding.etBatchUrls.text?.toString().orEmpty()
                val dir = binding.actvBatchFolder.text?.toString()?.trim().orEmpty().ifEmpty { initDir }
                val conc = binding.actvBatchConcurrent.text?.toString()?.toIntOrNull() ?: 2
                val startNow = binding.chkBatchStartNow.isChecked
                viewModel.enqueueBatch(urlsText, dir, conc, startNow) { count ->
                    val msg = if (count > 0) {
                        getString(R.string.batch_added_count, count)
                    } else {
                        getString(R.string.batch_no_valid_urls)
                    }
                    Toast.makeText(requireContext(), msg, Toast.LENGTH_SHORT).show()
                }
            }
            .setNegativeButton(R.string.action_cancel, null)
            .create()
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }
}
