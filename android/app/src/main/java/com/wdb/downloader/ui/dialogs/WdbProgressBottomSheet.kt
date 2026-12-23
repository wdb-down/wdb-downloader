/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.ui.dialogs

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.ArrayAdapter
import android.widget.Toast
import androidx.core.os.bundleOf
import androidx.fragment.app.activityViewModels
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.google.android.material.bottomsheet.BottomSheetDialogFragment
import com.google.android.material.tabs.TabLayout
import com.wdb.downloader.R
import com.wdb.downloader.data.AppPreferences
import com.wdb.downloader.data.entity.DownloadEntity
import com.wdb.downloader.data.entity.DownloadStatus
import com.wdb.downloader.databinding.BottomSheetWdbProgressBinding
import com.wdb.downloader.engine.FileSanitizer
import com.wdb.downloader.ui.StoragePathHelper
import com.wdb.downloader.ui.WdbViewModel
import com.wdb.downloader.ui.downloads.DownloadListAdapter
import kotlinx.coroutines.launch
import java.io.File

class WdbProgressBottomSheet : BottomSheetDialogFragment() {

    private var _binding: BottomSheetWdbProgressBinding? = null
    private val binding get() = _binding!!
    private val viewModel: WdbViewModel by activityViewModels()

    private var downloadId: Long = -1L
    private var currentEntity: DownloadEntity? = null
    private var detailsExpanded = false

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        _binding = BottomSheetWdbProgressBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)
        downloadId = arguments?.getLong(ARG_DOWNLOAD_ID, -1L) ?: -1L
        if (downloadId <= 0L) {
            dismiss()
            return
        }

        setupTabs()
        setupStatusControls()
        setupLimiterControls()
        observeEntity()
    }

    private fun setupTabs() {
        binding.tabLayoutProgress.addOnTabSelectedListener(object : TabLayout.OnTabSelectedListener {
            override fun onTabSelected(tab: TabLayout.Tab) {
                val isStatus = tab.position == 0
                binding.panelProgStatus.visibility = if (isStatus) View.VISIBLE else View.GONE
                binding.panelProgLimiter.visibility = if (isStatus) View.GONE else View.VISIBLE
            }
            override fun onTabUnselected(tab: TabLayout.Tab) = Unit
            override fun onTabReselected(tab: TabLayout.Tab) = Unit
        })
    }

    private fun setupStatusControls() {
        binding.btnProgHide.setOnClickListener { dismiss() }
        binding.btnProgPauseResume.setOnClickListener {
            currentEntity?.let { viewModel.pauseOrResume(it) }
        }
        binding.btnProgOpenFile.setOnClickListener {
            val e = currentEntity ?: return@setOnClickListener
            val path = e.filePath.ifBlank {
                File(e.targetDir, FileSanitizer.bersihkanIkonNama(e.name)).absolutePath
            }
            StoragePathHelper.openFile(requireContext(), path)
        }
        binding.btnProgToggleDetails.setOnClickListener {
            detailsExpanded = !detailsExpanded
            binding.tvProgConnectionsDetail.visibility = if (detailsExpanded) View.VISIBLE else View.GONE
            binding.btnProgToggleDetails.setText(
                if (detailsExpanded) R.string.prog_hide_details else R.string.prog_show_details
            )
        }
    }

    private fun setupLimiterControls() {
        val units = listOf("KB/s", "MB/s")
        binding.actvLimiterUnit.setAdapter(
            ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, units)
        )
        binding.actvLimiterUnit.setText("KB/s", false)

        val toggleInputs: (Boolean) -> Unit = { enabled ->
            binding.etLimiterValue.isEnabled = enabled
            binding.actvLimiterUnit.isEnabled = enabled
        }
        binding.chkLimiterEnable.setOnCheckedChangeListener { _, checked ->
            toggleInputs(checked)
        }

        val applyPreset: (String, String) -> Unit = { num, unit ->
            binding.chkLimiterEnable.isChecked = true
            binding.etLimiterValue.setText(num)
            binding.actvLimiterUnit.setText(unit, false)
        }
        binding.btnPreset256K.setOnClickListener { applyPreset("256", "KB/s") }
        binding.btnPreset512K.setOnClickListener { applyPreset("512", "KB/s") }
        binding.btnPreset1M.setOnClickListener { applyPreset("1", "MB/s") }
        binding.btnPreset2M.setOnClickListener { applyPreset("2", "MB/s") }

        binding.btnLimiterApply.setOnClickListener {
            val normalized = if (!binding.chkLimiterEnable.isChecked) {
                ""
            } else {
                val rawNum = binding.etLimiterValue.text?.toString()?.trim().orEmpty()
                val unitSuffix = if (binding.actvLimiterUnit.text?.toString() == "MB/s") "M" else "K"
                AppPreferences.normalizeSpeedLimit("$rawNum$unitSuffix")
            }
            if (normalized == null) {
                Toast.makeText(requireContext(), R.string.msg_invalid_limit, Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }
            viewModel.applyTaskSpeedLimit(
                downloadId = downloadId,
                limitNormalized = normalized,
                alsoGlobal = binding.chkLimiterSaveGlobal.isChecked
            )
            val label = normalized.ifBlank { getString(R.string.limit_unlimited) }
            Toast.makeText(requireContext(), getString(R.string.limiter_applied, label), Toast.LENGTH_SHORT).show()
        }
    }

    private fun observeEntity() {
        var initializedLimiterFields = false
        viewLifecycleOwner.lifecycleScope.launch {
            viewLifecycleOwner.repeatOnLifecycle(Lifecycle.State.STARTED) {
                launch {
                    viewModel.allDownloads.collect { list ->
                        val e = list.firstOrNull { it.id == downloadId } ?: return@collect
                        currentEntity = e
                        binding.tvProgTitle.text = FileSanitizer.bersihkanIkonNama(e.name)
                        binding.tvProgStage.text = DownloadListAdapter.formatStatusLabel(requireContext(), e)
                        binding.tvProgStage.setTextColor(DownloadListAdapter.statusColor(requireContext(), e.status))

                        val isIndet = e.status in setOf(
                            DownloadStatus.QUEUED,
                            DownloadStatus.STARTING,
                            DownloadStatus.PREPARING,
                            DownloadStatus.ASSEMBLING
                        )
                        binding.pbProgress.isIndeterminate = isIndet
                        binding.pbProgress.progress = e.progress.toInt().coerceIn(0, 100)
                        binding.tvProgSize.text = e.sizeText.ifBlank { "-" }
                        binding.tvProgSpeed.text = if (e.status == DownloadStatus.DOWNLOADING) e.speedText else "-"
                        binding.tvProgPercent.text = "${e.progress.toInt()}%"

                        val isCompleted = e.status == DownloadStatus.COMPLETED
                        binding.btnProgOpenFile.visibility = if (isCompleted) View.VISIBLE else View.GONE
                        binding.btnProgPauseResume.visibility = if (isCompleted) View.GONE else View.VISIBLE
                        val isPaused = e.status == DownloadStatus.PAUSED || e.status == DownloadStatus.CANCELED || e.status == DownloadStatus.FAILED
                        binding.btnProgPauseResume.setText(if (isPaused) R.string.action_resume else R.string.action_pause)

                        if (!initializedLimiterFields) {
                            initializedLimiterFields = true
                            val lim = e.speedLimit.ifBlank { viewModel.prefs.globalSpeedLimit }
                            if (lim.isNotBlank()) {
                                binding.chkLimiterEnable.isChecked = true
                                val isM = lim.endsWith("M", ignoreCase = true)
                                binding.etLimiterValue.setText(lim.dropLast(1))
                                binding.actvLimiterUnit.setText(if (isM) "MB/s" else "KB/s", false)
                            } else {
                                binding.chkLimiterEnable.isChecked = false
                                binding.etLimiterValue.isEnabled = false
                                binding.actvLimiterUnit.isEnabled = false
                            }
                        }
                    }
                }
                launch {
                    viewModel.connectionDetails.collect { detailsMap ->
                        val lines = detailsMap[downloadId].orEmpty()
                        binding.tvProgConnectionsDetail.text = if (lines.isEmpty()) {
                            getString(R.string.prog_details_empty)
                        } else {
                            lines.joinToString("\n")
                        }
                    }
                }
            }
        }
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }

    companion object {
        private const val ARG_DOWNLOAD_ID = "arg_download_id"

        fun newInstance(downloadId: Long): WdbProgressBottomSheet =
            WdbProgressBottomSheet().apply {
                arguments = bundleOf(ARG_DOWNLOAD_ID to downloadId)
            }
    }
}
