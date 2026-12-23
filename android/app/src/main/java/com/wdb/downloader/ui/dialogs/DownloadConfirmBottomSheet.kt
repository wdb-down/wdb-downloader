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
import android.webkit.CookieManager
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.os.bundleOf
import androidx.fragment.app.activityViewModels
import androidx.fragment.app.setFragmentResult
import com.google.android.material.bottomsheet.BottomSheetDialogFragment
import com.wdb.downloader.R
import com.wdb.downloader.databinding.BottomSheetDownloadConfirmBinding
import com.wdb.downloader.engine.CommandBuilder
import com.wdb.downloader.engine.CookieRequirementDetector
import com.wdb.downloader.engine.FileSanitizer
import com.wdb.downloader.ui.StoragePathHelper
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.launch
import com.wdb.downloader.ui.WdbViewModel

class DownloadConfirmBottomSheet : BottomSheetDialogFragment() {

    private var _binding: BottomSheetDownloadConfirmBinding? = null
    private val binding get() = _binding!!
    private var userOverriddenCookies: Boolean = false
    private val viewModel: WdbViewModel by activityViewModels()

    private val browseLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocumentTree()
    ) { uri ->
        if (uri != null) {
            val resolved = StoragePathHelper.resolveTreeUriToPath(uri)
            if (!resolved.isNullOrBlank()) {
                binding.actvSaveTo.setText(resolved, false)
                val catIdx = FileSanitizer.idxKategoriDariPath(resolved)
                binding.actvCategory.setText(categoryLabels()[catIdx], false)
            }
        }
    }

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        _binding = BottomSheetDownloadConfirmBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)

        val args = arguments ?: Bundle.EMPTY
        val initUrl = args.getString(ARG_URL).orEmpty()
        val initReferer = args.getString(ARG_REFERER).orEmpty()
        val initFilename = args.getString(ARG_FILENAME).orEmpty()
        val isBatchSetup = args.getBoolean(ARG_BATCH_SETUP, false)

        val prefs = viewModel.prefs
        binding.tvConfirmSubtitle.setText(
            if (isBatchSetup) R.string.confirm_subtitle_batch else R.string.confirm_subtitle_link
        )
        binding.etFileName.setText(
            if (isBatchSetup && initFilename.isBlank()) "Series Batch" else initFilename
        )
        binding.etTargetUrl.setText(initUrl)
        binding.etRefererUrl.setText(initReferer.ifEmpty { if (isBatchSetup) initUrl else "" })

        val fmtDetected = if (initUrl.isNotBlank()) {
            WdbViewModel.detectPresetIdxForUrl(initUrl, prefs.formatIdx)
        } else {
            prefs.formatIdx
        }

        val fmtLabels = formatLabels()
        val cdcLabels = codecLabels()
        val brwLabels = cookieLabels()
        val catLabels = categoryLabels()

        binding.actvConfirmFormat.setAdapter(ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, fmtLabels))
        binding.actvConfirmCodec.setAdapter(ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, cdcLabels))
        binding.actvConfirmBitrate.setAdapter(ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, CommandBuilder.BITRATE_VALS))
        binding.actvConfirmFps.setAdapter(ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, CommandBuilder.FPS_VALS))
        binding.actvConfirmConn.setAdapter(ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, CommandBuilder.CONN_VALS))
        binding.actvConfirmCookies.setAdapter(ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, brwLabels))

        binding.actvConfirmFormat.setText(fmtLabels[fmtDetected], false)
        binding.actvConfirmCodec.setText(cdcLabels[prefs.codecIdx], false)
        binding.actvConfirmBitrate.setText(CommandBuilder.BITRATE_VALS[prefs.bitrateIdx], false)
        binding.actvConfirmFps.setText(CommandBuilder.FPS_VALS[prefs.fpsIdx], false)
        binding.actvConfirmConn.setText(CommandBuilder.CONN_VALS[prefs.connIdx], false)
        binding.actvConfirmCookies.setText(brwLabels[prefs.browserIdx], false)
        binding.actvConfirmCookies.setOnItemClickListener { _, _, _, _ -> userOverriddenCookies = true }

        binding.chkConfirmSponsor.isChecked = prefs.sponsorBlock
        binding.chkConfirmThumb.isChecked = prefs.embedThumb
        binding.chkConfirmSubs.isChecked = prefs.embedSubs

        val initLoc = prefs.saveLocation
        binding.actvSaveTo.setText(initLoc, false)

        val freqList = viewModel.frequentDirs.value.map { it.path to it.count }
        val recs = StoragePathHelper.buildFolderRecommendations("", initLoc, freqList)
        binding.actvSaveTo.setAdapter(ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, recs))

        binding.actvConfirmFormat.setOnItemClickListener { _, _, pos, _ ->
            applyFormatDependencies(pos)
        }
        applyFormatDependencies(fmtDetected)
        applyCookieAutoDetection(initUrl, initReferer)

        binding.btnConfirmBrowse.setOnClickListener { browseLauncher.launch(null) }
        binding.btnConfirmCancel.setOnClickListener { dismiss() }

        binding.btnConfirmNow.setOnClickListener {
            submit(startNow = true, isBatchSetup = isBatchSetup)
        }
        binding.btnConfirmLater.setOnClickListener {
            submit(startNow = false, isBatchSetup = isBatchSetup)
        }
    }

    private fun submit(startNow: Boolean, isBatchSetup: Boolean) {
        val url = binding.etTargetUrl.text?.toString()?.trim().orEmpty()
        val saveDir = binding.actvSaveTo.text?.toString()?.trim().orEmpty()
            .ifEmpty { FileSanitizer.DEFAULT_ANDROID_DOWNLOAD_DIR }
        val fmtIdx = currentFormatIndex()
        val brwIdx = currentBrowserIndex()

        if (!isBatchSetup && !url.lowercase().startsWith("http://") && !url.lowercase().startsWith("https://")) {
            Toast.makeText(requireContext(), R.string.msg_enter_valid_url, Toast.LENGTH_SHORT).show()
            return
        }
        if (brwIdx == 5 && !viewModel.cookiesFile().isFile) {
            Toast.makeText(requireContext(), R.string.msg_cookies_missing, Toast.LENGTH_LONG).show()
            return
        }

        viewModel.prefs.saveLocation = saveDir

        if (isBatchSetup) {
            setFragmentResult(
                RESULT_BATCH_SETUP,
                bundleOf(
                    "saveDir" to saveDir,
                    "fmtIdx" to fmtIdx,
                    "cdcIdx" to currentCodecIndex(),
                    "brwIdx" to brwIdx,
                    "autoSubfolder" to false,
                    "startNow" to startNow
                )
            )
            dismiss()
            return
        }

        viewModel.enqueueDownload(
            WdbViewModel.EnqueueParams(
                rawUrl = url,
                targetDir = saveDir,
                customFilename = binding.etFileName.text?.toString()?.trim().orEmpty(),
                fmtIdx = fmtIdx,
                cdcIdx = currentCodecIndex(),
                brwIdx = brwIdx,
                connVal = binding.actvConfirmConn.text?.toString()?.ifBlank { "16" } ?: "16",
                bitrateVal = binding.actvConfirmBitrate.text?.toString()?.ifBlank { "192K" } ?: "192K",
                fpsVal = binding.actvConfirmFps.text?.toString()?.ifBlank { "Default" } ?: "Default",
                refVal = binding.etRefererUrl.text?.toString()?.trim().orEmpty(),
                sponsorFlag = binding.chkConfirmSponsor.isChecked,
                thumbFlag = binding.chkConfirmThumb.isChecked,
                subsFlag = binding.chkConfirmSubs.isChecked,
                autoSubfolder = false,
                startNow = startNow,
                extraHeaders = extractExtraHeaders(),
                cookiesFilePathOverride = arguments?.getString(ARG_COOKIES_FILE).orEmpty(),
                userAgentOverride = arguments?.getString(ARG_USER_AGENT).orEmpty()
            )
        )
        dismiss()
    }

    private fun extractExtraHeaders(): Map<String, String> {
        val map = linkedMapOf<String, String>()
        val keys = arguments?.getStringArrayList(ARG_HEADER_KEYS) ?: return map
        val vals = arguments?.getStringArrayList(ARG_HEADER_VALS) ?: return map
        for (i in keys.indices) {
            if (i < vals.size) {
                map[keys[i]] = vals[i]
            }
        }
        return map
    }

    private fun applyFormatDependencies(fmtIdx: Int) {
        val isNonMedia = fmtIdx >= 10
        binding.actvConfirmCodec.isEnabled = !isNonMedia
        binding.actvConfirmBitrate.isEnabled = !isNonMedia
        binding.actvConfirmFps.isEnabled = !isNonMedia
        binding.chkConfirmSponsor.isEnabled = !isNonMedia
        binding.chkConfirmThumb.isEnabled = !isNonMedia
        binding.chkConfirmSubs.isEnabled = !isNonMedia
        binding.actvConfirmCookies.isEnabled = (!isNonMedia || fmtIdx == CommandBuilder.FMT_PROTECTED_YTDLP)
    }

    private fun applyCookieAutoDetection(url: String, referer: String) {
        viewLifecycleOwner.lifecycleScope.launch {
            val cm = runCatching { CookieManager.getInstance() }.getOrNull()
            val result = CookieRequirementDetector.detectAsync(url, referer, cm)
            if (!userOverriddenCookies && _binding != null) {
                val shouldUse = result.required
                val newIdx = if (shouldUse) {
                    if (viewModel.prefs.browserIdx != 0) viewModel.prefs.browserIdx
                    else if (viewModel.cookiesFile().isFile) 5 else 0
                } else {
                    0
                }
                val labels = cookieLabels()
                binding.actvConfirmCookies.setText(labels[newIdx.coerceIn(0, labels.lastIndex)], false)
            }
            if (_binding != null) {
                binding.tvCookieStatus.text = result.reason + (result.warning?.let { " • $it" } ?: "")
            }
        }
    }

    private fun categoryLabels(): List<String> = listOf(
        getString(R.string.cat_opt_compressed),
        getString(R.string.cat_opt_documents),
        getString(R.string.cat_opt_music),
        getString(R.string.cat_opt_pictures),
        getString(R.string.cat_opt_videos),
        getString(R.string.cat_opt_general),
        getString(R.string.cat_opt_custom)
    )

    private fun formatLabels(): List<String> =
        if (viewModel.prefs.languageCode == "id") CommandBuilder.FORMAT_VALS_ID else CommandBuilder.FORMAT_VALS_EN

    private fun codecLabels(): List<String> =
        if (viewModel.prefs.languageCode == "id") CommandBuilder.CODEC_VALS_ID else CommandBuilder.CODEC_VALS_EN

    private fun cookieLabels(): List<String> =
        if (viewModel.prefs.languageCode == "id") CommandBuilder.COOKIES_VALS_ID else CommandBuilder.COOKIES_VALS_EN

    private fun currentFormatIndex(): Int =
        formatLabels().indexOf(binding.actvConfirmFormat.text?.toString().orEmpty()).takeIf { it >= 0 }
            ?: viewModel.prefs.formatIdx

    private fun currentCodecIndex(): Int =
        codecLabels().indexOf(binding.actvConfirmCodec.text?.toString().orEmpty()).takeIf { it >= 0 }
            ?: viewModel.prefs.codecIdx

    private fun currentBrowserIndex(): Int =
        cookieLabels().indexOf(binding.actvConfirmCookies.text?.toString().orEmpty()).takeIf { it >= 0 }
            ?: viewModel.prefs.browserIdx

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }

    companion object {
        private const val ARG_URL = "arg_url"
        private const val ARG_REFERER = "arg_referer"
        private const val ARG_FILENAME = "arg_filename"
        private const val ARG_BATCH_SETUP = "arg_batch_setup"
        private const val ARG_COOKIES_FILE = "arg_cookies_file"
        private const val ARG_USER_AGENT = "arg_user_agent"
        private const val ARG_HEADER_KEYS = "arg_header_keys"
        private const val ARG_HEADER_VALS = "arg_header_vals"
        const val RESULT_BATCH_SETUP = "batch_setup_result"

        fun newInstance(
            url: String = "",
            referer: String = "",
            filename: String = "",
            isBatchSetup: Boolean = false,
            cookiesFilePath: String = "",
            userAgent: String = "",
            extraHeaders: Map<String, String> = emptyMap()
        ): DownloadConfirmBottomSheet {
            return DownloadConfirmBottomSheet().apply {
                arguments = bundleOf(
                    ARG_URL to url,
                    ARG_REFERER to referer,
                    ARG_FILENAME to filename,
                    ARG_BATCH_SETUP to isBatchSetup,
                    ARG_COOKIES_FILE to cookiesFilePath,
                    ARG_USER_AGENT to userAgent,
                    ARG_HEADER_KEYS to ArrayList(extraHeaders.keys),
                    ARG_HEADER_VALS to ArrayList(extraHeaders.values)
                )
            }
        }
    }
}
