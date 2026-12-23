/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.engine

import java.io.File
import java.net.URI

/**
 * Builds download command argument lists for `aria2c` and `yt-dlp` with full parity
 * to `rakit_perintah_unduh()`, `_sanitasi_cmd_riwayat()`, `_baca_limit_dari_cmd()`,
 * and `_perbarui_limit_pada_cmd()` in the desktop Python reference.
 */
object CommandBuilder {

    const val FMT_BEST_4K_8K = 0
    const val FMT_MP4_1080P = 1
    const val FMT_MP4_720P = 2
    const val FMT_MP4_480P = 3
    const val FMT_MP4_360P = 4
    const val FMT_AUDIO_MP3 = 5
    const val FMT_AUDIO_M4A = 6
    const val FMT_AUDIO_FLAC = 7
    const val FMT_AUDIO_WAV = 8
    const val FMT_AUDIO_OPUS = 9
    const val FMT_GENERAL_ARIA2 = 10
    const val FMT_PROTECTED_YTDLP = 11

    val FORMAT_VALS_EN = listOf(
        "Best Quality (4K/8K)",
        "MP4 Video (Max 1080p)",
        "MP4 Video (Max 720p)",
        "MP4 Video (Max 480p)",
        "MP4 Video (Max 360p)",
        "Audio Only (MP3)",
        "Audio Only (M4A)",
        "Audio Only (FLAC)",
        "Audio Only (WAV)",
        "Audio Only (Opus)",
        "📁 General File (Fast / aria2)",
        "🛡️ Protected File (Cloudflare / yt-dlp)"
    )

    val FORMAT_VALS_ID = listOf(
        "Kualitas Terbaik (4K/8K)",
        "Video MP4 (Maks 1080p)",
        "Video MP4 (Maks 720p)",
        "Video MP4 (Maks 480p)",
        "Video MP4 (Maks 360p)",
        "Hanya Audio (MP3)",
        "Hanya Audio (M4A)",
        "Hanya Audio (FLAC)",
        "Hanya Audio (WAV)",
        "Hanya Audio (Opus)",
        "📁 File Umum (Cepat / aria2)",
        "🛡️ File Terproteksi (Cloudflare / yt-dlp)"
    )

    val CODEC_VALS_EN = listOf(
        "H.264 (Smooth Editing)",
        "HEVC/H.265 (High Quality)",
        "VP9 (YouTube Standard)",
        "AV1 (Small Size)"
    )

    val CODEC_VALS_ID = listOf(
        "H.264 (Lancar di-edit)",
        "HEVC/H.265 (Kualitas Tinggi)",
        "VP9 (Standar YouTube)",
        "AV1 (Ukuran Kecil)"
    )

    val CODEC_KEYS = listOf("avc", "hev", "vp9", "av01")

    val COOKIES_VALS_EN = listOf("None", "Firefox", "Chrome", "Brave", "Edge", "📁 File (cookies.txt)")
    val COOKIES_VALS_ID = listOf("Tidak Pakai", "Firefox", "Chrome", "Brave", "Edge", "📁 File (cookies.txt)")
    private val BROWSER_NAMES = listOf("", "firefox", "chrome", "brave", "edge")

    val BITRATE_VALS = listOf("320K", "256K", "192K", "128K")
    val FPS_VALS = listOf("Default", "24", "25", "30", "50", "60")
    val CONN_VALS = listOf("1", "4", "8", "16", "32")

    const val DEFAULT_UA =
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    const val DEFAULT_CH_UA =
        "\"Brave\";v=\"131\", \"Chromium\";v=\"131\", \"Not_A Brand\";v=\"24\""

    private val M4S_STREAM_REGEX = Regex("/(init|chunk)-stream[^/?#]+(\\?.*)?$", RegexOption.IGNORE_CASE)
    private val VIDEO_CONTAINER_EXTS = setOf(".mp4", ".mkv", ".webm", ".ts", ".avi", ".mov", ".flv")

    enum class EngineMode {
        ARIA2_PURE,
        YTDLP
    }

