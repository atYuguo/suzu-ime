// SPDX-FileCopyrightText: 2026 Rime community
//
// SPDX-License-Identifier: GPL-3.0-or-later

package com.osfans.trime.suzu

import io.kotest.core.spec.style.StringSpec
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.ints.shouldBeGreaterThan
import io.kotest.matchers.ints.shouldBeLessThan
import io.kotest.matchers.shouldBe

class AppUpdaterTest :
    StringSpec({
        val releases = "https://github.com/atYuguo/suzu-ime/releases"
        val version = "4.2.0.1"
        val tag = "NV-Hardened-v$version"
        val hex = "ab".repeat(32)

        fun asset(name: String, channel: String = tag) =
            """{"name":"$name","state":"uploaded","size":100,"digest":"sha256:$hex","browser_download_url":"$releases/download/$channel/$name"}"""

        fun release(channel: String, assets: String) =
            """{"tag_name":"$channel","draft":false,"prerelease":false,"assets":[$assets]}"""

        val standard = "suzu-android-v$version-arm64.apk"
        val optimized = "suzu-android-v$version-arm64-i8mm.apk"
        val apkRelease = release(tag, asset(standard) + "," + asset(optimized))

        "only accepts the fork's four-component NV-Hardened tags" {
            AppUpdater.tagOfReleaseUrl("$releases/tag/$tag") shouldBe tag
            AppUpdater.versionOfTag(tag) shouldBe version
            AppUpdater.tagOfReleaseUrl("$releases/latest") shouldBe null
            AppUpdater.tagOfReleaseUrl("https://github.com/other/repo/releases/tag/$tag") shouldBe null
            AppUpdater.tagOfReleaseUrl("http://github.com/atYuguo/suzu-ime/releases/tag/$tag") shouldBe null
            for (bad in listOf("Suzu-ime-v4.2.0", "Suzu-ime-v$version", "NV-Hardened-v4.2.0", "$tag-rc", "$tag.1", "$tag/")) {
                AppUpdater.versionOfTag(bad) shouldBe null
                AppUpdater.tagOfReleaseUrl("$releases/tag/$bad") shouldBe null
            }
        }

        "picks only the uploaded APK matching the device" {
            val r = AppUpdater.parseReleases("[$apkRelease]", i8mm = true).single()
            r.version shouldBe version
            r.page shouldBe "$releases/tag/$tag"
            r.apk.url shouldBe "$releases/download/$tag/$optimized"
            r.apk.sha256 shouldBe hex
            r.apk.size shouldBe 100L
            AppUpdater.parseReleases("[$apkRelease]", i8mm = false).single().apk.name shouldBe standard
            AppUpdater.parseReleases("[" + release(tag, asset(standard)) + "]", i8mm = true).shouldBeEmpty()
        }

        "desktop releases never trigger a cross-channel APK fallback" {
            val old = "Suzu-ime-v9.9.9"
            val oldRelease = release(old, asset("suzu-android-v9.9.9-arm64.apk", old))
            val win = asset("Suzu-Setup.exe")
            val mac = asset("Suzu.dmg")
            for (assets in listOf("", win, mac, "$win,$mac", asset("$standard.sha256"))) {
                val desktop = release(tag, assets)
                AppUpdater.parseReleases("[$desktop,$oldRelease]", i8mm = false).shouldBeEmpty()
            }
            val newerDesktop = release("NV-Hardened-v4.2.0.2", "")
            AppUpdater.parseReleases("[$newerDesktop,$oldRelease,$apkRelease]", i8mm = false)
                .map { it.version } shouldBe listOf(version)
        }

        "rejects drafts, incomplete uploads, wrong repositories, mismatched versions and invalid digests" {
            for (bad in listOf(
                apkRelease.replace("atYuguo", "1zumiii"),
                apkRelease.replace("github.com", "mirror.suzu-ime.com"),
                apkRelease.replace("suzu-android-v", "suzu-ime-v"),
                apkRelease.replace("/download/$tag/", "/download/Suzu-ime-v4.2.0/"),
                apkRelease.replace("suzu-android-v$version", "suzu-android-v4.2.0.2"),
                apkRelease.replace("sha256:", "invalid:"),
                apkRelease.replace(hex, "ab"),
                apkRelease.replace("uploaded", "starter"),
                apkRelease.replace(":100", ":0"),
                apkRelease.replace("draft\":false", "draft\":true"),
                apkRelease.replace("prerelease\":false", "prerelease\":true"),
            )) AppUpdater.parseReleases("[$bad]", i8mm = false).shouldBeEmpty()
        }

        "compares versions numerically" {
            AppUpdater.compareVersions("4.2.0.1", "4.2.0") shouldBeGreaterThan 0
            AppUpdater.compareVersions("4.2.0.10", "4.2.0.9") shouldBeGreaterThan 0
            AppUpdater.compareVersions("0.10.0", "0.9.9") shouldBeGreaterThan 0
            AppUpdater.compareVersions("0.3.0", "0.3.1") shouldBeLessThan 0
            AppUpdater.compareVersions("0.3", "0.3.0") shouldBe 0
            AppUpdater.compareVersions("0.3.1-rc1", "0.3.1") shouldBe 0
        }
    })
