/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.ui.browser

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.os.Bundle
import android.os.Message
import android.text.Editable
import android.text.TextWatcher
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.URLUtil
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.ArrayAdapter
import android.widget.PopupMenu
import android.widget.TextView
import android.widget.Toast
import androidx.fragment.app.Fragment
import androidx.fragment.app.activityViewModels
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.GridLayoutManager
import androidx.recyclerview.widget.RecyclerView
import androidx.webkit.WebSettingsCompat
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import com.google.android.material.bottomsheet.BottomSheetDialog
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.snackbar.Snackbar
import com.google.gson.JsonParser
import com.wdb.downloader.R
import com.wdb.downloader.browser.AdblockEngine
import com.wdb.downloader.browser.BrowserSessionStore
import com.wdb.downloader.browser.BrowserTabManager
import com.wdb.downloader.browser.MediaTitleSanitizer
import com.wdb.downloader.browser.YouTubeUrlNormalizer
import com.wdb.downloader.browser.YouTubeTitleCleaner
import com.wdb.downloader.browser.BrowserTabSnapshot
import com.wdb.downloader.browser.BrowserTabState
import com.wdb.downloader.browser.CapturedMediaItem
import com.wdb.downloader.browser.DetectedEpisodeItem
import com.wdb.downloader.browser.WebViewCookieBridge
import com.wdb.downloader.data.AppPreferences
import com.wdb.downloader.databinding.BottomSheetShieldsBinding
import com.wdb.downloader.databinding.DialogBookmarksHistoryBinding
import com.wdb.downloader.databinding.DialogCapturedStreamsBinding
import com.wdb.downloader.databinding.DialogTabSwitcherBinding
import com.wdb.downloader.databinding.FragmentBrowserBinding
import com.wdb.downloader.databinding.ItemBrowserTabBinding
import com.wdb.downloader.engine.CommandBuilder
import com.wdb.downloader.engine.FileSanitizer
import com.wdb.downloader.ui.WdbViewModel
import com.wdb.downloader.ui.dialogs.DownloadConfirmBottomSheet
import kotlinx.coroutines.launch
import java.io.File

class BrowserFragment : Fragment() {

    private var _binding: FragmentBrowserBinding? = null
    private val binding get() = _binding!!
    private val viewModel: WdbViewModel by activityViewModels()

