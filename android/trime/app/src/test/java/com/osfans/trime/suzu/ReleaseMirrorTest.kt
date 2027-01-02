// SPDX-FileCopyrightText: 2026 Rime community
//
// SPDX-License-Identifier: GPL-3.0-or-later

package com.osfans.trime.suzu

import io.kotest.core.spec.style.StringSpec
import io.kotest.matchers.shouldBe

class ReleaseMirrorTest :
    StringSpec({
        val hex = "c3".repeat(32)

        "hedged requests keep GitHub first and call mirrors only when needed" {
            ReleaseMirror.hedgeDelayMs = 300
            val started = java.util.Collections.synchronizedList(mutableListOf<String>())
            fun ok(n: String): () -> String = { started += n; n }
            fun hang(n: String): () -> String = { started += n; Thread.sleep(5_000); n }
            fun fail(n: String): () -> String = { started += n; error("$n down") }

            ReleaseMirror.hedgedBlocking(listOf(ok("github"), ok("cf"))) shouldBe "github"
            started.toList() shouldBe listOf("github")

            started.clear()
            var t = System.nanoTime()
            ReleaseMirror.hedgedBlocking(listOf(hang("github"), ok("cf"), ok("eo"))) shouldBe "cf"
            ((System.nanoTime() - t) / 1_000_000 in 250L..2_000L) shouldBe true

            started.clear()
            t = System.nanoTime()
            ReleaseMirror.hedgedBlocking(listOf(fail("github"), ok("cf"))) shouldBe "cf"
            ((System.nanoTime() - t) / 1_000_000 < 200L) shouldBe true

            val e = runCatching { ReleaseMirror.hedgedBlocking(listOf(fail("github"), fail("cf"), fail("eo"))) }.exceptionOrNull()
            e?.message shouldBe "github down"
            ReleaseMirror.hedgeDelayMs = 1000
        }

        "maps hashes and catalogs to mirror addresses" {
            ReleaseMirror.blobUrls(hex.uppercase()) shouldBe
                listOf("https://download.suzu-ime.com/blob/$hex", "https://mirror.suzu-ime.com/blob/$hex")
            ReleaseMirror.blobUrls("abc") shouldBe emptyList()
            ReleaseMirror.blobUrls("") shouldBe emptyList()
            ReleaseMirror.catalogUrls("dicts.json").first() shouldBe "https://download.suzu-ime.com/catalog/dicts.json"
            ReleaseMirror.alternates("https://github.com/x") shouldBe listOf("https://github.com/x")
            ReleaseMirror.firstOf(listOf("a", "b")) { if (it == "a") error("down") else it } shouldBe "b"
        }
    })
