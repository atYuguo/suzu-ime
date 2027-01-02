/*
 * SPDX-FileCopyrightText: 2026 1zumiii
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

package com.osfans.trime.suzu.sync.webdav

import com.osfans.trime.suzu.NetworkAccess

import okhttp3.Call
import okhttp3.CookieJar
import okhttp3.Credentials
import okhttp3.HttpUrl
import okhttp3.OkHttpClient
import okhttp3.RequestBody.Companion.toRequestBody
import okio.Buffer
import java.io.IOException
import java.security.cert.CertPathValidatorException
import java.security.cert.CertificateException
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLPeerUnverifiedException

/**
 * 搬运用的 HTTP（ime-303）。适配器只给出方法和路径，网址、账号和跳转都由这里处理，规则见 docs/design/webdav-sync.md。
 * 不写缓存和 Cookie，不自动重试，也不记日志。[send] 会阻塞，一次只发一个请求。
 */
internal class RemoteHttp(
    /** 同步目录 */
    private val root: HttpUrl,
    /** 为 null 时不登录 */
    account: String?,
    password: String = "",
    private val options: Options = Options(),
) {
    class Request(
        val method: String,
        val path: List<String> = emptyList(),
        val directory: Boolean = false,
        val headers: List<Pair<String, String>> = emptyList(),
        val body: ByteArray = ByteArray(0),
    )

    class Response(
        val status: Int = 0,
        /** remote::Error 的代号，收到响应时为空 */
        val error: String = "",
        val headers: List<Pair<String, String>> = emptyList(),
        val body: ByteArray = ByteArray(0),
    ) {
        fun header(name: String): String? = headers.firstOrNull { it.first.equals(name, true) }?.second
    }

    data class Options(
        /** 多久没有收发就算断开 */
        val idleMs: Long = 30_000,
        val totalMs: Long = 600_000,
        val fileLimit: Long = 64L shl 20,
        val listLimit: Long = 8L shl 20,
    )

    private val login = account?.let { Credentials.basic(it, password, Charsets.UTF_8) }

    private val client: OkHttpClient =
        OkHttpClient
            .Builder()
            .followRedirects(false)
            .followSslRedirects(false)
            .retryOnConnectionFailure(false)
            .cookieJar(CookieJar.NO_COOKIES)
            .connectTimeout(options.idleMs, TimeUnit.MILLISECONDS)
            .readTimeout(options.idleMs, TimeUnit.MILLISECONDS)
            .writeTimeout(options.idleMs, TimeUnit.MILLISECONDS)
            .callTimeout(options.totalMs, TimeUnit.MILLISECONDS)
            // OkHttp 遇到 503 和 Retry-After: 0 会自己重发一次，关不掉，只能不让它看到
            .addNetworkInterceptor { chain ->
                val r = chain.proceed(chain.request())
                if (r.code == 503 && r.header("Retry-After") == "0") r.newBuilder().removeHeader("Retry-After").build() else r
            }
            .build()

    private val lock = Any()
    private var stopped = false
    private var running: Call? = null

    val isCancelled: Boolean get() = synchronized(lock) { stopped }

    /** 正在发的请求立刻结束，之后的也不再发 */
    fun cancel() {
        synchronized(lock) {
            stopped = true
            running
        }?.cancel()
    }

    internal fun request(r: Request): okhttp3.Request? {
        if (!root.isHttps || !allowedMethod(r.method)) return null
        val url = RemoteAddress.url(root, r.path, r.directory) ?: return null
        if (!RemoteAddress.isInside(url, root)) return null
        val q = okhttp3.Request.Builder().url(url).header("User-Agent", "Suzu")
        for ((k, v) in r.headers) if (k.lowercase() !in RESERVED) q.header(k, v)
        if (login != null) q.header("Authorization", login)
        q.method(r.method, if (r.body.isNotEmpty() || r.method == "PUT") r.body.toRequestBody() else null)
        return q.build()
    }

    fun send(r: Request): Response {
        if (!NetworkAccess.webdav) return Response(error = "cancelled")
        val call =
            try {
                client.newCall(request(r) ?: return Response(error = "untrusted"))
            } catch (_: IllegalArgumentException) {
                return Response(error = "other")
            }
        synchronized(lock) {
            if (stopped) return Response(error = "cancelled")
            running = call
        }
        try {
            NetworkAccess.register(call, NetworkAccess.Channel.WEBDAV)
            call.execute().use { res ->
                if (isRedirect(res.code)) return Response(error = "untrusted")
                val limit = if (r.method == "GET") options.fileLimit else options.listLimit
                val body = Buffer()
                val from = res.body?.source()
                while (from != null) {
                    if (body.size > limit) return Response(error = "other")
                    if (from.read(body, 64 * 1024) < 0) break
                }
                return Response(res.code, headers = res.headers.toList(), body = body.readByteArray())
            }
        } catch (e: IOException) {
            return Response(error = if (isCancelled) "cancelled" else nameOf(e))
        } finally {
            NetworkAccess.release(call)
            synchronized(lock) { running = null }
        }
    }

    companion object {
        private val METHODS = setOf("PROPFIND", "GET", "PUT", "MKCOL", "DELETE")
        fun isRedirect(code: Int) = code in 300..399
        fun allowedMethod(method: String) = method in METHODS
        private val RESERVED = setOf("authorization", "cookie", "host", "user-agent")

        private fun nameOf(e: IOException): String {
            if (e is SSLPeerUnverifiedException) return "untrusted"
            val certificate = generateSequence<Throwable>(e) { it.cause }.take(8).any { it is CertificateException || it is CertPathValidatorException }
            return if (certificate) "untrusted" else "network"
        }

    }
}

/** 用户只写了主机时，不带账号试几个常见的位置 */
internal object RemoteFinder {
    sealed interface Found {
        data class Address(
            val url: HttpUrl,
        ) : Found

        /** remote::Error 的代号 */
        data class Failed(
            val error: String,
        ) : Found
    }

    private val QUICK = RemoteHttp.Options(idleMs = 8_000, totalMs = 12_000)

    /** 只为未指定路径的 HTTPS 服务查找目录。 */
    fun needed(text: String): Boolean {
        val url = RemoteAddress.normalize(text) ?: return false
        return RemoteAddress.isBare(url)
    }

    /** 要试好几个，所以每个只等一小会儿。started 交出正在用的连接，供界面取消 */
    fun find(
        text: String,
        options: RemoteHttp.Options = QUICK,
        started: (RemoteHttp) -> Unit = {},
    ): Found {
        if (!NetworkAccess.webdav) return Found.Failed("cancelled")
        val base = RemoteAddress.normalize(text) ?: return Found.Failed("bad_address")
        val http = RemoteHttp(base, null, options = options)
        started(http)
        var why = "network"
        for (path in if (RemoteAddress.isBare(base)) PLACES else listOf(emptyList())) {
            val r = http.send(RemoteHttp.Request("PROPFIND", path, directory = true, headers = listOf("Depth" to "0")))
            if (r.status == 0) return Found.Failed(r.error)
            if (r.status == 207 || r.status == 401) RemoteAddress.url(base, path, true)?.let { return Found.Address(it) }
            why = "bad_address"
        }
        return Found.Failed(why)
    }

    private val PLACES = listOf(emptyList(), listOf("dav"), listOf("webdav"), listOf("remote.php", "webdav"))
}
