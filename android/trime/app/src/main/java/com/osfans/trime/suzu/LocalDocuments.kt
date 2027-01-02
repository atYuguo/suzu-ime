// SPDX-License-Identifier: GPL-3.0-or-later

package com.osfans.trime.suzu

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContract
import com.osfans.trime.R
import com.osfans.trime.util.appContext

/** A document provider can relay writes to the network. Restrict reads and writes to local system storage. */
internal object LocalDocuments {
    private val authorities = setOf(
        "com.android.externalstorage.documents",
        "com.android.providers.downloads.documents",
        "com.android.providers.media.documents",
    )

    private fun result(code: Int, intent: Intent?): Uri? {
        if (code != Activity.RESULT_OK) return null
        val uri = intent?.data ?: return null
        if (uri.scheme == "content" && uri.authority?.let { it in authorities } == true) return uri
        Toast.makeText(appContext, R.string.nv_local_file, Toast.LENGTH_LONG).show()
        return null
    }

    class Open : ActivityResultContract<Array<String>, Uri?>() {
        override fun createIntent(context: Context, input: Array<String>) =
            Intent(Intent.ACTION_OPEN_DOCUMENT)
                .addCategory(Intent.CATEGORY_OPENABLE)
                .setType(input.singleOrNull() ?: "*/*")
                .putExtra(Intent.EXTRA_LOCAL_ONLY, true)
                .putExtra(Intent.EXTRA_MIME_TYPES, input)

        override fun parseResult(resultCode: Int, intent: Intent?) = result(resultCode, intent)
    }

    class Create(private val mime: String) : ActivityResultContract<String, Uri?>() {
        override fun createIntent(context: Context, input: String) =
            Intent(Intent.ACTION_CREATE_DOCUMENT)
                .addCategory(Intent.CATEGORY_OPENABLE)
                .setType(mime)
                .putExtra(Intent.EXTRA_LOCAL_ONLY, true)
                .putExtra(Intent.EXTRA_TITLE, input)

        override fun parseResult(resultCode: Int, intent: Intent?) = result(resultCode, intent)
    }
}