    data class DownloadCommandConfig(
        val url: String,
        val targetDir: String,
        val customFilename: String = "",
        val fmtIdx: Int = FMT_BEST_4K_8K,
        val cdcIdx: Int = 0,
        val brwIdx: Int = 0,
        val connVal: String = "16",
        val bitrateVal: String = "192K",
        val fpsVal: String = "Default",
        val refVal: String = "",
        val startTime: String = "",
        val endTime: String = "",
        val sponsorFlag: Boolean = false,
        val thumbFlag: Boolean = false,
        val subsFlag: Boolean = false,
        val globalSpeedLimit: String = "",
        val extraHeaders: Map<String, String> = emptyMap(),
        val allowInsecureTls: Boolean = false,
        val autoSubfolder: Boolean = false,
        val cookiesFilePath: String = "",
        val ytdlpBin: String = "yt-dlp",
        val aria2cBin: String = "aria2c",
        val jsRuntimeBin: String? = null,
        val userAgent: String = DEFAULT_UA,
        val secChUa: String = DEFAULT_CH_UA,
        val secChUaPlatform: String = "\"Linux\"",
        val createPartsDir: Boolean = true
    )

    data class BuiltCommand(
        val mode: EngineMode,
        val command: List<String>,
        val finalUrl: String,
        val effectiveTargetDir: String,
        val partsDir: String,
        val effectiveFmtIdx: Int
    )

