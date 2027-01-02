// SPDX-FileCopyrightText: 2026 1zumiii
//
// SPDX-License-Identifier: GPL-3.0-or-later

package com.osfans.trime.suzu.kbd.android

import android.content.Context
import android.inputmethodservice.InputMethodService
import android.os.Build
import android.view.inputmethod.InputConnection
import com.osfans.trime.data.prefs.AppPrefs
import com.osfans.trime.ime.keyboard.EditorOp
import com.osfans.trime.suzu.kbd.HostActions
import com.osfans.trime.util.AppUtils
import com.osfans.trime.util.customFormatDateTime

class AndroidHostActions(
    private val context: Context,
    private val connection: () -> InputConnection?,
    private val prefs: AppPrefs = AppPrefs.defaultInstance(),
    private val hideSelf: () -> Unit,
    private val launchSettings: () -> Unit = { AppUtils.launchMainActivity(context) },
    private val sdkInt: Int = Build.VERSION.SDK_INT,
) : HostActions {
    constructor(
        service: InputMethodService,
        prefs: AppPrefs = AppPrefs.defaultInstance(),
    ) : this(
        context = service,
        connection = { service.currentInputConnection },
        prefs = prefs,
        hideSelf = { service.requestHideSelf(0) },
    )

    override fun editorShortcut(op: EditorOp): Boolean {
        val ic = connection() ?: return false
        return when (op) {
            EditorOp.Undo -> {
                sdkInt >= Build.VERSION_CODES.M &&
                    prefs.keyboard.hookCtrlZY.getValue() &&
                    ic.performContextMenuAction(android.R.id.undo)
            }
            EditorOp.SelectAll -> {
                prefs.keyboard.hookCtrlA.getValue() &&
                    ic.performContextMenuAction(android.R.id.selectAll)
            }
        }
    }

    override fun openSettings() {
        launchSettings()
    }

    override fun hideKeyboard() {
        hideSelf()
    }

    override fun formattedNow(): String = customFormatDateTime("yyyy-MM-dd HH:mm")
}
