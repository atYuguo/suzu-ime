package com.osfans.trime.suzu.kbd

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.launch
import timber.log.Timber

/** 交给引擎的事按次序一件件做。[generation] 是输入框的代次，换输入框时加一；[awaitReady] 等引擎准备好 */
internal class EngineQueue(
    private val scope: CoroutineScope,
    private val generation: () -> Int,
    private val awaitReady: suspend () -> Unit,
) {
    private class Job(val generation: Int, val sessionScoped: Boolean, val key: Boolean, val block: suspend () -> Unit)

    private val jobs = Channel<Job>(Channel.UNLIMITED)

    private var running: kotlinx.coroutines.Job? = null

    /** Called on the IME thread before the next field can receive any output. */
    fun invalidate() {
        running?.cancel()
    }

    init {
        scope.launch {
            for (job in jobs) {
                val scoped = job.sessionScoped || job.key
                if (scoped && job.generation != generation()) continue
                try {
                    if (!scoped) {
                        job.block()
                    } else {
                        coroutineScope {
                            val task = launch(start = CoroutineStart.LAZY) {
                                if (job.key) awaitReady()
                                if (job.generation == generation()) job.block()
                            }
                            running = task
                            try {
                                task.join()
                            } finally {
                                running = null
                            }
                        }
                    }
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Throwable) {
                    val handler = scope.coroutineContext[CoroutineExceptionHandler]
                    if (handler != null) {
                        handler.handleException(scope.coroutineContext, e)
                    } else {
                        Timber.w(e, "InputSession: engine queue job failed")
                    }
                }
            }
        }
    }

    /** [sessionScoped]：换了输入框就不用做了。[key]：按键，引擎第一次准备词库时等它 */
    fun add(sessionScoped: Boolean = false, key: Boolean = false, block: suspend () -> Unit) {
        jobs.trySend(Job(generation(), sessionScoped, key, block))
    }
}
