/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.ui.downloads

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.os.Bundle
import android.text.Editable
import android.text.TextWatcher
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.ArrayAdapter
import android.widget.PopupMenu
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatDelegate
import androidx.core.os.LocaleListCompat
import androidx.core.view.GravityCompat
import androidx.fragment.app.Fragment
import androidx.fragment.app.activityViewModels
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import androidx.recyclerview.widget.GridLayoutManager
import androidx.recyclerview.widget.LinearLayoutManager
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.textfield.TextInputEditText
import com.wdb.downloader.R
import com.wdb.downloader.data.AppPreferences
import com.wdb.downloader.data.NemoViewMode
import com.wdb.downloader.data.entity.DownloadEntity
import com.wdb.downloader.data.entity.DownloadStatus
import com.wdb.downloader.databinding.FragmentDownloadsBinding
import com.wdb.downloader.engine.CommandBuilder
import com.wdb.downloader.engine.FileSanitizer
import com.wdb.downloader.ui.CategoryCounts
import com.wdb.downloader.ui.SidebarCategory
import com.wdb.downloader.ui.StoragePathHelper
import com.wdb.downloader.ui.WdbViewModel
import com.wdb.downloader.ui.dialogs.BatchDownloadDialogFragment
import com.wdb.downloader.ui.dialogs.DownloadConfirmBottomSheet
import com.wdb.downloader.ui.dialogs.PropertiesDialogFragment
import com.wdb.downloader.ui.dialogs.WdbProgressBottomSheet
import kotlinx.coroutines.FlowPreview
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.sample
import kotlinx.coroutines.launch
import java.io.File

class DownloadsFragment : Fragment() {

    private var _binding: FragmentDownloadsBinding? = null
    private val binding get() = _binding!!
    private val viewModel: WdbViewModel by activityViewModels()

    private lateinit var adapter: DownloadListAdapter
    private var lastRowsCount = 0

