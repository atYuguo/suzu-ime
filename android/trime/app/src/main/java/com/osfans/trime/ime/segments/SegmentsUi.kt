/*
 * SPDX-FileCopyrightText: 2015 - 2026 Rime community
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

package com.osfans.trime.ime.segments

import android.content.Context
import com.osfans.trime.R
import com.osfans.trime.data.theme.ThemeScope
import com.osfans.trime.ime.bar.ui.ToolButton
import splitties.dimensions.dp
import splitties.views.dsl.constraintlayout.bottomOfParent
import splitties.views.dsl.constraintlayout.centerHorizontally
import splitties.views.dsl.constraintlayout.constraintLayout
import splitties.views.dsl.constraintlayout.lParams
import splitties.views.dsl.constraintlayout.matchConstraints
import splitties.views.dsl.constraintlayout.topOfParent
import splitties.views.dsl.core.Ui
import splitties.views.dsl.core.add
import splitties.views.dsl.core.matchParent
import splitties.views.dsl.recyclerview.recyclerView

class SegmentsUi(override val ctx: Context, private val scope: ThemeScope) : Ui {
    val recyclerView = recyclerView {
        itemAnimator = null
    }

    val selectButton = ToolButton(ctx, R.drawable.ic_baseline_select_all_24, scope)

    override val root = constraintLayout {
        add(
            recyclerView,
            lParams(matchParent, matchConstraints) {
                topOfParent(dp(4))
                bottomOfParent(dp(4))
                centerHorizontally(dp(8))
            },
        )
    }

    fun setSelectButtonToSelectAll() {
        selectButton.setIcon(R.drawable.ic_baseline_select_all_24)
    }

    fun setSelectButtonToDeselect() {
        selectButton.setIcon(R.drawable.ic_baseline_deselect_24)
    }

    /** Restyles the toolbar buttons after a scheme switch. */
    fun refreshColors() {
        selectButton.refreshColors()
    }
}
