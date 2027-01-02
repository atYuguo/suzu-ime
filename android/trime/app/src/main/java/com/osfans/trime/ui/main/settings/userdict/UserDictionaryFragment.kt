/*
 * SPDX-FileCopyrightText: 2015 - 2026 Rime community
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

package com.osfans.trime.ui.main.settings.userdict

import com.osfans.trime.suzu.LocalDocuments

import android.os.Bundle
import androidx.lifecycle.lifecycleScope
import androidx.preference.Preference
import com.google.android.material.snackbar.Snackbar
import com.osfans.trime.R
import com.osfans.trime.data.userdict.UserDictManager
import com.osfans.trime.ui.common.PaddingPreferenceFragment
import com.osfans.trime.ui.common.SheetAction
import com.osfans.trime.ui.common.actionSheet
import com.osfans.trime.ui.common.mdiIcon
import com.osfans.trime.util.addCategory
import com.osfans.trime.util.importErrorDialog
import com.osfans.trime.util.toast
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** 用户词典：列出本机的用户词典，点按从底部弹出备份、导入、导出；“添加词典”从备份文件恢复一份词典 */
class UserDictionaryFragment : PaddingPreferenceFragment() {
    private var pendingDictionary: String? = null
    private val readDocument = registerForActivityResult(LocalDocuments.Open()) { uri ->
        if (uri != null) importFromDoc(uri, pendingDictionary)
        pendingDictionary = null
    }
    private val writeDocument = registerForActivityResult(LocalDocuments.Create("text/plain")) { uri ->
        val name = pendingDictionary
        if (uri != null && name != null) export(name, uri)
        pendingDictionary = null
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("dictionary", pendingDictionary)
    }

    override fun onCreatePreferences(
        savedInstanceState: Bundle?,
        rootKey: String?,
    ) {
        pendingDictionary = savedInstanceState?.getString("dictionary")
        build()
    }

    private fun build() {
        val ctx = requireContext()
        preferenceScreen = preferenceManager.createPreferenceScreen(ctx).apply {
            addCategory(R.string.user_dict_local) {
                for (name in UserDictManager.getUserDictList()) {
                    addPreference(
                        Preference(ctx).apply {
                            title = name
                            mdiIcon("book_open_outline")
                            widgetLayoutResource = R.layout.preference_widget_more
                            setOnPreferenceClickListener {
                                showActions(name)
                                true
                            }
                        },
                    )
                }
                addPreference(
                    Preference(ctx).apply {
                        setTitle(R.string.user_dict_add)
                        mdiIcon("plus")
                        setOnPreferenceClickListener {
                            pendingDictionary = null
                            readDocument.launch(arrayOf("text/plain"))
                            true
                        }
                    },
                )
            }
        }
    }

    private fun showSnackBar(text: String) {
        view?.let { Snackbar.make(it, text, Snackbar.LENGTH_SHORT).show() } ?: context?.toast(text)
    }

    private fun showActions(dictName: String) {
        val ctx = requireContext()
        ctx.actionSheet(
            icon = "book_open_outline",
            title = dictName,
            actions = listOf(
                SheetAction(getString(R.string.backup), trailingIcon = "archive_outline") { backup(dictName) },
                SheetAction(getString(R.string.import_), trailingIcon = "file_import_outline") {
                    pendingDictionary = dictName
                    readDocument.launch(arrayOf("text/plain"))
                },
                SheetAction(getString(R.string.export), trailingIcon = "file_export_outline") {
                    pendingDictionary = dictName
                    writeDocument.launch("$dictName.txt")
                },
            ),
            closeLabel = getString(R.string.user_dict_close),
        )
    }

    private fun backup(dictName: String) {
        lifecycleScope.launch {
            val success = withContext(Dispatchers.IO) { UserDictManager.backupUserDict(dictName) }
            if (!isAdded) return@launch
            // 失败也要告诉用户，免得以为已经备份好了
            showSnackBar(if (success) getString(R.string.backed_up_x_to_sync_dir, dictName) else getString(R.string.failure))
        }
    }

    private fun export(dictName: String, uri: android.net.Uri) {
        val ctx = requireContext()
        lifecycleScope.launch {
            try {
                val count = withContext(Dispatchers.IO) {
                    checkNotNull(ctx.contentResolver.openOutputStream(uri, "wt")).buffered().use { outs ->
                        UserDictManager.exportUserDict(outs, dictName, "export.txt").getOrThrow()
                    }
                }
                showSnackBar(ctx.getString(R.string.exported_n_entries, count))
            } catch (e: Throwable) {
                ctx.toast(e)
            }
        }
    }

    /** [dictName] 为 null 时把文件当作备份恢复成一份词典（添加词典），否则导入到这份词典 */
    private fun importFromDoc(
        uri: android.net.Uri,
        dictName: String?,
    ) {
        val ctx = requireContext()
        lifecycleScope.launch {
            try {
                if (dictName == null) {
                    val result = withContext(Dispatchers.IO) {
                        checkNotNull(ctx.contentResolver.openInputStream(uri)).use { UserDictManager.restoreUserDict(it, "restore.txt") }
                    }
                    if (result.isSuccess) {
                        showSnackBar(ctx.getString(R.string.restored_from_x, uri.lastPathSegment.orEmpty()))
                        if (isAdded) build()
                    } else {
                        result.exceptionOrNull()?.let { ctx.importErrorDialog(it) }
                    }
                } else {
                    val count = withContext(Dispatchers.IO) {
                        checkNotNull(ctx.contentResolver.openInputStream(uri)).use { UserDictManager.importUserDict(it, dictName, "import.txt").getOrThrow() }
                    }
                    showSnackBar(ctx.getString(R.string.import_n_entries, count))
                }
            } catch (e: Exception) {
                ctx.importErrorDialog(e)
            }
        }
    }
}
