/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */

import java.io.FileInputStream
import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.google.devtools.ksp")
}

val isReleaseBuild = gradle.startParameter.taskNames.any {
    it.contains("release", ignoreCase = true)
}

val keystoreProps = Properties().apply {
    val propsFile = rootProject.file("keystore.properties")
    if (propsFile.isFile) {
        FileInputStream(propsFile).use { load(it) }
    }
}

fun resolveSigningValue(propKey: String, envKey: String): String {
    val fromProp = keystoreProps.getProperty(propKey)?.trim().orEmpty()
    if (fromProp.isNotEmpty()) return fromProp
    return System.getenv(envKey)?.trim().orEmpty()
}

val releaseStoreFilePath = resolveSigningValue("storeFile", "WDB_KEYSTORE_FILE")
val releaseStorePassword = resolveSigningValue("storePassword", "WDB_KEYSTORE_PASSWORD")
val releaseKeyAlias = resolveSigningValue("keyAlias", "WDB_KEY_ALIAS")
val releaseKeyPassword = resolveSigningValue("keyPassword", "WDB_KEY_PASSWORD")

val resolvedStoreFile = if (releaseStoreFilePath.isNotEmpty()) {
    val cand = File(releaseStoreFilePath)
    if (cand.isAbsolute) cand else rootProject.file(releaseStoreFilePath)
} else {
    null
}

val hasReleaseSigning = resolvedStoreFile != null &&
    resolvedStoreFile.isFile &&
    releaseStorePassword.isNotEmpty() &&
    releaseKeyAlias.isNotEmpty() &&
    releaseKeyPassword.isNotEmpty()

android {
    namespace = "com.wdb.downloader"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.wdb.downloader"
        minSdk = 24
        targetSdk = 35
        versionCode = 2
        versionName = "1.0.4"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    signingConfigs {
        if (hasReleaseSigning) {
            create("release") {
                storeFile = resolvedStoreFile
                storePassword = releaseStorePassword
                keyAlias = releaseKeyAlias
                keyPassword = releaseKeyPassword
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            if (hasReleaseSigning) {
                signingConfig = signingConfigs.getByName("release")
            } else if (isReleaseBuild) {
                throw GradleException(
                    "Release signing keystore not configured. " +
                        "Create android/keystore.properties (see android/keystore.properties.example) " +
                        "or set WDB_KEYSTORE_FILE, WDB_KEYSTORE_PASSWORD, WDB_KEY_ALIAS, WDB_KEY_PASSWORD."
                )
            }
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
        debug {
            isMinifyEnabled = false
        }
    }

    splits {
        abi {
            isEnable = isReleaseBuild
            reset()
            include("arm64-v8a", "armeabi-v7a")
            isUniversalApk = false
        }
    }

    applicationVariants.all {
        val variant = this
        outputs.all {
            val out = this as com.android.build.gradle.internal.api.BaseVariantOutputImpl
            val abiFilter = out.getFilter("ABI") ?: "universal"
            out.outputFileName = "wdb-downloader-$abiFilter-v${variant.versionName}-${variant.buildType.name}.apk"
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildFeatures {
        viewBinding = true
        buildConfig = true
    }

    packaging {
        jniLibs {
            useLegacyPackaging = true
        }
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
    }

    testOptions {
        unitTests {
            isIncludeAndroidResources = false
            isReturnDefaultValues = true
        }
    }
}

ksp {
    arg("room.schemaLocation", "$projectDir/schemas")
}

dependencies {
    val youtubedlVersion = "0.18.1"
    val roomVersion = "2.6.1"
    val lifecycleVersion = "2.8.7"

    // Core & UI (XML + ViewBinding)
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.fragment:fragment-ktx:1.8.5")
    implementation("com.google.android.material:material:1.12.0")
    implementation("androidx.constraintlayout:constraintlayout:2.2.0")
    implementation("androidx.recyclerview:recyclerview:1.3.2")
    implementation("androidx.webkit:webkit:1.12.1")

    // Room + KSP
    implementation("androidx.room:room-runtime:$roomVersion")
    implementation("androidx.room:room-ktx:$roomVersion")
    ksp("androidx.room:room-compiler:$roomVersion")

    // Coroutines & Lifecycle
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:$lifecycleVersion")
    implementation("androidx.lifecycle:lifecycle-service:$lifecycleVersion")

    // yt-dlp + FFmpeg + aria2c native engine
    implementation("io.github.junkfood02.youtubedl-android:library:$youtubedlVersion")
    implementation("io.github.junkfood02.youtubedl-android:ffmpeg:$youtubedlVersion")
    implementation("io.github.junkfood02.youtubedl-android:aria2c:$youtubedlVersion")

    // Networking & JSON
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.google.code.gson:gson:2.11.0")

    // Unit Testing
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.9.0")
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
}
