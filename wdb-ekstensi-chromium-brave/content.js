// ============================================================
// KOMPATIBILITAS CHROME / FIREFOX
// Firefox memakai gaya callback dan tidak mengembalikan Promise dari
// chrome.runtime.sendMessage, jadi dipakai pembungkus Promise agar
// "await" tetap mendapat balasan di kedua browser.
// ============================================================
function _tanyaLatar(pesan) {
    return new Promise((resolve) => {
        try {
            const ret = chrome.runtime.sendMessage(pesan, (res) => {
                void chrome.runtime.lastError;
                resolve(res);
            });
            if (ret && typeof ret.then === "function") {
                ret.then(resolve, () => resolve(undefined));
            }
        } catch (e) {
            resolve(undefined);
        }
    });
}

let latestSniffedUrl = "";
let latestSniffedFilename = "";
let latestSniffedReferer = "";
let latestSniffedKey = "";
const IS_TOP_FRAME = (window === window.top);
let latestSniffedTime = 0;
let hasSniffedM3U8 = false;
let hasSniffedMaster = false;
let hasSniffedVideo = false;

// Kunci 1 stream unik per-URL episode & pantau pergantian <video> secara real-time
let lastTrackedHref = window.location.href;
let lastActiveVideoSrc = "";
let episodeStreamMap = {};
let lockedStreamKeys = new Set();
let preloadedStreamQueue = [];

function _kunciHalamanSaatIni(overrideUrl) {
    return overrideUrl || window.location.href;
}

function _nomorEpisodeTikTok(urlStr) {
    let m = (urlStr || "").match(/\/shortdrama\/episode\/\d+\/(\d+)/i);
    return m ? parseInt(m[1], 10) : null;
}

function _kunciUnikStream(rawUrl) {
    try {
        let u = new URL(rawUrl);
        let vid = u.searchParams.get("video_id") || u.searchParams.get("vid") || u.searchParams.get("item_id") || "";
        return u.pathname + (vid ? ("#" + vid) : "");
    } catch (e) {
        return rawUrl.split('?')[0];
    }
}

function _resetStateStream(preserveRecent) {
    let isBaruSajaMasuk = preserveRecent && latestSniffedUrl && ((Date.now() - latestSniffedTime) < 1200);
    if (isBaruSajaMasuk) {
        return;
    }
    latestSniffedUrl = "";
    latestSniffedFilename = "";
    latestSniffedReferer = "";
    latestSniffedKey = "";
    latestSniffedTime = 0;
    hasSniffedM3U8 = false;
    hasSniffedMaster = false;
    hasSniffedVideo = false;
}

function _cekPerpindahanHalamanSPA(overrideUrl) {
    let curKey = _kunciHalamanSaatIni(overrideUrl);
    if (curKey !== lastTrackedHref) {
        if (typeof window._wdbStopBatchWatch === "function") {
            window._wdbStopBatchWatch();
        }
        let prevKey = lastTrackedHref;
        let prevEp = _nomorEpisodeTikTok(prevKey);
        let curEp = _nomorEpisodeTikTok(curKey);
        let prevLockedKey = episodeStreamMap[prevKey] ? episodeStreamMap[prevKey].key : "";

        lastTrackedHref = curKey;

        // Untuk TikTok Short Drama: tangani perpindahan episode berurutan maupun lompat episode
        if (curKey.includes("tiktok.com/shortdrama/")) {
            let isMajuSatuEpisode = (prevEp !== null && curEp !== null && curEp === prevEp + 1);
            if (!isMajuSatuEpisode && !episodeStreamMap[curKey]) {
                // Jika melompat jauh (misal Ep 1 -> Ep 10), bersihkan antrean preload lama
                preloadedStreamQueue = [];
            }

            if (episodeStreamMap[curKey]) {
                latestSniffedUrl = episodeStreamMap[curKey].url;
                latestSniffedReferer = episodeStreamMap[curKey].referer;
                latestSniffedKey = episodeStreamMap[curKey].key;
                hasSniffedVideo = true;
            } else if (isMajuSatuEpisode && preloadedStreamQueue.length > 0) {
                // Promosikan stream preload episode berikutnya sebelum preload episode +2 menimpa slot ini
                while (preloadedStreamQueue.length > 0) {
                    let nextPre = preloadedStreamQueue.shift();
                    if (!lockedStreamKeys.has(nextPre.key)) {
                        episodeStreamMap[curKey] = nextPre;
                        lockedStreamKeys.add(nextPre.key);
                        latestSniffedUrl = nextPre.url;
                        latestSniffedReferer = nextPre.referer;
                        latestSniffedKey = nextPre.key;
                        hasSniffedVideo = true;
                        break;
                    }
                }
            } else {
                // Pertahankan stream jika baru saja masuk (< 1.2 detik) dan bukan milik episode lama
                let keepFresh = latestSniffedUrl && latestSniffedKey && latestSniffedKey !== prevLockedKey && ((Date.now() - latestSniffedTime) < 1200);
                if (keepFresh) {
                    episodeStreamMap[curKey] = {
                        url: latestSniffedUrl,
                        referer: latestSniffedReferer || "https://www.tiktok.com/",
                        key: latestSniffedKey
                    };
                    lockedStreamKeys.add(latestSniffedKey);
                    preloadedStreamQueue = preloadedStreamQueue.filter(item => item.key !== latestSniffedKey);
                } else {
                    _resetStateStream(false);
                }
            }
        } else {
            // Situs SPA lain: jika stream baru saja masuk tepat sebelum pushState (< 1.2 detik), jangan dihapus
            _resetStateStream(true);
        }
    }
    return curKey;
}

// Pilih elemen <video> yang benar-benar dominan di tengah layar (abaikan slide preload Ep N-1 / N+1 di tepi viewport)
function dapatkanVideoAktifDiLayar() {
    let videos = Array.from(document.querySelectorAll("video"));
    let vw = window.innerWidth || document.documentElement.clientWidth;
    let vh = window.innerHeight || document.documentElement.clientHeight;
    let bestVideo = null;
    let bestScore = -1;

    for (let v of videos) {
        let st = window.getComputedStyle(v);
        if (st.display === "none" || st.visibility === "hidden" || parseFloat(st.opacity) <= 0.05) continue;
        let rect = v.getBoundingClientRect();
        if (rect.width < 80 || rect.height < 80) continue;

        let totalArea = rect.width * rect.height;
        let visW = Math.max(0, Math.min(rect.right, vw) - Math.max(rect.left, 0));
        let visH = Math.max(0, Math.min(rect.bottom, vh) - Math.max(rect.top, 0));
        let visArea = visW * visH;
        let visRatio = totalArea > 0 ? (visArea / totalArea) : 0;

        // Wajib minimal 45% badan video terlihat di layar agar slide preload atas/bawah tidak pernah terpilih
        if (visRatio < 0.45) continue;

        let cx = (rect.left + rect.right) / 2;
        let cy = (rect.top + rect.bottom) / 2;
        let distCenter = Math.hypot(cx - (vw / 2), cy - (vh / 2));

        let isPlaying = (!v.paused && !v.ended && v.readyState >= 2);
        let score = (visRatio * 1e7) + visArea - (distCenter * 500) + (isPlaying ? 1e9 : 0) + (v.readyState >= 2 ? 5e4 : 0);
        if (score > bestScore) {
            bestScore = score;
            bestVideo = v;
        }
    }
    return bestVideo;
}

