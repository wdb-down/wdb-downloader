const DEFAULT_EXTS = 'm3u8, mp4, mkv, webm, ts, mp3, m4a, flac, wav, zip, rar, 7z, iso, pdf, exe, apk, tar, gz, epub';
let recentDownloads = new Set();
let canceledIds = new Set(); // Perekam ID unduhan yang sudah dibatalkan

// Cache ringan browser_hint (diisi oleh content script / storage) agar service worker
// MV3 tetap mengenali Brave secara akurat tanpa membaca cookie mentah.
let _cachedBrowserHint = "";
try {
    chrome.storage.local.get("wdb_browser_hint", (res) => {
        void chrome.runtime.lastError;
        if (res && typeof res.wdb_browser_hint === "string" && res.wdb_browser_hint) {
            _cachedBrowserHint = res.wdb_browser_hint;
        }
    });
} catch (e) {}

function _deteksiBrowserHintFallback() {
    try {
        const uaData = navigator.userAgentData;
        const brands = (uaData && Array.isArray(uaData.brands)) ? uaData.brands.map(b => b.brand).join(" ") : "";
        const ua = navigator.userAgent || "";
        const low = (brands + " " + ua).toLowerCase();
        if (low.includes("brave")) return "brave";
        if (low.includes("firefox")) return "firefox";
        if (low.includes("edg") || low.includes("edge")) return "edge";
        if (low.includes("opr") || low.includes("opera")) return "opera";
        if (low.includes("vivaldi")) return "vivaldi";
        if (low.includes("chromium")) return "chromium";
        return "chrome";
    } catch (e) {
        return "chrome";
    }
}

function _browserHint() {
    if (_cachedBrowserHint) return _cachedBrowserHint;
    return _deteksiBrowserHintFallback();
}

const _CF_COOKIE_NAMES = ["cf_clearance", "__cf_bm", "cf_chl_2", "cf_chl_prog", "cf_chl_rc_ni"];
const _SESSION_COOKIE_NAMES = ["sessionid", "c_user", "xs", "auth_token", "ct0", "sessdata", "bili_jct", "sid", "ssid", "hsid", "login_info", "phpsessid", "jsessionid", "connect.sid", "ds_user_id", "_twitter_sess", "li_at", "patreon_session"];

function _ambilCookiesPromise(urlAmbil) {
    return new Promise((resolve) => {
        try {
            if (!chrome.cookies || typeof chrome.cookies.getAll !== "function" || !urlAmbil) {
                resolve([]);
                return;
            }
            let selesai = false;
            const finish = (cookies) => {
                if (selesai) return;
                selesai = true;
                resolve(Array.isArray(cookies) ? cookies : []);
            };
            try {
                const ret = chrome.cookies.getAll({ url: urlAmbil }, (cookies) => {
                    void chrome.runtime.lastError;
                    finish(cookies);
                });
                if (ret && typeof ret.then === "function") {
                    ret.then(finish, () => finish([]));
                }
            } catch (e) {
                finish([]);
            }
            // Batas keras agar pembacaan DB cookie tidak menahan pengiriman ke WDB.
            setTimeout(() => finish([]), 75);
        } catch (e) {
            resolve([]);
        }
    });
}

function detectCookieHints(url, tabUrl) {
    const result = { has_cf_cookie: false, has_session_cookie: false };
    const urls = [];
    if (url) urls.push(url);
    if (tabUrl && tabUrl !== url) {
        try {
            if (!url || new URL(tabUrl).host !== new URL(url).host) urls.push(tabUrl);
        } catch (e) {
            urls.push(tabUrl);
        }
    }
    if (urls.length === 0) return Promise.resolve(result);

    const kerja = Promise.all(urls.map((u) => _ambilCookiesPromise(u))).then((semuaCookies) => {
        for (const cookies of semuaCookies) {
            if (!Array.isArray(cookies)) continue;
            for (const c of cookies) {
                if (!c || !c.name) continue;
                const n = String(c.name).toLowerCase();
                if (_CF_COOKIE_NAMES.indexOf(n) !== -1) result.has_cf_cookie = true;
                if (_SESSION_COOKIE_NAMES.indexOf(n) !== -1) result.has_session_cookie = true;
            }
        }
        return result;
    }).catch(() => result);

    // Hard timeout 80 ms; fallback aman ke false jika browser sedang sibuk.
    const batas = new Promise((resolve) => {
        setTimeout(() => resolve(result), 80);
    });
    return Promise.race([kerja, batas]);
}

// ============================================================
// KOMPATIBILITAS CHROME / EDGE / BRAVE / FIREFOX
// Firefox MV3 memakai gaya callback dan tidak mengembalikan Promise
// dari chrome.*, jadi semua pemanggilan API di bawah memakai callback
// eksplisit agar aman di kedua browser.
// ============================================================
function _ambilStateSesi(keys) {
    return new Promise((resolve) => {
        try {
            const ret = chrome.storage.session.get(keys, (hasil) => {
                void chrome.runtime.lastError;
                resolve(hasil || {});
            });
            if (ret && typeof ret.then === "function") {
                ret.then((v) => resolve(v || {}), () => resolve({}));
            }
        } catch (e) {
            resolve({});
        }
    });
}

// Jangan blokir 5 detik saat service worker MV3 sekadar bangun dari tidur;
// hanya aktifkan window startup ketika browser benar-benar baru diluncurkan (onStartup)
let isBrowserStarting = false;
let _startupResetTimer = null;

function _tandaiBrowserBaruMulai() {
    isBrowserStarting = true;
    if (_startupResetTimer) clearTimeout(_startupResetTimer);
    if (chrome.storage && chrome.storage.session) {
        chrome.storage.session.set({ wdb_boot_ts: Date.now() }, () => { void chrome.runtime.lastError; });
    }
    _startupResetTimer = setTimeout(() => {
        isBrowserStarting = false;
        _startupResetTimer = null;
    }, 5000);
}

let tabCapturedMedia = {};
let tabManifestMemory = {}; // Menyimpan base URL manifest terakhir per tab
const capturedRequestHeaders = new Map();
const MAX_CAPTURED_HEADERS = 400;

let _sessionSaveTimer = null;

function _jadwalkanSimpanSessionState() {
    if (!(chrome.storage && chrome.storage.session)) return;
    if (_sessionSaveTimer) clearTimeout(_sessionSaveTimer);
    _sessionSaveTimer = setTimeout(() => {
        _sessionSaveTimer = null;
        try {
            const mediaHeadersObj = {};
            const wantedUrls = new Set();
            for (const tid of Object.keys(tabCapturedMedia)) {
                const list = tabCapturedMedia[tid];
                if (!Array.isArray(list)) continue;
                for (const item of list) {
                    if (item && item.url) wantedUrls.add(item.url);
                }
            }
            for (const u of wantedUrls) {
                const h = capturedRequestHeaders.get(u);
                if (h && Object.keys(h).length > 0) mediaHeadersObj[u] = h;
            }
            // Simpan juga maksimal 40 request header terbaru agar intercept unduhan file aman setelah worker bangun
            const recentEntries = Array.from(capturedRequestHeaders.entries()).slice(-40);
            for (const [u, h] of recentEntries) {
                if (!mediaHeadersObj[u] && h && Object.keys(h).length > 0) {
                    mediaHeadersObj[u] = h;
                }
            }
            chrome.storage.session.set({
                wdb_tab_media: tabCapturedMedia,
                wdb_tab_manifest: tabManifestMemory,
                wdb_req_headers: mediaHeadersObj
            }, () => { void chrome.runtime.lastError; });
        } catch (e) {}
    }, 250);
}

