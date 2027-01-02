/*
 * SPDX-FileCopyrightText: 2026 Rime community
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

package com.osfans.trime.suzu

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.selects.onTimeout
import kotlinx.coroutines.selects.select

/** 仅用于资源目录、词库与模型。安装包只从指定 GitHub 仓库下载。 */
object ReleaseMirror {
    const val BASE = "https://download.suzu-ime.com/"
    private val SHA = Regex("[0-9a-f]{64}")

    /** 第二个镜像：腾讯云 EdgeOne 全球加速，回源到同一个 R2，内容相同。Cloudflare 那条线不通时再试它 */
    private const val BACKUP = "https://mirror.suzu-ime.com/"

    /** 镜像地址依次可试的线路：Cloudflare，再 EdgeOne。不是镜像的地址原样返回 */
    fun alternates(url: String): List<String> =
        if (url.startsWith(BASE)) listOf(url, BACKUP + url.removePrefix(BASE)) else listOf(url)

    /** 延迟竞速时，前一路还没结果，隔多久加发下一路 */
    @Volatile var hedgeDelayMs = 1000L

    private val hedgeScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /**
     * 延迟竞速（hedged requests），用于读名录、清单这类小请求：先发第一路（通常是 GitHub），
     * 还没结果时每隔 [hedgeDelayMs] 加发下一路，某一路失败就立刻发下一路。
     * 先拿到有效结果的那路胜出，其余取消（阻塞的连接在后台自行超时，不再等它）；都失败时抛出第一路的错误。
     * GitHub 正常时镜像收不到请求。
     */
    @OptIn(ExperimentalCoroutinesApi::class)
    suspend fun <T> hedged(attempts: List<() -> T>): T {
        require(attempts.isNotEmpty())
        val results = Channel<Pair<Int, Result<T>>>(Channel.UNLIMITED)
        val jobs = mutableListOf<Job>()
        val errors = arrayOfNulls<Throwable>(attempts.size)
        var next = 0
        var pending = 0
        fun start() {
            val i = next++
            pending++
            jobs += hedgeScope.launch { results.send(i to runCatching { attempts[i]() }) }
        }
        start()
        try {
            while (pending > 0) {
                // 结果与计时用 select 一起等：withTimeoutOrNull 包住 receive 时，结果恰在超时那一刻到达会被丢掉，
                // pending 减不到 0，其余几路都失败后最后的 receive 会一直等下去
                val r = if (next < attempts.size) {
                    select<Pair<Int, Result<T>>?> {
                        results.onReceive { it }
                        onTimeout(hedgeDelayMs) { null }
                    }
                } else {
                    results.receive()
                }
                if (r == null) {
                    start()
                    continue
                }
                pending--
                val (i, result) = r
                result.onSuccess { return it }
                errors[i] = result.exceptionOrNull()
                if (next < attempts.size) start()
            }
            throw errors[0] ?: errors.filterNotNull().first()
        } finally {
            jobs.forEach { it.cancel() }
        }
    }

    /** 同上，供已在后台线程上的阻塞代码调用 */
    fun <T> hedgedBlocking(attempts: List<() -> T>): T = runBlocking { hedged(attempts) }

    /** 依次试每个地址，返回第一个成功的结果；都失败时抛出最后一个错误 */
    fun <T> firstOf(urls: List<String>, block: (String) -> T): T {
        var last: Exception = java.io.IOException("No mirror")
        for (url in urls) {
            try {
                return block(url)
            } catch (e: Exception) {
                if (e is kotlinx.coroutines.CancellationException) throw e
                last = e
            }
        }
        throw last
    }

    /** 词库包、模型等按 SHA-256 存放的文件（Sync Catalog Mirror 工作流上传前已核对哈希，下载后仍要自己核对） */
    fun blobUrls(sha256: String): List<String> =
        sha256.lowercase().takeIf { SHA.matches(it) }?.let { alternates("${BASE}blob/$it") }.orEmpty()

    /** 词库与模型目录的镜像，内容与仓库 main 分支上的相同 */
    fun catalogUrls(name: String) = alternates("${BASE}catalog/$name")
}