    private val folderPickerLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocumentTree()
    ) { uri ->
        if (uri != null) {
            val resolved = StoragePathHelper.resolveTreeUriToPath(uri)
            if (!resolved.isNullOrBlank()) {
                binding.actvSaveFolder.setText(resolved, false)
                viewModel.prefs.saveLocation = resolved
                updateStatusBar()
            }
        }
    }

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        _binding = FragmentDownloadsBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)
        setupDrawerAndHeader()
        setupToolbarAndViewModes()
        setupQuickBar()
        setupOptionsPanel()
        setupRecyclerView()
        observeViewModel()
    }

    private fun setupDrawerAndHeader() {
        binding.btnOpenDrawer.setOnClickListener {
            binding.drawerLayout.openDrawer(GravityCompat.START)
        }
        binding.btnToggleLanguage.setOnClickListener {
            val next = if (viewModel.prefs.languageCode == "id") "en" else "id"
            viewModel.prefs.languageCode = next
            val tag = if (next == "id") "in" else "en"
            AppCompatDelegate.setApplicationLocales(LocaleListCompat.forLanguageTags(tag))
        }
        binding.navigationView.setNavigationItemSelectedListener { item ->
            val cat = when (item.itemId) {
                R.id.nav_cat_all -> SidebarCategory.ALL
                R.id.nav_cat_compressed -> SidebarCategory.COMPRESSED
                R.id.nav_cat_documents -> SidebarCategory.DOCUMENTS
                R.id.nav_cat_music -> SidebarCategory.MUSIC
                R.id.nav_cat_pictures -> SidebarCategory.PICTURES
                R.id.nav_cat_videos -> SidebarCategory.VIDEOS
                R.id.nav_cat_unfinished -> SidebarCategory.UNFINISHED
                R.id.nav_cat_finished -> SidebarCategory.FINISHED
                else -> SidebarCategory.ALL
            }
            viewModel.selectCategory(cat)
            binding.drawerLayout.closeDrawer(GravityCompat.START)
            true
        }
    }

    private fun setupToolbarAndViewModes() {
        binding.btnTbAdd.setOnClickListener {
            val preUrl = binding.etQuickUrl.text?.toString()?.trim().orEmpty()
            DownloadConfirmBottomSheet.newInstance(
                url = preUrl,
                referer = binding.etOptReferer.text?.toString()?.trim().orEmpty()
            ).show(childFragmentManager, "DownloadConfirm")
        }
        binding.btnTbBatch.setOnClickListener {
            BatchDownloadDialogFragment().show(childFragmentManager, "BatchDownload")
        }
        binding.btnTbPauseResume.setOnClickListener {
            val targets = resolveSelectedOrFirstActive()
            if (targets.isEmpty()) return@setOnClickListener
            targets.forEach { viewModel.pauseOrResume(it) }
        }
        binding.btnTbStop.setOnClickListener {
            val targets = resolveSelectedOrFirstActive()
            targets.forEach { viewModel.stopDownload(it.id) }
        }
        binding.btnTbStopAll.setOnClickListener {
            viewModel.stopAllDownloads()
        }
        binding.btnTbDelete.setOnClickListener {
            val selected = resolveSelectedEntities()
            if (selected.isNotEmpty()) {
                viewModel.removeFromList(selected.map { it.id })
            }
        }
        binding.btnTbClearCompleted.setOnClickListener {
            viewModel.clearCompleted()
        }
        binding.btnTbOptions.setOnClickListener {
            val show = binding.panelOptions.visibility != View.VISIBLE
            binding.panelOptions.visibility = if (show) View.VISIBLE else View.GONE
            viewModel.prefs.showOptionsPanel = show
        }
        binding.btnTbSpeedLimit.setOnClickListener {
            showGlobalSpeedLimitDialog()
        }

        binding.toggleViewMode.addOnButtonCheckedListener { _, checkedId, isChecked ->
            if (!isChecked) return@addOnButtonCheckedListener
            val mode = when (checkedId) {
                R.id.btnViewIcon -> NemoViewMode.ICON
                R.id.btnViewCompact -> NemoViewMode.COMPACT
                else -> NemoViewMode.LIST
            }
            if (viewModel.viewMode.value != mode) {
                viewModel.setViewMode(mode)
            }
        }
    }

    private fun setupQuickBar() {
        binding.actvSaveFolder.setText(viewModel.prefs.saveLocation, false)
        binding.btnBrowseFolder.setOnClickListener {
            folderPickerLauncher.launch(null)
        }

        binding.etQuickUrl.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) = Unit
            override fun afterTextChanged(s: Editable?) {
                val url = s?.toString().orEmpty()
                if (url.isNotBlank()) {
                    val detected = WdbViewModel.detectPresetIdxForUrl(url, viewModel.prefs.formatIdx)
                    if (detected != viewModel.prefs.formatIdx) {
                        val labels = formatLabels()
                        binding.actvOptFormat.setText(labels[detected], false)
                        applyFormatDependencies(detected)
                    }
                }
            }
        })

        binding.btnDownloadNow.setOnClickListener {
            val url = binding.etQuickUrl.text?.toString()?.trim().orEmpty()
            if (!url.lowercase().startsWith("http://") && !url.lowercase().startsWith("https://")) {
                Toast.makeText(requireContext(), R.string.msg_enter_valid_url, Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }
            val fmtIdx = currentFormatIndex()
            val brwIdx = currentBrowserIndex()
            if (brwIdx == 5 && !viewModel.cookiesFile().isFile) {
                Toast.makeText(requireContext(), R.string.msg_cookies_missing, Toast.LENGTH_LONG).show()
                return@setOnClickListener
            }
            val rawDir = binding.actvSaveFolder.text?.toString()?.trim().orEmpty()
                .ifEmpty { viewModel.prefs.saveLocation }
            val targetDir = rawDir

            viewModel.prefs.saveLocation = rawDir
            viewModel.enqueueDownload(
                WdbViewModel.EnqueueParams(
                    rawUrl = url,
                    targetDir = targetDir,
                    fmtIdx = fmtIdx,
                    cdcIdx = currentCodecIndex(),
                    brwIdx = brwIdx,
                    connVal = binding.actvOptConn.text?.toString()?.ifBlank { "16" } ?: "16",
                    bitrateVal = binding.actvOptBitrate.text?.toString()?.ifBlank { "192K" } ?: "192K",
                    fpsVal = binding.actvOptFps.text?.toString()?.ifBlank { "Default" } ?: "Default",
                    refVal = binding.etOptReferer.text?.toString()?.trim().orEmpty(),
                    startTime = binding.etOptTrimStart.text?.toString()?.trim().orEmpty(),
                    endTime = binding.etOptTrimEnd.text?.toString()?.trim().orEmpty(),
                    sponsorFlag = binding.chkOptSponsor.isChecked,
                    thumbFlag = binding.chkOptThumb.isChecked,
                    subsFlag = binding.chkOptSubs.isChecked,
                    autoSubfolder = false,
                    startNow = true
                )
            )
            binding.etQuickUrl.setText("")
            binding.etOptReferer.setText("")
        }
    }

    private fun setupOptionsPanel() {
        val prefs = viewModel.prefs
        binding.panelOptions.visibility = if (prefs.showOptionsPanel) View.VISIBLE else View.GONE

        val fmtLabels = formatLabels()
        val cdcLabels = codecLabels()
        val brwLabels = cookieLabels()

        binding.actvOptFormat.setAdapter(ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, fmtLabels))
        binding.actvOptCodec.setAdapter(ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, cdcLabels))
        binding.actvOptBitrate.setAdapter(ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, CommandBuilder.BITRATE_VALS))
        binding.actvOptFps.setAdapter(ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, CommandBuilder.FPS_VALS))
        binding.actvOptConn.setAdapter(ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, CommandBuilder.CONN_VALS))
        binding.actvOptCookies.setAdapter(ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, brwLabels))

        binding.actvOptFormat.setText(fmtLabels[prefs.formatIdx], false)
        binding.actvOptCodec.setText(cdcLabels[prefs.codecIdx], false)
        binding.actvOptBitrate.setText(CommandBuilder.BITRATE_VALS[prefs.bitrateIdx], false)
        binding.actvOptFps.setText(CommandBuilder.FPS_VALS[prefs.fpsIdx], false)
        binding.actvOptConn.setText(CommandBuilder.CONN_VALS[prefs.connIdx], false)
        binding.actvOptCookies.setText(brwLabels[prefs.browserIdx], false)

        binding.chkOptSponsor.isChecked = prefs.sponsorBlock
        binding.chkOptThumb.isChecked = prefs.embedThumb
        binding.chkOptSubs.isChecked = prefs.embedSubs

        binding.actvOptFormat.setOnItemClickListener { _, _, pos, _ ->
            prefs.formatIdx = pos
            applyFormatDependencies(pos)
        }
        binding.actvOptCodec.setOnItemClickListener { _, _, pos, _ -> prefs.codecIdx = pos }
        binding.actvOptBitrate.setOnItemClickListener { _, _, pos, _ -> prefs.bitrateIdx = pos }
        binding.actvOptFps.setOnItemClickListener { _, _, pos, _ -> prefs.fpsIdx = pos }
        binding.actvOptConn.setOnItemClickListener { _, _, pos, _ -> prefs.connIdx = pos }
        binding.actvOptCookies.setOnItemClickListener { _, _, pos, _ -> prefs.browserIdx = pos }

        binding.chkOptSponsor.setOnCheckedChangeListener { _, checked -> prefs.sponsorBlock = checked }
        binding.chkOptThumb.setOnCheckedChangeListener { _, checked -> prefs.embedThumb = checked }
        binding.chkOptSubs.setOnCheckedChangeListener { _, checked -> prefs.embedSubs = checked }

        applyFormatDependencies(prefs.formatIdx)
    }

    private fun applyFormatDependencies(fmtIdx: Int) {
        val isNonMedia = fmtIdx >= 10
        binding.actvOptCodec.isEnabled = !isNonMedia
        binding.actvOptBitrate.isEnabled = !isNonMedia
        binding.actvOptFps.isEnabled = !isNonMedia
        binding.etOptTrimStart.isEnabled = !isNonMedia
        binding.etOptTrimEnd.isEnabled = !isNonMedia
        binding.chkOptSponsor.isEnabled = !isNonMedia
        binding.chkOptThumb.isEnabled = !isNonMedia
        binding.chkOptSubs.isEnabled = !isNonMedia
        binding.actvOptCookies.isEnabled = (!isNonMedia || fmtIdx == CommandBuilder.FMT_PROTECTED_YTDLP)
    }

    private fun setupRecyclerView() {
        adapter = DownloadListAdapter(
            onItemClick = { entity ->
                viewModel.setSingleSelection(entity.id)
                if (entity.status in setOf(
                        DownloadStatus.STARTING,
                        DownloadStatus.PREPARING,
                        DownloadStatus.DOWNLOADING,
                        DownloadStatus.ASSEMBLING,
                        DownloadStatus.PAUSED
                    )
                ) {
                    WdbProgressBottomSheet.newInstance(entity.id)
                        .show(childFragmentManager, "WdbProgress_${entity.id}")
                } else {
                    viewModel.toggleItemSelection(entity.id)
                }
            },
            onItemLongClick = { entity, anchor ->
                viewModel.setSingleSelection(entity.id)
                showItemContextMenu(entity, anchor)
            },
            onMoreClick = { entity, anchor ->
                viewModel.setSingleSelection(entity.id)
                showItemContextMenu(entity, anchor)
            }
        )
        binding.rvDownloads.adapter = adapter
        applyLayoutManagerForMode(viewModel.viewMode.value)
    }

    private fun applyLayoutManagerForMode(mode: NemoViewMode) {
        adapter.viewMode = mode
        binding.rvDownloads.layoutManager = when (mode) {
            NemoViewMode.ICON -> GridLayoutManager(requireContext(), 2)
            NemoViewMode.LIST, NemoViewMode.COMPACT -> LinearLayoutManager(requireContext())
        }
        val checkId = when (mode) {
            NemoViewMode.ICON -> R.id.btnViewIcon
            NemoViewMode.COMPACT -> R.id.btnViewCompact
            NemoViewMode.LIST -> R.id.btnViewList
        }
        if (binding.toggleViewMode.checkedButtonId != checkId) {
            binding.toggleViewMode.check(checkId)
        }
    }

    @OptIn(FlowPreview::class)
    private fun observeViewModel() {
        viewLifecycleOwner.lifecycleScope.launch {
            viewLifecycleOwner.repeatOnLifecycle(Lifecycle.State.STARTED) {
                launch {
                    combine(viewModel.filteredDownloads, viewModel.selectedIds) { list, sel ->
                        list.map { DownloadUiRow(it, sel.contains(it.id)) }
                    }.sample(300L).collect { rows ->
                        lastRowsCount = rows.size
                        adapter.submitList(rows)
                        binding.emptyView.visibility = if (rows.isEmpty()) View.VISIBLE else View.GONE
                        updateStatusBar()
                    }
                }
                launch {
                    viewModel.viewMode.collect { mode ->
                        applyLayoutManagerForMode(mode)
                    }
                }
                launch {
                    viewModel.selectedCategory.collect { cat ->
                        binding.tvHeaderCategory.text = categoryTitle(cat)
                    }
                }
                launch {
                    viewModel.categoryCounts.collect { counts ->
                        updateDrawerMenuCounts(counts)
                        updateStatusBar()
                    }
                }
                launch {
                    viewModel.frequentDirs.collect { dirs ->
                        val recs = StoragePathHelper.buildFolderRecommendations(
                            query = "",
                            currentPath = binding.actvSaveFolder.text?.toString().orEmpty(),
                            frequentPaths = dirs.map { it.path to it.count }
                        )
                        binding.actvSaveFolder.setAdapter(
                            ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, recs)
                        )
                    }
                }
                launch {
                    viewModel.globalLimitDisplay.collect {
                        updateStatusBar()
                    }
                }
            }
        }
    }

    private fun updateDrawerMenuCounts(counts: CategoryCounts) {
        val menu = binding.navigationView.menu
        menu.findItem(R.id.nav_cat_all)?.title =
            getString(R.string.cat_count_format, getString(R.string.cat_all), counts.all)
        menu.findItem(R.id.nav_cat_compressed)?.title =
            getString(R.string.cat_count_format, getString(R.string.cat_compressed), counts.compressed)
        menu.findItem(R.id.nav_cat_documents)?.title =
            getString(R.string.cat_count_format, getString(R.string.cat_documents), counts.documents)
        menu.findItem(R.id.nav_cat_music)?.title =
            getString(R.string.cat_count_format, getString(R.string.cat_music), counts.music)
        menu.findItem(R.id.nav_cat_pictures)?.title =
            getString(R.string.cat_count_format, getString(R.string.cat_pictures), counts.pictures)
        menu.findItem(R.id.nav_cat_videos)?.title =
            getString(R.string.cat_count_format, getString(R.string.cat_videos), counts.videos)
        menu.findItem(R.id.nav_cat_unfinished)?.title =
            getString(R.string.cat_count_format, getString(R.string.cat_unfinished), counts.unfinished)
        menu.findItem(R.id.nav_cat_finished)?.title =
            getString(R.string.cat_count_format, getString(R.string.cat_finished), counts.finished)
    }

    private fun updateStatusBar() {
        val all = viewModel.allDownloads.value
        val activeCount = all.count {
            it.status in setOf(
                DownloadStatus.QUEUED,
                DownloadStatus.STARTING,
                DownloadStatus.PREPARING,
                DownloadStatus.DOWNLOADING,
                DownloadStatus.ASSEMBLING
            )
        }
        val activeStr = if (activeCount > 0) {
            getString(R.string.status_active_count, activeCount)
        } else {
            getString(R.string.status_idle)
        }
        val limit = viewModel.globalLimitDisplay.value.ifBlank { getString(R.string.limit_unlimited) }
        val folder = binding.actvSaveFolder.text?.toString()?.ifBlank { viewModel.prefs.saveLocation }
            ?: viewModel.prefs.saveLocation
        binding.tvStatusBar.text = getString(
            R.string.status_bar_format,
            lastRowsCount,
            folder,
            limit,
            activeStr
        )
    }

    private fun showItemContextMenu(entity: DownloadEntity, anchor: View) {
        val popup = PopupMenu(requireContext(), anchor)
        popup.menuInflater.inflate(R.menu.menu_download_context, popup.menu)
        popup.setOnMenuItemClickListener { item ->
            when (item.itemId) {
                R.id.ctx_start_resume -> viewModel.pauseOrResume(entity)
                R.id.ctx_stop -> viewModel.stopDownload(entity.id)
                R.id.ctx_stop_all -> viewModel.stopAllDownloads()
                R.id.ctx_show_progress -> {
                    WdbProgressBottomSheet.newInstance(entity.id)
                        .show(childFragmentManager, "WdbProgress_${entity.id}")
                }
                R.id.ctx_rename_file -> showRenameDialog(entity)
                R.id.ctx_remove_list -> viewModel.removeFromList(listOf(entity.id))
                R.id.ctx_delete_disk -> showDeleteDiskConfirmation(listOf(entity))
                R.id.ctx_remove_completed -> viewModel.clearCompleted()
                R.id.ctx_redownload -> viewModel.redownload(entity)
                R.id.ctx_update_url -> showUpdateUrlDialog(entity)
                R.id.ctx_open_file -> {
                    val path = entity.filePath.ifBlank {
                        File(entity.targetDir, FileSanitizer.bersihkanIkonNama(entity.name)).absolutePath
                    }
                    StoragePathHelper.openFile(requireContext(), path)
                }
                R.id.ctx_open_folder -> StoragePathHelper.openFolder(requireContext(), entity.targetDir)
                R.id.ctx_copy_url -> {
                    val cm = requireContext().getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    cm.setPrimaryClip(ClipData.newPlainText("WDB URL", entity.url))
                    Toast.makeText(requireContext(), R.string.msg_copied, Toast.LENGTH_SHORT).show()
                }
                R.id.ctx_properties -> {
                    PropertiesDialogFragment.newInstance(entity.id)
                        .show(childFragmentManager, "Properties_${entity.id}")
                }
                else -> return@setOnMenuItemClickListener false
            }
            true
        }
        popup.show()
    }

    private fun showRenameDialog(entity: DownloadEntity) {
        val cleanName = FileSanitizer.bersihkanIkonNama(entity.name)
        val file = if (entity.filePath.isNotBlank() && File(entity.filePath).isFile) {
            File(entity.filePath)
        } else {
            File(entity.targetDir, cleanName)
        }
        if (!file.isFile) {
            Toast.makeText(requireContext(), R.string.msg_file_missing, Toast.LENGTH_SHORT).show()
            return
        }
        val input = TextInputEditText(requireContext()).apply {
            setText(file.nameWithoutExtension)
            hint = getString(R.string.dlg_rename_hint)
        }
        MaterialAlertDialogBuilder(requireContext())
            .setTitle(R.string.dlg_rename_title)
            .setView(input)
            .setPositiveButton(R.string.btn_save) { _, _ ->
                val newStem = input.text?.toString()?.trim().orEmpty()
                if (newStem.isNotEmpty()) {
                    viewLifecycleOwner.lifecycleScope.launch {
                        val res = viewModel.renamePhysicalFile(entity, newStem)
                        res.onFailure { err ->
                            Toast.makeText(
                                requireContext(),
                                getString(R.string.dlg_rename_failed, err.message ?: ""),
                                Toast.LENGTH_SHORT
                            ).show()
                        }
                    }
                }
            }
            .setNegativeButton(R.string.action_cancel, null)
            .show()
    }

    private fun showUpdateUrlDialog(entity: DownloadEntity) {
        val input = TextInputEditText(requireContext()).apply {
            setText(entity.url)
            hint = getString(R.string.dlg_update_url_hint)
        }
        MaterialAlertDialogBuilder(requireContext())
            .setTitle(R.string.dlg_update_url_title)
            .setView(input)
            .setPositiveButton(R.string.action_resume) { _, _ ->
                val newUrl = input.text?.toString()?.trim().orEmpty()
                if (newUrl.lowercase().startsWith("http://") || newUrl.lowercase().startsWith("https://")) {
                    viewModel.updateUrlAndResume(entity, newUrl)
                } else {
                    Toast.makeText(requireContext(), R.string.msg_enter_valid_url, Toast.LENGTH_SHORT).show()
                }
            }
            .setNegativeButton(R.string.action_cancel, null)
            .show()
    }

    private fun showDeleteDiskConfirmation(entities: List<DownloadEntity>) {
        if (entities.isEmpty()) return
        val msg = if (entities.size == 1) {
            getString(R.string.dlg_delete_disk_msg, FileSanitizer.bersihkanIkonNama(entities[0].name))
        } else {
            getString(R.string.dlg_delete_disk_multi_msg, entities.size)
        }
        MaterialAlertDialogBuilder(requireContext())
            .setTitle(R.string.dlg_delete_disk_title)
            .setMessage(msg)
            .setPositiveButton(R.string.btn_delete) { _, _ ->
                viewModel.deleteFromDisk(entities)
            }
            .setNegativeButton(R.string.action_cancel, null)
            .show()
    }

    private fun showGlobalSpeedLimitDialog() {
        val input = TextInputEditText(requireContext()).apply {
            setText(viewModel.prefs.globalSpeedLimit)
            hint = getString(R.string.dlg_global_limit_hint)
        }
        MaterialAlertDialogBuilder(requireContext())
            .setTitle(R.string.dlg_global_limit_title)
            .setView(input)
            .setPositiveButton(R.string.btn_apply) { _, _ ->
                val norm = AppPreferences.normalizeSpeedLimit(input.text?.toString())
                if (norm == null) {
                    Toast.makeText(requireContext(), R.string.msg_invalid_limit, Toast.LENGTH_SHORT).show()
                } else {
                    viewModel.applyGlobalSpeedLimit(norm)
                }
            }
            .setNegativeButton(R.string.action_cancel, null)
            .show()
    }

    private fun resolveSelectedEntities(): List<DownloadEntity> {
        val sel = viewModel.selectedIds.value
        return viewModel.filteredDownloads.value.filter { sel.contains(it.id) }
    }

    private fun resolveSelectedOrFirstActive(): List<DownloadEntity> {
        val selected = resolveSelectedEntities()
        if (selected.isNotEmpty()) return selected
        return viewModel.filteredDownloads.value.filter {
            it.status in setOf(
                DownloadStatus.QUEUED,
                DownloadStatus.STARTING,
                DownloadStatus.PREPARING,
                DownloadStatus.DOWNLOADING
            )
        }.take(1)
    }

    private fun categoryTitle(cat: SidebarCategory): String = when (cat) {
        SidebarCategory.ALL -> getString(R.string.cat_all)
        SidebarCategory.COMPRESSED -> getString(R.string.cat_compressed)
        SidebarCategory.DOCUMENTS -> getString(R.string.cat_documents)
        SidebarCategory.MUSIC -> getString(R.string.cat_music)
        SidebarCategory.PICTURES -> getString(R.string.cat_pictures)
        SidebarCategory.VIDEOS -> getString(R.string.cat_videos)
        SidebarCategory.UNFINISHED -> getString(R.string.cat_unfinished)
        SidebarCategory.FINISHED -> getString(R.string.cat_finished)
    }

    private fun formatLabels(): List<String> =
        if (viewModel.prefs.languageCode == "id") CommandBuilder.FORMAT_VALS_ID else CommandBuilder.FORMAT_VALS_EN

    private fun codecLabels(): List<String> =
        if (viewModel.prefs.languageCode == "id") CommandBuilder.CODEC_VALS_ID else CommandBuilder.CODEC_VALS_EN

    private fun cookieLabels(): List<String> =
        if (viewModel.prefs.languageCode == "id") CommandBuilder.COOKIES_VALS_ID else CommandBuilder.COOKIES_VALS_EN

    private fun currentFormatIndex(): Int {
        val txt = binding.actvOptFormat.text?.toString().orEmpty()
        val idx = formatLabels().indexOf(txt)
        return if (idx >= 0) idx else viewModel.prefs.formatIdx
    }

    private fun currentCodecIndex(): Int {
        val txt = binding.actvOptCodec.text?.toString().orEmpty()
        val idx = codecLabels().indexOf(txt)
        return if (idx >= 0) idx else viewModel.prefs.codecIdx
    }

    private fun currentBrowserIndex(): Int {
        val txt = binding.actvOptCookies.text?.toString().orEmpty()
        val idx = cookieLabels().indexOf(txt)
        return if (idx >= 0) idx else viewModel.prefs.browserIdx
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }
}