// Ambil URL HTTP/HTTPS langsung dari elemen <video> yang aktif di layar (bukan blob:)
function ambilUrlLangsungDariVideo(videoEl) {
    if (!videoEl) return "";
    let kandidat = [videoEl.currentSrc, videoEl.src];
    let sources = videoEl.querySelectorAll("source");
    for (let s of sources) {
        if (s.src) kandidat.push(s.src);
    }
    for (let u of kandidat) {
        if (u && (u.startsWith("http://") || u.startsWith("https://"))) {
            return u;
        }
    }
    // Tandai pemutar MSE/blob agar pemanggil tahu harus pakai jalur sniffer jaringan
    let srcMentah = videoEl.currentSrc || videoEl.src || "";
    if (srcMentah.startsWith("blob:")) videoEl.dataset.wdbBlob = "1";
    return "";
}

// Deteksi pergantian video di tempat (meski URL halaman tidak berubah sama sekali)
function _pantauPergantianVideoAktif(videoTarget) {
    let curPage = _cekPerpindahanHalamanSPA();
    let v = videoTarget || dapatkanVideoAktifDiLayar();
    if (!v) return;

    let srcNow = v.currentSrc || v.src || "";
    if (!srcNow || srcNow === lastActiveVideoSrc) return;

    let prevSrc = lastActiveVideoSrc;
    lastActiveVideoSrc = srcNow;

    if (!prevSrc) return; // Abaikan inisialisasi awal pertama kali

    if (curPage.includes("tiktok.com/shortdrama/")) {
        // Jika player mengganti video di URL yang sama, sinkronkan stream barunya
        if (srcNow.startsWith("http://") || srcNow.startsWith("https://")) {
            let dKey = _kunciUnikStream(srcNow);
            episodeStreamMap[curPage] = { url: srcNow, referer: "https://www.tiktok.com/", key: dKey };
            lockedStreamKeys.add(dKey);
            latestSniffedUrl = srcNow;
            latestSniffedKey = dKey;
            latestSniffedTime = Date.now();
            hasSniffedVideo = true;
        }
    } else {
        // Situs streaming non-TikTok: reset state lama jika stream baru belum masuk
        _resetStateStream(true);
    }
}

document.addEventListener("loadstart", (e) => {
    if (e.target && e.target.tagName === "VIDEO") {
        let rect = e.target.getBoundingClientRect();
        if (rect.width >= 80 && rect.height >= 80) {
            _pantauPergantianVideoAktif(e.target);
        }
    }
}, true);

document.addEventListener("playing", (e) => {
    if (e.target && e.target.tagName === "VIDEO") {
        let rect = e.target.getBoundingClientRect();
        if (rect.width >= 80 && rect.height >= 80) {
            _pantauPergantianVideoAktif(e.target);
        }
    }
}, true);

window.addEventListener("popstate", () => _cekPerpindahanHalamanSPA());
window.addEventListener("hashchange", () => _cekPerpindahanHalamanSPA());
// Loop pemantau: rapat saat tab terlihat, lebih longgar saat di latar
// belakang (tab batch tetap terpantau tanpa membebani CPU).
(function _loopPantauHalaman() {
    _cekPerpindahanHalamanSPA();
    _pantauPergantianVideoAktif();
    setTimeout(_loopPantauHalaman, document.hidden ? 1500 : 400);
})();

window.addEventListener("message", (ev) => {
    if (ev.source !== window || !ev.data || ev.data.source !== "WDB_PAGE_HOOK_MANIFEST") return;
    if (!ev.data.url || !ev.data.url.startsWith("http")) return;
    try {
        chrome.runtime.sendMessage({
            aksi: "xdm_manifest_dari_hook",
            url: ev.data.url,
            referer: ev.data.referer || window.location.href,
            isMaster: !!ev.data.isMaster,
            kind: ev.data.kind || "hls"
        });
    } catch (e) {}
});

let _wdbBatchSedangJalan = false;

