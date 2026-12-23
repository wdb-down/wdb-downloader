(() => {
    if (window.__WDB_PAGE_HOOK_LOADED__) return;
    const _wdbHost = ((window.location && window.location.hostname) || "").toLowerCase();
    if (/(^|\.)(challenges\.cloudflare\.com|cloudflarecaptcha\.com|hcaptcha\.com|recaptcha\.net|dnstest\.dev)$/.test(_wdbHost)) {
        return;
    }
    window.__WDB_PAGE_HOOK_LOADED__ = true;

    const episodeMediaMap = new Map();
    const reportedManifests = new Set();

    function _notifyBridge(method, payloadObj) {
        try {
            if (window.WdbBridge && typeof window.WdbBridge[method] === "function") {
                window.WdbBridge[method](JSON.stringify(payloadObj));
            }
        } catch (e) {}
    }

    function _normalisasiTos(urlStr) {
        if (!urlStr || typeof urlStr !== "string") return "";
        const m = urlStr.match(/(\/video\/tos\/[^?#]+)/i);
        return m ? m[1].toLowerCase() : "";
    }

    function _ambilUrlVideoTerbaik(node, expectedEpNum = null) {
        if (!node || typeof node !== "object") return null;

        const skipContainerKey = /^(episodes|episodeList|episode_list|itemList|item_list|awemeList|aweme_list|videoList|video_list|recommendList|relatedList|children|siblings)$/i;
        const prioritasKeys = ["playAddr", "play_addr", "PlayAddr", "downloadAddr", "download_addr", "urlList", "UrlList", "url_list", "video", "bitrateInfo"];
        const visitedSet = new WeakSet();
        let foundUrl = "";
        let foundVid = "";
        const stack = [{ node: node, isTarget: !expectedEpNum }];
        let visited = 0;

        while (stack.length > 0 && visited < 500) {
            visited++;
            const item = stack.pop();
            const cur = item.node;
            if (!cur) continue;

            if (typeof cur === "string") {
                if (item.isTarget && cur.startsWith("http") && cur.includes("/video/tos/") && !cur.includes("mime_type=audio_")) {
                    if (!foundUrl || cur.includes("mime_type=video_")) {
                        foundUrl = cur;
                    }
                }
                continue;
            }

            if (typeof cur === "object") {
                if (visitedSet.has(cur)) continue;
                visitedSet.add(cur);

                if (Array.isArray(cur)) {
                    const looksLikeEpList = cur.length > 1 && cur[0] && typeof cur[0] === "object" && (
                        cur[0].episodeNumber !== undefined || cur[0].episode_number !== undefined ||
                        cur[0].episodeNo !== undefined || cur[0].aweme_id !== undefined
                    );
                    if (looksLikeEpList) continue;
                    for (const v of cur) {
                        if (v && (typeof v === "object" || typeof v === "string")) {
                            stack.push({ node: v, isTarget: item.isTarget });
                        }
                    }
                    continue;
                }

                let currentIsTarget = item.isTarget;
                if (expectedEpNum) {
                    const epChk = cur.episodeNumber ?? cur.episode_number ?? cur.episodeNo ?? cur.episode_no ?? cur.episode_num ?? cur.epNum ?? cur.episode;
                    if (epChk !== undefined && epChk !== null && /^\d{1,3}$/.test(String(epChk).trim())) {
                        if (parseInt(String(epChk).trim(), 10) === expectedEpNum) {
                            currentIsTarget = true;
                        } else {
                            continue;
                        }
                    }
                }

                if (!foundVid && currentIsTarget) {
                    const idCand = cur.video_id || cur.videoId || cur.aweme_id || cur.awemeId || cur.item_id || cur.itemId || cur.id;
                    if (typeof idCand === "string" && /^\d{15,22}$/.test(idCand)) {
                        foundVid = idCand;
                    }
                }

                for (const k of Object.keys(cur)) {
                    if (prioritasKeys.includes(k) || skipContainerKey.test(k)) continue;
                    const v = cur[k];
                    if (v && (typeof v === "object" || typeof v === "string")) {
                        stack.push({ node: v, isTarget: currentIsTarget });
                    }
                }
                for (const pk of prioritasKeys) {
                    if (cur[pk]) stack.push({ node: cur[pk], isTarget: currentIsTarget });
                }
            }
        }

        if (!foundUrl && !foundVid) return null;
        return {
            url: foundUrl,
            tosPath: _normalisasiTos(foundUrl),
            videoId: foundVid
        };
    }

    function _pindaiJsonEpisode(root) {
        if (!root || typeof root !== "object") return;
        const stack = [root];
        let visited = 0;

        while (stack.length > 0 && visited < 12000) {
            visited++;
            const node = stack.pop();
            if (!node || typeof node !== "object") continue;

            if (!Array.isArray(node)) {
                const epRaw = node.episodeNumber ?? node.episode_number ?? node.episodeNo ?? node.episode_no ?? node.episode_num ?? node.epNum ?? node.episode;
                if (epRaw !== undefined && epRaw !== null && /^\d{1,3}$/.test(String(epRaw).trim())) {
                    const epNum = parseInt(String(epRaw).trim(), 10);
                    if (epNum >= 1 && epNum <= 500) {
                        const info = _ambilUrlVideoTerbaik(node, epNum);
                        if (info && (info.url || info.videoId)) {
                            const prev = episodeMediaMap.get(epNum);
                            if (!prev || (!prev.url && info.url)) {
                                episodeMediaMap.set(epNum, info);
                                if (info.url) {
                                    _notifyBridge("onMediaDetected", {
                                        url: info.url,
                                        referer: window.location.href,
                                        title: (document.title || "TikTok ShortDrama") + " - Ep " + String(epNum).padStart(2, "0"),
                                        kind: "tiktok_shortdrama"
                                    });
                                }
                            }
                        }
                    }
                }
            }

            const vals = Array.isArray(node) ? node : Object.values(node);
            for (const v of vals) {
                if (v && typeof v === "object") stack.push(v);
            }
        }
    }

    function _pindaiScriptJsonHalaman() {
        const scripts = document.querySelectorAll('script#__UNIVERSAL_DATA_FOR_REHYDRATION__, script#SIGI_STATE, script[type="application/json"]');
        for (const sc of scripts) {
            const txt = sc.textContent;
            if (!txt || txt.length < 50 || !txt.includes("/video/tos/")) continue;
            try {
                _pindaiJsonEpisode(JSON.parse(txt));
            } catch (e) {}
        }
    }

    function _resolusiUrlAbsolut(rawUrl) {
        if (!rawUrl || typeof rawUrl !== "string") return "";
        try {
            return new URL(rawUrl, window.location.href).href;
        } catch (e) {
            return rawUrl;
        }
    }

    function _laporJikaManifestTeks(rawUrl, sampleText) {
        if (!rawUrl || !sampleText || typeof sampleText !== "string") return;
        const absUrl = _resolusiUrlAbsolut(rawUrl);
        if (!absUrl.startsWith("http://") && !absUrl.startsWith("https://")) return;

        const isHls = /^\s*#EXTM3U\b/.test(sampleText);
        const isDash = !isHls && /<MPD[\s>]/i.test(sampleText);
        if (!isHls && !isDash) return;

        if (reportedManifests.has(absUrl)) return;
        reportedManifests.add(absUrl);
        if (reportedManifests.size > 120) {
            const firstKey = reportedManifests.values().next().value;
            if (firstKey) reportedManifests.delete(firstKey);
        }

        const isMaster = isDash || /#EXT-X-STREAM-INF/i.test(sampleText);
        _notifyBridge("onMediaDetected", {
            url: absUrl,
            referer: window.location.href,
            title: document.title || "",
            isMaster: isMaster,
            kind: isDash ? "dash" : "hls"
        });
    }

    async function _intipManifestFetch(res, reqUrl) {
        try {
            if (!res || !res.ok || !res.body) return;
            const finalUrl = _resolusiUrlAbsolut(res.url || reqUrl || "");
            if (!finalUrl.startsWith("http")) return;
            if (/\.(css|js|mjs|woff2?|ttf|otf|svg|ico)(\?|#|$)/i.test(finalUrl)) return;

            const ct = ((res.headers && res.headers.get("content-type")) || "").toLowerCase();
            if (
                ct.includes("javascript") || ct.includes("text/css") || ct.includes("application/json") ||
                ct.includes("font/") || ct.startsWith("video/") || ct.startsWith("audio/")
            ) return;

            const cl = parseInt((res.headers && res.headers.get("content-length")) || "0", 10) || 0;
            if (cl > 2 * 1024 * 1024) return;

            const clone = res.clone();
            const reader = clone.body.getReader();
            const { value } = await reader.read();
            try { reader.cancel().catch(() => {}); } catch (e) {}
            if (!value || value.length === 0) return;

            const head = new TextDecoder("utf-8", { fatal: false }).decode(value.slice(0, 2048));
            _laporJikaManifestTeks(finalUrl, head);
        } catch (e) {}
    }

    const _isTikTokHost = /(^|\.)tiktok\.com$/.test(_wdbHost);
    const _isIframePlayer = (() => {
        try { return window.self !== window.top; } catch (e) { return true; }
    })();
    const _isStreamingUrl = /\/(watch|embed|player|episode|stream|movie|film|drama|anime|nonton|drakor|video)\b/i.test(window.location.pathname || "");

    let _netHooksInstalled = false;

    function _aktifkanHookJaringan() {
        if (_netHooksInstalled) return;
        _netHooksInstalled = true;

        const origFetch = window.fetch;
        if (typeof origFetch === "function") {
            window.fetch = function(...args) {
                const p = origFetch.apply(this, args);
                try {
                    const reqUrl = typeof args[0] === "string" ? args[0] : (args[0] && args[0].url) || "";
                    const isTikTokApi = _isTikTokHost && /shortdrama|drama|episode|item|aweme|detail|series/i.test(reqUrl);
                    p.then((res) => {
                        try {
                            if (isTikTokApi) {
                                const ct = (res.headers && res.headers.get("content-type")) || "";
                                if (ct.includes("json") || ct.includes("text/plain")) {
                                    res.clone().text().then((txt) => {
                                        if (txt && txt.includes("/video/tos/")) {
                                            try { _pindaiJsonEpisode(JSON.parse(txt)); } catch (e) {}
                                        }
                                    }).catch(() => {});
                                }
                            }
                            _intipManifestFetch(res, reqUrl);
                        } catch (e) {}
                    }).catch(() => {});
                } catch (e) {}
                return p;
            };
        }

        const origOpen = XMLHttpRequest.prototype.open;
        const origSend = XMLHttpRequest.prototype.send;
        XMLHttpRequest.prototype.open = function(method, url, ...rest) {
            this._wdbUrl = typeof url === "string" ? url : "";
            return origOpen.call(this, method, url, ...rest);
        };
        XMLHttpRequest.prototype.send = function(...args) {
            try {
                this.addEventListener("load", () => {
                    try {
                        const xhrUrl = this.responseURL || this._wdbUrl || "";
                        const rType = this.responseType || "";

                        if (
                            _isTikTokHost &&
                            (rType === "" || rType === "text") &&
                            this._wdbUrl &&
                            /shortdrama|drama|episode|item|aweme|detail|series/i.test(this._wdbUrl) &&
                            typeof this.responseText === "string" &&
                            this.responseText.includes("/video/tos/")
                        ) {
                            _pindaiJsonEpisode(JSON.parse(this.responseText));
                        }

                        if (this.status >= 200 && this.status < 300 && xhrUrl) {
                            if (rType === "" || rType === "text") {
                                if (typeof this.responseText === "string" && this.responseText.length > 0 && this.responseText.length <= 2 * 1024 * 1024) {
                                    _laporJikaManifestTeks(xhrUrl, this.responseText.slice(0, 2048));
                                }
                            } else if (rType === "arraybuffer" && this.response && this.response.byteLength > 0 && this.response.byteLength <= 2 * 1024 * 1024) {
                                const slice = new Uint8Array(this.response, 0, Math.min(2048, this.response.byteLength));
                                const head = new TextDecoder("utf-8", { fatal: false }).decode(slice);
                                _laporJikaManifestTeks(xhrUrl, head);
                            }
                        }
                    } catch (e) {}
                });
            } catch (e) {}
            return origSend.apply(this, args);
        };
    }

    if (_isTikTokHost || _isIframePlayer || _isStreamingUrl) {
        _aktifkanHookJaringan();
    } else {
        for (const msName of ["MediaSource", "ManagedMediaSource"]) {
            const OrigMS = window[msName];
            if (typeof OrigMS === "function") {
                try {
                    window[msName] = new Proxy(OrigMS, {
                        construct(target, argArray, newTarget) {
                            _aktifkanHookJaringan();
                            return Reflect.construct(target, argArray, newTarget);
                        }
                    });
                } catch (e) {}
            }
        }
    }

    function _bersihkanJudulSerial() {
        let t = (document.title || "Series").replace(/\s*[|\-–—]\s*(TikTok|YouTube|Watch Online).*$/i, "").trim();
        t = t.replace(/\s*(?:Episode|Eps?|Ep)\s*\d+.*$/i, "").trim();
        return t || "Series";
    }

    function _kumpulkanEpisode() {
        const curUrl = window.location.href;
        const judulSerial = _bersihkanJudulSerial();
        const mapEp = new Map();

        const mTT = curUrl.match(/^(https?:\/\/[^/]+\/shortdrama\/episode\/(\d+))\/(\d+)/i);
        if (mTT) {
            const baseTT = mTT[1];
            const epAktif = parseInt(mTT[3], 10) || 1;
            let maxEp = epAktif;
            const angkaGrid = new Set([epAktif]);

            document.querySelectorAll('a[href*="/shortdrama/episode/' + mTT[2] + '/"]').forEach(a => {
                const m = a.href.match(/\/shortdrama\/episode\/\d+\/(\d+)/i);
                if (m) {
                    const n = parseInt(m[1], 10);
                    if (n >= 1 && n <= 300) {
                        maxEp = Math.max(maxEp, n);
                        angkaGrid.add(n);
                    }
                }
            });

            document.querySelectorAll('button, [role="button"], [role="tab"], li, div, span, p, a').forEach(el => {
                if (el.children.length > 2) return;
                const t = (el.textContent || "").replace(/\s+/g, " ").trim();
                if (!t || t.length > 12) return;
                const mRange = t.match(/^(\d{1,3})\s*[-–~]\s*(\d{1,3})$/);
                if (mRange) {
                    const a = parseInt(mRange[1], 10);
                    const b = parseInt(mRange[2], 10);
                    if (a >= 1 && b > a && b <= 300) maxEp = Math.max(maxEp, b);
                    return;
                }
                if (/^\d{1,3}$/.test(t)) {
                    const n = parseInt(t, 10);
                    if (n >= 1 && n <= 300) angkaGrid.add(n);
                }
            });

            let runMax = 0;
            for (let k = 1; k <= 300; k++) {
                if (angkaGrid.has(k)) runMax = k;
                else if (k > 2 && k > runMax + 1) break;
            }
            if (runMax >= 2) maxEp = Math.max(maxEp, runMax);
            if (maxEp < 2) maxEp = Math.max(epAktif, 10);

            for (let i = 1; i <= maxEp; i++) {
                const pad = String(i).padStart(2, "0");
                const cached = episodeMediaMap.get(i);
                mapEp.set(i, {
                    epNum: i,
                    url: (cached && cached.url) ? cached.url : (baseTT + "/" + i),
                    filename: judulSerial + " - Episode " + pad + ".mp4"
                });
            }
            return { episodes: Array.from(mapEp.values()), isTikTokShortDrama: true, judulSerial };
        }

        const curOrigin = window.location.origin;
        const curPath = window.location.pathname.toLowerCase();
        const slugBase = curPath.replace(/[-_/]?(?:episode|eps?|ep)[-_/]?\d+.*$/i, "").replace(/\/+$/, "");

        const mCurEp = curPath.match(/(?:episode|eps?|ep)[-_/]?(\d+)/i);
        if (mCurEp) {
            const nCur = parseInt(mCurEp[1], 10);
            const pad = String(nCur).padStart(2, "0");
            mapEp.set(nCur, { epNum: nCur, url: curUrl.split("#")[0], filename: judulSerial + " - Episode " + pad + ".mp4" });
        }

        document.querySelectorAll("a[href]").forEach(a => {
            const href = a.href;
            if (!href || !href.startsWith(curOrigin)) return;
            const cleanHref = href.split("#")[0];
            let pLow = "";
            try { pLow = new URL(cleanHref).pathname.toLowerCase(); } catch (e) { return; }
            const txt = (a.textContent || "").trim();
            const mEpUrl = pLow.match(/(?:episode|eps?|ep)[-_/]?(\d+)/i);
            const sameSeries = slugBase && slugBase.length >= 4 && pLow.startsWith(slugBase);
            if (mEpUrl && (sameSeries || /^\d{1,3}$/.test(txt) || /^(?:eps?|episode)\s*\d+/i.test(txt))) {
                const n = parseInt(mEpUrl[1], 10);
                if (n >= 1 && n <= 500 && !mapEp.has(n)) {
                    const pad = String(n).padStart(2, "0");
                    mapEp.set(n, { epNum: n, url: cleanHref, filename: judulSerial + " - Episode " + pad + ".mp4" });
                }
            }
        });

        return {
            episodes: Array.from(mapEp.values()).sort((a, b) => a.epNum - b.epNum),
            isTikTokShortDrama: false,
            judulSerial
        };
    }

    function _scanDomVideosAndEpisodes() {
        try {
            _pindaiScriptJsonHalaman();
            document.querySelectorAll("video, audio, source").forEach(el => {
                const src = el.currentSrc || el.src || "";
                if (src && (src.startsWith("http://") || src.startsWith("https://"))) {
                    _notifyBridge("onMediaDetected", {
                        url: src,
                        referer: window.location.href,
                        title: document.title || "",
                        kind: el.tagName.toLowerCase()
                    });
                }
            });
            const epInfo = _kumpulkanEpisode();
            if (epInfo.episodes && epInfo.episodes.length > 0) {
                _notifyBridge("onEpisodesDetected", epInfo);
            }
        } catch (e) {}
    }

    window.__WDB_ENABLE_BG_PLAY__ = function(enabled) {
        if (!enabled || window.__WDB_BG_PLAY_SHIMMED__) return;
        window.__WDB_BG_PLAY_SHIMMED__ = true;
        try {
            Object.defineProperty(document, "hidden", { get: () => false, configurable: true });
            Object.defineProperty(document, "visibilityState", { get: () => "visible", configurable: true });
            window.addEventListener("visibilitychange", (e) => { e.stopImmediatePropagation(); }, true);
            document.addEventListener("visibilitychange", (e) => { e.stopImmediatePropagation(); }, true);
        } catch (e) {}
    };

    window.__WDB_RESCAN__ = _scanDomVideosAndEpisodes;

    // ---------------------------------------------------------------------------
    // YouTube SPA sync: history hooks, title extraction, canonical reporting
    // ---------------------------------------------------------------------------
    const _isYouTube = /(^|\.)youtube\.com$/.test(_wdbHost) || _wdbHost === "youtu.be";

    function _ytVideoId() {
        try {
            const u = new URL(window.location.href);
            if (u.hostname.indexOf("youtu.be") >= 0) {
                const seg = u.pathname.replace(/^\/+/, "").split("/")[0];
                return seg || null;
            }
            let m = u.pathname.match(/\/shorts\/([A-Za-z0-9_-]+)/);
            if (m) return m[1];
            m = u.pathname.match(/\/live\/([A-Za-z0-9_-]+)/);
            if (m) return m[1];
            m = u.pathname.match(/\/embed\/([A-Za-z0-9_-]+)/);
            if (m) return m[1];
            return u.searchParams.get("v");
        } catch (e) {
            return null;
        }
    }

    function _ytCleanTitle(raw) {
        if (raw == null) return "";
        let t = String(raw).trim();
        t = t.replace(/^\(\d+\)\s*/, "");
        t = t.replace(/\s*[-–—]\s*YouTube\s*$/i, "");
        t = t.trim();
        if (!t || t.toLowerCase() === "youtube") return "";
        return t;
    }

    function _ytExtractTitle(videoId) {
        // 1. mediaSession
        try {
            const ms = navigator.mediaSession && navigator.mediaSession.metadata;
            if (ms && ms.title) {
                const c = _ytCleanTitle(ms.title);
                if (c) return c;
            }
        } catch (e) {}
        // 2. DOM selectors
        const selectors = [
            "h2.slim-video-information-title",
            "ytm-slim-video-information-renderer h2",
            ".slim-video-information-title .yt-core-attributed-string",
            "ytm-reel-player-header-renderer h2",
            "ytd-watch-metadata h1 yt-formatted-string",
            "h1.ytd-watch-metadata"
        ];
        for (let i = 0; i < selectors.length; i++) {
            try {
                const el = document.querySelector(selectors[i]);
                const txt = el ? (el.textContent || el.innerText || "") : "";
                const c = _ytCleanTitle(txt);
                if (c) return c;
            } catch (e) {}
        }
        // 3. ytInitialPlayerResponse (only if videoId matches)
        try {
            const ipr = window.ytInitialPlayerResponse;
            const vd = ipr && ipr.videoDetails;
            if (vd && vd.title) {
                if (!videoId || !vd.videoId || vd.videoId === videoId) {
                    const c = _ytCleanTitle(vd.title);
                    if (c) return c;
                }
            }
        } catch (e) {}
        // 4. document.title
        const c = _ytCleanTitle(document.title || "");
        if (c) return c;
        return "";
    }

    function _ytReport() {
        if (!_isYouTube) return;
        const vid = _ytVideoId();
        if (!vid) return;
        const title = _ytExtractTitle(vid);
        _notifyBridge("onYouTubeVideo", {
            videoId: vid,
            pageUrl: window.location.href,
            title: title
        });
    }

    function _ytInstallHistoryHooks() {
        if (window.__WDB_YT_HOOKS__) return;
        window.__WDB_YT_HOOKS__ = true;
        const wrap = function (orig) {
            return function () {
                const r = orig.apply(this, arguments);
                setTimeout(_ytReport, 0);
                setTimeout(_ytReport, 300);
                setTimeout(_ytReport, 1000);
                return r;
            };
        };
        try { history.pushState = wrap(history.pushState); } catch (e) {}
        try { history.replaceState = wrap(history.replaceState); } catch (e) {}
        window.addEventListener("popstate", function () {
            setTimeout(_ytReport, 0);
            setTimeout(_ytReport, 300);
            setTimeout(_ytReport, 1000);
        });
        window.addEventListener("yt-navigate-finish", function () {
            setTimeout(_ytReport, 0);
            setTimeout(_ytReport, 300);
            setTimeout(_ytReport, 1000);
        });
        window.addEventListener("yt-page-data-updated", function () {
            setTimeout(_ytReport, 0);
            setTimeout(_ytReport, 300);
            setTimeout(_ytReport, 1000);
        });
    }

    function _ytStartObserver() {
        if (window.__WDB_YT_OBS__) return;
        window.__WDB_YT_OBS__ = true;
        let lastTitle = "";
        const tryReport = function () {
            const vid = _ytVideoId();
            if (!vid) return;
            const t = _ytExtractTitle(vid);
            if (t && t !== lastTitle) {
                lastTitle = t;
                _ytReport();
            }
        };
        try {
            const obs = new MutationObserver(function () { tryReport(); });
            obs.observe(document.documentElement || document.body, { childList: true, subtree: true });
        } catch (e) {}
        document.addEventListener("loadedmetadata", function (e) {
            if (e && e.target && e.target.tagName === "VIDEO") {
                setTimeout(_ytReport, 0);
            }
        }, true);
        document.addEventListener("play", function (e) {
            if (e && e.target && e.target.tagName === "VIDEO") {
                setTimeout(_ytReport, 0);
            }
        }, true);
    }

    window.__WDB_YOUTUBE_SYNC__ = _ytReport;

    if (_isYouTube) {
        _ytInstallHistoryHooks();
        _ytStartObserver();
        setTimeout(_ytReport, 500);
        setTimeout(_ytReport, 1500);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", () => setTimeout(_scanDomVideosAndEpisodes, 400));
    } else {
        setTimeout(_scanDomVideosAndEpisodes, 400);
    }
})();
