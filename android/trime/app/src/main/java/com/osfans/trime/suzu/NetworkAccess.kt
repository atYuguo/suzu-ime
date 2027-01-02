// SPDX-License-Identifier: GPL-3.0-or-later

package com.osfans.trime.suzu

import android.content.Context
import android.widget.Toast
import com.osfans.trime.R
import com.osfans.trime.ui.common.SheetButton
import com.osfans.trime.ui.common.settingsSheet
import com.osfans.trime.util.appContext
import kotlinx.coroutines.Job
import okhttp3.Call
import java.io.IOException
import kotlin.coroutines.AbstractCoroutineContextElement
import kotlin.coroutines.CoroutineContext

/** Device-local grants. Do not use the default preferences, which can be imported or synced. */
internal object NetworkAccess {
    enum class Channel { DOWNLOADS, BLUETOOTH, WEBDAV }

    private val prefs get() = appContext.getSharedPreferences("nv_private_network_v1", Context.MODE_PRIVATE)
    private data class Active(val channel: Channel, val permit: ModelPermit?)
    private val active = mutableMapOf<Call, Active>()
    @Volatile var modelEpoch = 0L
        private set

    // Direct boot, an unavailable preferences store or a malformed value all deny access.
    fun allowed(channel: Channel): Boolean = runCatching { prefs.getBoolean(channel.name, false) }.getOrDefault(false)
    val online get() = allowed(Channel.DOWNLOADS)
    val bluetooth get() = allowed(Channel.BLUETOOTH)
    val webdav get() = allowed(Channel.WEBDAV)

    fun set(channel: Channel, enabled: Boolean) {
        val cancel = synchronized(this) {
            prefs.edit().putBoolean(channel.name, enabled).apply()
            if (!enabled && channel == Channel.DOWNLOADS) modelEpoch++
            if (enabled) emptyList() else active.filterValues { it.channel == channel }.keys.toList()
        }
        cancel.forEach { it.cancel() }
    }

    fun requireOnline(context: Context): Boolean {
        if (online) return true
        Toast.makeText(context, R.string.nv_network_disabled, Toast.LENGTH_LONG).show()
        return false
    }

    @Synchronized
    fun register(call: Call, channel: Channel, permit: ModelPermit? = null) {
        val oneShot = channel == Channel.DOWNLOADS && permit?.valid == true
        if (permit != null && !oneShot) throw IOException("Model download cancelled")
        if (!oneShot && !allowed(channel)) throw IOException(appContext.getString(R.string.nv_network_disabled))
        active[call] = Active(channel, permit)
    }

    fun cancelDownload(job: Job?) {
        if (job == null) return
        job.cancel()
        val calls = synchronized(this) {
            active.filterValues { it.permit?.belongsTo(job) == true }.keys.toList()
        }
        calls.forEach { it.cancel() }
    }

    @Synchronized
    fun release(call: Call) {
        active.remove(call)
    }
}

/** A single selected model (or combination) in one job. No app-wide or persisted exception. */
class ModelPermit private constructor() : AbstractCoroutineContextElement(Key) {
    @Volatile private var owner: Job? = null
    private val epoch = NetworkAccess.modelEpoch
    internal val valid get() = owner?.isActive == true && epoch == NetworkAccess.modelEpoch
    internal fun belongsTo(job: Job) = owner === job

    @Synchronized
    internal fun bind(job: Job) {
        check(owner == null)
        owner = job
    }

    companion object Key : CoroutineContext.Key<ModelPermit> {
        internal fun ask(context: Context, title: String, start: (ModelPermit) -> Unit) {
            context.settingsSheet(
                icon = "download",
                title = context.getString(R.string.nv_model_title),
                message = context.getString(R.string.nv_model_notice, title),
                cancel = context.getString(android.R.string.cancel),
                confirm = SheetButton(context.getString(R.string.nv_model_once)) { start(ModelPermit()) },
            ).show()
        }
    }
}