const sessionReadyPromise = (async () => {
    if (!(chrome.storage && chrome.storage.session)) return;
    try {
        const res = await _ambilStateSesi([
            "wdb_boot_ts", "wdb_tab_media", "wdb_tab_manifest", "wdb_req_headers"
        ]);
        if (typeof res.wdb_boot_ts === "number") {
            const sisa = 5000 - (Date.now() - res.wdb_boot_ts);
            if (sisa > 0 && sisa <= 5000) {
                isBrowserStarting = true;
                if (_startupResetTimer) clearTimeout(_startupResetTimer);
                _startupResetTimer = setTimeout(() => {
                    isBrowserStarting = false;
                    _startupResetTimer = null;
                }, sisa);
            }
        }
        if (res.wdb_tab_media && typeof res.wdb_tab_media === "object") {
            for (const [tid, arr] of Object.entries(res.wdb_tab_media)) {
                if (!Array.isArray(arr)) continue;
                if (!tabCapturedMedia[tid]) {
                    tabCapturedMedia[tid] = arr;
                } else {
                    const existing = new Set(tabCapturedMedia[tid].map(x => x && x.url));
                    for (const item of arr) {
                        if (item && item.url && !existing.has(item.url)) {
                            tabCapturedMedia[tid].push(item);
                            existing.add(item.url);
                        }
                    }
                    if (tabCapturedMedia[tid].length > 50) tabCapturedMedia[tid].length = 50;
                }
            }
        }
        if (res.wdb_tab_manifest && typeof res.wdb_tab_manifest === "object") {
            for (const [tid, base] of Object.entries(res.wdb_tab_manifest)) {
                if (!tabManifestMemory[tid]) tabManifestMemory[tid] = base;
            }
        }
        if (res.wdb_req_headers && typeof res.wdb_req_headers === "object") {
            for (const [u, h] of Object.entries(res.wdb_req_headers)) {
                if (!capturedRequestHeaders.has(u) && h && typeof h === "object") {
                    capturedRequestHeaders.set(u, h);
                }
            }
        }
    } catch (e) {}
})();

function _simpanHeaderRequest(url, headersArr) {
    if (!url || !Array.isArray(headersArr) || headersArr.length === 0) return;
    const keep = {};
    for (let h of headersArr) {
        if (!h || !h.name || h.value === undefined) continue;
        const nLow = h.name.toLowerCase();
        if (
            nLow === "referer" || nLow === "origin" || nLow === "cookie" ||
            nLow === "user-agent" || nLow === "authorization" ||
            nLow.startsWith("x-")
        ) {
            keep[h.name] = h.value;
        }
    }
    if (Object.keys(keep).length === 0) return;
    if (capturedRequestHeaders.has(url)) capturedRequestHeaders.delete(url);
    capturedRequestHeaders.set(url, keep);
    if (capturedRequestHeaders.size > MAX_CAPTURED_HEADERS) {
        const firstKey = capturedRequestHeaders.keys().next().value;
        if (firstKey) capturedRequestHeaders.delete(firstKey);
    }
}

function _ambilRefererAsli(url, fallbackRef = "") {
    const hdrs = capturedRequestHeaders.get(url);
    if (hdrs) {
        for (let k of Object.keys(hdrs)) {
            if (k.toLowerCase() === "referer" && hdrs[k]) return hdrs[k];
        }
    }
    return fallbackRef;
}

(function _pasangPerekamHeader() {
    const fn = (details) => {
        if (isBrowserStarting || details.tabId < 0) return;
        if (details.requestHeaders) {
            _simpanHeaderRequest(details.url, details.requestHeaders);
        }
    };
    try {
        chrome.webRequest.onBeforeSendHeaders.addListener(
            fn,
            { urls: ["<all_urls>"] },
            ["requestHeaders", "extraHeaders"]
        );
    } catch (e) {
        chrome.webRequest.onBeforeSendHeaders.addListener(
            fn,
            { urls: ["<all_urls>"] },
            ["requestHeaders"]
        );
    }
})();

function buatMenuKonteksWDB() {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: "wdb-download-link",
      title: "⬇️ Download link dengan WDB Manager",
      contexts: ["link", "video", "audio"]
    });
    chrome.contextMenus.create({
      id: "wdb-batch-link",
      title: "📥 Tambah ke Antrean Batch WDB",
      contexts: ["link", "video", "audio"]
    });
    chrome.contextMenus.create({
      id: "wdb-batch-selection",
      title: "📋 Kirim Semua Link di Teks Terblok ke Batch WDB",
      contexts: ["selection"]
    });
  });
}

chrome.runtime.onInstalled.addListener(() => {
  buatMenuKonteksWDB();
  if (chrome.storage && chrome.storage.session) {
    chrome.storage.session.set({ wdb_boot_ts: Date.now() - 10000 }, () => { void chrome.runtime.lastError; });
  }
});
chrome.runtime.onStartup.addListener(() => {
  _tandaiBrowserBaruMulai();
  buatMenuKonteksWDB();
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  const targetLink = info.linkUrl || info.srcUrl;
  const refUrl = tab ? (tab.url || "") : "";
  if (info.menuItemId === "wdb-download-link" && targetLink) {
    kirimKeWDB(targetLink, refUrl);
  } else if (info.menuItemId === "wdb-batch-link" && targetLink) {
    kirimKeWDB(targetLink, refUrl, "[WDB_BATCH]");
  } else if (info.menuItemId === "wdb-batch-selection" && tab && tab.id >= 0) {
    chrome.tabs.sendMessage(tab.id, { aksi: "ambil_link_terblok" }, { frameId: 0 }, () => { void chrome.runtime.lastError; });
  }
});

function _adalahUrlVirtualPlayer(rawUrl) {
  const u = (rawUrl || "").toLowerCase();
  return u.includes("#mp4/r2/") || (u.includes("storage.googleapis.com/mediastorage/") && u.includes("maxchunksize="));
}

async function kirimKeWDB(url, referer = "", filename = "", headers = null) {
  const effHeaders = (headers && typeof headers === "object" && Object.keys(headers).length > 0)
    ? headers
    : (capturedRequestHeaders.get(url) || {});
  const cookieHints = await detectCookieHints(url, referer);
  const hints = {
    browser_hint: _browserHint(),
    has_cf_cookie: cookieHints.has_cf_cookie,
    has_session_cookie: cookieHints.has_session_cookie
  };
  fetch("http://127.0.0.1:6868/download", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      url: url,
      referer: referer || "",
      filename: filename || "",
      headers: effHeaders,
      hints: hints
    })
  }).catch(() => console.log("WDB belum berjalan"));
}

function kirimDaftarBatchKeWDB(items) {
  if (!Array.isArray(items) || items.length === 0) return;
  items.forEach((it, idx) => {
    if (!it || !it.url) return;
    setTimeout(() => {
      const fnClean = (it.filename || "").replace(/^\[WDB_BATCH\]/, "");
      kirimKeWDB(it.url, it.referer || "", "[WDB_BATCH]" + fnClean, it.headers || null);
    }, idx * 180);
  });
}

function simpanMediaTab(tabId, entry) {
  if (tabId < 0 || !entry || !entry.url) return;
  if (!tabCapturedMedia[tabId]) tabCapturedMedia[tabId] = [];
  const arr = tabCapturedMedia[tabId];
  const existIdx = arr.findIndex(x => x.url === entry.url);
  if (existIdx >= 0) {
    arr[existIdx] = entry;
  } else {
    arr.unshift(entry);
    if (arr.length > 50) arr.pop();
  }
  _jadwalkanSimpanSessionState();
}

// =======================================================
// MESIN AUTO-HARVESTER SEMUA EPISODE (1 TAB LATAR BELAKANG)
// =======================================================
const BATCH_BLANK_FLUSH_MS = 2200;         // Flush 2.2 detik agar koneksi media episode lama mati total (TikTok sering buffering panjang)
const BATCH_PLAY_HOLD_MS = 10000;          // Batas tunggu verifikasi <video> sebelum fallback ke kandidat jaringan
const BATCH_DIRECT_HOLD_MS = 800;          // Jeda singkat setelah URL langsung dari <video> aktif terverifikasi
const BATCH_BLOB_HOLD_MS = 1800;           // Jeda singkat setelah mode blob/MSE terverifikasi
const BATCH_DELAY_ANTAR_EPISODE_MS = 3000; // Jeda setelah link dikirim ke WDB sebelum lanjut episode berikutnya
const BATCH_DELAY_AUTOPLAY_MS = 1000;      // Jeda setelah halaman selesai muat sebelum verifikasi DOM
const BATCH_TIMEOUT_EPISODE_MS = 90000;    // Batas tunggu maksimal per episode (90 detik)
const MIN_SOSMED_VIDEO_BYTES = 500 * 1024; // Minimal 500 KB agar file mini / init / probe ditolak

let batchState = {
    active: false,
    sourceTabId: null,
    workerTabId: null,
    workerTabCurrentUrl: "",
    queue: [],
    index: 0,
    successCount: 0,
    episodeCaptured: false,
    isFlushingBlank: false,
    pageLoadingSeen: false,
    pageCompleteSeen: false,
    blobNotified: false,
    navStartedAt: 0,
    pendingCandidate: null,
    pageHint: null,
    lastCapturedKey: "",
    reqSeqCounter: 0,
    reqOrderMap: new Map(),
    candidates: new Map(),
    capturedKeys: new Set(),
    timer: null,
    holdTimer: null,
    nextTimer: null,
    autoplayTimer: null,
    retryNavTimer: null
};

