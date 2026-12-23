# WDB Download Manager Pro — ProGuard / R8 Rules (GPLv3+)

# Keep new pure utility objects used by unit/UI code
-keep class com.wdb.downloader.engine.CookieRequirementDetector { *; }
-keep class com.wdb.downloader.browser.MediaTitleSanitizer { *; }
-keep class com.wdb.downloader.browser.BrowserSessionCodec { *; }

# Keep all annotation attributes and generics signatures
-keepattributes *Annotation*,Signature,InnerClasses,EnclosingMethod

# youtubedl-android, youtubedl-common, FFmpeg, aria2c & reflection dependencies
-keep class com.yausername.youtubedl_android.** { *; }
-keep class com.yausername.youtubedl_common.** { *; }
-keep class com.yausername.ffmpeg.** { *; }
-keep class com.yausername.aria2c.** { *; }
-dontwarn com.yausername.**

# Apache Commons Compress & Commons IO (ExtraFieldUtils instantiates ZipExtraField subclasses via reflection)
-keep class org.apache.commons.compress.** { *; }
-dontwarn org.apache.commons.compress.**
-keep class org.apache.commons.io.** { *; }
-dontwarn org.apache.commons.io.**

# Jackson mappers used by youtubedl-android
-keep class com.fasterxml.jackson.** { *; }
-dontwarn com.fasterxml.jackson.**

# Room entities, DAOs, and Database
-keep class * extends androidx.room.RoomDatabase
-keep @androidx.room.Entity class * { *; }
-keep @androidx.room.Dao interface * { *; }
-keepclassmembers class com.wdb.downloader.data.entity.** { *; }

# Gson models (history.json & aria2 RPC)
-keep class com.wdb.downloader.data.HistoryExportItem { *; }

# WebView @JavascriptInterface bridge
-keepclassmembers class com.wdb.downloader.ui.browser.BrowserFragment$WdbJsBridge {
    @android.webkit.JavascriptInterface <methods>;
}

# OkHttp & Conscrypt / platform warnings
-dontwarn okhttp3.**
-dontwarn okio.**
-dontwarn org.conscrypt.**
-dontwarn org.bouncycastle.**
-dontwarn org.openjsse.**
