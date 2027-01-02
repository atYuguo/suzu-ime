// SPDX-License-Identifier: GPL-3.0-or-later

package com.osfans.trime.suzu

import com.osfans.trime.suzu.ReadHttp.Source
import com.osfans.trime.suzu.migration.RimeMigrationArchive
import io.kotest.core.spec.style.StringSpec
import io.kotest.matchers.shouldBe
import okhttp3.HttpUrl.Companion.toHttpUrl

class PrivacyPolicyTest :
    StringSpec({
        fun accepts(url: String, source: Source, redirect: Boolean = false) =
            ReadHttp.accepts(url.toHttpUrl(), source, redirect)

        "only the fork can supply an APK or update metadata" {
            val asset = "https://github.com/atYuguo/suzu-ime/releases/download/NV-Hardened-v4.2.0.1/suzu-android-v4.2.0.1-arm64-i8mm.apk"
            accepts(asset, Source.UPDATE) shouldBe true
            accepts("$asset.sha256", Source.UPDATE) shouldBe false
            accepts(asset.replace("-i8mm.apk", ".apk"), Source.UPDATE) shouldBe true
            accepts(AppUpdater.RELEASES_API, Source.UPDATE) shouldBe true
            for (url in listOf(
                "https://github.com/atYuguo/suzu-ime/releases/latest",
                asset.replace("NV-Hardened-v", "Suzu-ime-v"),
                asset.replace("4.2.0.1", "4.2.0"),
                asset.replace("android-v4.2.0.1", "android-v4.2.0.2"),
                asset.replace("atYuguo", "1zumiii"), asset.replace("github.com", "download.suzu-ime.com"),
                asset.replace("https:", "http:"), asset.replace("github.com", "github.com.example"),
                "$asset?message=test", "https://mirror.suzu-ime.com/catalog/models.json",
            )) {
                accepts(url, Source.UPDATE) shouldBe false
                accepts(url, Source.UPDATE, true) shouldBe false
            }
            val cdn = "https://release-assets.githubusercontent.com/file?signature=test"
            accepts(cdn, Source.UPDATE, true) shouldBe true
            accepts(cdn, Source.UPDATE) shouldBe false
        }

        "supports selected model files and voice archives without allowing metadata or other hosts" {
            val files = SuzuModels.BUILTIN.flatMap { it.files }.map { it.url } +
                "https://huggingface.co/TelegramMessenger/TinyASR/resolve/e536ec4abc61625b162a37275b9bdb6b23c1cc5d/models/zh.tzf.gz"
            for (url in files) {
                accepts(url, Source.MODEL) shouldBe true
                accepts(url.replace("huggingface.co", "hf-mirror.com"), Source.MODEL) shouldBe true
                accepts(url, Source.UPDATE) shouldBe false
                accepts("$url?text=test", Source.MODEL) shouldBe false
            }
            accepts(SuzuModels.CATALOG_URL, Source.MODEL) shouldBe false
            accepts(SuzuModels.CATALOG_URL, Source.CATALOG) shouldBe true
            accepts("https://evil.example/model", Source.MODEL, true) shouldBe false
            accepts("http://huggingface.co/cache", Source.MODEL, true) shouldBe false
        }

        "migration never includes sync secrets, old diagnostics, identity or database files" {
            for (path in listOf(
                "suzu_sync/peers.tsv", "custom/identity.key", "sync/remote.json", "suzu_offline/secret",
                "select_2026.txt", "foo/ctx_reset.txt", "custom/input_log_01", "Stats/old.jsonl",
                "log.txt/../user.yaml", "Clipboard.DB", "installation.yaml", "suzu/index/1",
                "llm_errors.txt", "rime_llm_log.txt.old", "suzu_ai_log.txt", "recent_pairs.archive.tsv",
                "recent_words.tsv.nv-tmp",
            )) RimeMigrationArchive.includes(path) shouldBe false
            RimeMigrationArchive.includes("default.custom.yaml") shouldBe true
        }
    })