    fun rakitPerintahUnduh(config: DownloadCommandConfig): BuiltCommand {
        var url = config.url.trim()
        val urlInitLow = url.lowercase()
        if (urlInitLow.contains(".m4s") && (urlInitLow.contains("/init-stream") || urlInitLow.contains("/chunk-stream"))) {
            url = M4S_STREAM_REGEX.replace(url, "/manifest.mpd$2")
        }

        val hdrMap = linkedMapOf<String, Pair<String, String>>()
        for ((hk, hv) in config.extraHeaders) {
            val kClean = hk.replace("\r", "").replace("\n", "").trim()
            val vClean = hv.replace("\r", "").replace("\n", "").trim()
            if (kClean.isNotEmpty() && vClean.isNotEmpty()) {
                hdrMap[kClean.lowercase()] = kClean to vClean
            }
        }

        var refVal = config.refVal.trim()
        if (refVal.isEmpty() && hdrMap.containsKey("referer")) {
            refVal = hdrMap["referer"]!!.second
        }
        val originHdr = hdrMap["origin"]?.second.orEmpty()
        val extraPassHdrs = hdrMap.entries
            .filter { (lk, _) -> lk == "cookie" || lk == "authorization" || lk.startsWith("x-") }
            .map { it.value }

        val urlLow = url.lowercase()
        val isTiktokCdn = listOf(
            "tiktok.com/video/tos",
            "tiktokcdn",
            "byteoversea",
            "ibytedtos",
            "mime_type=video_"
        ).any { urlLow.contains(it) }
        val isM3u8 = listOf(".m3u8", ".mpd", ".ts", ".m4s").any { urlLow.contains(it) }

        var brwIdx = config.brwIdx
        if (isM3u8 && !isTiktokCdn) {
            brwIdx = 0
            runCatching {
                val uHost = URI(url)
                val rHost = if (refVal.isNotEmpty()) URI(refVal) else null
                val uAuth = uHost.authority.orEmpty()
                val rAuth = rHost?.authority.orEmpty()
                if (rHost == null || (rAuth != uAuth && (uAuth.contains("embed.") || uAuth.contains("vidrift")))) {
                    if (!uHost.scheme.isNullOrBlank() && uAuth.isNotBlank()) {
                        refVal = "${uHost.scheme}://$uAuth/"
                    }
                }
            }
        }

        var fmtIdx = config.fmtIdx
        if (isTiktokCdn) {
            if (refVal.isEmpty()) {
                refVal = "https://www.tiktok.com/"
            }
            if (fmtIdx == FMT_GENERAL_ARIA2) {
                fmtIdx = FMT_PROTECTED_YTDLP
            }
        }

        val customFilename = if (config.customFilename.isNotBlank()) {
            FileSanitizer.sanitasiNamaFile(config.customFilename)
        } else {
            ""
        }

        val isAudioExtract = fmtIdx in FMT_AUDIO_MP3..FMT_AUDIO_OPUS
        val hasTrim = config.startTime.isNotBlank() || config.endTime.isNotBlank()
        val isRawMp4Mkv = listOf(".mp4", ".mkv", ".avi", ".webm").any { urlLow.contains(it) } &&
            !isM3u8 && !isTiktokCdn
        if (isRawMp4Mkv && fmtIdx != FMT_PROTECTED_YTDLP && !isAudioExtract && !hasTrim) {
            fmtIdx = FMT_GENERAL_ARIA2
        }

        val connInt = config.connVal.trim().toIntOrNull() ?: 16
        val connVal = config.connVal.trim().ifEmpty { "16" }
        val aria2SafeConn = minOf(maxOf(connInt, 1), 16).toString()

        val isYoutube = urlLow.contains("youtube.com") || urlLow.contains("youtu.be")
        val uaAsli = if (!isYoutube && hdrMap.containsKey("user-agent")) {
            hdrMap["user-agent"]!!.second
        } else {
            config.userAgent
        }
        val chUaAsli = config.secChUa
        val chPlatform = config.secChUaPlatform

        val effectiveTargetDir = FileSanitizer.normalisasiPath(config.targetDir).also {
            if (config.createPartsDir && it.isNotEmpty()) {
                runCatching { File(it).mkdirs() }
            }
        }
        val partsDir = FileSanitizer.dapatkanFolderPart(effectiveTargetDir)
        if (config.createPartsDir) {
            runCatching { File(partsDir).mkdirs() }
        }

        val globalSpeedLimit = config.globalSpeedLimit.trim()
        val cookieFileExists = config.cookiesFilePath.isNotBlank() && File(config.cookiesFilePath).exists()
        val cmd = mutableListOf<String>()
        val mode: EngineMode

        if (fmtIdx == FMT_GENERAL_ARIA2) {
            mode = EngineMode.ARIA2_PURE
            cmd += listOf(
                config.aria2cBin,
                "-x", aria2SafeConn,
                "-s", aria2SafeConn,
                "-k", "1M",
                "-j", aria2SafeConn,
                "--min-split-size=1M",
                "--split", aria2SafeConn,
                "--disk-cache=64M",
                "--file-allocation=none",
                "--stream-piece-selector=default",
                "--timeout=10",
                "--max-tries=0",
                "--retry-wait=1"
            )
            if (config.allowInsecureTls) {
                cmd += "--check-certificate=false"
            }
            cmd += listOf(
                "-U", uaAsli,
                "--continue=true",
                "--max-connection-per-server=$aria2SafeConn",
                "--content-disposition",
                "--show-console-readout=false",
                "--summary-interval=1",
                "--enable-color=false",
                "--header=Accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
                "--header=Accept-Language: en-US,en;q=0.9",
                "--header=sec-ch-ua: $chUaAsli",
                "--header=sec-ch-ua-mobile: ?0",
                "--header=sec-ch-ua-platform: $chPlatform",
                "--header=Sec-Fetch-Dest: document",
                "--header=Sec-Fetch-Mode: navigate",
                "--header=Upgrade-Insecure-Requests: 1"
            )

            val hasAria2CookieFile = cookieFileExists && brwIdx == 5
            if (hasAria2CookieFile) {
                cmd += "--load-cookies=${config.cookiesFilePath}"
            }

            if (refVal.isNotEmpty()) {
                cmd += "--referer=$refVal"
            } else if (urlLow.contains("romsforever")) {
                cmd += "--referer=https://romsforever.co/"
            } else {
                runCatching {
                    val parsedHost = URI(url)
                    if (!parsedHost.scheme.isNullOrBlank() && !parsedHost.authority.isNullOrBlank()) {
                        cmd += "--referer=${parsedHost.scheme}://${parsedHost.authority}/"
                    }
                }
            }

            if (originHdr.isNotEmpty()) {
                cmd += "--header=Origin: $originHdr"
            } else if (refVal.isNotEmpty()) {
                runCatching {
                    val parsedRef = URI(refVal)
                    if (!parsedRef.scheme.isNullOrBlank() && !parsedRef.authority.isNullOrBlank()) {
                        cmd += "--header=Origin: ${parsedRef.scheme}://${parsedRef.authority}"
                    }
                }
            }

            for ((hk, hv) in extraPassHdrs) {
                if (hasAria2CookieFile && hk.equals("cookie", ignoreCase = true)) {
                    continue
                }
                cmd += "--header=$hk: $hv"
            }

            if (globalSpeedLimit.isNotEmpty()) {
                cmd += "--max-overall-download-limit=$globalSpeedLimit"
            }
            if (customFilename.isNotEmpty()) {
                cmd += listOf("-o", File(customFilename).name)
            }
            cmd += listOf("-d", partsDir, url)
        } else if (fmtIdx == FMT_PROTECTED_YTDLP) {
            mode = EngineMode.YTDLP
            cmd += listOf(
                config.ytdlpBin,
                "--no-overwrites",
                "--continue",
                "--newline",
                "--impersonate", "chrome"
            )
            if (config.allowInsecureTls) {
                cmd += "--no-check-certificates"
            }
            if (!isYoutube) {
                val sb = StringBuilder(
                    "aria2c:-x $aria2SafeConn -s $aria2SafeConn -j $aria2SafeConn -k 1M " +
                        "--min-split-size=1M --disk-cache=64M --file-allocation=none " +
                        "--stream-piece-selector=geom --summary-interval=1 " +
                        "--show-console-readout=false --timeout=8 --max-tries=0 --retry-wait=1"
                )
                if (config.allowInsecureTls) sb.append(" --check-certificate=false")
                if (globalSpeedLimit.isNotEmpty()) sb.append(" --max-overall-download-limit=$globalSpeedLimit")
                cmd += listOf("--downloader", "http,https,m3u8:aria2c", "--downloader-args", sb.toString())
            } else {
                cmd += listOf("--http-chunk-size", "10M")
            }

            if (!isYoutube) {
                cmd += listOf(
                    "--user-agent", uaAsli,
                    "--add-header", "sec-ch-ua: $chUaAsli",
                    "--add-header", "sec-ch-ua-mobile: ?0",
                    "--add-header", "sec-ch-ua-platform: $chPlatform",
                    "--add-header", "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
                    "--add-header", "Accept-Language: en-US,en;q=0.9",
                    "--add-header", "Sec-Fetch-Dest: document",
                    "--add-header", "Sec-Fetch-Mode: navigate",
                    "--add-header", "Sec-Fetch-User: ?1",
                    "--add-header", "Upgrade-Insecure-Requests: 1"
                )
                if (refVal.isNotEmpty()) {
                    cmd += listOf("--referer", refVal)
                } else if (urlLow.contains("romsforever")) {
                    cmd += listOf("--referer", "https://romsforever.co/")
                } else {
                    runCatching {
                        val parsedHost = URI(url)
                        if (!parsedHost.scheme.isNullOrBlank() && !parsedHost.authority.isNullOrBlank()) {
                            cmd += listOf("--referer", "${parsedHost.scheme}://${parsedHost.authority}/")
                        }
                    }
                }
                if (originHdr.isNotEmpty()) {
                    cmd += listOf("--add-header", "Origin: $originHdr")
                }
                for ((hk, hv) in extraPassHdrs) {
                    if (brwIdx > 0 && hk.equals("cookie", ignoreCase = true)) continue
                    cmd += listOf("--add-header", "$hk: $hv")
                }
            }

            val effConc = if (globalSpeedLimit.isNotEmpty()) "1" else connVal
            val hlsConc = if (isM3u8) "12" else effConc
            cmd += listOf(
                "--concurrent-fragments", hlsConc,
                "--socket-timeout", if (isM3u8) "15" else "8",
                "--retries", if (isM3u8) "5" else "infinite",
                "--fragment-retries", if (isM3u8) "5" else "infinite"
            )
            if (isM3u8) {
                cmd += listOf("--buffer-size", "16K", "--hls-prefer-native")
            }
            if (globalSpeedLimit.isNotEmpty()) {
                cmd += listOf("--limit-rate", globalSpeedLimit)
            }

            appendCookieArgs(cmd, brwIdx, config.cookiesFilePath)
            cmd += listOf("-P", "home:$effectiveTargetDir", "-P", "temp:$partsDir")
            if (customFilename.isNotEmpty()) {
                val bn = File(customFilename).name
                val outName = if (bn.contains("%(ext)s")) bn else {
                    val dot = bn.lastIndexOf('.')
                    val stem = if (dot > 0) bn.substring(0, dot) else bn
                    "$stem.%(ext)s"
                }
                cmd += listOf("-o", outName)
            } else {
                cmd += listOf("-o", "%(title)s_%(id)s.%(ext)s")
            }
            cmd += url
        } else {
            mode = EngineMode.YTDLP
            cmd += listOf(config.ytdlpBin, "--no-overwrites", "--continue", "--newline")
            val effConc = if (globalSpeedLimit.isNotEmpty()) "1" else connVal
            val hlsConc = if (isM3u8) "12" else effConc
            cmd += listOf(
                "--concurrent-fragments", hlsConc,
                "--retries", if (isM3u8) "5" else "infinite",
                "--fragment-retries", if (isM3u8) "5" else "infinite"
            )
            if (isM3u8) {
                cmd += listOf("--buffer-size", "16K", "--socket-timeout", "15")
            }
            if (globalSpeedLimit.isNotEmpty()) {
                cmd += listOf("--limit-rate", globalSpeedLimit)
            }

            if (!isYoutube) {
                cmd += listOf("--user-agent", uaAsli)
                if (refVal.isNotEmpty()) {
                    cmd += listOf("--referer", refVal)
                }
                if (originHdr.isNotEmpty()) {
                    cmd += listOf("--add-header", "Origin: $originHdr")
                } else if (refVal.isNotEmpty()) {
                    runCatching {
                        val parsedRef = URI(refVal)
                        if (!parsedRef.scheme.isNullOrBlank() && !parsedRef.authority.isNullOrBlank()) {
                            cmd += listOf("--add-header", "Origin: ${parsedRef.scheme}://${parsedRef.authority}")
                        }
                    }
                }
                for ((hk, hv) in extraPassHdrs) {
                    if (brwIdx > 0 && hk.equals("cookie", ignoreCase = true)) continue
                    cmd += listOf("--add-header", "$hk: $hv")
                }
                cmd += listOf(
                    "--add-header", "Accept: */*",
                    "--add-header", "Accept-Language: en-US,en;q=0.9",
                    "--add-header", "Sec-Fetch-Dest: empty",
                    "--add-header", "Sec-Fetch-Mode: cors"
                )
            }

            cmd += listOf("--extractor-args", "youtube:player_client=default")
            if (!config.jsRuntimeBin.isNullOrBlank()) {
                cmd += listOf("--js-runtimes", config.jsRuntimeBin)
            }
            cmd += listOf("--fixup", "detect_or_warn", "--socket-timeout", "8")
            if (config.allowInsecureTls) {
                cmd += "--no-check-certificate"
            }

            cmd += listOf("-P", "home:$effectiveTargetDir", "-P", "temp:$partsDir")
            if (customFilename.isNotEmpty()) {
                var outFn = File(customFilename).name
                if (isAudioExtract) {
                    val dotIdx = outFn.lastIndexOf('.')
                    if (dotIdx > 0) {
                        val extA = outFn.substring(dotIdx).lowercase()
                        if (extA in VIDEO_CONTAINER_EXTS) {
                            outFn = "${outFn.substring(0, dotIdx)}.%(ext)s"
                        }
                    }
                }
                cmd += listOf("-o", outFn)
            } else {
                cmd += listOf("-o", "%(title)s_%(id)s.%(ext)s")
            }

            val c = CODEC_KEYS.getOrElse(config.cdcIdx) { "avc" }
            when (fmtIdx) {
                FMT_BEST_4K_8K -> cmd += listOf(
                    "-f", "bestvideo[vcodec^=$c]+bestaudio/bestvideo+bestaudio/best",
                    "--merge-output-format", "mp4"
                )
                FMT_MP4_1080P -> cmd += listOf(
                    "-f", "bestvideo[height<=1080][vcodec^=$c]+bestaudio/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
                    "--merge-output-format", "mp4"
                )
                FMT_MP4_720P -> cmd += listOf(
                    "-f", "bestvideo[height<=720][vcodec^=$c]+bestaudio/bestvideo[height<=720]+bestaudio/best[height<=720]/best",
                    "--merge-output-format", "mp4"
                )
                FMT_MP4_480P -> cmd += listOf(
                    "-f", "bestvideo[height<=480][vcodec^=$c]+bestaudio/bestvideo[height<=480]+bestaudio/best[height<=480]/best",
                    "--merge-output-format", "mp4"
                )
                FMT_MP4_360P -> cmd += listOf(
                    "-f", "bestvideo[height<=360][vcodec^=$c]+bestaudio/bestvideo[height<=360]+bestaudio/best[height<=360]/best",
                    "--merge-output-format", "mp4"
                )
                FMT_AUDIO_MP3 -> cmd += listOf("-x", "--audio-format", "mp3", "--audio-quality", config.bitrateVal)
                FMT_AUDIO_M4A -> cmd += listOf("-x", "--audio-format", "m4a", "--audio-quality", config.bitrateVal)
                FMT_AUDIO_FLAC -> cmd += listOf("-x", "--audio-format", "flac")
                FMT_AUDIO_WAV -> cmd += listOf("-x", "--audio-format", "wav")
                FMT_AUDIO_OPUS -> cmd += listOf("-x", "--audio-format", "opus", "--audio-quality", config.bitrateVal)
            }

            if (config.fpsVal != "Default" && fmtIdx in FMT_BEST_4K_8K..FMT_MP4_360P) {
                cmd += listOf("--postprocessor-args", "Video:-r ${config.fpsVal}")
            }

            if (hasTrim) {
                val sTime = config.startTime.trim().ifEmpty { "00:00:00" }
                val eTime = config.endTime.trim().ifEmpty { "inf" }
                cmd += listOf("--download-sections", "*$sTime-$eTime")
            } else if (isYoutube) {
                cmd += listOf("--http-chunk-size", "10M")
            } else {
                val sb = StringBuilder(
                    "aria2c:-x $aria2SafeConn -s $aria2SafeConn -j $aria2SafeConn -k 1M " +
                        "--min-split-size=1M --disk-cache=64M --file-allocation=none " +
                        "--stream-piece-selector=default --summary-interval=1 " +
                        "--show-console-readout=false --timeout=8 --max-tries=0 --retry-wait=1"
                )
                if (config.allowInsecureTls) sb.append(" --check-certificate=false")
                if (globalSpeedLimit.isNotEmpty()) sb.append(" --max-overall-download-limit=$globalSpeedLimit")
                cmd += listOf("--downloader", "aria2c", "--downloader-args", sb.toString())
            }

            appendCookieArgs(cmd, brwIdx, config.cookiesFilePath)

            if (config.sponsorFlag && isYoutube) {
                cmd += listOf("--sponsorblock-remove", "sponsor,intro,outro,interaction")
            }
            if (config.thumbFlag && !isM3u8) {
                cmd += listOf("--embed-thumbnail", "--embed-metadata")
            }
            if (config.subsFlag && !isM3u8) {
                cmd += listOf("--write-auto-sub", "--sub-lang", "id,en", "--embed-subs")
            }
            cmd += url
        }

        return BuiltCommand(
            mode = mode,
            command = cmd,
            finalUrl = url,
            effectiveTargetDir = effectiveTargetDir,
            partsDir = partsDir,
            effectiveFmtIdx = fmtIdx
        )
    }

