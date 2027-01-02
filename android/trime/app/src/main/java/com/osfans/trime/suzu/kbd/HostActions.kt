// SPDX-FileCopyrightText: 2026 1zumiii
//
// SPDX-License-Identifier: GPL-3.0-or-later

package com.osfans.trime.suzu.kbd

import com.osfans.trime.ime.keyboard.EditorOp

interface HostActions {

    /** 编辑快捷键：按旧 hookKeyboard 的规则尝试用上下文菜单完成，完成时返回 true */
    fun editorShortcut(op: EditorOp): Boolean

    fun openSettings()

    fun hideKeyboard()

    /** 按 yyyy-MM-dd HH:mm 格式化的当前时间 */
    fun formattedNow(): String

    data object NoOp : HostActions {
        override fun editorShortcut(op: EditorOp): Boolean = false
        override fun openSettings() = Unit
        override fun hideKeyboard() = Unit
        override fun formattedNow(): String = ""
    }
}