function _bersihkanSemuaTimerBatch() {
    for (let k of ["timer", "holdTimer", "nextTimer", "autoplayTimer", "retryNavTimer"]) {
        if (batchState[k]) {
            clearTimeout(batchState[k]);
            batchState[k] = null;
        }
    }
    batchState.pageHint = null;
}

function _urlTabCocokEpisode(tabUrl, epUrl) {
    if (!tabUrl || !epUrl || tabUrl.startsWith("about:")) return false;
    let mEp = epUrl.match(/\/shortdrama\/episode\/(\d+)\/(\d+)/i);
    if (mEp) {
        let mTab = tabUrl.match(/\/shortdrama\/episode\/(\d+)\/(\d+)/i);
        return !!(mTab && mTab[1] === mEp[1] && mTab[2] === mEp[2]);
    }
    return tabUrl.startsWith("http://") || tabUrl.startsWith("https://");
}

function _kunciUnikStreamBg(rawUrl) {
    try {
        let u = new URL(rawUrl);
        let p = u.pathname.replace(/\/+$/, "");
        let mTos = p.match(/(\/video\/tos\/.+)$/i);
        if (mTos) {
            p = mTos[1];
        }
        let vid = u.searchParams.get("video_id") || u.searchParams.get("vid") || u.searchParams.get("item_id") || u.searchParams.get("file_id") || "";
        return p + (vid ? ("#" + vid) : "");
    } catch (e) {
        return (rawUrl || "").split('?')[0];
    }
}

function _semuaKunciStreamBg(rawUrl, extraVid = "") {
    let keys = [];
    if (rawUrl) {
        try {
            let u = new URL(rawUrl);
            let p = u.pathname.replace(/\/+$/, "");
            let mTos = p.match(/(\/video\/tos\/.+)$/i);
            if (mTos) p = mTos[1];
            if (p) keys.push("p:" + p.toLowerCase());

            for (let param of ["video_id", "vid", "item_id", "aweme_id"]) {
                let val = u.searchParams.get(param);
                if (val && val.length >= 6) keys.push("v:" + val.toLowerCase());
            }
        } catch (e) {
            let base = String(rawUrl).split('?')[0].toLowerCase();
            if (base) keys.push("p:" + base);
        }
    }
    if (extraVid && String(extraVid).length >= 6) {
        keys.push("v:" + String(extraVid).toLowerCase());
    }
    return keys;
}

function _sudahTertangkapBatch(rawUrl, extraVid = "") {
    let keys = _semuaKunciStreamBg(rawUrl, extraVid);
    return keys.some(k => batchState.capturedKeys.has(k));
}

function _tandaiTertangkapBatch(rawUrl, extraVid = "") {
    let keys = _semuaKunciStreamBg(rawUrl, extraVid);
    for (let k of keys) batchState.capturedKeys.add(k);
}

function _kirimStatusBatchKeTabAsal(teks, selesai = false) {
    if (!batchState.sourceTabId) return;
    chrome.tabs.sendMessage(batchState.sourceTabId, {
        aksi: "xdm_batch_status",
        teks: teks,
        selesai: selesai,
        active: batchState.active
    }, { frameId: 0 }, () => { void chrome.runtime.lastError; });
}

function _hentikanBatchEpisode(pesanAkhir = "") {
    _bersihkanSemuaTimerBatch();
    let wTab = batchState.workerTabId;
    batchState.active = false;
    batchState.workerTabId = null;
    batchState.episodeCaptured = false;
    batchState.isFlushingBlank = false;
    batchState.pageLoadingSeen = false;
    batchState.pageCompleteSeen = false;
    batchState.blobNotified = false;
    batchState.pendingCandidate = null;
    batchState.candidates.clear();
    batchState.queue = [];
    batchState.capturedKeys.clear();

    if (wTab) {
        chrome.tabs.remove(wTab, () => { void chrome.runtime.lastError; });
    }
    if (pesanAkhir) {
        _kirimStatusBatchKeTabAsal(pesanAkhir, true);
    }
    batchState.sourceTabId = null;
}

function _jadwalkanPengamanEpisode(tabId, idxSaatIni, ep) {
    // 1. Timeout pengaman per episode
    batchState.timer = setTimeout(() => {
        if (!batchState.active || batchState.episodeCaptured || batchState.index !== idxSaatIni) return;
        _finalisasiEpisodeBatch(true);
    }, BATCH_TIMEOUT_EPISODE_MS);

    // 2. Pengaman anti-blank: cek setelah 1.8 detik, jika tab masih nyangkut di about:blank paksa muat ulang ep.url
    batchState.retryNavTimer = setTimeout(() => {
        if (!batchState.active || batchState.isFlushingBlank || batchState.workerTabId !== tabId || batchState.index !== idxSaatIni) return;
        chrome.tabs.get(tabId, (t) => {
            if (chrome.runtime.lastError || !t) return;
            let uNow = t.url || t.pendingUrl || "";
            if (!uNow || uNow.startsWith("about:")) {
                chrome.tabs.update(tabId, { url: ep.url }, () => { void chrome.runtime.lastError; });
            }
        });
    }, 1800);

    // 3. Fallback pancing autoplay jika status "complete" telat/tidak pernah muncul
    batchState.autoplayTimer = setTimeout(() => {
        if (!batchState.active || batchState.isFlushingBlank || batchState.episodeCaptured || batchState.workerTabId !== tabId || batchState.index !== idxSaatIni) return;
        batchState.pageLoadingSeen = true;
        chrome.tabs.sendMessage(tabId, {
            aksi: "xdm_batch_autoplay",
            batchIndex: idxSaatIni,
            expectedUrl: ep.url
        }, () => { void chrome.runtime.lastError; });
    }, 4500);
}

function _muatEpisodeSaatIniDiWorker() {
    if (!batchState.active || !batchState.workerTabId) return;
    let idxSaatIni = batchState.index;
    let ep = batchState.queue[idxSaatIni];
    if (!ep) {
        let totalOk = batchState.successCount;
        let totalAll = batchState.queue.length;
        _hentikanBatchEpisode(`✅ ${totalOk}/${totalAll} Ep!`);
        return;
    }

    _bersihkanSemuaTimerBatch();
    batchState.isFlushingBlank = false;
    batchState.episodeCaptured = false;
    batchState.workerTabCurrentUrl = "";
    batchState.pageLoadingSeen = true;
    batchState.pageCompleteSeen = false;
    batchState.blobNotified = false;
    batchState.pendingCandidate = null;
    batchState.candidates.clear();
    batchState.reqOrderMap.clear();
    batchState.reqSeqCounter = 0;
    batchState.navStartedAt = Date.now();
    delete tabManifestMemory[batchState.workerTabId];

    _kirimStatusBatchKeTabAsal(`⏳ ${idxSaatIni + 1}/${batchState.queue.length} (Ep ${ep.epNum})`);
    _jadwalkanPengamanEpisode(batchState.workerTabId, idxSaatIni, ep);

    chrome.tabs.update(batchState.workerTabId, { url: ep.url }, () => {
        if (chrome.runtime.lastError) _hentikanBatchEpisode("⚠️ Batch terhenti");
    });
}

function _lanjutEpisodeBatchBerikutnya() {
    if (!batchState.active) return;
    _bersihkanSemuaTimerBatch();

    if (batchState.index >= batchState.queue.length) {
        let totalOk = batchState.successCount;
        let totalAll = batchState.queue.length;
        _hentikanBatchEpisode(`✅ ${totalOk}/${totalAll} Ep!`);
        return;
    }

    let idxSaatIni = batchState.index;
    let ep = batchState.queue[idxSaatIni];
    batchState.episodeCaptured = false;
    batchState.pendingCandidate = null;
    batchState.candidates.clear();
    batchState.workerTabCurrentUrl = "";
    batchState.pageLoadingSeen = false;
    batchState.pageCompleteSeen = false;
    batchState.blobNotified = false;

    if (batchState.workerTabId) {
        // Antar-episode: flush singkat ke about:blank agar player lama mati bersih
        batchState.isFlushingBlank = true;
        _kirimStatusBatchKeTabAsal(`🔄 Reset -> Ep ${ep.epNum}...`);
        chrome.tabs.update(batchState.workerTabId, { url: "about:blank" }, () => {
            if (chrome.runtime.lastError) _hentikanBatchEpisode("⚠️ Batch terhenti");
        });
        batchState.nextTimer = setTimeout(() => {
            if (batchState.active && batchState.workerTabId) {
                _muatEpisodeSaatIniDiWorker();
            }
        }, BATCH_BLANK_FLUSH_MS);
    } else {
        // Episode 1: langsung buka ep.url tanpa lewat about:blank
        batchState.isFlushingBlank = false;
        batchState.navStartedAt = Date.now();
        _kirimStatusBatchKeTabAsal(`⏳ 1/${batchState.queue.length} (Ep ${ep.epNum})`);
        chrome.tabs.create({ url: ep.url, active: false }, (tab) => {
            if (chrome.runtime.lastError || !tab) {
                _hentikanBatchEpisode("⚠️ Gagal buka tab");
                return;
            }
            batchState.workerTabId = tab.id;
            batchState.pageLoadingSeen = true;
            chrome.tabs.update(tab.id, { muted: true }, () => { void chrome.runtime.lastError; });
            _jadwalkanPengamanEpisode(tab.id, idxSaatIni, ep);
        });
    }
}

