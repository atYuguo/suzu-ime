// SPDX-License-Identifier: GPL-3.0-or-later

package com.osfans.trime.suzu

import okhttp3.CookieJar
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import java.io.Closeable
import java.io.IOException
import java.util.concurrent.TimeUnit

/** Only fixed, bodyless reads. Authorization is checked before DNS, including every redirect. */
internal object ReadHttp {
    enum class Source { UPDATE, CATALOG, DICTIONARY, MODEL }

    private val client by lazy {
        OkHttpClient.Builder()
            .cookieJar(CookieJar.NO_COOKIES)
            .followRedirects(false)
            .followSslRedirects(false)
            .retryOnConnectionFailure(false)
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(30, TimeUnit.SECONDS)
            .build()
    }
    private val mirrors = setOf("download.suzu-ime.com", "mirror.suzu-ime.com")
    private val blob = Regex("/blob/[a-f0-9]{64}")
    private val releaseFile = Regex(
        "/atYuguo/suzu-ime/releases/download/Suzu-ime-v[0-9]+[.][0-9]+[.][0-9]+/suzu-android-v[0-9]+[.][0-9]+[.][0-9]+-arm64(-i8mm)?[.]apk([.]sha256)?",
    )
    private val modelFile = Regex("/(IzumiThe3rd/[A-Za-z0-9._-]+|TelegramMessenger/TinyASR)/resolve/[a-f0-9]{40}/(models/)?[A-Za-z0-9._-]+")

    internal fun accepts(url: HttpUrl, source: Source, redirect: Boolean): Boolean {
        if (!url.isHttps || url.port != 443 || url.username.isNotEmpty() || url.password.isNotEmpty() || url.fragment != null) return false
        val host = url.host
        val path = url.encodedPath
        if (redirect) {
            return when (source) {
                Source.UPDATE, Source.DICTIONARY -> host == "release-assets.githubusercontent.com"
                Source.MODEL -> host in setOf("huggingface.co", "hf-mirror.com", "cdn-lfs.hf.co", "cdn-lfs.huggingface.co") ||
                    host.endsWith(".xethub.hf.co") || host.endsWith(".hf-mirror.com") || host.endsWith(".hf.co")
                Source.CATALOG -> false
            }
        }
        if (source == Source.UPDATE && url.toString() == AppUpdater.RELEASES_API) return true
        if (url.query != null) return false
        return when (source) {
            Source.UPDATE -> host == "github.com" && (path == "/atYuguo/suzu-ime/releases/latest" || releaseFile.matches(path))
            Source.CATALOG -> url.toString() == SuzuModels.CATALOG_URL ||
                url.toString() == "https://raw.githubusercontent.com/1zumiii/suzu-ime/main/dicts.json" ||
                host in mirrors && path in setOf("/catalog/models.json", "/catalog/dicts.json")
            Source.DICTIONARY -> host in mirrors && blob.matches(path) || com.osfans.trime.suzu.dict.DictCatalog.allowedDownload(url.toString())
            Source.MODEL -> host in mirrors && blob.matches(path) ||
                host in setOf("huggingface.co", "hf-mirror.com") && modelFile.matches(path)
        }
    }

    class Read(private val response: Response, private val call: okhttp3.Call) : Closeable {
        val responseCode get() = response.code
        val contentLengthLong get() = response.body?.contentLength() ?: -1L
        val inputStream get() = checkNotNull(response.body).byteStream()
        fun getHeaderField(name: String) = response.header(name)
        fun disconnect() = close()
        override fun close() {
            NetworkAccess.release(call)
            response.close()
        }
    }

    fun open(
        value: String,
        source: Source,
        range: String? = null,
        head: Boolean = false,
        permit: ModelPermit? = null,
        timeout: Int = 30_000,
    ): Read {
        var url = value.toHttpUrl()
        val readClient = client.newBuilder().readTimeout(timeout.toLong(), TimeUnit.MILLISECONDS).build()
        repeat(5) { hop ->
            if (!accepts(url, source, hop != 0)) throw IOException("Untrusted download URL")
            val request = Request.Builder().url(url).apply {
                if (head) this.head() else this.get()
                header("User-Agent", "Suzu-Android")
                if (value == AppUpdater.RELEASES_API) header("Accept", "application/vnd.github+json")
                if (range != null) {
                    require(range.matches(Regex("bytes=[0-9]+-[0-9]*")))
                    header("Range", range)
                    header("Accept-Encoding", "identity")
                }
            }.build()
            val call = readClient.newCall(request)
            val model = if (source == Source.MODEL) permit else null
            if (source == Source.MODEL && model?.valid != true) throw IOException("Model download cancelled")
            NetworkAccess.register(call, NetworkAccess.Channel.DOWNLOADS, model)
            val response = try {
                call.execute()
            } catch (e: Throwable) {
                NetworkAccess.release(call)
                throw e
            }
            val read = Read(response, call)
            if (!response.isRedirect || value == AppUpdater.RELEASES_PAGE + "/latest") return read
            read.use {
                val next = response.header("Location")?.let { url.resolve(it) } ?: throw IOException("Invalid redirect")
                if (source == Source.UPDATE && !value.startsWith(AppUpdater.RELEASES_PAGE + "/download/")) {
                    throw IOException("Unexpected redirect")
                }
                url = next
            }
        }
        throw IOException("Too many redirects")
    }
}