    private val adblockEngine = AdblockEngine()
    private val tabManager = BrowserTabManager()
    private var hookScriptText: String = ""
    private var pendingBatchEpisodes: List<DetectedEpisodeItem> = emptyList()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        adblockEngine.loadFromAssets(requireContext())
        hookScriptText = runCatching {
            requireContext().assets.open("wdb_page_hook.js").bufferedReader().use { it.readText() }
        }.getOrDefault("")
    }

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        _binding = FragmentBrowserBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)

        childFragmentManager.setFragmentResultListener(
            DownloadConfirmBottomSheet.RESULT_BATCH_SETUP,
            viewLifecycleOwner
        ) { _, bundle ->
            val saveDir = bundle.getString("saveDir") ?: FileSanitizer.DEFAULT_ANDROID_DOWNLOAD_DIR
            val fmtIdx = bundle.getInt("fmtIdx", CommandBuilder.FMT_PROTECTED_YTDLP)
            val cdcIdx = bundle.getInt("cdcIdx", viewModel.prefs.codecIdx)
            val brwIdx = bundle.getInt("brwIdx", 5)
            val autoSub = false
            val startNow = bundle.getBoolean("startNow", true)
            val tab = tabManager.getActiveTab()
            val refUrl = tab?.url.orEmpty()
            val ua = tab?.webView?.settings?.userAgentString.orEmpty()
            val cookiesFile = if (tab != null && refUrl.isNotBlank()) {
                WebViewCookieBridge.exportCookiesToFile(requireContext(), refUrl, refUrl)?.absolutePath.orEmpty()
            } else ""

            val eps = pendingBatchEpisodes
            pendingBatchEpisodes = emptyList()
            for (ep in eps) {
                viewModel.enqueueDownload(
                    WdbViewModel.EnqueueParams(
                        rawUrl = ep.url,
                        targetDir = saveDir,
                        customFilename = ep.filename,
                        fmtIdx = fmtIdx,
                        cdcIdx = cdcIdx,
                        brwIdx = brwIdx,
                        refVal = refUrl,
                        autoSubfolder = autoSub,
                        startNow = startNow,
                        cookiesFilePathOverride = cookiesFile,
                        userAgentOverride = ua
                    )
                )
            }
            if (eps.isNotEmpty()) {
                Toast.makeText(
                    requireContext(),
                    getString(R.string.batch_added_count, eps.size),
                    Toast.LENGTH_SHORT
                ).show()
            }
        }

        setupAddressAndToolbar()
        setupFindInPage()
        setupFloatingPills()

        if (tabManager.getTabs().isEmpty()) {
            val (activeIdx, snaps) = BrowserSessionStore.load(requireContext())
            if (snaps.isNotEmpty()) {
                val created = mutableListOf<BrowserTabState>()
                for (snap in snaps) {
                    val t = tabManager.createTab(
                        initialUrl = snap.url.ifBlank { BrowserTabState.DEFAULT_HOME_URL },
                        isIncognito = snap.incognito
                    )
                    if (snap.title.isNotBlank()) t.title = snap.title
                    created += t
                }
                val idx = activeIdx.coerceIn(0, created.lastIndex)
                tabManager.switchTo(created[idx].id)
            } else {
                tabManager.createTab()
            }
        }
        renderActiveTab()
    }

    private fun setupAddressAndToolbar() {
        binding.btnBrwBack.setOnClickListener {
            val wv = tabManager.getActiveTab()?.webView
            if (wv != null && wv.canGoBack()) wv.goBack()
        }
        binding.btnBrwForward.setOnClickListener {
            val wv = tabManager.getActiveTab()?.webView
            if (wv != null && wv.canGoForward()) wv.goForward()
        }
        binding.btnBrwReload.setOnClickListener {
            tabManager.getActiveTab()?.webView?.reload()
        }
        binding.etBrwAddress.setOnEditorActionListener { v, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_GO || actionId == EditorInfo.IME_ACTION_DONE) {
                navigateInput(v.text?.toString().orEmpty())
                hideKeyboard(v)
                true
            } else false
        }
        binding.btnBrwShields.setOnClickListener { showShieldsSheet() }
        binding.btnBrwTabs.setOnClickListener { showTabSwitcherDialog() }
        binding.btnBrwMenu.setOnClickListener { showBrowserMenu(it) }
    }

    private fun setupFindInPage() {
        binding.etFindQuery.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) = Unit
            override fun afterTextChanged(s: Editable?) {
                val q = s?.toString().orEmpty()
                tabManager.getActiveTab()?.webView?.findAllAsync(q)
            }
        })
        binding.btnFindNext.setOnClickListener {
            tabManager.getActiveTab()?.webView?.findNext(true)
        }
        binding.btnFindPrev.setOnClickListener {
            tabManager.getActiveTab()?.webView?.findNext(false)
        }
        binding.btnFindClose.setOnClickListener {
            binding.panelFindInPage.visibility = View.GONE
            tabManager.getActiveTab()?.webView?.clearMatches()
        }
    }

    private fun setupFloatingPills() {
        binding.fabWdbSniff.setOnClickListener {
            showCapturedStreamsSheet()
        }
        binding.fabAllEp.setOnClickListener {
            showEpisodesSheet()
        }
    }

    private fun navigateInput(raw: String) {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return
        val url = when {
            trimmed.startsWith("http://", ignoreCase = true) ||
                trimmed.startsWith("https://", ignoreCase = true) -> trimmed
            trimmed.contains(".") && !trimmed.contains(" ") -> "https://$trimmed"
            else -> "https://duckduckgo.com/?q=${android.net.Uri.encode(trimmed)}"
        }
        val upgraded = adblockEngine.maybeUpgradeHttps(url)
        val tab = tabManager.getActiveTab() ?: return
        tab.url = upgraded
        tab.webView?.loadUrl(upgraded)
    }

    private fun renderActiveTab() {
        val tab = tabManager.getActiveTab() ?: return
        tab.lastUsedAt = System.currentTimeMillis()

        val wv = ensureWebViewForTab(tab)
        binding.webViewHost.removeAllViews()
        (wv.parent as? ViewGroup)?.removeView(wv)
        binding.webViewHost.addView(
            wv,
            ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
            )
        )

        tabManager.hibernateExcessWebViews(tab.id)
        updateTabUiIndicators(tab)
        runCatching { persistSession() }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun ensureWebViewForTab(tab: BrowserTabState): WebView {
        tab.webView?.let { return it }

        val wv = WebView(requireContext()).apply {
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                databaseEnabled = !tab.isIncognito
                javaScriptCanOpenWindowsAutomatically = false
                setSupportMultipleWindows(true)
                mediaPlaybackRequiresUserGesture = false
                mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
                applyDesktopAndDarkSettings(this, tab)
            }
        }

        val cm = CookieManager.getInstance()
        cm.setAcceptCookie(true)
        cm.setAcceptThirdPartyCookies(wv, !adblockEngine.isThirdPartyCookieBlocked(tab.url))

        // Layer 1: Document-start hook injection + safe WdbBridge
        wv.addJavascriptInterface(WdbJsBridge(tab), "WdbBridge")
        if (hookScriptText.isNotEmpty() && WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) {
            runCatching {
                WebViewCompat.addDocumentStartJavaScript(wv, hookScriptText, setOf("*"))
            }
        }

        wv.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val targetUrl = request?.url?.toString().orEmpty()
                if (targetUrl.isEmpty()) return false
                if (!targetUrl.startsWith("http://") && !targetUrl.startsWith("https://")) {
                    return true // block custom intent hijacking in browser
                }
                if (adblockEngine.isSuspiciousRedirectOrPopup(tab.url, targetUrl)) {
                    tab.blockedCount++
                    updateShieldsButton(tab)
                    showPopupBlockedSnackbar(targetUrl, tab)
                    return true
                }
                val upgraded = adblockEngine.maybeUpgradeHttps(targetUrl)
                if (upgraded != targetUrl) {
                    view?.loadUrl(upgraded)
                    return true
                }
                return false
            }

            override fun shouldInterceptRequest(
                view: WebView?,
                request: WebResourceRequest?
            ): WebResourceResponse? {
                val reqUrl = request?.url?.toString().orEmpty()
                if (reqUrl.isEmpty()) return null

                if (adblockEngine.shouldBlock(tab.url, reqUrl)) {
                    tab.blockedCount++
                    activity?.runOnUiThread {
                        if (_binding != null && tabManager.getActiveTab()?.id == tab.id) {
                            updateShieldsButton(tab)
                        }
                    }
                    return adblockEngine.emptyBlockedResponse()
                }

                // Layer 2: Network Media Sniffer
                if (isMediaUrl(reqUrl)) {
                    val low = reqUrl.lowercase()
                    val suppressChunk = tab.youtubeMedia.shouldSuppressNetworkMedia(reqUrl) &&
                        low.contains("googlevideo.com") && low.contains("videoplayback")
                    if (!suppressChunk) {
                        val hdrs = request?.requestHeaders.orEmpty()
                        val referer = hdrs["Referer"] ?: hdrs["referer"] ?: tab.url
                        val clean = MediaTitleSanitizer.clean(tab.title, reqUrl)
                        val captured = CapturedMediaItem(
                            url = reqUrl,
                            referer = referer,
                            title = tab.title,
                            kind = detectMediaKind(reqUrl),
                            headers = hdrs,
                            suggestedTitle = clean,
                            streamType = detectMediaKind(reqUrl).uppercase(),
                            variantLabel = if (reqUrl.lowercase().contains("master")) "Master" else MediaTitleSanitizer.filenameFromUrl(reqUrl)
                        )
                        val isNew = !tab.capturedMedia.containsKey(reqUrl)
                        tab.youtubeMedia.registerNetworkMedia(captured)
                        if (isNew && tab.capturedMedia.containsKey(reqUrl)) {
                            activity?.runOnUiThread {
                                if (_binding != null && tabManager.getActiveTab()?.id == tab.id) {
                                    updateSnifferPills(tab)
                                }
                            }
                        }
                    }
                }
                return null
            }

            override fun onPageStarted(view: WebView?, url: String?, favicon: Bitmap?) {
                if (!url.isNullOrBlank()) {
                    tab.url = url
                    tab.blockedCount = 0
                    tab.youtubeMedia.onNavigatedAwayFromYouTube()
                    tab.youtubeMedia.capturedMedia.clear()
                    tab.detectedEpisodes.clear()
                    syncYouTubeCanonicalMedia(tab, url, null)
                    cm.setAcceptThirdPartyCookies(wv, !adblockEngine.isThirdPartyCookieBlocked(url))
                    if (tabManager.getActiveTab()?.id == tab.id && _binding != null) {
                        binding.etBrwAddress.setText(url)
                        updateTabUiIndicators(tab)
                    }
                    persistSession()
                }
            }

            override fun doUpdateVisitedHistory(view: WebView?, url: String?, isReload: Boolean) {
                super.doUpdateVisitedHistory(view, url, isReload)
                if (!url.isNullOrBlank()) {
                    tab.url = url
                    if (tabManager.getActiveTab()?.id == tab.id && _binding != null) {
                        binding.etBrwAddress.setText(url)
                    }
                    syncYouTubeCanonicalMedia(tab, url, tab.title)
                    view?.evaluateJavascript("window.__WDB_YOUTUBE_SYNC__ && window.__WDB_YOUTUBE_SYNC__();", null)
                }
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                if (view == null) return
                val shields = adblockEngine.getShieldsForUrl(url)
                if (shields.shieldsEnabled) {
                    view.evaluateJavascript(AdblockEngine.COSMETIC_CSS_JS, null)
                }
                if (hookScriptText.isNotEmpty() && !WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) {
                    view.evaluateJavascript(hookScriptText, null)
                }
                if (tab.backgroundPlay) {
                    view.evaluateJavascript("window.__WDB_ENABLE_BG_PLAY__ && window.__WDB_ENABLE_BG_PLAY__(true);", null)
                }
                view.evaluateJavascript("window.__WDB_RESCAN__ && window.__WDB_RESCAN__();", null)
                view.evaluateJavascript("window.__WDB_YOUTUBE_SYNC__ && window.__WDB_YOUTUBE_SYNC__();", null)
                syncYouTubeCanonicalMedia(tab, tab.url, tab.title)

                if (!url.isNullOrBlank() && !tab.isIncognito) {
                    viewModel.recordBrowsingVisit(tab.title, url)
                }
            }
        }

        wv.webChromeClient = object : WebChromeClient() {
            override fun onProgressChanged(view: WebView?, newProgress: Int) {
                if (_binding != null && tabManager.getActiveTab()?.id == tab.id) {
                    binding.pbBrwLoad.visibility = if (newProgress in 1..99) View.VISIBLE else View.GONE
                    binding.pbBrwLoad.progress = newProgress
                }
            }

            override fun onReceivedTitle(view: WebView?, title: String?) {
                if (!title.isNullOrBlank()) {
                    tab.title = title
                }
            }

            override fun onCreateWindow(
                view: WebView?,
                isDialog: Boolean,
                isUserGesture: Boolean,
                resultMsg: Message?
            ): Boolean {
                val hitUrl = view?.hitTestResult?.extra.orEmpty()
                tab.blockedCount++
                updateShieldsButton(tab)
                if (hitUrl.startsWith("http://") || hitUrl.startsWith("https://")) {
                    showPopupBlockedSnackbar(hitUrl, tab)
                }
                return false
            }
        }

        // Layer 4: DownloadListener for direct file links (.pdf, .zip, .apk, etc.)
        wv.setDownloadListener { dlUrl, userAgent, contentDisposition, mimeType, _ ->
            val guessed = URLUtil.guessFileName(dlUrl, contentDisposition, mimeType)
            openDownloadConfirmationFromBrowser(
                tab = tab,
                targetUrl = dlUrl,
                filename = guessed,
                userAgent = userAgent,
                extraHeaders = emptyMap()
            )
        }

        tab.webView = wv
        val bundle = tab.savedBundle
        if (bundle != null && wv.restoreState(bundle) != null) {
            tab.savedBundle = null
        } else {
            wv.loadUrl(tab.url)
        }
        return wv
    }

    private fun applyDesktopAndDarkSettings(settings: WebSettings, tab: BrowserTabState) {
        if (tab.desktopMode) {
            settings.userAgentString = CommandBuilder.DEFAULT_UA
            settings.useWideViewPort = true
            settings.loadWithOverviewMode = true
        } else {
            settings.userAgentString = null
            settings.useWideViewPort = true
            settings.loadWithOverviewMode = true
        }
        if (WebViewFeature.isFeatureSupported(WebViewFeature.ALGORITHMIC_DARKENING)) {
            runCatching { WebSettingsCompat.setAlgorithmicDarkeningAllowed(settings, tab.forceDark) }
        }
    }

    private fun updateTabUiIndicators(tab: BrowserTabState) {
        if (_binding == null) return
        binding.etBrwAddress.setText(tab.url)
        binding.tvIncognitoBanner.visibility = if (tab.isIncognito) View.VISIBLE else View.GONE
        binding.btnBrwTabs.text = tabManager.getTabs().size.toString()
        updateShieldsButton(tab)
        updateSnifferPills(tab)
    }

    private fun updateShieldsButton(tab: BrowserTabState) {
        if (_binding == null) return
        val shieldsOn = adblockEngine.getShieldsForUrl(tab.url).shieldsEnabled
        binding.btnBrwShields.text = if (shieldsOn) "🛡️ ${tab.blockedCount}" else "🛡️ OFF"
    }

    private fun syncYouTubeCanonicalMedia(tab: BrowserTabState, pageUrl: String, pageTitle: String?) {
        val videoId = YouTubeUrlNormalizer.extractVideoId(pageUrl)
        if (videoId == null) {
            if (tab.youtubeMedia.currentVideoId != null) {
                tab.youtubeMedia.onNavigatedAwayFromYouTube()
                if (_binding != null && tabManager.getActiveTab()?.id == tab.id) {
                    updateSnifferPills(tab)
                }
            }
            return
        }
        tab.youtubeMedia.onNavigatedToVideo(videoId, pageUrl, pageTitle ?: tab.title)
        if (_binding != null && tabManager.getActiveTab()?.id == tab.id) {
            updateSnifferPills(tab)
        }
    }

    private fun updateSnifferPills(tab: BrowserTabState) {
        if (_binding == null) return
        binding.fabWdbSniff.text = getString(R.string.brw_wdb_pill, tab.capturedMedia.size)
        if (tab.detectedEpisodes.isNotEmpty()) {
            binding.fabAllEp.visibility = View.VISIBLE
            binding.fabAllEp.text = getString(R.string.brw_all_ep_pill, tab.detectedEpisodes.size)
        } else {
            binding.fabAllEp.visibility = View.GONE
        }
    }

    private fun showPopupBlockedSnackbar(url: String, tab: BrowserTabState) {
        val root = _binding?.browserRoot ?: return
        Snackbar.make(root, R.string.brw_popup_blocked, Snackbar.LENGTH_LONG)
            .setAction(R.string.brw_allow) {
                val created = tabManager.createTab(url, isIncognito = tab.isIncognito)
                renderActiveTab()
                created.webView?.loadUrl(url)
            }
            .show()
    }

    private fun showShieldsSheet() {
        val tab = tabManager.getActiveTab() ?: return
        val currentUrl = tab.url
        val host = AdblockEngine.extractHost(currentUrl).ifEmpty { currentUrl }
        val sheet = BottomSheetDialog(requireContext())
        val sb = BottomSheetShieldsBinding.inflate(layoutInflater)

        val currentSettings = adblockEngine.getShieldsForUrl(currentUrl)
        sb.tvShieldsDomain.text = getString(R.string.brw_shields_title, host)
        sb.tvShieldsBlockedCount.text = getString(R.string.brw_shields_blocked, tab.blockedCount)
        sb.switchShieldsMaster.isChecked = currentSettings.shieldsEnabled
        sb.switchShields3pCookies.isChecked = currentSettings.blockThirdPartyCookies
        sb.switchShieldsHttpsOnly.isChecked = currentSettings.httpsOnly

        val saveAndReload: () -> Unit = {
            val updated = AdblockEngine.DomainShieldSettings(
                shieldsEnabled = sb.switchShieldsMaster.isChecked,
                blockThirdPartyCookies = sb.switchShields3pCookies.isChecked,
                httpsOnly = sb.switchShieldsHttpsOnly.isChecked
            )
            adblockEngine.setShieldsForUrl(currentUrl, updated)
            tab.webView?.let { wv ->
                CookieManager.getInstance().setAcceptThirdPartyCookies(wv, !adblockEngine.isThirdPartyCookieBlocked(currentUrl))
            }
            updateShieldsButton(tab)
        }

        sb.switchShieldsMaster.setOnCheckedChangeListener { _, _ -> saveAndReload() }
        sb.switchShields3pCookies.setOnCheckedChangeListener { _, _ -> saveAndReload() }
        sb.switchShieldsHttpsOnly.setOnCheckedChangeListener { _, _ -> saveAndReload() }

        sb.btnShieldsUpdateFilters.setOnClickListener {
            sb.btnShieldsUpdateFilters.isEnabled = false
            viewLifecycleOwner.lifecycleScope.launch {
                val res = adblockEngine.updateFiltersFromUrl(requireContext(), viewModel.prefs.adblockFilterUrl)
                sb.btnShieldsUpdateFilters.isEnabled = true
                res.onSuccess { count ->
                    Toast.makeText(
                        requireContext(),
                        getString(R.string.brw_filters_updated, count),
                        Toast.LENGTH_SHORT
                    ).show()
                }.onFailure { err ->
                    Toast.makeText(requireContext(), err.message ?: "Update failed", Toast.LENGTH_SHORT).show()
                }
            }
        }

        sheet.setContentView(sb.root)
        sheet.show()
    }

    private fun showTabSwitcherDialog() {
        val dialog = BottomSheetDialog(requireContext())
        val db = DialogTabSwitcherBinding.inflate(layoutInflater)

        lateinit var tabAdapter: TabGridAdapter
        tabAdapter = TabGridAdapter(
            activeId = tabManager.activeTabId,
            onSelect = { tab ->
                tabManager.switchTo(tab.id)
                renderActiveTab()
                dialog.dismiss()
            },
            onClose = { tab ->
                tabManager.closeTab(tab.id)
                renderActiveTab()
                tabAdapter.update(tabManager.getTabs(), tabManager.activeTabId)
            }
        )
        db.rvBrowserTabs.layoutManager = GridLayoutManager(requireContext(), 2)
        db.rvBrowserTabs.adapter = tabAdapter
        tabAdapter.update(tabManager.getTabs(), tabManager.activeTabId)

        db.btnTabNewNormal.setOnClickListener {
            tabManager.createTab(isIncognito = false)
            renderActiveTab()
            dialog.dismiss()
        }
        db.btnTabNewIncognito.setOnClickListener {
            tabManager.createTab(isIncognito = true)
            renderActiveTab()
            dialog.dismiss()
        }

        dialog.setContentView(db.root)
        dialog.show()
    }

    private fun showBrowserMenu(anchor: View) {
        val tab = tabManager.getActiveTab() ?: return
        val popup = PopupMenu(requireContext(), anchor)
        val m = popup.menu
        m.add(0, 1, 0, R.string.brw_new_tab)
        m.add(0, 2, 1, R.string.brw_new_incognito)
        m.add(0, 3, 2, R.string.brw_add_bookmark)
        m.add(0, 4, 3, R.string.brw_bookmarks)
        m.add(0, 5, 4, R.string.brw_history)
        m.add(0, 6, 5, R.string.brw_find_in_page)
        val itemDesktop = m.add(0, 7, 6, R.string.brw_desktop_site).apply {
            isCheckable = true; isChecked = tab.desktopMode
        }
        val itemDark = m.add(0, 8, 7, R.string.brw_force_dark).apply {
            isCheckable = true; isChecked = tab.forceDark
        }
        val itemBg = m.add(0, 9, 8, R.string.brw_bg_play).apply {
            isCheckable = true; isChecked = tab.backgroundPlay
        }

        popup.setOnMenuItemClickListener { item ->
            when (item.itemId) {
                1 -> { tabManager.createTab(isIncognito = false); renderActiveTab() }
                2 -> { tabManager.createTab(isIncognito = true); renderActiveTab() }
                3 -> {
                    viewModel.addBookmark(tab.title, tab.url)
                    Toast.makeText(requireContext(), R.string.brw_bookmark_saved, Toast.LENGTH_SHORT).show()
                }
                4 -> showBookmarksDialog()
                5 -> showHistoryDialog()
                6 -> {
                    binding.panelFindInPage.visibility = View.VISIBLE
                    binding.etFindQuery.requestFocus()
                }
                7 -> {
                    tab.desktopMode = !itemDesktop.isChecked
                    tab.webView?.let { wv ->
                        applyDesktopAndDarkSettings(wv.settings, tab)
                        wv.reload()
                    }
                }
                8 -> {
                    tab.forceDark = !itemDark.isChecked
                    tab.webView?.let { wv ->
                        applyDesktopAndDarkSettings(wv.settings, tab)
                        wv.reload()
                    }
                }
                9 -> {
                    tab.backgroundPlay = !itemBg.isChecked
                    if (tab.backgroundPlay) {
                        tab.webView?.evaluateJavascript("window.__WDB_ENABLE_BG_PLAY__ && window.__WDB_ENABLE_BG_PLAY__(true);", null)
                    }
                }
            }
            true
        }
        popup.show()
    }

    private fun showCapturedStreamsSheet() {
        val tab = tabManager.getActiveTab() ?: return
        val sheet = BottomSheetDialog(requireContext())
        val sb = DialogCapturedStreamsBinding.inflate(layoutInflater)

        val streams = tab.capturedMedia.values.toList()
            .sortedWith(compareBy({ if (it.url.lowercase().contains("master")) 0 else 1 }, { it.url }))
        if (streams.isEmpty()) {
            sb.lvCapturedStreams.adapter = ArrayAdapter(
                requireContext(),
                android.R.layout.simple_list_item_1,
                listOf(getString(R.string.brw_captured_empty))
            )
        } else {
            sb.lvCapturedStreams.adapter = object : android.widget.BaseAdapter() {
                override fun getCount(): Int = streams.size
                override fun getItem(position: Int): Any = streams[position]
                override fun getItemId(position: Int): Long = position.toLong()
                override fun getView(position: Int, convertView: View?, parent: ViewGroup?): View {
                    val v = convertView ?: LayoutInflater.from(requireContext())
                        .inflate(android.R.layout.simple_list_item_2, parent, false)
                    val item = streams[position]
                    val rawTitle = item.suggestedTitle.ifBlank { item.title }
                    val clean = if (item.kind == "youtube" || item.streamType == "YOUTUBE") rawTitle else MediaTitleSanitizer.clean(rawTitle, item.url)
                    val type = item.streamType.ifBlank { detectMediaKind(item.url).uppercase() }
                    val label = item.variantLabel.ifBlank {
                        if (item.url.lowercase().contains("master")) "Master" else MediaTitleSanitizer.filenameFromUrl(item.url)
                    }
                    v.findViewById<TextView>(android.R.id.text1).text = "$clean [$type \u2022 $label]"
                    val hostPath = runCatching { java.net.URI(item.url).let { "${it.host ?: ""}${it.path ?: ""}" } }.getOrDefault(item.url)
                    v.findViewById<TextView>(android.R.id.text2).text = hostPath
                    return v
                }
            }
            sb.lvCapturedStreams.setOnItemClickListener { _, _, pos, _ ->
                val chosen = streams[pos]
                sheet.dismiss()
                val rawChosen = chosen.suggestedTitle.ifBlank { chosen.title }
                val clean = if (chosen.kind == "youtube" || chosen.streamType == "YOUTUBE") rawChosen else MediaTitleSanitizer.clean(rawChosen, chosen.url)
                val ext = if (chosen.kind == "hls" || chosen.kind == "dash") "mp4" else chosen.kind.ifBlank { "mp4" }
                openDownloadConfirmationFromBrowser(
                    tab = tab,
                    targetUrl = chosen.url,
                    filename = FileSanitizer.sanitasiNamaFile("$clean.$ext"),
                    userAgent = tab.webView?.settings?.userAgentString.orEmpty(),
                    extraHeaders = chosen.headers,
                    refererOverride = chosen.referer
                )
            }
        }

        sb.btnDownloadCurrentPage.setOnClickListener {
            sheet.dismiss()
            val ytTitle = if (YouTubeUrlNormalizer.isVideoPage(tab.url)) {
                YouTubeTitleCleaner.clean(tab.title) ?: tab.title
            } else ""
            val initName = if (ytTitle.isNotBlank()) FileSanitizer.sanitasiNamaFile(ytTitle) else ""
            openDownloadConfirmationFromBrowser(
                tab = tab,
                targetUrl = tab.url,
                filename = initName,
                userAgent = tab.webView?.settings?.userAgentString.orEmpty(),
                extraHeaders = emptyMap()
            )
        }

        sheet.setContentView(sb.root)
        sheet.show()
    }

    private fun showEpisodesSheet() {
        val tab = tabManager.getActiveTab() ?: return
        val eps = tab.detectedEpisodes.toList()
        if (eps.isEmpty()) return

        val labels = eps.map { "Ep ${it.epNum}: ${it.filename}" }.toTypedArray()
        MaterialAlertDialogBuilder(requireContext())
            .setTitle("${getString(R.string.brw_episodes_title)} (${eps.size})")
            .setItems(labels) { _, idx ->
                val ep = eps[idx]
                openDownloadConfirmationFromBrowser(
                    tab = tab,
                    targetUrl = ep.url,
                    filename = ep.filename,
                    userAgent = tab.webView?.settings?.userAgentString.orEmpty(),
                    extraHeaders = emptyMap()
                )
            }
            .setPositiveButton(R.string.brw_download_all_ep) { _, _ ->
                pendingBatchEpisodes = eps
                val cookiesFile = WebViewCookieBridge.exportCookiesToFile(requireContext(), tab.url, tab.url)
                DownloadConfirmBottomSheet.newInstance(
                    url = tab.url,
                    referer = tab.url,
                    filename = tab.seriesTitle.ifBlank { "Series Batch" },
                    isBatchSetup = true,
                    cookiesFilePath = cookiesFile?.absolutePath.orEmpty(),
                    userAgent = tab.webView?.settings?.userAgentString.orEmpty()
                ).show(childFragmentManager, "BatchSetupConfirm")
            }
            .setNegativeButton(R.string.btn_close, null)
            .show()
    }

    private fun openDownloadConfirmationFromBrowser(
        tab: BrowserTabState,
        targetUrl: String,
        filename: String,
        userAgent: String,
        extraHeaders: Map<String, String>,
        refererOverride: String = ""
    ) {
        val ref = refererOverride.ifBlank { tab.url }
        val cookiesFile = if (!tab.isIncognito) {
            WebViewCookieBridge.exportCookiesToFile(requireContext(), targetUrl, ref)
        } else null

        DownloadConfirmBottomSheet.newInstance(
            url = targetUrl,
            referer = ref,
            filename = filename,
            isBatchSetup = false,
            cookiesFilePath = cookiesFile?.absolutePath.orEmpty(),
            userAgent = userAgent,
            extraHeaders = extraHeaders
        ).show(childFragmentManager, "BrowserDownloadConfirm")
    }

    private fun showBookmarksDialog() {
        val dialog = BottomSheetDialog(requireContext())
        val db = DialogBookmarksHistoryBinding.inflate(layoutInflater)
        db.etHistSearch.visibility = View.GONE
        db.btnHistClearAll.visibility = View.GONE

        val list = viewModel.bookmarks.value
        val adapter = ArrayAdapter(
            requireContext(),
            android.R.layout.simple_list_item_1,
            list.map { "${it.title}\n${it.url}" }
        )
        db.lvBookmarksOrHistory.adapter = adapter
        db.lvBookmarksOrHistory.setOnItemClickListener { _, _, pos, _ ->
            navigateInput(list[pos].url)
            dialog.dismiss()
        }
        db.lvBookmarksOrHistory.setOnItemLongClickListener { _, _, pos, _ ->
            viewModel.deleteBookmark(list[pos].id)
            dialog.dismiss()
            true
        }
        dialog.setContentView(db.root)
        dialog.show()
    }

    private fun showHistoryDialog() {
        val dialog = BottomSheetDialog(requireContext())
        val db = DialogBookmarksHistoryBinding.inflate(layoutInflater)

        var currentItems = viewModel.browsingHistory.value
        val refreshList: (String) -> Unit = { q ->
            viewLifecycleOwner.lifecycleScope.launch {
                currentItems = if (q.isBlank()) {
                    viewModel.browsingHistory.value
                } else {
                    viewModel.repository.searchBrowsingHistory(q)
                }
                db.lvBookmarksOrHistory.adapter = ArrayAdapter(
                    requireContext(),
                    android.R.layout.simple_list_item_1,
                    currentItems.map { "${it.title}\n${it.url}" }
                )
            }
        }
        refreshList("")

        db.etHistSearch.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) = Unit
            override fun afterTextChanged(s: Editable?) {
                refreshList(s?.toString().orEmpty())
            }
        })
        db.btnHistClearAll.setOnClickListener {
            viewModel.clearBrowsingHistory()
            dialog.dismiss()
        }
        db.lvBookmarksOrHistory.setOnItemClickListener { _, _, pos, _ ->
            if (pos in currentItems.indices) {
                navigateInput(currentItems[pos].url)
                dialog.dismiss()
            }
        }
        db.lvBookmarksOrHistory.setOnItemLongClickListener { _, _, pos, _ ->
            if (pos in currentItems.indices) {
                viewModel.deleteBrowsingHistory(currentItems[pos].id)
                refreshList(db.etHistSearch.text?.toString().orEmpty())
            }
            true
        }

        dialog.setContentView(db.root)
        dialog.show()
    }

    private fun hideKeyboard(view: View) {
        val imm = requireContext().getSystemService(Context.INPUT_METHOD_SERVICE) as? InputMethodManager
        imm?.hideSoftInputFromWindow(view.windowToken, 0)
    }

    private fun persistSession() {
        runCatching {
            val tabs = tabManager.getTabs().filter { !it.isIncognito }
            if (tabs.isEmpty()) return
            val activeId = tabManager.activeTabId
            val activeIndex = tabs.indexOfFirst { it.id == activeId }.coerceAtLeast(0)
            val snaps = tabs.map { t ->
                BrowserTabSnapshot(
                    url = t.url,
                    title = t.title,
                    incognito = t.isIncognito
                )
            }
            BrowserSessionStore.save(requireContext(), activeIndex, snaps)
        }
    }

    override fun onPause() {
        super.onPause()
        CookieManager.getInstance().flush()
        val tab = tabManager.getActiveTab()
        if (tab != null && !tab.backgroundPlay) {
            tab.webView?.onPause()
        }
        persistSession()
    }

    override fun onStop() {
        super.onStop()
        CookieManager.getInstance().flush()
        persistSession()
    }

    override fun onResume() {
        super.onResume()
        tabManager.getActiveTab()?.webView?.onResume()
    }

    override fun onDestroyView() {
        binding.webViewHost.removeAllViews()
        _binding = null
        super.onDestroyView()
    }

    override fun onDestroy() {
        tabManager.destroyAll()
        super.onDestroy()
    }

    inner class WdbJsBridge(private val tab: BrowserTabState) {
        @JavascriptInterface
        fun onMediaDetected(jsonPayload: String) {
            runCatching {
                val obj = JsonParser.parseString(jsonPayload).asJsonObject
                val mediaUrl = obj.get("url")?.asString.orEmpty()
                if (!mediaUrl.startsWith("http://") && !mediaUrl.startsWith("https://")) return
                val low = mediaUrl.lowercase()
                if (low.contains("googlevideo.com") && low.contains("videoplayback") && tab.youtubeMedia.canonicalUrl != null) return
                val referer = obj.get("referer")?.asString ?: tab.url
                val title = obj.get("title")?.asString ?: tab.title
                val kind = obj.get("kind")?.asString ?: detectMediaKind(mediaUrl)
                val clean = MediaTitleSanitizer.clean(title, mediaUrl)
                val item = CapturedMediaItem(
                    url = mediaUrl,
                    referer = referer,
                    title = title,
                    kind = kind,
                    headers = mapOf("Referer" to referer),
                    suggestedTitle = clean,
                    streamType = kind.uppercase(),
                    variantLabel = if (mediaUrl.lowercase().contains("master")) "Master" else MediaTitleSanitizer.filenameFromUrl(mediaUrl)
                )
                val isNew = !tab.capturedMedia.containsKey(mediaUrl)
                tab.youtubeMedia.registerNetworkMedia(item)
                if (isNew && tab.capturedMedia.containsKey(mediaUrl)) {
                    activity?.runOnUiThread {
                        if (_binding != null && tabManager.getActiveTab()?.id == tab.id) {
                            updateSnifferPills(tab)
                        }
                    }
                }
            }
        }

        @JavascriptInterface
        fun onYouTubeVideo(jsonPayload: String) {
            runCatching {
                val obj = JsonParser.parseString(jsonPayload).asJsonObject
                val videoId = obj.get("videoId")?.asString.orEmpty()
                if (videoId.isBlank()) return
                val pageUrl = obj.get("pageUrl")?.asString ?: tab.url
                val title = obj.get("title")?.asString
                activity?.runOnUiThread {
                    syncYouTubeCanonicalMedia(tab, pageUrl, title)
                    if (!title.isNullOrBlank()) {
                        tab.youtubeMedia.updateTitle(title)
                    }
                    if (_binding != null && tabManager.getActiveTab()?.id == tab.id) {
                        updateSnifferPills(tab)
                    }
                }
            }
        }

        @JavascriptInterface
        fun onEpisodesDetected(jsonPayload: String) {
            runCatching {
                val obj = JsonParser.parseString(jsonPayload).asJsonObject
                val epsArr = obj.getAsJsonArray("episodes") ?: return
                val parsed = mutableListOf<DetectedEpisodeItem>()
                for (elem in epsArr) {
                    if (!elem.isJsonObject) continue
                    val eo = elem.asJsonObject
                    val num = eo.get("epNum")?.asInt ?: continue
                    val u = eo.get("url")?.asString.orEmpty()
                    val fn = eo.get("filename")?.asString.orEmpty()
                    if (u.isNotEmpty()) parsed += DetectedEpisodeItem(num, u, fn)
                }
                tab.seriesTitle = obj.get("judulSerial")?.asString.orEmpty()
                tab.detectedEpisodes.clear()
                tab.detectedEpisodes.addAll(parsed)
                activity?.runOnUiThread {
                    if (_binding != null && tabManager.getActiveTab()?.id == tab.id) {
                        updateSnifferPills(tab)
                    }
                }
            }
        }
    }

    private class TabGridAdapter(
        private var activeId: Int,
        private val onSelect: (BrowserTabState) -> Unit,
        private val onClose: (BrowserTabState) -> Unit
    ) : RecyclerView.Adapter<TabGridAdapter.VH>() {

        private var items: List<BrowserTabState> = emptyList()

        fun update(newItems: List<BrowserTabState>, newActiveId: Int) {
            items = newItems
            activeId = newActiveId
            notifyDataSetChanged()
        }

        class VH(val b: ItemBrowserTabBinding) : RecyclerView.ViewHolder(b.root)

        override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
            val b = ItemBrowserTabBinding.inflate(LayoutInflater.from(parent.context), parent, false)
            return VH(b)
        }

        override fun onBindViewHolder(holder: VH, position: Int) {
            val tab = items[position]
            val prefix = if (tab.isIncognito) "🕵️ " else ""
            holder.b.tvTabTitle.text = "$prefix${tab.title}"
            holder.b.tvTabUrl.text = tab.url
            if (tab.thumbnail != null && tab.thumbnail?.isRecycled == false) {
                holder.b.ivTabThumb.setImageBitmap(tab.thumbnail)
            } else {
                holder.b.ivTabThumb.setImageDrawable(null)
            }
            holder.b.cardTab.strokeWidth = if (tab.id == activeId) 4 else 1
            holder.b.root.setOnClickListener { onSelect(tab) }
            holder.b.btnCloseTab.setOnClickListener { onClose(tab) }
        }

        override fun getItemCount(): Int = items.size
    }

    companion object {
        private val MEDIA_HINTS = listOf(
            ".m3u8", ".mpd", ".mp4", ".ts", ".m4s", "master.txt",
            "tiktok.com/video/tos", "tiktokcdn", "byteoversea", "ibytedtos", "mime_type=video_"
        )

        fun isMediaUrl(url: String): Boolean {
            val low = url.lowercase()
            return MEDIA_HINTS.any { low.contains(it) }
        }

        fun detectMediaKind(url: String): String {
            val low = url.lowercase()
            return when {
                low.contains(".m3u8") || low.contains("master.txt") -> "hls"
                low.contains(".mpd") -> "dash"
                low.contains("tiktok") || low.contains("mime_type=video_") -> "mp4"
                low.contains(".mp4") -> "mp4"
                low.contains(".ts") -> "ts"
                else -> "stream"
            }
        }
    }
}
