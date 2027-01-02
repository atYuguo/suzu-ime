/*
 * SPDX-FileCopyrightText: 2015 - 2025 Rime community
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

package com.osfans.trime.ui.main.log

import android.content.Context
import android.util.AttributeSet
import android.widget.HorizontalScrollView
import androidx.core.text.buildSpannedString
import androidx.core.text.color
import com.osfans.trime.ui.common.themeColor
import splitties.views.dsl.core.add
import splitties.views.dsl.core.lParams
import splitties.views.dsl.core.matchParent
import splitties.views.dsl.core.wrapContent
import splitties.views.dsl.recyclerview.recyclerView
import splitties.views.recyclerview.verticalLayoutManager

/**
 * A scroll view to look up the app log.
 *
 * This file is adapted from fcitx5-android project.
 * Source:
 * [fcitx5-android/LogView](https://github.com/fcitx5-android/fcitx5-android/blob/5ac719c3547165a3e77fe265c471a5a211580320/app/src/main/java/org/fcitx/fcitx5/android/ui/main/log/LogView.kt)
 */
class LogView
@JvmOverloads
constructor(
    context: Context,
    attributeSet: AttributeSet? = null,
) : HorizontalScrollView(context, attributeSet) {
    private val logAdapter = LogAdapter()

    private val recyclerView =
        recyclerView {
            adapter = logAdapter
            layoutManager = verticalLayoutManager()
        }

    init {
        add(
            recyclerView,
            lParams(wrapContent, matchParent),
        )
    }

    fun append(content: String) {
        logAdapter.append(
            buildSpannedString {
                color(themeColor(android.R.attr.colorForeground)) { append(content) }
            },
        )
    }

    fun clear() {
        logAdapter.clear()
    }

    fun scrollToBottom() {
        recyclerView.scrollToPosition(logAdapter.itemCount - 1)
    }
}