    private fun appendCookieArgs(cmd: MutableList<String>, brwIdx: Int, cookiesFilePath: String) {
        if (brwIdx in 1..4) {
            cmd += listOf("--cookies-from-browser", BROWSER_NAMES[brwIdx])
        } else if (brwIdx == 5 && cookiesFilePath.isNotBlank()) {
            cmd += listOf("--cookies", cookiesFilePath)
        }
    }

    /**
     * Strips sensitive `Cookie` and `Authorization` headers before persisting commands to Room / `history.json`.
     * Mirrors `_sanitasi_cmd_riwayat()` from `wdb-downloader.py`.
     */
    fun sanitasiCmdRiwayat(cmdList: List<String>?): List<String> {
        if (cmdList.isNullOrEmpty()) return emptyList()
        val out = mutableListOf<String>()
        var skipNext = false
        for (idx in cmdList.indices) {
            if (skipNext) {
                skipNext = false
                continue
            }
            val arg = cmdList[idx]
            if ((arg == "--add-header" || arg == "--header") && idx + 1 < cmdList.size) {
                val hName = cmdList[idx + 1].substringBefore(':').trim().lowercase()
                if (hName == "cookie" || hName == "authorization") {
                    skipNext = true
                    continue
                }
            } else if (arg.startsWith("--header=") || arg.startsWith("--add-header=")) {
                val hVal = arg.substringAfter('=')
                val hName = hVal.substringBefore(':').trim().lowercase()
                if (hName == "cookie" || hName == "authorization") {
                    continue
                }
            }
            out += arg
        }
        return out
    }