function _cocokDenganHintHalaman(cand, hint) {
    if (!cand || !hint) return false;
    let urlLow = (cand.url || "").toLowerCase();
    let keyLow = (cand.key || "").toLowerCase();
    if (hint.tosPath && (keyLow.includes(hint.tosPath) || urlLow.includes(hint.tosPath))) {
        return true;
    }
    if (hint.videoId && urlLow.includes(hint.videoId.toLowerCase())) {
        return true;
    }
    return false;
}

function _pilihKandidatTerbaikDariJaringan(isEpTikTok) {
    let hint = batchState.pageHint;
    let semua = Array.from(batchState.candidates.values()).filter(c => !_sudahTertangkapBatch(c.url, c.videoId));

    // 1. Prioritas tertinggi: kecocokan eksak dari React props / API JSON (WAJIB belum pernah diunduh)
    if (hint) {
        let cocokHint = semua.find(c => _cocokDenganHintHalaman(c, hint));
        if (cocokHint) return cocokHint;
        if (hint.url && hint.url.startsWith("http") && !_sudahTertangkapBatch(hint.url, hint.videoId)) {
            return {
                url: hint.url,
                referer: "https://www.tiktok.com/",
                key: _kunciUnikStreamBg(hint.url),
                videoId: hint.videoId || "",
                fromDirectVideo: false
            };
        }
    }

    if (semua.length === 0) return null;

    if (isEpTikTok) {
        semua.sort((a, b) => {
            if (a.firstReqSeq !== b.firstReqSeq) return a.firstReqSeq - b.firstReqSeq;
            return a.firstSeenAt - b.firstSeenAt;
        });
        return semua[0];
    }

    semua.sort((a, b) => {
        if (a.isManifest !== b.isManifest) {
            return a.isManifest ? -1 : 1;
        }
        if (a.effectiveSize !== b.effectiveSize) {
            return b.effectiveSize - a.effectiveSize;
        }
        return a.firstReqSeq - b.firstReqSeq;
    });

    return semua[0];
}

function _finalisasiEpisodeBatch(forceNow = false) {
    if (!batchState.active || batchState.episodeCaptured) return;
    let ep = batchState.queue[batchState.index];
    if (!ep) return;

    let isEpTikTok = (ep.url || "").toLowerCase().includes("tiktok.com/shortdrama/");
    let cand = null;

    // Prioritas mutlak: URL langsung dari elemen <video> aktif (selama belum pernah diunduh)
    if (
        batchState.pendingCandidate &&
        batchState.pendingCandidate.fromDirectVideo &&
        !_sudahTertangkapBatch(batchState.pendingCandidate.url, batchState.pendingCandidate.videoId)
    ) {
        cand = batchState.pendingCandidate;
    } else if (
        (isEpTikTok && (batchState.pageHint || batchState.blobNotified || forceNow)) ||
        (!isEpTikTok && (batchState.blobNotified || forceNow))
    ) {
        cand = _pilihKandidatTerbaikDariJaringan(isEpTikTok);
    }

    // Pengaman akhir: tolak mutlak jika video ini sudah pernah dikirim ke WDB
    if (cand && _sudahTertangkapBatch(cand.url, cand.videoId)) {
        cand = null;
    }

    if (!cand) {
        if (forceNow) {
            batchState.index++;
            _lanjutEpisodeBatchBerikutnya();
        }
        return;
    }

    let extraVid = cand.videoId || (batchState.pageHint && _cocokDenganHintHalaman(cand, batchState.pageHint) ? batchState.pageHint.videoId : "");

    batchState.episodeCaptured = true;
    batchState.pendingCandidate = null;
    batchState.candidates.clear();
    batchState.reqOrderMap.clear();
    _bersihkanSemuaTimerBatch();

    batchState.lastCapturedKey = cand.key;
    _tandaiTertangkapBatch(cand.url, extraVid);
    batchState.successCount++;
    kirimKeWDB(cand.url, cand.referer || ep.url, "[WDB_BATCH]" + ep.filename);
    _kirimStatusBatchKeTabAsal(`✓ Ep ${ep.epNum} (${batchState.successCount}/${batchState.queue.length})`);

    batchState.index++;
    batchState.nextTimer = setTimeout(_lanjutEpisodeBatchBerikutnya, BATCH_DELAY_ANTAR_EPISODE_MS);
}

function _tangkapStreamEpisodeBatch(streamUrl, refererUrl, meta = {}) {
    if (!batchState.active || batchState.episodeCaptured || batchState.isFlushingBlank) return false;
    let ep = batchState.queue[batchState.index];
    if (!ep) return false;

    if (!meta.fromDirectVideo && !batchState.pageLoadingSeen) {
        return false;
    }

    // Verifikasi tambahan: pastikan tab worker saat ini ADA di URL episode yang sedang diproses.
    // Ini mencegah segmen episode lama yang telat datang ikut tertangkap sebagai episode baru.
    if (!meta.fromDirectVideo && batchState.workerTabCurrentUrl) {
        if (!_urlTabCocokEpisode(batchState.workerTabCurrentUrl, ep.url)) {
            return false;
        }
    }

    let isEpTikTok = (ep.url || "").toLowerCase().includes("tiktok.com/shortdrama/");
    if (isEpTikTok && !meta.fromDirectVideo && !meta.isManifest) {
        if (!meta.isTikTokStream) return false;
        if (meta.effectiveSize > 0 && meta.effectiveSize < MIN_SOSMED_VIDEO_BYTES) return false;
        if (meta.effectiveSize === 0 && !meta.isVideoContentType && !meta.fromCache) return false;
    }

    if (!isEpTikTok && !meta.fromDirectVideo && !meta.isManifest) {
        if (meta.effectiveSize > 0 && meta.effectiveSize < MIN_SOSMED_VIDEO_BYTES) return false;
    }

    // TOLAK MUTLAK video yang sudah pernah diunduh (baik dari direct <video> maupun webRequest)
    if (_sudahTertangkapBatch(streamUrl, meta.videoId)) {
        return false;
    }

    let sKey = _kunciUnikStreamBg(streamUrl);

    // KASUS 1: URL langsung dari elemen <video> yang aktif di layar
    if (meta.fromDirectVideo) {
        batchState.pendingCandidate = {
            url: streamUrl,
            referer: refererUrl || ep.url,
            key: sKey,
            videoId: meta.videoId || "",
            fromDirectVideo: true,
            isManifest: !!meta.isManifest,
            effectiveSize: meta.effectiveSize || 0
        };
        if (batchState.holdTimer) {
            clearTimeout(batchState.holdTimer);
            batchState.holdTimer = null;
        }
        _kirimStatusBatchKeTabAsal(`▶ Ep ${ep.epNum} (video aktif OK)`);
        batchState.holdTimer = setTimeout(() => _finalisasiEpisodeBatch(true), BATCH_DIRECT_HOLD_MS);
        return true;
    }

    // KASUS 2: Stream dari jaringan (webRequest)
    let now = Date.now();
    let reqSeq = batchState.reqOrderMap.has(sKey) ? batchState.reqOrderMap.get(sKey) : (++batchState.reqSeqCounter);
    let rangeEnd = meta.rangeEnd || 0;
    let prevMap = batchState.candidates.get(sKey);
    if (prevMap) {
        prevMap.url = streamUrl;
        prevMap.referer = refererUrl || prevMap.referer;
        prevMap.hitCount += 1;
        if (meta.fromCache) prevMap.fromCache = true;
        if (rangeEnd > prevMap.maxByteEnd) prevMap.maxByteEnd = rangeEnd;
        if ((meta.effectiveSize || 0) > prevMap.effectiveSize) prevMap.effectiveSize = meta.effectiveSize || 0;
        prevMap.lastSeenAt = now;
    } else {
        batchState.candidates.set(sKey, {
            url: streamUrl,
            referer: refererUrl || ep.url,
            key: sKey,
            videoId: meta.videoId || "",
            fromDirectVideo: false,
            isManifest: !!meta.isManifest,
            isTikTokStream: !!meta.isTikTokStream,
            fromCache: !!meta.fromCache,
            effectiveSize: meta.effectiveSize || 0,
            hitCount: 1,
            maxByteEnd: rangeEnd,
            firstReqSeq: reqSeq,
            firstSeenAt: now,
            lastSeenAt: now
        });
    }

    if (batchState.pendingCandidate && batchState.pendingCandidate.fromDirectVideo) {
        return true;
    }

    // Jika pageHint dari React/API sudah masuk & cocok (dan belum pernah diunduh), langsung kunci
    if (batchState.pageHint && _cocokDenganHintHalaman(batchState.candidates.get(sKey), batchState.pageHint)) {
        if (batchState.holdTimer) {
            clearTimeout(batchState.holdTimer);
            batchState.holdTimer = null;
        }
        _kirimStatusBatchKeTabAsal(`▶ Ep ${ep.epNum} (cocok API)`);
        batchState.holdTimer = setTimeout(() => _finalisasiEpisodeBatch(true), BATCH_DIRECT_HOLD_MS);
        return true;
    }

    if (isEpTikTok && !batchState.pageCompleteSeen) {
        return true;
    }

    if (!batchState.holdTimer) {
        let detik = Math.round(BATCH_PLAY_HOLD_MS / 1000);
        _kirimStatusBatchKeTabAsal(`▶ Ep ${ep.epNum} (tunggu putar ${detik}d)...`);
        batchState.holdTimer = setTimeout(() => _finalisasiEpisodeBatch(true), BATCH_PLAY_HOLD_MS);
    }
    return true;
}

chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
    if (request.aksi === "wdb_set_browser_hint") {
        if (request.hint && typeof request.hint === "string") {
            const h = request.hint.toLowerCase();
            _cachedBrowserHint = h;
            try { chrome.storage.local.set({ wdb_browser_hint: h }, () => { void chrome.runtime.lastError; }); } catch (e) {}
        }
        sendResponse({ ok: true });
        return true;
    }
    if (request.aksi === "kirim_ke_wdb") {
        sessionReadyPromise.then(() => {
            kirimKeWDB(request.url, request.referer, request.filename, request.headers || null);
        });
    } else if (request.aksi === "kirim_batch_ke_wdb") {
        sessionReadyPromise.then(() => {
            kirimDaftarBatchKeWDB(request.items || []);
        });
    } else if (request.aksi === "ambil_media_tab") {
        const tid = request.tabId;
        sessionReadyPromise.then(() => {
            sendResponse({ media: (tid !== undefined && tabCapturedMedia[tid]) ? tabCapturedMedia[tid] : [] });
        });
        return true;
    } else if (request.aksi === "xdm_manifest_dari_hook") {
        const tid = sender.tab ? sender.tab.id : -1;
        const url = request.url || "";
        const urlLower = url.toLowerCase();
        if (tid < 0 || !url.startsWith("http")) return;
        if (XDM_BLACKLIST.some(keyword => urlLower.includes(keyword))) return;

        let fallbackRef = request.referer || "";
        try { if (!fallbackRef) fallbackRef = new URL(url).origin + "/"; } catch (e) {}
        const realReferer = _ambilRefererAsli(url, fallbackRef);
        const filename = "Stream_" + Date.now() + ".mp4";

        tabManifestMemory[tid] = url.split('?')[0];

        if (batchState.active && tid === batchState.workerTabId) {
            _tangkapStreamEpisodeBatch(url, realReferer, {
                isManifest: true,
                effectiveSize: 0
            });
            return;
        }

        simpanMediaTab(tid, {
            url: url,
            filename: filename,
            referer: realReferer,
            isM3U8: true,
            headers: capturedRequestHeaders.get(url) || {}
        });

        chrome.tabs.sendMessage(tid, {
            aksi: "xdm_video_terdeteksi",
            url: url,
            filename: filename,
            referer: realReferer,
            isM3U8: true,
            isMaster: !!request.isMaster,
            isTikTokStream: false,
            isAudioOnly: false,
            contentLength: 0
        }, { frameId: 0 }, () => { void chrome.runtime.lastError; });
        return;
    } else if (request.aksi === "xdm_video_dari_iframe") {
        const tid = sender.tab ? sender.tab.id : -1;
        const url = request.url || "";
        const urlLower = url.toLowerCase();
        if (tid < 0 || !url.startsWith("http") || _adalahUrlVirtualPlayer(url)) return;
        if (XDM_BLACKLIST.some(keyword => urlLower.includes(keyword))) return;

        let fallbackRef = request.referer || "";
        try { if (!fallbackRef) fallbackRef = new URL(url).origin + "/"; } catch (e) {}
        const realReferer = _ambilRefererAsli(url, fallbackRef);
        const filename = "Media_" + Date.now() + ".mp4";

        simpanMediaTab(tid, {
            url: url,
            filename: filename,
            referer: realReferer,
            isM3U8: false,
            headers: capturedRequestHeaders.get(url) || {}
        });

        chrome.tabs.sendMessage(tid, {
            aksi: "xdm_video_terdeteksi",
            url: url,
            filename: filename,
            referer: realReferer,
            isM3U8: false,
            isTikTokStream: false,
            isAudioOnly: false,
            contentLength: 0
        }, { frameId: 0 }, () => { void chrome.runtime.lastError; });
        return;
    } else if (request.aksi === "minta_kandidat_media") {
        const tid = sender.tab ? sender.tab.id : -1;
        sessionReadyPromise.then(() => {
            const arr = tabCapturedMedia[tid] || [];
            if (arr.length > 0) {
                const best = arr[0];
                chrome.tabs.sendMessage(tid, {
                    aksi: "xdm_video_terdeteksi",
                    url: best.url,
                    filename: best.filename || "",
                    referer: best.referer || "",
                    isM3U8: !!best.isM3U8,
                    isAudioOnly: false,
                    contentLength: 0
                }, () => { void chrome.runtime.lastError; });
            }
            sendResponse({ media: arr });
        });
        return true;
    } else if (request.aksi === "mulai_batch_episode") {
        if (batchState.active) {
            _hentikanBatchEpisode("⏹ Batch dibatalkan");
            return;
        }
        if (!request.episodes || request.episodes.length === 0) return;
        batchState.active = true;
        batchState.sourceTabId = sender.tab ? sender.tab.id : null;
        batchState.workerTabId = null;
        batchState.workerTabCurrentUrl = "";
        batchState.queue = request.episodes;
        batchState.index = 0;
        batchState.successCount = 0;
        batchState.episodeCaptured = false;
        batchState.isFlushingBlank = false;
        batchState.pageLoadingSeen = false;
        batchState.pageCompleteSeen = false;
        batchState.blobNotified = false;
        batchState.pendingCandidate = null;
        batchState.pageHint = null;
        batchState.lastCapturedKey = "";
        batchState.reqSeqCounter = 0;
        batchState.reqOrderMap.clear();
        batchState.candidates.clear();
        batchState.capturedKeys.clear();

        let basePageUrl = (request.pageUrl || request.episodes[0].url || "").split("#")[0];
        let setupUrl = basePageUrl + "#wdb_batch_setup=" + Date.now();
        let batchLabel = (request.judulSerial || "Series") + " (" + request.episodes.length + " Episode)";
        kirimKeWDB(setupUrl, basePageUrl, "[WDB_BATCH_SETUP]" + batchLabel);

        _lanjutEpisodeBatchBerikutnya();
    } else if (request.aksi === "batal_batch_episode") {
        if (batchState.active) {
            _hentikanBatchEpisode("⏹ Batch dibatalkan");
        }
    } else if (request.aksi === "xdm_batch_ad_playing") {
        if (batchState.active && sender.tab && sender.tab.id === batchState.workerTabId) {
            let epAktif = batchState.queue[batchState.index];
            if (epAktif && !(epAktif.url || "").toLowerCase().includes("tiktok.com/shortdrama")) {
                // Hapus link iklan yang mungkin sempat tertangkap oleh jaringan
                batchState.candidates.clear();
                batchState.pendingCandidate = null;
                batchState.pageHint = null;
                // Batalkan timer tunggu agar tidak melakukan finalisasi prematur
                if (batchState.holdTimer) {
                    clearTimeout(batchState.holdTimer);
                    batchState.holdTimer = null;
                }
            }
        }
        sendResponse({ accepted: true });
        return;
    } else if (request.aksi === "xdm_batch_direct_url") {
        if (!batchState.active || batchState.isFlushingBlank || !sender.tab || sender.tab.id !== batchState.workerTabId || !request.url || _adalahUrlVirtualPlayer(request.url)) {
            sendResponse({ accepted: false });
            return;
        }
        if (typeof request.batchIndex === "number" && request.batchIndex !== batchState.index) {
            sendResponse({ accepted: false });
            return;
        }
        
        // Cek duplikat sebelum memproses lebih lanjut
        if (_sudahTertangkapBatch(request.url)) {
            sendResponse({ accepted: false, reason: "already_captured" });
            return;
        }

        let epAktif = batchState.queue[batchState.index];
        if (!epAktif || (request.pageUrl && !_urlTabCocokEpisode(request.pageUrl, epAktif.url))) {
            sendResponse({ accepted: false });
            return;
        }

        let ok = _tangkapStreamEpisodeBatch(request.url, request.referer || "", {
            fromDirectVideo: true,
            verifiedPlaying: !!request.verifiedPlaying
        });
        sendResponse({ accepted: !!ok });
        return;
    } else if (request.aksi === "xdm_batch_playing_blob") {
        if (!batchState.active || batchState.isFlushingBlank || !sender.tab || sender.tab.id !== batchState.workerTabId) {
            sendResponse({ accepted: false });
            return;
        }
        if (typeof request.batchIndex === "number" && request.batchIndex !== batchState.index) {
            sendResponse({ accepted: false });
            return;
        }
        let epAktif = batchState.queue[batchState.index];
        if (!epAktif || (request.pageUrl && !_urlTabCocokEpisode(request.pageUrl, epAktif.url))) {
            sendResponse({ accepted: false });
            return;
        }
        
        if (request.pageHint && request.pageHint.url && _sudahTertangkapBatch(request.pageHint.url)) {
            if (!request.allowFallback) {
                sendResponse({ accepted: false, reason: "duplicate_hint" });
                return;
            }
        }

        if (batchState.blobNotified || batchState.episodeCaptured) {
            sendResponse({ accepted: true });
            return;
        }

        let hint = request.pageHint || null;
        if (hint && _sudahTertangkapBatch(hint.url, hint.videoId)) {
            // Hint dari DOM/React ternyata video lama (duplikat) -> tolak agar content.js menunggu video baru
            if (!request.allowFallback) {
                sendResponse({ accepted: false, reason: "duplicate_hint" });
                return;
            }
            hint = null;
        }

        batchState.blobNotified = true;
        if (hint) {
            batchState.pageHint = hint;
        }
        if (batchState.holdTimer) {
            clearTimeout(batchState.holdTimer);
            batchState.holdTimer = null;
        }
        _kirimStatusBatchKeTabAsal(`▶ Ep ${epAktif.epNum} (berputar)...`);
        batchState.holdTimer = setTimeout(() => _finalisasiEpisodeBatch(true), BATCH_BLOB_HOLD_MS);
        sendResponse({ accepted: true });
        return;
    }
});