function _kumpulkanLinkHalamanUntukPopup() {
    const fileExts = /\.(mp4|mkv|webm|mov|avi|mp3|m4a|flac|wav|opus|zip|rar|7z|tar|gz|iso|pdf|doc|docx|xls|xlsx|ppt|pptx|epub|apk|exe|deb|appimage|jpg|jpeg|png|webp)(\?|#|$)/i;
    const mediaExts = /\.(mp4|mkv|webm|m3u8|mpd|mp3|m4a|flac|wav|opus)(\?|#|$)/i;
    const seen = new Set();
    const out = [];

    // 1. Cek elemen <video> dan <audio> langsung di DOM
    document.querySelectorAll("video, audio").forEach(el => {
        const src = ambilUrlLangsungDariVideo(el);
        if (src && !seen.has(src)) {
            seen.add(src);
            out.push({
                url: src,
                referer: window.location.href,
                filename: "",
                label: (document.title || "Media").trim(),
                category: "media",
                tag: el.tagName
            });
        }
    });

    // 2. Pindai seluruh tautan <a href> yang valid di halaman
    document.querySelectorAll("a[href]").forEach(a => {
        const href = a.href;
        if (!href || !href.startsWith("http")) return;
        const clean = href.split("#")[0];
        if (seen.has(clean)) return;
        seen.add(clean);

        const isMedia = mediaExts.test(clean);
        const isFile = !isMedia && fileExts.test(clean);
        const rawTxt = (a.textContent || "").replace(/\s+/g, " ").trim();
        const baseName = decodeURIComponent(clean.split("/").pop().split("?")[0] || "");
        const label = rawTxt || baseName || clean;

        out.push({
            url: clean,
            referer: window.location.href,
            filename: (isFile || isMedia) ? baseName : "",
            label: label.slice(0, 90),
            category: isMedia ? "media" : (isFile ? "file" : "all"),
            tag: isMedia ? "MEDIA" : (isFile ? "FILE" : "LINK")
        });
    });

    return out;
}

function _kirimLinkDariSeleksiTeks() {
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0) return;

    const found = new Set();
    for (let i = 0; i < sel.rangeCount; i++) {
        const frag = sel.getRangeAt(i).cloneContents();
        frag.querySelectorAll("a[href]").forEach(a => {
            if (a.href && a.href.startsWith("http")) found.add(a.href.split("#")[0]);
        });
    }
    const plain = sel.toString() || "";
    const matches = plain.match(/https?:\/\/[^\s<>"']+/gi) || [];
    matches.forEach(u => found.add(u.replace(/[),.;]+$/, "")));

    const items = Array.from(found).map(u => ({
        url: u,
        referer: window.location.href,
        filename: ""
    }));

    if (items.length > 0) {
        chrome.runtime.sendMessage({ aksi: "kirim_batch_ke_wdb", items: items });
    }
}

try {
    chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
        if (request.aksi === "ambil_daftar_link_halaman") {
            if (!IS_TOP_FRAME) return;
            sendResponse({ links: _kumpulkanLinkHalamanUntukPopup() });
            return;
        }
        if (request.aksi === "ambil_link_terblok") {
            if (!IS_TOP_FRAME) return;
            _kirimLinkDariSeleksiTeks();
            return;
        }
        if (request.aksi === "xdm_halaman_berubah") {
            if (!IS_TOP_FRAME) return;
            _cekPerpindahanHalamanSPA(request.url);
            return;
        }

        if (request.aksi === "xdm_batch_status") {
            if (!IS_TOP_FRAME) return;
            _wdbBatchSedangJalan = !!request.active;
            let bSpan = document.querySelector("#wdb-batch-text");
            let bWrap = document.querySelector("#wdb-batch-action");
            if (bSpan) {
                bSpan.textContent = request.teks || "All Ep";
                if (request.selesai) {
                    setTimeout(() => {
                        if (!_wdbBatchSedangJalan && bSpan) {
                            bSpan.textContent = "All Ep";
                            if (bWrap) bWrap.style.background = "rgba(0,0,0,0.18)";
                        }
                    }, 3500);
                }
            }
            if (bWrap && request.active) {
                bWrap.style.background = "#e67e22";
            } else if (bWrap && request.selesai) {
                bWrap.style.background = "#2e7d32";
            }
            return;
        }

        if (request.aksi === "xdm_batch_autoplay") {
            let targetIdx = request.batchIndex;
            let expectedUrl = request.expectedUrl || "";

            // Jangan reset watcher jika sudah aktif memantau episode (batchIndex) yang sama
            if (window._wdbAutoplayTimer && window._wdbAutoplayBatchIdx === targetIdx) {
                return;
            }
            if (typeof window._wdbStopBatchWatch === "function") {
                window._wdbStopBatchWatch();
            }

            let isTikTokSD = expectedUrl.toLowerCase().includes("tiktok.com/shortdrama/") || window.location.href.toLowerCase().includes("tiktok.com/shortdrama/");
            let mEpTarget = (expectedUrl || window.location.href).match(/\/shortdrama\/episode\/(\d+)\/(\d+)/i);
            let epTargetNum = mEpTarget ? parseInt(mEpTarget[2], 10) : null;

            let startTimeMap = new WeakMap();
            let watchStartedAt = Date.now();
            let selesaiTerkirim = false;
            let sedangInspect = false;

            function _cocokDenganTarget() {
                if (!expectedUrl) return true;
                let cleanCur = (window.location.href || "").split('#')[0].split('?')[0].replace(/\/+$/, '').toLowerCase();
                let cleanExp = (expectedUrl || "").split('#')[0].split('?')[0].replace(/\/+$/, '').toLowerCase();
                let mExp = cleanExp.match(/\/shortdrama\/episode\/(\d+)\/(\d+)/i);
                if (mExp) {
                    let mCur = cleanCur.match(/\/shortdrama\/episode\/(\d+)\/(\d+)/i);
                    return !!(mCur && mCur[1] === mExp[1] && mCur[2] === mExp[2]);
                }
                return cleanCur.startsWith("http://") || cleanCur.startsWith("https://");
            }

            function _mintaInfoPageHook(videoEl) {
                return new Promise((resolve) => {
                    const reqId = "wdb_" + Date.now() + "_" + Math.random().toString(36).slice(2);
                    if (videoEl) {
                        document.querySelectorAll('video[data-wdb-inspect="1"]').forEach(el => el.removeAttribute("data-wdb-inspect"));
                        videoEl.setAttribute("data-wdb-inspect", "1");
                    }

                    let done = false;
                    const cleanup = (res) => {
                        if (done) return;
                        done = true;
                        window.removeEventListener("message", onRes);
                        if (videoEl) videoEl.removeAttribute("data-wdb-inspect");
                        resolve(res);
                    };

                    const onRes = (ev) => {
                        if (ev.source !== window || !ev.data || ev.data.source !== "WDB_PAGE_HOOK_RES" || ev.data.reqId !== reqId) return;
                        cleanup({ fiberInfo: ev.data.fiberInfo || null, apiInfo: ev.data.apiInfo || null });
                    };

                    window.addEventListener("message", onRes);
                    window.postMessage({ type: "WDB_REQ_VIDEO_INFO", reqId: reqId, epNum: epTargetNum }, "*");
                    setTimeout(() => cleanup({ fiberInfo: null, apiInfo: null }), 350);
                });
            }

            function _hentiWatcher() {
                if (window._wdbAutoplayTimer) {
                    clearInterval(window._wdbAutoplayTimer);
                    window._wdbAutoplayTimer = null;
                }
                window._wdbAutoplayBatchIdx = null;
                for (let evName of ["timeupdate", "playing", "loadeddata", "canplay"]) {
                    document.removeEventListener(evName, _onMediaEvent, true);
                }
            }
            window._wdbStopBatchWatch = _hentiWatcher;
            window._wdbAutoplayBatchIdx = targetIdx;

                        async function _kirimDariVideo(vEl, verifiedPlaying, allowFallback) {
                if (selesaiTerkirim || sedangInspect || !vEl) return false;
                if (!_cocokDenganTarget()) return false;
                sedangInspect = true;

                try {
                    // 1. PRIORITAS UTAMA: URL langsung dari <video> yang sedang berputar di layar
                    let direct = ambilUrlLangsungDariVideo(vEl);
                    let refUrl = window.location.href.includes("tiktok.com") ? "https://www.tiktok.com/" : window.location.href;

                    if (direct) {
                        let dLow = direct.toLowerCase();
                        if (!dLow.includes("mime_type=audio_") && !dLow.includes("ttwstatic")) {
                            let res = null;
                            try {
                                res = await _tanyaLatar({
                                    aksi: "xdm_batch_direct_url",
                                    url: direct,
                                    referer: refUrl,
                                    batchIndex: targetIdx,
                                    pageUrl: window.location.href,
                                    verifiedPlaying: verifiedPlaying
                                });
                            } catch (e) {}

                            if (res && res.accepted !== false) {
                                selesaiTerkirim = true;
                                _hentiWatcher();
                                return true;
                            }
                            return false; 
                        }
                    }

                    // 2. FALLBACK: Minta info dari halaman (React/API) - HANYA jika video berupa blob/MSE
                    let hookRes = null;
                    if (epTargetNum) {
                        try {
                            hookRes = await _mintaInfoPageHook(vEl);
                        } catch (err) {
                            hookRes = null;
                        }
                    }

                    if (selesaiTerkirim || !_cocokDenganTarget()) {
                        sedangInspect = false;
                        return false;
                    }

                    let bestHint = hookRes ? (hookRes.apiInfo || hookRes.fiberInfo) : null;

                    if (bestHint && bestHint.url) {
                        let res = null;
                        try {
                            res = await _tanyaLatar({
                                aksi: "xdm_batch_direct_url",
                                url: bestHint.url,
                                referer: "https://www.tiktok.com/",
                                batchIndex: targetIdx,
                                pageUrl: window.location.href,
                                verifiedPlaying: verifiedPlaying,
                                videoId: bestHint.videoId || ""
                            });
                        } catch (e) {}

                        if (res && res.accepted !== false) {
                            selesaiTerkirim = true;
                            _hentiWatcher();
                            return true;
                        }
                        return false;
                    }

                    // 3. MODE BLOB/MSE (HLS/DASH/TikTok blob): beri tahu background agar mengambil stream jaringan terbaik
                    if (verifiedPlaying || allowFallback) {
                        let resBlob = null;
                        try {
                            resBlob = await _tanyaLatar({
                                aksi: "xdm_batch_playing_blob",
                                batchIndex: targetIdx,
                                pageUrl: window.location.href,
                                verifiedPlaying: verifiedPlaying,
                                allowFallback: !!allowFallback,
                                pageHint: bestHint || null
                            });
                        } catch (e) {}

                        if (resBlob && resBlob.accepted !== false) {
                            selesaiTerkirim = true;
                            _hentiWatcher();
                            return true;
                        }
                    }
                } finally {
                    sedangInspect = false;
                }
                return false;
            }

            let lastAdNotified = 0;
            function _cekVideoBerputar(eventTargetVideo) {
                if (selesaiTerkirim || sedangInspect || !_cocokDenganTarget()) return;
                let elapsed = Date.now() - watchStartedAt;

                let vAktif = null;
                if (eventTargetVideo && eventTargetVideo.tagName === "VIDEO") {
                    let st = window.getComputedStyle(eventTargetVideo);
                    let r = eventTargetVideo.getBoundingClientRect();
                    let vw = window.innerWidth || document.documentElement.clientWidth;
                    let vh = window.innerHeight || document.documentElement.clientHeight;
                    
                    let visW = Math.max(0, Math.min(r.right, vw) - Math.max(r.left, 0));
                    let visH = Math.max(0, Math.min(r.bottom, vh) - Math.max(r.top, 0));
                    let visRatio = (r.width * r.height) > 0 ? ((visW * visH) / (r.width * r.height)) : 0;

                    if (st.display !== "none" && st.visibility !== "hidden" && parseFloat(st.opacity) > 0.05 && r.width >= 80 && r.height >= 80 && visRatio >= 0.45) {
                        vAktif = eventTargetVideo;
                    }
                }
                if (!vAktif) {
                    vAktif = isTikTokSD
                        ? (dapatkanVideoAktifDiLayar() || (elapsed >= 3000 ? document.querySelector("video") : null))
                        : (dapatkanVideoAktifDiLayar() || document.querySelector("video"));
                }
                if (!vAktif) return;

                if (!startTimeMap.has(vAktif)) {
                    startTimeMap.set(vAktif, vAktif.currentTime || 0);
                }
                if (vAktif.paused) {
                    try {
                        vAktif.muted = true;
                        vAktif.play().catch(() => {});
                    } catch (e) {}
                }

                let tAwal = startTimeMap.get(vAktif) || 0;
                let tNow = vAktif.currentTime || 0;
                let benarBerputar = (!vAktif.paused && !vAktif.ended && vAktif.readyState >= 2 && tNow >= 0.25 && (tNow - tAwal) >= 0.15);

                if (benarBerputar) {
                    // Deteksi iklan pre-roll hanya jika durasi benar-benar diketahui & singkat (< 180 detik)
                    if (!isTikTokSD) {
                        let dur = vAktif.duration;
                        let isAd = (dur > 0 && isFinite(dur) && dur < 180);

                        if (isAd) {
                            if (Date.now() - lastAdNotified > 1000) {
                                lastAdNotified = Date.now();
                                try {
                                    chrome.runtime.sendMessage({ aksi: "xdm_batch_ad_playing", batchIndex: targetIdx });
                                } catch (e) {}
                            }
                            return;
                        }
                    }
                    _kirimDariVideo(vAktif, true, elapsed >= 4500);
                    return;
                }

                if (elapsed >= 3500 && vAktif.readyState >= 1) {
                    _kirimDariVideo(vAktif, false, elapsed >= 5500);
                }
            }

            // Beri waktu 60 detik untuk situs film (Non-TikTok) agar iklan selesai
            let maxWatchTime = isTikTokSD ? 9500 : 60000;

            function _onMediaEvent(e) {
                if (selesaiTerkirim || !e.target || e.target.tagName !== "VIDEO") return;
                _cekVideoBerputar(e.target);
            }

            for (let evName of ["timeupdate", "playing", "loadeddata", "canplay"]) {
                document.addEventListener(evName, _onMediaEvent, true);
            }
            _cekVideoBerputar(null);

            window._wdbAutoplayTimer = setInterval(() => {
                if (selesaiTerkirim || (Date.now() - watchStartedAt) >= maxWatchTime) {
                    _hentiWatcher();
                    return;
                }
                _cekVideoBerputar(null);
            }, 450);
            return;
        }

			if (request.aksi === "xdm_video_terdeteksi") {
				if (!IS_TOP_FRAME) return;
				let curPage = _cekPerpindahanHalamanSPA();

            // Jangan biarkan trek audio-only menimpa stream video
            if (request.isAudioOnly && hasSniffedVideo) {
                return;
            }

            let sKey = _kunciUnikStream(request.url);

            // Penanganan khusus TikTok Short Drama: kunci 1 stream per episode & pisahkan preload
            if (curPage.includes("tiktok.com/shortdrama/")) {
                if (!request.isTikTokStream && !request.isM3U8) {
                    return;
                }
                let sudahTerkunci = episodeStreamMap[curPage];

                if (!sudahTerkunci) {
                    if (!lockedStreamKeys.has(sKey)) {
                        episodeStreamMap[curPage] = {
                            url: request.url,
                            referer: request.referer || "https://www.tiktok.com/",
                            key: sKey
                        };
                        lockedStreamKeys.add(sKey);
                        preloadedStreamQueue = preloadedStreamQueue.filter(item => item.key !== sKey);
                        latestSniffedUrl = request.url;
                        latestSniffedReferer = request.referer || "https://www.tiktok.com/";
                        latestSniffedKey = sKey;
                        latestSniffedTime = Date.now();
                        hasSniffedVideo = true;
                    }
                } else if (sudahTerkunci.key === sKey) {
                    // Perbarui token query terbaru milik episode yang sama
                    sudahTerkunci.url = request.url;
                    latestSniffedUrl = request.url;
                    latestSniffedKey = sKey;
                    latestSniffedTime = Date.now();
                } else if (!lockedStreamKeys.has(sKey)) {
                    // Simpan stream preload episode berikutnya ke antrean, JANGAN timpa episode aktif!
                    let existIdx = preloadedStreamQueue.findIndex(item => item.key === sKey);
                    if (existIdx >= 0) {
                        preloadedStreamQueue[existIdx].url = request.url;
                    } else {
                        preloadedStreamQueue.push({
                            url: request.url,
                            referer: request.referer || "https://www.tiktok.com/",
                            key: sKey
                        });
                        if (preloadedStreamQueue.length > 6) preloadedStreamQueue.shift();
                    }
                }
                munculkanTombol();
                return;
            }

            // KUNCI PRIORITAS FILM: Jangan timpa manifest dengan .mp4 iklan,
            // dan jangan timpa master playlist dengan sub-playlist resolusi rendah
            if (hasSniffedM3U8 && !request.isM3U8) {
                return;
            }
            if (hasSniffedMaster && request.isM3U8 && !request.isMaster) {
                return;
            }
            if (request.isM3U8) {
                hasSniffedM3U8 = true;
                if (request.isMaster) {
                    hasSniffedMaster = true;
                }
            }
            if (!request.isAudioOnly) {
                hasSniffedVideo = true;
            }
            latestSniffedUrl = request.url;
            latestSniffedFilename = request.filename || "";
            latestSniffedKey = sKey;
            latestSniffedTime = Date.now();
            if (request.referer) latestSniffedReferer = request.referer;
            munculkanTombol();
        }
    });
} catch (e) {}