    private val HANDOFF_LIMIT_REGEX =
        Regex("--max-overall-download-limit=([0-9.]+[KMG]?)", RegexOption.IGNORE_CASE)

    fun bacaLimitDariCmd(cmdList: List<String>?): String {
        if (cmdList.isNullOrEmpty()) return ""
        for (idx in cmdList.indices) {
            val arg = cmdList[idx]
            when {
                (arg == "-r" || arg == "--limit-rate") && idx + 1 < cmdList.size ->
                    return cmdList[idx + 1].trim()
                arg.startsWith("--limit-rate=") ->
                    return arg.substringAfter('=').trim()
                arg.startsWith("--max-overall-download-limit=") ->
                    return arg.substringAfter('=').trim()
                arg.startsWith("--max-download-limit=") ->
                    return arg.substringAfter('=').trim()
                arg.startsWith("aria2c:") && arg.contains("--max-overall-download-limit=") -> {
                    val m = HANDOFF_LIMIT_REGEX.find(arg)
                    if (m != null) return m.groupValues[1].trim()
                }
            }
        }
        return ""
    }

    fun perbaruiLimitPadaCmd(
        cmdList: List<String>,
        limitVal: String,
        origConc: String? = null
    ): List<String> {
        if (cmdList.isEmpty()) return cmdList
        val lim = limitVal.trim().uppercase()
        val exeName = File(cmdList[0]).name.lowercase()
        val isAria2Pure = exeName.contains("aria2")

        val baru = mutableListOf<String>()
        var skipNext = false
        var replaceConcNext = false
        var hasConcArg = false

        for (arg in cmdList) {
            if (skipNext) {
                skipNext = false
                continue
            }
            if (replaceConcNext) {
                replaceConcNext = false
                baru += if (lim.isNotEmpty()) "1" else (origConc?.takeIf { it.isNotBlank() } ?: arg)
                continue
            }
            if (arg == "-r" || arg == "--limit-rate") {
                skipNext = true
                continue
            }
            if (arg.startsWith("--limit-rate=") ||
                arg.startsWith("--max-overall-download-limit=") ||
                arg.startsWith("--max-download-limit=")
            ) {
                continue
            }
            if ((arg == "-N" || arg == "--concurrent-fragments") && !isAria2Pure) {
                hasConcArg = true
                replaceConcNext = true
                baru += "--concurrent-fragments"
                continue
            }
            if (arg.startsWith("--concurrent-fragments=") && !isAria2Pure) {
                hasConcArg = true
                val valLama = arg.substringAfter('=')
                val targetConc = if (lim.isNotEmpty()) "1" else (origConc?.takeIf { it.isNotBlank() } ?: valLama)
                baru += "--concurrent-fragments=$targetConc"
                continue
            }
            if (arg.startsWith("aria2c:")) {
                val cleanedHandoff = HANDOFF_LIMIT_REGEX.replace(arg, "")
                    .replace(Regex("\\s{2,}"), " ")
                    .trim()
                baru += if (lim.isNotEmpty()) {
                    "$cleanedHandoff --max-overall-download-limit=$lim"
                } else {
                    cleanedHandoff
                }
                continue
            }
            baru += arg
        }

        if (lim.isNotEmpty()) {
            val insertIdx = maxOf(1, baru.size - 1)
            if (isAria2Pure) {
                baru.add(insertIdx, "--max-overall-download-limit=$lim")
            } else {
                baru.add(insertIdx, lim)
                baru.add(insertIdx, "--limit-rate")
                if (!hasConcArg) {
                    baru.add(insertIdx, "1")
                    baru.add(insertIdx, "--concurrent-fragments")
                }
            }
        }
        return baru
    }
}