// --- FUNGSI PEMBATALAN PINTAR ---
function amanBatalDownload(id) {
    if (canceledIds.has(id)) return;
    canceledIds.add(id);
    chrome.downloads.cancel(id, () => {
        void chrome.runtime.lastError;
        chrome.downloads.erase({ id: id }, () => {
            void chrome.runtime.lastError;
        });
    });
}

// Firefox tidak punya downloads.onDeterminingFilename, jadi unduhan dicegat
// sesaat setelah dibuat. Jika WDB menerima, unduhan browser dibatalkan.
// Di Chrome fungsi ini tidak didaftarkan (lihat bagian pencegat unduhan).
function _pencegatUnduhanFirefox(downloadItem) {
    if (isBrowserStarting) return;
    const targetUrl = downloadItem.finalUrl || downloadItem.url;
    if (!targetUrl) return;
    if (/^(blob|data|moz-extension|chrome-extension|about|file):/i.test(targetUrl)) return;
    if (dispatchedDownloadIds.has(downloadItem.id)) return;

    (async () => {
        try {
            if (!(await _cocokUnduhanWDB(downloadItem, targetUrl))) return;
            await _kirimInterceptKeWDB(downloadItem, targetUrl);
        } catch (e) {}
    })();
}

let dispatchedDownloadIds = new Set();

function _ambilInfoHeaderUnduhan(downloadItem, targetUrl) {
    let hdrs = capturedRequestHeaders.get(targetUrl);
    if (!hdrs && downloadItem.url && downloadItem.url !== targetUrl) {
        hdrs = capturedRequestHeaders.get(downloadItem.url);
    }
    const refBrowser = downloadItem.referrer || "";
    const refAsli = _ambilRefererAsli(targetUrl, _ambilRefererAsli(downloadItem.url || "", refBrowser));
    return { headers: hdrs || {}, referer: refAsli };
}

async function _kirimInterceptKeWDB(downloadItem, targetUrl) {
    if (!targetUrl || dispatchedDownloadIds.has(downloadItem.id)) return false;
    dispatchedDownloadIds.add(downloadItem.id);
    setTimeout(() => dispatchedDownloadIds.delete(downloadItem.id), 15000);

    await sessionReadyPromise;
    const { headers, referer } = _ambilInfoHeaderUnduhan(downloadItem, targetUrl);
    const ctrl = new AbortController();
    const tId = setTimeout(() => ctrl.abort(), 1500);
    try {
        const cookieHints = await detectCookieHints(targetUrl, referer);
        const hints = {
            browser_hint: _browserHint(),
            has_cf_cookie: cookieHints.has_cf_cookie,
            has_session_cookie: cookieHints.has_session_cookie
        };
        const response = await fetch("http://127.0.0.1:6868/download", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            signal: ctrl.signal,
            body: JSON.stringify({
                url: targetUrl,
                referer: referer || "",
                // Firefox memberi path lengkap di onCreated; kirim nama file saja
                filename: (downloadItem.filename || "").split(/[\\/]/).pop() || "",
                headers: headers,
                hints: hints
            })
        });
        if (response.ok) {
            amanBatalDownload(downloadItem.id);
            return true;
        }
        return false;
    } catch (e) {
        console.log("WDB Mati");
        return false;
    } finally {
        clearTimeout(tId);
    }
}

function _bacaAllowedExtsAsync() {
    return new Promise((resolve) => {
        try {
            chrome.storage.sync.get({ allowed_exts: DEFAULT_EXTS }, (items) => {
                if (chrome.runtime.lastError) {
                    resolve(DEFAULT_EXTS);
                    return;
                }
                resolve((items && items.allowed_exts) ? items.allowed_exts : DEFAULT_EXTS);
            });
        } catch (e) {
            resolve(DEFAULT_EXTS);
        }
    });
}

// Satu tempat pencocokan ekstensi/URL agar jalur Chrome (onDeterminingFilename)
// dan jalur Firefox (onCreated) berperilaku identik.
async function _cocokUnduhanWDB(downloadItem, targetUrl) {
    const extStr = await _bacaAllowedExtsAsync();
    const allowedExts = extStr.split(',').map(e => e.replace(/\./g, '').trim().toLowerCase());

    const urlLower = targetUrl.toLowerCase();
    const finalName = downloadItem.filename ? downloadItem.filename.toLowerCase() : "";
    const mimeType = downloadItem.mime ? downloadItem.mime.toLowerCase() : "";

    const isExtMatch = allowedExts.some(ext => {
        if (!ext) return false;
        return finalName.endsWith("." + ext) || urlLower.includes("." + ext + "?") || urlLower.endsWith("." + ext) || mimeType.includes(ext);
    });
    return isExtMatch || recentDownloads.has(targetUrl) || !!(downloadItem.url && recentDownloads.has(downloadItem.url));
}

// =======================================================
// MESIN SNIFFER MEDIA "XDM CORE" (SUPPORT M3U8, MPD DASH & ANTI-IKLAN)
// =======================================================
const XDM_BLACKLIST = [
    "googletagmanager", "google-analytics", "doubleclick", "pixel", "tracker",
    "metrics", "youtube.com/api", "iklan", "banner", "preroll", "adserver",
    "popunder", "vast", "ima3", "judi", "slot", "gacor", "casino", "betting", "promo",
    "manifest.json", "webmanifest", "ttwstatic", "lf16-tiktok-web", "sf16-website",
    ".vtt", "/subtitle", "/caption"
];

