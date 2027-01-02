/*
 * SPDX-FileCopyrightText: 2026 1zumiii
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

package com.osfans.trime.suzu.sync.webdav

import io.kotest.core.spec.style.StringSpec
import io.kotest.matchers.shouldBe
import okhttp3.Credentials
import okhttp3.HttpUrl.Companion.toHttpUrl

class RemoteHttpTest :
    StringSpec({
        val root = "https://dav.example.org/Suzu/".toHttpUrl()
        val http = RemoteHttp(root, "alice", "secret")

        "requires HTTPS even for local addresses and rejects all redirects" {
            val local = RemoteHttp("http://127.0.0.1/".toHttpUrl(), "alice", "secret")
            local.request(RemoteHttp.Request("GET")) shouldBe null
            for (code in 300..399) RemoteHttp.isRedirect(code) shouldBe true
            RemoteHttp.isRedirect(207) shouldBe false
        }

        "only allows native WebDAV methods in the configured folder" {
            for (method in listOf("PROPFIND", "GET", "PUT", "MKCOL", "DELETE")) {
                http.request(RemoteHttp.Request(method, listOf("file")))!!.url.toString() shouldBe "https://dav.example.org/Suzu/file"
            }
            for (method in listOf("POST", "HEAD", "COPY", "MOVE", "OPTIONS", "PATCH")) {
                http.request(RemoteHttp.Request(method)) shouldBe null
            }
            http.request(RemoteHttp.Request("PUT", listOf(".."))) shouldBe null
        }

        "uses only the configured credentials and no cookies" {
            val r = RemoteHttp.Request("PROPFIND", headers = listOf(
                "Depth" to "1", "Host" to "other.example.org", "Cookie" to "secret", "authorization" to "other",
            ))
            val q = http.request(r)!!
            q.header("Depth") shouldBe "1"
            q.header("Host") shouldBe null
            q.header("Cookie") shouldBe null
            q.header("Authorization") shouldBe Credentials.basic("alice", "secret", Charsets.UTF_8)
            RemoteHttp(root, null).request(r)!!.header("Authorization") shouldBe null
        }
    })
