/*
 * SPDX-FileCopyrightText: 2026 1zumiii
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

package com.osfans.trime.suzu.ai

import android.content.Context
import java.io.File

/** Native service files are kept in internal, non-backed-up storage. */
object AiEvents {
    fun dir(context: Context): File =
        File(context.noBackupFilesDir, "suzu_ai").also { it.mkdirs() }

    @Suppress("UNUSED_PARAMETER")
    fun append(context: Context, line: String) = Unit
}