// OTAK CERDAS: Filter Mutlak Berdasarkan Platform
function getDynamicScrolledUrl() {
    let curPage = _cekPerpindahanHalamanSPA();
    let currentUrl = window.location.href;

    // --- 1. DAFTAR PUTIH (WHITELIST) PLATFORM UMUM YT-DLP ---
    const whitelistYtDlp = [
        "youtube.com", "youtu.be", "bilibili.tv", "bilibili.com",
        "twitter.com", "x.com", "twitch.tv", "reddit.com",
        "vimeo.com", "dailymotion.com", "soundcloud.com",
        "pinterest.com", "linkedin.com", "rumble.com", "odysee.com",
        "vidio.com", "netflix.com", "crunchyroll.com", "pornhub.com"
    ];

    if (whitelistYtDlp.some(domain => currentUrl.includes(domain))) {
        return currentUrl;
    }

    let activeVideo = dapatkanVideoAktifDiLayar();

    // --- 2. FACEBOOK (Penanganan Khusus Scrolling Beranda) ---
    if (currentUrl.includes("facebook.com") || currentUrl.includes("fb.watch")) {
        if (currentUrl.includes("/reel/") || currentUrl.includes("/watch") || currentUrl.includes("/videos/")) {
            return currentUrl.split('?')[0];
        }
        if (activeVideo) {
            let container = activeVideo.parentElement;
            for (let i = 0; i < 12; i++) {
                if (!container || container === document.body) break;
                if (container.querySelectorAll("video").length > 1) break;
                let a = container.querySelector('a[href*="/reel/"], a[href*="/watch"], a[href*="/videos/"]');
                if (a) return a.href.split('?')[0];
                container = container.parentElement;
            }
        }
        return currentUrl;
    }

    // --- 3. INSTAGRAM (Penanganan Khusus Scrolling Feed/Reels) ---
    if (currentUrl.includes("instagram.com")) {
        if (currentUrl.includes("/p/") || currentUrl.includes("/reel")) {
            return currentUrl.split('?')[0];
        }
        if (activeVideo) {
            let container = activeVideo.parentElement;
            for (let i = 0; i < 12; i++) {
                if (!container || container === document.body) break;
                if (container.querySelectorAll("video").length > 1) break;
                let a = container.querySelector('a[href*="/p/"], a[href*="/reel/"]');
                if (a) return a.href.split('?')[0];

                let matchIG = container.innerHTML.match(/href="[^"]*(\/(p|reel|reels)\/[a-zA-Z0-9_-]+\/?)[^"]*"/i);
                if (matchIG) return "https://www.instagram.com" + matchIG[1];

                container = container.parentElement;
            }
        }
        return currentUrl;
    }

    // --- 4. TIKTOK (Penanganan Khusus Short Drama & Scrolling FYP) ---
    if (currentUrl.includes("tiktok.com")) {
        if (currentUrl.includes("/shortdrama/")) {
            // Prioritas 1: Baca URL langsung dari elemen <video> yang sedang tampil & diputar di layar
            let directSrc = ambilUrlLangsungDariVideo(activeVideo);
            if (directSrc) {
                let dKey = _kunciUnikStream(directSrc);
                episodeStreamMap[curPage] = { url: directSrc, referer: "https://www.tiktok.com/", key: dKey };
                lockedStreamKeys.add(dKey);
                preloadedStreamQueue = preloadedStreamQueue.filter(item => item.key !== dKey);
                return directSrc;
            }
            // Prioritas 2: Gunakan stream yang sudah terkunci untuk URL episode ini
            if (episodeStreamMap[curPage] && episodeStreamMap[curPage].url) {
                return episodeStreamMap[curPage].url;
            }
            // Prioritas 3: Jika episode diputar dari cache preload tanpa request jaringan baru, ambil urutan terdepan
            while (preloadedStreamQueue.length > 0) {
                let nextPre = preloadedStreamQueue.shift();
                if (!lockedStreamKeys.has(nextPre.key)) {
                    episodeStreamMap[curPage] = nextPre;
                    lockedStreamKeys.add(nextPre.key);
                    return nextPre.url;
                }
            }
            return latestSniffedUrl || currentUrl;
        }
        if (currentUrl.includes("/video/")) {
            return currentUrl.split('?')[0];
        }
        if (activeVideo) {
            let container = activeVideo.parentElement;
            for (let i = 0; i < 12; i++) {
                if (!container || container === document.body) break;
                if (container.querySelectorAll("video").length > 1) break;
                let a = container.querySelector('a[href*="/video/"]');
                if (a && a.href.includes("@")) return a.href.split('?')[0];

                let matchTT = container.innerHTML.match(/(\/@[a-zA-Z0-9_.-]+\/video\/\d+)/i);
                if (matchTT) return "https://www.tiktok.com" + matchTT[1];

                container = container.parentElement;
            }
        }
        return currentUrl;
    }

    // --- 5. SITUS STREAMING LAINNYA ---
    let directOther = ambilUrlLangsungDariVideo(activeVideo);
    if (!hasSniffedM3U8 && directOther) {
        return directOther;
    }
    if (latestSniffedUrl !== "") {
        return latestSniffedUrl;
    }

    // Buntu total: minta ulang kandidat media terakhir yang tersimpan di background
    try { chrome.runtime.sendMessage({ aksi: "minta_kandidat_media" }); } catch (e) {}
    return currentUrl;
}

