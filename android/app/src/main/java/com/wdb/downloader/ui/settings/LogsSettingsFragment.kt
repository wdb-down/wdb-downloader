/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.ui.settings

import android.annotation.SuppressLint
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.os.PowerManager
import android.provider.Settings
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.ArrayAdapter
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatDelegate
import androidx.core.os.LocaleListCompat
import androidx.fragment.app.Fragment
import androidx.fragment.app.activityViewModels
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.wdb.downloader.BuildConfig
import com.wdb.downloader.R
import com.wdb.downloader.databinding.FragmentLogsSettingsBinding
import com.wdb.downloader.ui.WdbViewModel
import com.wdb.downloader.update.AppUpdateManager
import com.wdb.downloader.update.AppUpdateUi
import kotlinx.coroutines.launch

class LogsSettingsFragment : Fragment() {

    private var _binding: FragmentLogsSettingsBinding? = null
    private val binding get() = _binding!!
    private val viewModel: WdbViewModel by activityViewModels()

    private val importCookiesLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri ->
        if (uri != null) {
            viewModel.importCookiesFile(uri) { ok, bytes ->
                if (ok) {
                    updateCookiesStatus()
                    Toast.makeText(
                        requireContext(),
                        getString(R.string.set_cookies_status_ok, bytes),
                        Toast.LENGTH_SHORT
                    ).show()
                }
            }
        }
    }

    private val exportHistoryLauncher = registerForActivityResult(
        ActivityResultContracts.CreateDocument("application/json")
    ) { uri ->
        if (uri != null) {
            viewModel.exportHistoryToUri(uri) { ok ->
                if (ok) Toast.makeText(requireContext(), R.string.msg_copied, Toast.LENGTH_SHORT).show()
            }
        }
    }

    private val importHistoryLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri ->
        if (uri != null) {
            viewModel.importHistoryFromUri(uri) { count ->
                Toast.makeText(
                    requireContext(),
                    getString(R.string.batch_added_count, count),
                    Toast.LENGTH_SHORT
                ).show()
            }
        }
    }

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        _binding = FragmentLogsSettingsBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)
        setupLogsControls()
        setupSettingsControls()
        observeLogs()
    }

    private fun setupLogsControls() {
        binding.btnCopyLog.setOnClickListener {
            val cm = requireContext().getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            cm.setPrimaryClip(ClipData.newPlainText("WDB Log", binding.tvTerminalLog.text))
            Toast.makeText(requireContext(), R.string.msg_copied, Toast.LENGTH_SHORT).show()
        }
        binding.btnClearLog.setOnClickListener {
            viewModel.clearLogs()
        }
    }

    @SuppressLint("BatteryLife")
    private fun setupSettingsControls() {
        val prefs = viewModel.prefs
        val langs = listOf("English", "Bahasa Indonesia")
        binding.actvLanguage.setAdapter(ArrayAdapter(requireContext(), android.R.layout.simple_list_item_1, langs))
        binding.actvLanguage.setText(if (prefs.languageCode == "id") langs[1] else langs[0], false)
        binding.actvLanguage.setOnItemClickListener { _, _, pos, _ ->
            val nextCode = if (pos == 1) "id" else "en"
            if (prefs.languageCode != nextCode) {
                prefs.languageCode = nextCode
                val tag = if (nextCode == "id") "in" else "en"
                AppCompatDelegate.setApplicationLocales(LocaleListCompat.forLanguageTags(tag))
            }
        }

        binding.switchNotifyDone.isChecked = prefs.notifyOnDone
        binding.switchNotifyDone.setOnCheckedChangeListener { _, checked ->
            prefs.notifyOnDone = checked
        }

        var suppressTlsListener = false
        binding.switchInsecureTls.isChecked = prefs.allowInsecureTls
        binding.switchInsecureTls.setOnCheckedChangeListener { _, checked ->
            if (suppressTlsListener) return@setOnCheckedChangeListener
            if (checked) {
                // Mandatory MITM warning dialog before activating Allow Insecure TLS
                suppressTlsListener = true
                binding.switchInsecureTls.isChecked = false
                suppressTlsListener = false

                MaterialAlertDialogBuilder(requireContext())
                    .setTitle(R.string.dlg_mitm_title)
                    .setMessage(R.string.dlg_mitm_msg)
                    .setPositiveButton(R.string.btn_enable_anyway) { _, _ ->
                        suppressTlsListener = true
                        binding.switchInsecureTls.isChecked = true
                        suppressTlsListener = false
                        prefs.allowInsecureTls = true
                    }
                    .setNegativeButton(R.string.action_cancel, null)
                    .show()
            } else {
                prefs.allowInsecureTls = false
            }
        }

        binding.switchLocalBridge.isChecked = prefs.localBridgeServerEnabled
        binding.switchLocalBridge.setOnCheckedChangeListener { _, checked ->
            val ok = viewModel.setLocalBridgeEnabled(checked)
            if (checked && ok) {
                Toast.makeText(requireContext(), R.string.msg_local_bridge_running, Toast.LENGTH_SHORT).show()
            }
        }

        updateCookiesStatus()
        binding.btnImportCookies.setOnClickListener {
            importCookiesLauncher.launch(arrayOf("text/plain", "*/*"))
        }

        binding.btnUpdateYtDlp.setOnClickListener {
            binding.btnUpdateYtDlp.isEnabled = false
            binding.btnUpdateYtDlp.setText(R.string.set_updating_ytdlp)
            viewModel.updateYtDlpEngine { res ->
                if (!isAdded || _binding == null) return@updateYtDlpEngine
                binding.btnUpdateYtDlp.isEnabled = true
                binding.btnUpdateYtDlp.setText(R.string.set_update_ytdlp)
                Toast.makeText(requireContext(), res.message, Toast.LENGTH_LONG).show()
            }
        }

        binding.switchAutoCheckAppUpdates.isChecked = prefs.autoCheckAppUpdates
        binding.switchAutoCheckAppUpdates.setOnCheckedChangeListener { _, checked ->
            prefs.autoCheckAppUpdates = checked
        }

        val appUpdateManager = AppUpdateManager()
        binding.btnCheckAppUpdates.setOnClickListener {
            binding.btnCheckAppUpdates.isEnabled = false
            binding.btnCheckAppUpdates.setText(R.string.set_checking_updates)
            viewLifecycleOwner.lifecycleScope.launch {
                val res = appUpdateManager.checkForUpdate()
                if (!isAdded || _binding == null) return@launch
                binding.btnCheckAppUpdates.isEnabled = true
                binding.btnCheckAppUpdates.setText(R.string.set_check_updates_now)
                if (res.errorMessage != null) {
                    Toast.makeText(requireContext(), res.errorMessage, Toast.LENGTH_SHORT).show()
                } else if (res.hasUpdate) {
                    AppUpdateUi.promptAndInstall(
                        context = requireContext(),
                        scope = viewLifecycleOwner.lifecycleScope,
                        manager = appUpdateManager,
                        result = res
                    )
                } else {
                    Toast.makeText(
                        requireContext(),
                        getString(R.string.upd_up_to_date, BuildConfig.VERSION_NAME),
                        Toast.LENGTH_SHORT
                    ).show()
                }
            }
        }

        binding.btnAboutLicenses.setOnClickListener {
            AboutLicensesDialogFragment().show(childFragmentManager, "AboutLicenses")
        }

        binding.btnExportHistory.setOnClickListener {
            exportHistoryLauncher.launch("history.json")
        }
        binding.btnImportHistory.setOnClickListener {
            importHistoryLauncher.launch(arrayOf("application/json", "*/*"))
        }

        binding.btnAllFilesAccess.setOnClickListener {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                if (!Environment.isExternalStorageManager()) {
                    runCatching {
                        startActivity(
                            Intent(
                                Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                                Uri.parse("package:${requireContext().packageName}")
                            )
                        )
                    }.onFailure {
                        startActivity(Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION))
                    }
                } else {
                    Toast.makeText(requireContext(), "All Files Access already granted", Toast.LENGTH_SHORT).show()
                }
            }
        }

        binding.btnBatteryOpt.setOnClickListener {
            val pm = requireContext().getSystemService(Context.POWER_SERVICE) as? PowerManager
            val pkg = requireContext().packageName
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M && pm?.isIgnoringBatteryOptimizations(pkg) == false) {
                runCatching {
                    startActivity(
                        Intent(
                            Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                            Uri.parse("package:$pkg")
                        )
                    )
                }.onFailure {
                    startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
                }
            } else {
                Toast.makeText(requireContext(), "Battery optimization already ignored", Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun updateCookiesStatus() {
        val f = viewModel.cookiesFile()
        binding.tvCookiesStatus.text = if (f.isFile) {
            getString(R.string.set_cookies_status_ok, f.length())
        } else {
            getString(R.string.set_cookies_status_none)
        }
    }

    private fun observeLogs() {
        viewLifecycleOwner.lifecycleScope.launch {
            viewLifecycleOwner.repeatOnLifecycle(Lifecycle.State.STARTED) {
                viewModel.terminalLogs.collect { lines ->
                    binding.tvTerminalLog.text = lines.joinToString("\n")
                    binding.scrollTerminalLog.post {
                        binding.scrollTerminalLog.fullScroll(View.FOCUS_DOWN)
                    }
                }
            }
        }
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }
}
