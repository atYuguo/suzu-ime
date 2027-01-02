/*
 * SPDX-FileCopyrightText: 2015 - 2025 Rime community
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

package com.osfans.trime.ui.main.settings

import com.osfans.trime.R
import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageManager
import android.os.Bundle
import androidx.annotation.Keep
import androidx.fragment.app.activityViewModels
import androidx.lifecycle.lifecycleScope
import androidx.preference.Preference
import androidx.preference.PreferenceScreen
import com.osfans.trime.data.prefs.AppPrefs
import com.osfans.trime.data.prefs.PreferenceDelegate
import com.osfans.trime.data.prefs.PreferenceDelegateFragment
import com.osfans.trime.suzu.settings.SettingsDeploy
import com.osfans.trime.ui.common.settingsSheet
import com.osfans.trime.ui.common.SheetButton
import android.os.Build
import com.osfans.trime.ui.main.MainViewModel
import com.osfans.trime.util.addCategory
import com.osfans.trime.util.toast
import kotlinx.coroutines.launch

class AdvancedSettingsFragment : PreferenceDelegateFragment(AppPrefs.defaultInstance().advanced) {

    private val showAppIcon = AppPrefs.defaultInstance().advanced.showAppIcon

    @Keep
    private val onShowAppIconChange = PreferenceDelegate.OnChangeListener<Boolean> { _, v ->
        showAppIcon(requireContext(), v)
    }

    private val viewModel: MainViewModel by activityViewModels()

    private val maintenanceControls = mutableListOf<Preference>()

    override fun onPreferenceUiCreated(screen: PreferenceScreen) {
        screen.addCategory(screen.context.getString(R.string.suzu_cat_setup)) {
            addPreference(
                androidx.preference.Preference(context).apply {
                    isIconSpaceReserved = false
                    title = context.getString(R.string.suzu_reopen_setup)
                    setOnPreferenceClickListener {
                        context.startActivity(android.content.Intent(context, com.osfans.trime.ui.setup.SetupActivity::class.java))
                        true
                    }
                },
            )
        }
        maintenanceControls.clear()
        screen.addCategory(screen.context.getString(R.string.suzu_maintenance)) {
            addPreference(
                Preference(context).also(maintenanceControls::add).apply {
                    isIconSpaceReserved = false
                    setTitle(R.string.suzu_rebuild_index)
                    setSummary(R.string.suzu_rebuild_index_summary)
                    setOnPreferenceClickListener {
                        val app = context.applicationContext
                        SettingsDeploy.start(viewModel.rime, rebuildIndex = true) { ok ->
                            val msg = if (ok) R.string.suzu_rebuild_index_done else R.string.suzu_rebuild_index_failed
                            app.toast(app.getString(msg))
                        }
                        true
                    }
                },
            )
        }
        screen.addCategory(screen.context.getString(R.string.nv_privacy)) {
            addPreference(
                Preference(context).apply {
                    setTitle(R.string.nv_erase)
                    setSummary(R.string.nv_erase_summary)
                    setOnPreferenceClickListener {
                        val ctx = context
                        ctx.settingsSheet(
                            icon = "delete_outline",
                            title = ctx.getString(R.string.nv_erase),
                            message = ctx.getString(R.string.nv_erase_warning),
                            destructive = true,
                            confirm = SheetButton(ctx.getString(R.string.nv_erase_confirm)) {
                                val app = ctx.applicationContext
                                val stores = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
                                    listOf(app, app.createDeviceProtectedStorageContext())
                                } else listOf(app)
                                val ok = stores.map { storage ->
                                    listOf("clipboard.db", "collection.db").map { name ->
                                        runCatching {
                                            !storage.getDatabasePath(name).exists() || storage.deleteDatabase(name)
                                        }.getOrDefault(false)
                                    }.all { it }
                                }.all { it }
                                ctx.toast(if (ok) R.string.nv_erased else R.string.nv_erase_failed)
                            },
                            cancel = ctx.getString(android.R.string.cancel),
                        ).show()
                        true
                    }
                },
            )
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        lifecycleScope.launch {
            SettingsDeploy.running.collect { busy -> maintenanceControls.forEach { it.isEnabled = !busy } }
        }
        showAppIcon.registerOnChangeListener(onShowAppIconChange)
    }

    override fun onDestroy() {
        showAppIcon.unregisterOnChangeListener(onShowAppIconChange)
        super.onDestroy()
    }

    companion object {
        private const val SETTINGS_ACTIVITY_NAME = "com.osfans.trime.MainLauncherAlias"

        fun showAppIcon(context: Context, enable: Boolean) {
            val state = if (enable) {
                PackageManager.COMPONENT_ENABLED_STATE_ENABLED
            } else {
                PackageManager.COMPONENT_ENABLED_STATE_DISABLED
            }
            context.packageManager.setComponentEnabledSetting(
                ComponentName(context, SETTINGS_ACTIVITY_NAME),
                state,
                PackageManager.DONT_KILL_APP,
            )
        }
    }
}
