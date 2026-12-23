/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.update

import android.content.Context
import android.os.Build
import android.widget.Toast
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.wdb.downloader.R
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch

object AppUpdateUi {

    fun promptAndInstall(
        context: Context,
        scope: CoroutineScope,
        manager: AppUpdateManager,
        result: AppUpdateManager.UpdateCheckResult
    ) {
        val asset = result.apkAsset ?: return
        val abi = AppUpdateManager.selectPreferredAbi(Build.SUPPORTED_ABIS)
        MaterialAlertDialogBuilder(context)
            .setTitle(context.getString(R.string.upd_available_title, result.latestVersion))
            .setMessage(
                context.getString(
                    R.string.upd_available_msg,
                    result.latestVersion,
                    abi,
                    asset.name
                )
            )
            .setPositiveButton(R.string.upd_btn_install) { _, _ ->
                Toast.makeText(context, R.string.upd_downloading, Toast.LENGTH_SHORT).show()
                scope.launch {
                    val dlRes = manager.downloadAndVerifyApk(context, result)
                    if (dlRes.success && dlRes.apkFile != null) {
                        val launched = manager.triggerApkInstall(context, dlRes.apkFile)
                        if (!launched) {
                            Toast.makeText(context, R.string.upd_install_permission, Toast.LENGTH_LONG).show()
                        }
                    } else {
                        Toast.makeText(
                            context,
                            dlRes.errorMessage ?: "Download failed",
                            Toast.LENGTH_LONG
                        ).show()
                    }
                }
            }
            .setNegativeButton(R.string.action_cancel, null)
            .show()
    }
}
