// SPDX-License-Identifier: GPL-3.0-or-later

package com.osfans.trime.ui.common

import android.content.Context
import android.os.Build
import android.view.ActionMode
import android.view.DragEvent
import android.view.Menu
import android.view.MenuItem
import android.view.View
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputConnection
import com.google.android.material.textfield.TextInputEditText

/** Settings fields accept typing, without clipboard, drag/drop or external text actions. */
class PrivateEditText(context: Context) : TextInputEditText(context) {
    init {
        val deny = object : ActionMode.Callback {
            override fun onCreateActionMode(mode: ActionMode, menu: Menu) = false
            override fun onPrepareActionMode(mode: ActionMode, menu: Menu) = false
            override fun onActionItemClicked(mode: ActionMode, item: MenuItem) = false
            override fun onDestroyActionMode(mode: ActionMode) = Unit
        }
        isLongClickable = false
        isSaveEnabled = false
        customSelectionActionModeCallback = deny
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) customInsertionActionModeCallback = deny
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) importantForContentCapture = View.IMPORTANT_FOR_CONTENT_CAPTURE_NO
    }

    override fun onCreateInputConnection(outAttrs: EditorInfo): InputConnection? =
        super.onCreateInputConnection(outAttrs).also {
            outAttrs.imeOptions = outAttrs.imeOptions or EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING
        }

    override fun onTextContextMenuItem(id: Int): Boolean =
        id == android.R.id.selectAll && super.onTextContextMenuItem(id)

    override fun onDragEvent(event: DragEvent) = false
}