// Bersihkan memori manifest, pastikan URL tab cocok dengan episode target, & pancing verifikasi <video>
chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
    let curTabUrl = changeInfo.url || (tab && (tab.url || tab.pendingUrl)) || "";
    if (changeInfo.url || changeInfo.status === "loading") {
        const hadData = (tabId in tabManifestMemory) || (tabId in tabCapturedMedia);
        delete tabManifestMemory[tabId];
        if (changeInfo.status === "loading") {
            delete tabCapturedMedia[tabId];
        }
        if (hadData) _jadwalkanSimpanSessionState();
        if (tabId === batchState.workerTabId && changeInfo.url && !changeInfo.url.startsWith("about:")) {
            batchState.workerTabCurrentUrl = changeInfo.url;
        }
        if (batchState.active && tabId === batchState.workerTabId && !batchState.isFlushingBlank) {
            let epTarget = batchState.queue[batchState.index];
            if (epTarget && _urlTabCocokEpisode(curTabUrl, epTarget.url)) {
                if (changeInfo.status === "loading" || changeInfo.status === "complete") {
                    batchState.pageLoadingSeen = true;
                }
            }
        }
    }
    if (changeInfo.url && !changeInfo.url.startsWith("about:")) {
        chrome.tabs.sendMessage(tabId, {
            aksi: "xdm_halaman_berubah",
            url: changeInfo.url
        }, { frameId: 0 }, () => { void chrome.runtime.lastError; });
    }
    if (batchState.active && tabId === batchState.workerTabId && !batchState.isFlushingBlank && changeInfo.status === "complete") {
        let idxSaatIni = batchState.index;
        let epSaatIni = batchState.queue[idxSaatIni];
        if (!epSaatIni || !_urlTabCocokEpisode(curTabUrl, epSaatIni.url)) return;

        batchState.pageLoadingSeen = true;
        batchState.pageCompleteSeen = true;

        if (batchState.candidates.size > 0 && !batchState.holdTimer && !batchState.episodeCaptured) {
            batchState.holdTimer = setTimeout(() => _finalisasiEpisodeBatch(true), BATCH_PLAY_HOLD_MS);
        }

        const kirimPerintahAutoplay = () => {
            if (batchState.active && !batchState.isFlushingBlank && !batchState.episodeCaptured && batchState.workerTabId === tabId && batchState.index === idxSaatIni) {
                chrome.tabs.sendMessage(tabId, {
                    aksi: "xdm_batch_autoplay",
                    batchIndex: idxSaatIni,
                    expectedUrl: epSaatIni.url
                }, () => { void chrome.runtime.lastError; });
            }
        };

        setTimeout(kirimPerintahAutoplay, BATCH_DELAY_AUTOPLAY_MS);
        setTimeout(kirimPerintahAutoplay, BATCH_DELAY_AUTOPLAY_MS + 3000);
    }
});

chrome.tabs.onRemoved.addListener((tabId) => {
    const hadData = (tabId in tabManifestMemory) || (tabId in tabCapturedMedia);
    delete tabManifestMemory[tabId];
    delete tabCapturedMedia[tabId];
    if (hadData) _jadwalkanSimpanSessionState();
    if (batchState.active && tabId === batchState.workerTabId) {
        batchState.workerTabId = null;
        _hentikanBatchEpisode("⏹ Tab batch ditutup");
    }
});

// Catat urutan permintaan keluar (reqSeq) untuk tab batch agar tidak tertukar akibat beda kecepatan respon server CDN
chrome.webRequest.onBeforeRequest.addListener(
    function(details) {
        if (!batchState.active || batchState.isFlushingBlank || details.tabId !== batchState.workerTabId) return;
        let uLow = (details.url || "").toLowerCase();
        if (uLow.includes("/video/tos/") || uLow.includes(".m3u8") || uLow.includes(".mpd") || uLow.includes(".mp4")) {
            if (uLow.includes("mime_type=audio_")) return;
            let k = _kunciUnikStreamBg(details.url);
            if (!batchState.reqOrderMap.has(k)) {
                batchState.reqOrderMap.set(k, ++batchState.reqSeqCounter);
            }
        }
    },
    { urls: ["<all_urls>"] }
);