// Sinyal lintas-frame dari page_hook/background: pancing tombol walau frame ini tak punya <video>
window.addEventListener("message", (ev) => {
    if (ev.source === window && ev.data && ev.data.type === "WDB_SINYAL_MEDIA") {
        munculkanTombol();
    }
});


function munculkanTombol() {
    if (!IS_TOP_FRAME || window.wdbButtonInjected) return;
    // Dokumen XML/PDF bisa belum punya <body>; jangan error berulang.
    if (!document.body) return;
    window.wdbButtonInjected = true;

    let btn = document.createElement("div");
    btn.id = "wdb-floating-btn";
    
    btn.style.cssText = `
        position: fixed; top: 80px; left: 30px; z-index: 2147483647; 
        background: linear-gradient(180deg, #1e88e5, #1565c0); color: white; 
        border: 1px solid #0d47a1; border-radius: 6px; 
        font-family: Arial, sans-serif; font-size: 13px; font-weight: bold; 
        cursor: pointer; box-shadow: 0px 4px 10px rgba(0,0,0,0.5); 
        opacity: 0.9; user-select: none; transition: opacity 0.2s, background 0.2s;
        display: flex; align-items: stretch; overflow: hidden;
    `;

    btn.innerHTML = `
        <div id="wdb-dl-action" style="display: flex; align-items: center; gap: 8px; padding: 7px 10px; flex-grow: 1; transition: background 0.2s;">
            <img id="wdb-btn-icon" alt="" style="width: 20px; height: 20px; pointer-events: none; border-radius: 4px;">
            <span id="wdb-btn-text" style="white-space: nowrap; pointer-events: none;">Download this Video</span>
        </div>
        <div id="wdb-batch-action" title="Download Semua Episode (Klik lagi untuk batal)" style="background: rgba(0,0,0,0.18); border-left: 1px solid rgba(255,255,255,0.22); display: flex; align-items: center; gap: 4px; padding: 0 9px; transition: background 0.2s;">
            <span style="font-size: 13px; pointer-events: none;">📚</span>
            <span id="wdb-batch-text" style="font-size: 11px; white-space: nowrap; pointer-events: none;">All Ep</span>
        </div>
        <div id="wdb-toggle-action" style="background: rgba(0,0,0,0.28); border-left: 1px solid rgba(255,255,255,0.15); display: flex; align-items: center; justify-content: center; padding: 0 7px; transition: background 0.2s;">
            <span id="wdb-toggle-icon" style="font-size: 10px; pointer-events: none;">◀</span>
        </div>
    `;

    const iconImg = btn.querySelector("#wdb-btn-icon");
    if (iconImg) iconImg.src = chrome.runtime.getURL("icon.png");

    let textSpan = btn.querySelector("#wdb-btn-text");
    let dlAction = btn.querySelector("#wdb-dl-action");
    let batchBtn = btn.querySelector("#wdb-batch-action");
    let batchText = btn.querySelector("#wdb-batch-text");
    let toggleBtn = btn.querySelector("#wdb-toggle-action");
    let toggleIcon = btn.querySelector("#wdb-toggle-icon");

    batchBtn.onmouseover = () => { if (!_wdbBatchSedangJalan) batchBtn.style.background = "rgba(0,0,0,0.42)"; };
    batchBtn.onmouseout = () => { if (!_wdbBatchSedangJalan) batchBtn.style.background = "rgba(0,0,0,0.18)"; };
    toggleBtn.onmouseover = () => { toggleBtn.style.background = "rgba(0,0,0,0.5)"; };
    toggleBtn.onmouseout = () => { toggleBtn.style.background = "rgba(0,0,0,0.28)"; };
    btn.onmouseover = () => { btn.style.opacity = "1.0"; };
    btn.onmouseout = () => { btn.style.opacity = "0.9"; };

    function setCompactMode(isCompact) {
        if (isCompact) {
            textSpan.style.display = "none";
            batchText.style.display = "none";
            dlAction.style.padding = "7px";
            batchBtn.style.padding = "0 7px";
            toggleIcon.innerText = "▶";
        } else {
            textSpan.style.display = "inline";
            batchText.style.display = "inline";
            dlAction.style.padding = "7px 10px";
            batchBtn.style.padding = "0 9px";
            toggleIcon.innerText = "◀";
        }
    }

    chrome.storage.local.get(['wdb_compact'], function(res) {
        setCompactMode(res.wdb_compact === true);
    });

    function _bersihkanJudulSerial() {
        const uiBlacklist = /^(tiktok|notifikasi|notifications?|kotak masuk|inbox|pesan|messages?|aktivitas|activity|komentar|comments?|tentang|about|anda mungkin|you may|episode|beranda|home|for you|untuk anda|mengikuti|following|jelajahi|explore|teman|friends|live|siaran langsung|profil|profile|unggah|upload|masuk|log ?in|daftar|sign ?up|cari|search|selengkapnya|lainnya|more)$/i;

        // 1. Cek document.title terlebih dulu (buang angka notifikasi seperti "(1) " di awal tab)
        let rawJudul = (document.title || "")
            .replace(/^\(\d+\+?\)\s*/, "")
            .replace(/^TikTok\s*[-–|]\s*Make Your Day$/i, "")
            .replace(/\s*[-–|]\s*TikTok.*$/i, "")
            .trim();
        if (uiBlacklist.test(rawJudul)) {
            rawJudul = "";
        }

        // 2. Jika document.title generik pada TikTok Short Drama, cari judul serial asli yang tampil di layar
        if (!rawJudul && window.location.href.includes("tiktok.com/shortdrama/")) {
            // Baca dari Meta Tag (og:title) yang biasanya berisi judul drama paling akurat
            let ogTitle = document.querySelector('meta[property="og:title"]');
            if (ogTitle && ogTitle.content) {
                rawJudul = ogTitle.content.replace(/\s*\|\s*TikTok.*$/i, "").replace(/TikTok\s*[-–|]\s*Make Your Day/i, "").trim();
            }

            if (!rawJudul) {
                let selectorPrioritas = [
                    "[class*='DramaTitle']",
                    "[class*='SeriesTitle']",
                    "[data-e2e*='drama-title']",
                    "[data-e2e*='short-drama']",
                    "h1",
                    "h2"
                ];
                for (let sel of selectorPrioritas) {
                    let els = document.querySelectorAll(sel);
                    for (let el of els) {
                        // Abaikan elemen di dalam navigasi, header, atau panel notifikasi
                        if (el.closest("nav, header, [role='navigation'], [class*='Notif'], [class*='Inbox'], [class*='Header']")) continue;
                        let rect = el.getBoundingClientRect();
                        if (rect.width < 20 || rect.height < 10) continue;
                        let t = (el.textContent || "").replace(/\s+/g, " ").trim();
                        if (t.length >= 3 && t.length <= 120 && !uiBlacklist.test(t) && !/^\d[\d.,\sKM]*$/i.test(t)) {
                            rawJudul = t;
                            break;
                        }
                    }
                    if (rawJudul) break;
                }
            }
        }

        let j = (rawJudul || "Series")
            .replace(/nonton|streaming|film|subtitle|indonesia|lk21|layarkaca21|gratis|unduh|download/gi, "")
            .replace(/[-–|]*\s*(?:episode|eps?|ep)\s*\.?\s*\d+.*$/i, "")
            .replace(/[\\/:*?"<>|]+/g, "")
            .replace(/\s+/g, " ")
            .trim();
        return j || "Series";
    }

    function _kumpulkanDaftarEpisodeDiHalaman() {
        let curUrl = window.location.href;
        let judulSerial = _bersihkanJudulSerial();
        let mapEp = new Map();

        // 1. POLA TIKTOK SHORT DRAMA (/shortdrama/episode/<id>/<ep>)
        let mTT = curUrl.match(/^(https?:\/\/[^/]+\/shortdrama\/episode\/(\d+))\/(\d+)/i);
        if (mTT) {
            let baseTT = mTT[1];
            let epAktif = parseInt(mTT[3], 10) || 1;
            let maxEp = epAktif;
            let angkaGrid = new Set([epAktif]);

            // 1a. Pindai tautan episode jika berbentuk <a href>
            document.querySelectorAll('a[href*="/shortdrama/episode/' + mTT[2] + '/"]').forEach(a => {
                let m = a.href.match(/\/shortdrama\/episode\/\d+\/(\d+)/i);
                if (m) {
                    let n = parseInt(m[1], 10);
                    if (n >= 1 && n <= 300) {
                        maxEp = Math.max(maxEp, n);
                        angkaGrid.add(n);
                    }
                }
            });

            // 1b. Pindai tab rentang (seperti "1-24", "25-48") dan tombol kotak angka episode (termasuk <span>/<p>)
            document.querySelectorAll('button, [role="button"], [role="tab"], li, div, span, p, a').forEach(el => {
                if (el.children.length > 2) return;
                let t = (el.textContent || "").replace(/\s+/g, " ").trim();
                if (!t || t.length > 12) return;

                let mRange = t.match(/^(\d{1,3})\s*[-–~]\s*(\d{1,3})$/);
                if (mRange) {
                    let a = parseInt(mRange[1], 10);
                    let b = parseInt(mRange[2], 10);
                    if (a >= 1 && b > a && b <= 300) {
                        maxEp = Math.max(maxEp, b);
                    }
                    return;
                }

                if (/^\d{1,3}$/.test(t)) {
                    let n = parseInt(t, 10);
                    if (n >= 1 && n <= 300) {
                        angkaGrid.add(n);
                    }
                }
            });

            // Validasi angka berurutan (1, 2, 3...) agar angka acak di luar daftar episode tidak ikut terbaca
            let runMax = 0;
            for (let k = 1; k <= 300; k++) {
                if (angkaGrid.has(k)) {
                    runMax = k;
                } else if (k > 2 && k > runMax + 1) {
                    break;
                }
            }
            if (runMax >= 2) {
                maxEp = Math.max(maxEp, runMax);
            }

            // Jika panel episode belum terbuka, tetap izinkan input rentang manual di prompt
            if (maxEp < 2) maxEp = Math.max(epAktif, 10);

            for (let i = 1; i <= maxEp; i++) {
                let pad = String(i).padStart(2, "0");
                mapEp.set(i, {
                    epNum: i,
                    url: `${baseTT}/${i}`,
                    filename: `${judulSerial} - Episode ${pad}.mp4`
                });
            }
            return { episodes: Array.from(mapEp.values()), isTikTokShortDrama: true, baseTT, judulSerial };
        }

        // 2. POLA SITUS STREAMING SERIAL (Layarkaca21 / NontonDrama / daftar link episode)
        let curOrigin = window.location.origin;
        let curPath = window.location.pathname.toLowerCase();
        let slugBase = curPath
            .replace(/[-_/]?(?:episode|eps?|ep)[-_/]?\d+.*$/i, "")
            .replace(/\/+$/, "");

        let mCurEp = curPath.match(/(?:episode|eps?|ep)[-_/]?(\d+)/i);
        if (mCurEp) {
            let nCur = parseInt(mCurEp[1], 10);
            let pad = String(nCur).padStart(2, "0");
            mapEp.set(nCur, {
                epNum: nCur,
                url: curUrl.split('#')[0],
                filename: `${judulSerial} - Episode ${pad}.mp4`
            });
        }

        document.querySelectorAll("a[href]").forEach(a => {
            let href = a.href;
            if (!href || !href.startsWith(curOrigin)) return;
            let cleanHref = href.split('#')[0];
            let pLow = "";
            try {
                pLow = new URL(cleanHref).pathname.toLowerCase();
            } catch (e) {
                return;
            }

            let txt = (a.textContent || "").trim();
            let mEpUrl = pLow.match(/(?:episode|eps?|ep)[-_/]?(\d+)/i);
            let sameSeries = slugBase && slugBase.length >= 4 && pLow.startsWith(slugBase);

            if (mEpUrl && (sameSeries || /^\d{1,3}$/.test(txt) || /^(?:eps?|episode)\s*\d+/i.test(txt))) {
                let n = parseInt(mEpUrl[1], 10);
                if (n >= 1 && n <= 500 && !mapEp.has(n)) {
                    let pad = String(n).padStart(2, "0");
                    mapEp.set(n, {
                        epNum: n,
                        url: cleanHref,
                        filename: `${judulSerial} - Episode ${pad}.mp4`
                    });
                }
            }
        });

        return {
            episodes: Array.from(mapEp.values()).sort((a, b) => a.epNum - b.epNum),
            isTikTokShortDrama: false,
            baseTT: "",
            judulSerial
        };
    }

    batchBtn.onmousedown = (e) => { e.preventDefault(); e.stopPropagation(); };
    batchBtn.onclick = function(e) {
        e.preventDefault();
        e.stopPropagation();

        if (_wdbBatchSedangJalan) {
            try {
                chrome.runtime.sendMessage({ aksi: "batal_batch_episode" });
            } catch (error) {
                if (error && error.message && error.message.includes("Extension context invalidated")) {
                    alert("⚠️ Ekstensi WDB diperbarui! Halaman akan dimuat ulang otomatis untuk sinkronisasi.");
                    window.location.reload();
                }
            }
            return;
        }

        let hasilScan = _kumpulkanDaftarEpisodeDiHalaman();
        let semuaEp = hasilScan.episodes;
        if (semuaEp.length <= 1) {
            alert("Daftar episode tidak ditemukan di halaman ini.\nPastikan Anda membuka halaman serial yang memiliki daftar episode.");
            return;
        }

        let epMin = semuaEp[0].epNum;
        let epMax = semuaEp[semuaEp.length - 1].epNum;
        let rentang = prompt(
            `Serial: ${hasilScan.judulSerial}\nDitemukan ${semuaEp.length} episode (${epMin}–${epMax}).\nMasukkan rentang episode yang ingin diunduh (contoh: ${epMin}-${epMax}) lalu klik OK:`,
            `${epMin}-${epMax}`
        );
        if (!rentang) return;

        let pilihan = [];
        let mRng = rentang.trim().match(/^(\d+)\s*[-–]\s*(\d+)$/);
        if (mRng) {
            let a = Math.min(parseInt(mRng[1], 10), parseInt(mRng[2], 10));
            let b = Math.max(parseInt(mRng[1], 10), parseInt(mRng[2], 10));
            if (hasilScan.isTikTokShortDrama && hasilScan.baseTT) {
                for (let i = a; i <= b; i++) {
                    let pad = String(i).padStart(2, "0");
                    pilihan.push({
                        epNum: i,
                        url: `${hasilScan.baseTT}/${i}`,
                        filename: `${hasilScan.judulSerial} - Episode ${pad}.mp4`
                    });
                }
            } else {
                pilihan = semuaEp.filter(x => x.epNum >= a && x.epNum <= b);
            }
        } else if (/^\d+(?:\s*,\s*\d+)*$/.test(rentang.trim())) {
            let nums = rentang.split(",").map(s => parseInt(s.trim(), 10));
            if (hasilScan.isTikTokShortDrama && hasilScan.baseTT) {
                let seenN = new Set();
                for (let i of nums) {
                    if (seenN.has(i)) continue;
                    seenN.add(i);
                    let pad = String(i).padStart(2, "0");
                    pilihan.push({
                        epNum: i,
                        url: `${hasilScan.baseTT}/${i}`,
                        filename: `${hasilScan.judulSerial} - Episode ${pad}.mp4`
                    });
                }
            } else {
                let setNum = new Set(nums);
                pilihan = semuaEp.filter(x => setNum.has(x.epNum));
            }
        } else {
            pilihan = semuaEp;
        }

        if (pilihan.length === 0) return;
        try {
            chrome.runtime.sendMessage({
                aksi: "mulai_batch_episode",
                episodes: pilihan,
                judulSerial: hasilScan.judulSerial,
                pageUrl: window.location.href
            });
            _wdbBatchSedangJalan = true;
            batchBtn.style.background = "#e67e22";
            batchText.textContent = `⏳ 0/${pilihan.length}`;
        } catch (error) {
            if (error && error.message && error.message.includes("Extension context invalidated")) {
                alert("⚠️ Ekstensi WDB diperbarui! Halaman akan dimuat ulang otomatis untuk sinkronisasi.");
                window.location.reload();
            }
        }
    };

    toggleBtn.onclick = function(e) {
        e.stopPropagation(); 
        chrome.storage.local.get(['wdb_compact'], function(res) {
            let newState = !(res.wdb_compact === true);
            chrome.storage.local.set({wdb_compact: newState});
            setCompactMode(newState);
        });
    };

    let startX, startY, initialX, initialY, dragged = false;

    btn.onmousedown = function(e) {
        if (e.target.closest('#wdb-toggle-action') || e.target.closest('#wdb-batch-action')) return; 

        e.preventDefault(); e.stopPropagation();
        startX = e.clientX; startY = e.clientY;
        initialX = btn.offsetLeft; initialY = btn.offsetTop;
        dragged = false;
        
        // Jangan memakai document.onmousemove/onmouseup: itu menimpa handler
        // milik halaman. Pakai listener sendiri lalu dilepas saat selesai.
        const onMove = function(ev) {
            let dx = ev.clientX - startX; let dy = ev.clientY - startY;
            if (Math.abs(dx) > 5 || Math.abs(dy) > 5) { dragged = true; btn.style.cursor = 'grabbing'; }
            btn.style.left = Math.max(0, Math.min(window.innerWidth - 40, initialX + dx)) + 'px';
            btn.style.top = Math.max(0, Math.min(window.innerHeight - 40, initialY + dy)) + 'px';
            btn.style.right = 'auto';
        };

        const onUp = function() {
            document.removeEventListener("mousemove", onMove, true);
            document.removeEventListener("mouseup", onUp, true);
            btn.style.cursor = 'pointer';
            if (!dragged) eksekusiDownload();
        };

        document.addEventListener("mousemove", onMove, true);
        document.addEventListener("mouseup", onUp, true);
    };

    function eksekusiDownload() {
        let targetUrl = getDynamicScrolledUrl();
        let refererUrl = window.location.href; 
        let finalFilename = "";
        
        let urlWeb = window.location.href.toLowerCase();
        
        // Cek apakah web saat ini ada di daftar resmi/sosial media
        const daftarResmi = [
            "youtube.com", "youtu.be", "bilibili.tv", "bilibili.com", 
            "twitter.com", "x.com", "twitch.tv", "reddit.com", 
            "vimeo.com", "dailymotion.com", "soundcloud.com", 
            "pinterest.com", "linkedin.com", "rumble.com", "odysee.com",
            "tiktok.com", "instagram.com", "facebook.com", "fb.watch",
            "vidio.com", "netflix.com", "crunchyroll.com"
        ];
        
        let isPlatformResmi = daftarResmi.some(domain => urlWeb.includes(domain));
        let isTikTokShortDrama = urlWeb.includes("tiktok.com/shortdrama/");

        if (isTikTokShortDrama) {
            refererUrl = "https://www.tiktok.com/";
            let mEp = window.location.pathname.match(/\/shortdrama\/episode\/(\d+)\/(\d+)/i);
            let epTag = mEp ? (" - Episode " + mEp[2]) : "";
            let judulDrama = (document.title || "")
                .replace(/\s*\|\s*TikTok.*$/i, "")
                .replace(/[\\/:*?"<>|]+/g, "")
                .replace(/\s+/g, " ")
                .trim();
            if (judulDrama && epTag && judulDrama.toLowerCase().includes("episode")) {
                epTag = "";
            }
            finalFilename = judulDrama ? (judulDrama + epTag + ".mp4") : ("TikTok_ShortDrama" + epTag + ".mp4");
        } else if (!isPlatformResmi) {
            if (latestSniffedReferer) {
                refererUrl = latestSniffedReferer;
            }
            let judulBersih = (document.title || "")
                .replace(/nonton|streaming|film|subtitle|indonesia|lk21|layarkaca21|gratis|unduh|download/gi, "")
                .replace(/[\\/:*?"<>|]+/g, "")
                .replace(/\s+/g, " ")
                .trim();
            finalFilename = judulBersih ? (judulBersih + ".mp4") : latestSniffedFilename;
        }

        try {
            chrome.runtime.sendMessage({ 
                aksi: "kirim_ke_wdb", 
                url: targetUrl, 
                referer: refererUrl,
                filename: finalFilename
            });
            
            let wasCompact = (textSpan.style.display === "none");

            if (!wasCompact) textSpan.innerHTML = "✅ Meluncur!";
            dlAction.style.background = "#2e7d32";

            if (window._wdbDlResetTimer) clearTimeout(window._wdbDlResetTimer);
            window._wdbDlResetTimer = setTimeout(() => {
                if (!wasCompact) textSpan.innerHTML = "Download this Video";
                dlAction.style.background = "transparent";
            }, 2000);
            
        } catch (error) {
            if (error.message.includes("Extension context invalidated")) {
                alert("⚠️ Ekstensi WDB diperbarui! Halaman akan dimuat ulang otomatis untuk sinkronisasi.");
                window.location.reload();
            }
        }
    }

document.body.appendChild(btn);
}

const _reportedIframeVideos = new Set();
setInterval(() => {
    let videos = Array.from(document.querySelectorAll("video")).filter(v => v.offsetWidth > 250);
    if (videos.length === 0) return;

    if (IS_TOP_FRAME) {
        munculkanTombol();
    } else {
        for (let v of videos) {
            let direct = ambilUrlLangsungDariVideo(v);
            if (direct && !_reportedIframeVideos.has(direct)) {
                if (_reportedIframeVideos.size > 300) _reportedIframeVideos.clear();
                _reportedIframeVideos.add(direct);
                try {
                    chrome.runtime.sendMessage({
                        aksi: "xdm_video_dari_iframe",
                        url: direct,
                        referer: window.location.href
                    });
                } catch (e) {}
            }
        }
    }
}, 2000);

// === Deteksi browser_hint (non-sensitif) ===
// Deteksi Brave di content script (konteks halaman) karena navigator.brave?.isBrave()
// sering hanya tersedia di sini, bukan di service worker MV3. Hasilnya disimpan ke
// chrome.storage.local (cache ringan) agar service worker selalu mengenali "brave".
if (window === window.top) {
    (async () => {
        try {
            let hint = "";
            if (navigator.brave && typeof navigator.brave.isBrave === "function") {
                try { if (await navigator.brave.isBrave()) hint = "brave"; } catch (e) {}
            }
            if (!hint) {
                const ua = navigator.userAgent || "";
                const brands = (navigator.userAgentData && Array.isArray(navigator.userAgentData.brands))
                    ? navigator.userAgentData.brands.map(b => b.brand).join(" ") : "";
                const low = (brands + " " + ua).toLowerCase();
                if (low.includes("firefox")) hint = "firefox";
                else if (low.includes("edg") || low.includes("edge")) hint = "edge";
                else if (low.includes("opr") || low.includes("opera")) hint = "opera";
                else if (low.includes("vivaldi")) hint = "vivaldi";
                else if (low.includes("chromium")) hint = "chromium";
                else hint = "chrome";
            }
            try { chrome.storage.local.set({ wdb_browser_hint: hint }, () => { void chrome.runtime.lastError; }); } catch (e) {}
            try { chrome.runtime.sendMessage({ aksi: "wdb_set_browser_hint", hint: hint }, () => { void chrome.runtime.lastError; }); } catch (e) {}
        } catch (e) {}
    })();
}
