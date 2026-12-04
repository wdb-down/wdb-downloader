(() => {
    if (window.__WDB_PAGE_HOOK_LOADED__) return;
    const _wdbHost = (window.location && window.location.hostname || "").toLowerCase();
    if (/(^|\.)(challenges\.cloudflare\.com|cloudflarecaptcha\.com|hcaptcha\.com|recaptcha\.net|dnstest\.dev)$/.test(_wdbHost)) {
        return;
    }
    window.__WDB_PAGE_HOOK_LOADED__ = true;

    const episodeMediaMap = new Map();

    function _normalisasiTos(urlStr) {
        if (!urlStr || typeof urlStr !== "string") return "";
        let m = urlStr.match(/(\/video\/tos\/[^?#]+)/i);
        return m ? m[1].toLowerCase() : "";
    }

        function _ambilUrlVideoTerbaik(node, expectedEpNum = null) {
        if (!node || typeof node !== "object") return null;

        const skipContainerKey = /^(episodes|episodeList|episode_list|itemList|item_list|awemeList|aweme_list|videoList|video_list|recommendList|relatedList|children|siblings)$/i;
        const prioritasKeys = ["playAddr", "play_addr", "PlayAddr", "downloadAddr", "download_addr", "urlList", "UrlList", "url_list", "video", "bitrateInfo"];
        const visitedSet = new WeakSet();
        let foundUrl = "";
        let foundVid = "";
        let stack = [{ node: node, isTarget: !expectedEpNum }];
        let visited = 0;

        while (stack.length > 0 && visited < 500) {
            visited++;
            let item = stack.pop();
            let cur = item.node;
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
                    let looksLikeEpList = cur.length > 1 && cur[0] && typeof cur[0] === "object" && (
                        cur[0].episodeNumber !== undefined || cur[0].episode_number !== undefined ||
                        cur[0].episodeNo !== undefined || cur[0].aweme_id !== undefined
                    );
                    if (looksLikeEpList) continue; // Selalu lewati daftar banyak episode di semua level
                    for (let v of cur) {
                        if (v && (typeof v === "object" || typeof v === "string")) {
                            stack.push({ node: v, isTarget: item.isTarget });
                        }
                    }
                    continue;
                }

                let currentIsTarget = item.isTarget;
                if (expectedEpNum) {
                    let epChk = cur.episodeNumber ?? cur.episode_number ?? cur.episodeNo ?? cur.episode_no ?? cur.episode_num ?? cur.epNum ?? cur.episode;
                    if (epChk !== undefined && epChk !== null && /^\d{1,3}$/.test(String(epChk).trim())) {
                        if (parseInt(String(epChk).trim(), 10) === expectedEpNum) {
                            currentIsTarget = true;
                        } else {
                            continue; // Selalu tolak sub-objek episode lain meski parent sudah isTarget
                        }
                    }
                }

                if (!foundVid && currentIsTarget) {
                    let idCand = cur.video_id || cur.videoId || cur.aweme_id || cur.awemeId || cur.item_id || cur.itemId || cur.id;
                    if (typeof idCand === "string" && /^\d{15,22}$/.test(idCand)) {
                        foundVid = idCand;
                    }
                }

                // Push non-prioritas DULU, lalu prioritas TERAKHIR agar stack.pop() memproses playAddr duluan
                for (let k of Object.keys(cur)) {
                    if (prioritasKeys.includes(k) || skipContainerKey.test(k)) continue;
                    let v = cur[k];
                    if (v && (typeof v === "object" || typeof v === "string")) {
                        stack.push({ node: v, isTarget: currentIsTarget });
                    }
                }
                for (let pk of prioritasKeys) {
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
        let stack = [root];
        let visited = 0;

        while (stack.length > 0 && visited < 12000) {
            visited++;
            let node = stack.pop();
            if (!node || typeof node !== "object") continue;

            if (!Array.isArray(node)) {
                let epRaw = node.episodeNumber ?? node.episode_number ?? node.episodeNo ?? node.episode_no ?? node.episode_num ?? node.epNum ?? node.episode;
                if (epRaw !== undefined && epRaw !== null && /^\d{1,3}$/.test(String(epRaw).trim())) {
                    let epNum = parseInt(String(epRaw).trim(), 10);
                    if (epNum >= 1 && epNum <= 500) {
                        let info = _ambilUrlVideoTerbaik(node, epNum);
                        if (info && (info.url || info.videoId)) {
                            let prev = episodeMediaMap.get(epNum);
                            if (!prev || (!prev.url && info.url)) {
                                episodeMediaMap.set(epNum, info);
                            }
                        }
                    }
                }
            }

            let vals = Array.isArray(node) ? node : Object.values(node);
            for (let v of vals) {
                if (v && typeof v === "object") stack.push(v);
            }
        }
    }

    function _pindaiScriptJsonHalaman() {
        let scripts = document.querySelectorAll('script#__UNIVERSAL_DATA_FOR_REHYDRATION__, script#SIGI_STATE, script[type="application/json"]');
        for (let sc of scripts) {
            let txt = sc.textContent;
            if (!txt || txt.length < 50 || !txt.includes("/video/tos/")) continue;
            try {
                _pindaiJsonEpisode(JSON.parse(txt));
            } catch (e) {}
        }
    }

const reportedManifests = new Set();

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
        window.postMessage({
            source: "WDB_PAGE_HOOK_MANIFEST",
            url: absUrl,
            referer: window.location.href,
            isMaster: isMaster,
            kind: isDash ? "dash" : "hls"
        }, "*");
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

    // 1 & 2. Pasang hook fetch/XHR secara selektif (lazy) agar tidak memicu false-positive error CSP di situs biasa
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
        // Situs biasa: aktifkan hook jaringan secara otomatis hanya jika halaman membuat MediaSource (HLS/DASH player)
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

    // 3. Baca langsung React props/fiber pada elemen <video> yang sedang berputar (cocokkan epNum)
    function _ekstrakInfoDariReactVideo(videoEl, epNum) {
        if (!videoEl) return null;
        try {
            let el = videoEl;
            for (let depth = 0; depth < 6 && el; depth++) {
                let keys = Object.keys(el);
                for (let k of keys) {
                    if (k.startsWith("__reactProps$")) {
                        if (epNum) _pindaiJsonEpisode(el[k]);
                        let res = _ambilUrlVideoTerbaik(el[k], epNum);
                        if (res && (res.url || res.videoId)) return res;
                    }
                    if (k.startsWith("__reactFiber$") || k.startsWith("__reactInternalInstance$")) {
                        let fiber = el[k];
                        for (let fStep = 0; fStep < 12 && fiber; fStep++) {
                            let mp = fiber.memoizedProps;
                            if (mp && typeof mp === "object") {
                                if (epNum) _pindaiJsonEpisode(mp);
                                let res = _ambilUrlVideoTerbaik(mp, epNum);
                                if (res && (res.url || res.videoId)) return res;
                            }
                            fiber = fiber.return;
                        }
                    }
                }
                el = el.parentElement;
            }
        } catch (e) {}
        return null;
    }

    window.addEventListener("message", (event) => {
        if (event.source !== window || !event.data || event.data.type !== "WDB_REQ_VIDEO_INFO") return;
        const { reqId, epNum } = event.data;

        let targetVideo = document.querySelector('video[data-wdb-inspect="1"]');
        let fiberInfo = _ekstrakInfoDariReactVideo(targetVideo, epNum);

        if (epNum && !episodeMediaMap.has(epNum)) {
            _pindaiScriptJsonHalaman();
        }
        let apiInfo = epNum ? (episodeMediaMap.get(epNum) || null) : null;

        window.postMessage({
            source: "WDB_PAGE_HOOK_RES",
            reqId: reqId,
            fiberInfo: fiberInfo,
            apiInfo: apiInfo
        }, "*");
    });
})();