chrome.webRequest.onResponseStarted.addListener(
    function(details) {
        if (isBrowserStarting || details.tabId < 0) return;

        // Hanya terima respons sukses (200 OK / 206 Partial Content), abaikan 302/403/404/204
        if (details.statusCode && details.statusCode !== 200 && details.statusCode !== 206) return;

        let url = details.url;
        let urlLower = url.toLowerCase();

        if (urlLower.startsWith("blob:") || urlLower.startsWith("data:") || urlLower.startsWith("chrome-extension:") || _adalahUrlVirtualPlayer(url)) return;
        if (XDM_BLACKLIST.some(keyword => urlLower.includes(keyword))) return;

        // 1. JIKA MUNCUL SEGMEN DASH (.m4s / init-stream / chunk-stream):
        // Deteksi manifest baru berdasarkan base path agar pergantian episode tanpa refresh tetap tertangkap
        if (urlLower.includes(".m4s") || urlLower.includes("init-stream") || urlLower.includes("chunk-stream")) {
            if (urlLower.includes("/init-stream")) {
                let guessedMpd = url.replace(/\/init-stream[^/?#]+(\?.*)?$/i, "/manifest.mpd$1");
                let mpdBase = guessedMpd.split('?')[0];
                if (tabManifestMemory[details.tabId] !== mpdBase) {
                    let originRef = details.initiator ? (details.initiator + "/") : (new URL(url).origin + "/");
                    let realRef = _ambilRefererAsli(url, originRef);
                    let initHeaders = capturedRequestHeaders.get(url) || {};
                    let mpdFilename = "Film_" + Date.now() + ".mp4";

                    tabManifestMemory[details.tabId] = mpdBase;
                    if (Object.keys(initHeaders).length > 0) {
                        capturedRequestHeaders.set(guessedMpd, initHeaders);
                    }

                    if (batchState.active && details.tabId === batchState.workerTabId) {
                        _tangkapStreamEpisodeBatch(guessedMpd, realRef, { isManifest: true, effectiveSize: 0 });
                        return;
                    }

                    simpanMediaTab(details.tabId, {
                        url: guessedMpd,
                        filename: mpdFilename,
                        referer: realRef,
                        isM3U8: true,
                        headers: initHeaders
                    });

                    chrome.tabs.sendMessage(details.tabId, {
                        aksi: "xdm_video_terdeteksi",
                        url: guessedMpd,
                        filename: mpdFilename,
                        referer: realRef,
                        isM3U8: true,
                        isMaster: true,
                        isAudioOnly: false,
                        contentLength: 0
                    }, { frameId: 0 }, () => { void chrome.runtime.lastError; });
                }
            }
            return;
        }

        // 2. ABAIKAN POTONGAN SEGMEN (.ts / seg- / frag-)
        if (urlLower.endsWith(".ts") || urlLower.includes(".ts?") || /\/(seg|segment|chunk|frag)[-_0-9]/i.test(urlLower)) {
            return;
        }

        // 3. BACA HEADER RESPON TERLEBIH DAHULU (CONTENT-TYPE, CONTENT-LENGTH, CONTENT-RANGE)
        let contentType = "";
        let contentLength = 0;
        let totalRangeSize = 0;
        let rangeStart = 0;
        let rangeEnd = 0;

        if (details.responseHeaders) {
            for (let header of details.responseHeaders) {
                let hName = header.name.toLowerCase();
                let hVal = (header.value || "").toLowerCase();

                if (hName === "content-type") {
                    contentType = hVal;
                } else if (hName === "content-length") {
                    contentLength = parseInt(hVal, 10) || 0;
                } else if (hName === "content-range") {
                    let mFull = hVal.match(/bytes\s+(\d+)-(\d+)\/(\d+|\*)/i);
                    if (mFull) {
                        rangeStart = parseInt(mFull[1], 10) || 0;
                        rangeEnd = parseInt(mFull[2], 10) || 0;
                        if (mFull[3] !== "*") totalRangeSize = parseInt(mFull[3], 10) || 0;
                    } else {
                        let mRange = hVal.match(/\/(\d+)$/);
                        if (mRange) totalRangeSize = parseInt(mRange[1], 10) || 0;
                    }
                }
            }
        }

        let effectiveSize = totalRangeSize > 0 ? totalRangeSize : contentLength;

        // Deteksi manifest streaming murni (TIDAK lagi memakai "/manifest" mentah agar manifest.json tidak tertangkap!)
        let isManifestExt = (
            urlLower.includes(".m3u8?") || urlLower.endsWith(".m3u8") ||
            urlLower.includes(".mpd?") || urlLower.endsWith(".mpd") ||
            urlLower.includes("master.txt")
        );
        let isManifest = isManifestExt || contentType.includes("mpegurl") || contentType.includes("dash+xml");

        // Blokir tipe non-media, KECUALI request bertipe "media" (CDN sering menyamar sebagai image/json/octet-stream)
        if (!isManifest && contentType && details.type !== "media") {
            const nonMediaTypes = [
                "application/json", "application/manifest", "text/html", "text/css",
                "text/javascript", "application/javascript", "application/x-javascript",
                "text/vtt", "image/", "font/"
            ];
            if (nonMediaTypes.some(t => contentType.includes(t))) {
                return;
            }
        }

        let isTikTokHost = (
            urlLower.includes("tiktokcdn") || urlLower.includes("tiktok.com") ||
            urlLower.includes("byteoversea") || urlLower.includes("ibytedtos")
        );
        let isAudioOnly = urlLower.includes("mime_type=audio_") || contentType.startsWith("audio/");
        let isTikTokStream = (
            isTikTokHost &&
            !isAudioOnly &&
            (urlLower.includes("/video/tos/") || urlLower.includes("mime_type=video_") || contentType.startsWith("video/"))
        );

        let isMedia = isManifest || isTikTokStream || (details.type === "media");

        if (contentType.startsWith("video/")) {
            if (!contentType.includes("mp2t") && !contentType.includes("iso.segment")) {
                isMedia = true;
                isAudioOnly = false;
            }
        } else if (contentType.startsWith("audio/")) {
            if (!contentType.includes("mp2t") && !contentType.includes("iso.segment")) {
                isMedia = true;
                isAudioOnly = true;
            }
        }

        if (!isMedia) {
            const videoExts = ['.mp4', '.m3u8', '.mpd', '.mkv', '.webm'];
            const audioExts = ['.mp3', '.m4a', '.aac', '.opus', '.flac', '.wav'];
            if (videoExts.some(ext => urlLower.includes(ext + "?") || urlLower.endsWith(ext))) {
                isMedia = true;
                isAudioOnly = false;
            } else if (audioExts.some(ext => urlLower.includes(ext + "?") || urlLower.endsWith(ext))) {
                isMedia = true;
                isAudioOnly = true;
            }
        }

        // Heuristik aliran samaran (Hydrax/dll): path /stream|play|hls|dash|embed + payload besar atau range
        if (!isMedia && /\/(stream|play|hls|dash|vid|embed)[/?]/i.test(urlLower)) {
            if (rangeEnd > 0 || effectiveSize >= 2 * 1024 * 1024) {
                isMedia = true;
                isAudioOnly = false;
            }
        }

        // Blokir trek audio-only dari host TikTok agar tidak pernah menimpa stream video
        if (isTikTokHost && isAudioOnly) {
            return;
        }

        // 4. FILTER UKURAN ANTI-IKLAN & ANTI-FILE MINI (.mp4 600B-2KB / PROBE / INIT)
        let isSosmed = (
            isTikTokHost || urlLower.includes("instagram") ||
            urlLower.includes("fbcdn") || urlLower.includes("twimg")
        );

        // Untuk TikTok/Sosmed: wajib >= 500 KB agar file probe/init/mini (648B - 1.9KiB) dibuang!
        if (isMedia && !isManifest && isSosmed && !isAudioOnly) {
            if (effectiveSize > 0 && effectiveSize < MIN_SOSMED_VIDEO_BYTES) {
                return;
            }
        }

// Untuk situs non-sosmed: tolak iklan video pendek (< 15 MB untuk 200 OK utuh,
        // atau < 2 MB untuk 206 range/chunk yang tidak mencantumkan total ukuran)
        if (isMedia && !isManifest && !isSosmed && !isAudioOnly && effectiveSize > 0) {
            let minBytes = (details.statusCode === 206 && totalRangeSize === 0) ? (2 * 1024 * 1024) : 15728640;
            if (effectiveSize < minBytes) {
                return;
            }
        }

        if (isMedia) {
            if (isManifest) {
                tabManifestMemory[details.tabId] = url.split('?')[0];
            }
            let filename = (isTikTokHost || isTikTokStream)
                ? ("TikTok_Video_" + Date.now() + ".mp4")
                : ("Media_" + Date.now() + ".mp4");
            let fallbackRef = details.initiator ? (details.initiator + "/") : (new URL(url).origin + "/");
            let realReferer = isTikTokStream
                ? "https://www.tiktok.com/"
                : _ambilRefererAsli(url, fallbackRef);

            // Jika berasal dari tab pemanen batch, kirim HANYA jika lulus validasi video asli
            if (batchState.active && details.tabId === batchState.workerTabId) {
                if (isManifest || isTikTokStream || !isAudioOnly) {
                    _tangkapStreamEpisodeBatch(url, realReferer, {
                        isManifest: isManifest,
                        isTikTokStream: isTikTokStream,
                        effectiveSize: effectiveSize,
                        rangeStart: rangeStart,
                        rangeEnd: rangeEnd,
                        fromCache: !!details.fromCache,
                        isVideoContentType: contentType.startsWith("video/")
                    });
                }
                return;
            }

            simpanMediaTab(details.tabId, {
                url: url,
                filename: filename,
                referer: realReferer,
                isM3U8: isManifest,
                headers: capturedRequestHeaders.get(url) || {}
            });

            chrome.tabs.sendMessage(details.tabId, {
                aksi: "xdm_video_terdeteksi",
                url: url,
                filename: filename,
                referer: realReferer,
                isM3U8: isManifest,
                isMaster: isManifest && /master/i.test(urlLower),
                isTikTokStream: isTikTokStream,
                isAudioOnly: isAudioOnly,
                contentLength: effectiveSize
            }, { frameId: 0 }, () => { void chrome.runtime.lastError; });
        }
    },
    { urls: ["<all_urls>"] },
    ["responseHeaders"]
);

// --- PERISAI ANTI-BOCOR TINGKAT TINGGI (LEVEL 2) ---
chrome.webRequest.onHeadersReceived.addListener(
    function(details) {
        if (isBrowserStarting) return;
        
        let urlLower = details.url.toLowerCase();
        const mediaExts = ['.mp4', '.m3u8', '.mkv', '.webm', '.ts', '.mp3', '.m4a', '.zip', '.rar', '.iso'];
        let isMatch = mediaExts.some(ext => urlLower.includes(ext + "?") || urlLower.endsWith(ext));
        
        let isAttachment = false;
        if (details.responseHeaders) {
            for (let header of details.responseHeaders) {
                if (header.name.toLowerCase() === "content-disposition" && header.value.toLowerCase().includes("attachment")) {
                    isAttachment = true;
                    break;
                }
            }
        }

        if (isMatch || isAttachment) {
            recentDownloads.add(details.url);
            setTimeout(() => recentDownloads.delete(details.url), 5000);
        }
    },
    {urls: ["<all_urls>"]},
    ["responseHeaders"] 
);

// --- PENCEGAT UNDUHAN TERPUSAT (TAHAN SAVE AS SEBELUM WDB MERESPONS) ---
const _adaOnDeterminingFilename = !!(chrome.downloads && chrome.downloads.onDeterminingFilename);

if (_adaOnDeterminingFilename) {
chrome.downloads.onDeterminingFilename.addListener((downloadItem, suggest) => {
    if (isBrowserStarting) return;

    let targetUrl = downloadItem.finalUrl || downloadItem.url;
    if (!targetUrl || /^(blob|data|chrome-extension|moz-extension|about|file):/i.test(targetUrl)) return;

    if (dispatchedDownloadIds.has(downloadItem.id)) return;

    let suggested = false;
    const safeSuggest = () => {
        if (!suggested) {
            suggested = true;
            try { suggest(); } catch (e) {}
        }
    };

    (async () => {
        try {
            if (!(await _cocokUnduhanWDB(downloadItem, targetUrl))) {
                safeSuggest();
                return;
            }

            const handledByWDB = await _kirimInterceptKeWDB(downloadItem, targetUrl);
            if (!handledByWDB) {
                safeSuggest();
            }
        } catch (e) {
            safeSuggest();
        }
    })();

    return true;
});
} else {
    chrome.downloads.onCreated.addListener(_pencegatUnduhanFirefox);
}

// Pembersih Memori Latar Belakang
chrome.downloads.onErased.addListener((downloadId) => {
    canceledIds.delete(downloadId);
    dispatchedDownloadIds.delete(downloadId);
});
