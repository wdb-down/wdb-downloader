/*
 * WDB Download Manager Pro
 * Copyright (C) 2026 WDB Downloader Contributors
 * License: GNU General Public License v3.0 or later (GPLv3+)
 */
package com.wdb.downloader.ui.settings

import android.app.Dialog
import android.os.Bundle
import androidx.fragment.app.DialogFragment
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.tabs.TabLayout
import com.wdb.downloader.BuildConfig
import com.wdb.downloader.R
import com.wdb.downloader.databinding.DialogAboutLicensesBinding

class AboutLicensesDialogFragment : DialogFragment() {

    private var _binding: DialogAboutLicensesBinding? = null
    private val binding get() = _binding!!

    override fun onCreateDialog(savedInstanceState: Bundle?): Dialog {
        _binding = DialogAboutLicensesBinding.inflate(layoutInflater)
        binding.tvAboutVersion.text = getString(R.string.about_version, BuildConfig.VERSION_NAME)

        val gplText = runCatching {
            requireContext().assets.open("licenses/LICENSE").bufferedReader().use { it.readText() }
        }.getOrDefault("GNU General Public License v3.0 or later (GPLv3+)")

        val thirdPartyText = runCatching {
            requireContext().assets.open("licenses/THIRD_PARTY_LICENSES.txt").bufferedReader().use { it.readText() }
        }.getOrDefault("")

        binding.tvLicenseBody.text = gplText
        binding.tabLayoutLicenses.addOnTabSelectedListener(object : TabLayout.OnTabSelectedListener {
            override fun onTabSelected(tab: TabLayout.Tab) {
                binding.tvLicenseBody.text = if (tab.position == 0) gplText else thirdPartyText
            }
            override fun onTabUnselected(tab: TabLayout.Tab) = Unit
            override fun onTabReselected(tab: TabLayout.Tab) = Unit
        })

        return MaterialAlertDialogBuilder(requireContext())
            .setTitle(R.string.about_title)
            .setView(binding.root)
            .setPositiveButton(R.string.btn_close, null)
            .create()
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }
}
