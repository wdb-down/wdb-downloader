/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.fragment.app.Fragment
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.wdb.downloader.databinding.ActivityMainBinding
import com.wdb.downloader.ui.WdbViewModel
import com.wdb.downloader.ui.browser.BrowserFragment
import com.wdb.downloader.ui.dialogs.DownloadConfirmBottomSheet
import com.wdb.downloader.ui.downloads.DownloadsFragment
import com.wdb.downloader.ui.settings.LogsSettingsFragment
import com.wdb.downloader.update.AppUpdateManager
import com.wdb.downloader.update.AppUpdateUi
import kotlinx.coroutines.launch

class MainActivity : AppCompatActivity() {

    private lateinit var binding: ActivityMainBinding
    private val viewModel: WdbViewModel by viewModels()
    private var activeTabId: Int = R.id.tab_downloads

    private val notifPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { _ -> }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)

        requestNotificationPermissionIfNeeded()

        if (savedInstanceState != null) {
            activeTabId = savedInstanceState.getInt(KEY_ACTIVE_TAB, R.id.tab_downloads)
        } else {
            showFragmentForTab(R.id.tab_downloads)
        }

        binding.bottomNavigation.selectedItemId = activeTabId
        binding.bottomNavigation.setOnItemSelectedListener { item ->
            activeTabId = item.itemId
            showFragmentForTab(item.itemId)
            true
        }

        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                viewModel.externalLinkCaptures.collect { capture ->
                    openConfirmSheet(
                        url = capture.url,
                        referer = capture.referer,
                        filename = capture.filename,
                        headers = capture.headers
                    )
                }
            }
        }

        handleIncomingIntent(intent)

        if (savedInstanceState == null && viewModel.prefs.autoCheckAppUpdates) {
            val updater = AppUpdateManager()
            lifecycleScope.launch {
                val res = updater.checkForUpdate()
                if (res.hasUpdate && !isFinishing && !isDestroyed) {
                    AppUpdateUi.promptAndInstall(
                        context = this@MainActivity,
                        scope = lifecycleScope,
                        manager = updater,
                        result = res
                    )
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIncomingIntent(intent)
    }

    private fun handleIncomingIntent(incoming: Intent?) {
        if (incoming == null) return
        val rawText = when (incoming.action) {
            Intent.ACTION_SEND -> incoming.getStringExtra(Intent.EXTRA_TEXT).orEmpty()
            Intent.ACTION_VIEW -> incoming.dataString.orEmpty()
            else -> ""
        }
        val url = extractFirstHttpUrl(rawText) ?: return
        openConfirmSheet(url = url, referer = "", filename = "", headers = emptyMap())
    }

    private fun openConfirmSheet(
        url: String,
        referer: String,
        filename: String,
        headers: Map<String, String>
    ) {
        DownloadConfirmBottomSheet.newInstance(
            url = url,
            referer = referer,
            filename = filename,
            extraHeaders = headers
        ).show(supportFragmentManager, "ExternalDownloadConfirm")
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putInt(KEY_ACTIVE_TAB, activeTabId)
    }

    private fun showFragmentForTab(tabId: Int) {
        val tag = when (tabId) {
            R.id.tab_browser -> TAG_BROWSER
            R.id.tab_logs_settings -> TAG_LOGS_SETTINGS
            else -> TAG_DOWNLOADS
        }
        val fm = supportFragmentManager
        val tx = fm.beginTransaction()
        for (existing in fm.fragments) {
            tx.hide(existing)
        }
        var target: Fragment? = fm.findFragmentByTag(tag)
        if (target == null) {
            target = when (tabId) {
                R.id.tab_browser -> BrowserFragment()
                R.id.tab_logs_settings -> LogsSettingsFragment()
                else -> DownloadsFragment()
            }
            tx.add(R.id.fragmentContainer, target, tag)
        } else {
            tx.show(target)
        }
        tx.commit()
    }

    private fun requestNotificationPermissionIfNeeded() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val granted = ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.POST_NOTIFICATIONS
            ) == PackageManager.PERMISSION_GRANTED
            if (!granted) {
                notifPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
    }

    companion object {
        private const val KEY_ACTIVE_TAB = "active_tab"
        private const val TAG_DOWNLOADS = "tab_downloads"
        private const val TAG_BROWSER = "tab_browser"
        private const val TAG_LOGS_SETTINGS = "tab_logs_settings"
        private val HTTP_URL_REGEX = Regex("https?://\\S+", RegexOption.IGNORE_CASE)

        fun extractFirstHttpUrl(text: String): String? {
            return HTTP_URL_REGEX.find(text)?.value?.trimEnd('.', ',', ')', ']', '"', '\'')
        }
    }
}
