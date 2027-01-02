"""Offline tests for the two independent NV-Hardened release workflows."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".github/scripts"))
import nv_release as nv  # noqa: E402

VERSION = "4.2.0.1"
TAG = "NV-Hardened-v" + VERSION
COMMIT = "a" * 40


class NVRelease(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def make(self, platform):
        folder = self.root / platform
        folder.mkdir()
        binary = folder / nv.INSTALLERS[platform].format(VERSION)
        binary.write_bytes(b"MZtest" if platform == "windows" else b"xar!test")
        Path(str(binary) + ".sha256").write_text(f"{nv.digest(binary)}  {binary.name}\n")
        return nv.artifacts(folder, platform, VERSION)

    def test_channel_and_version(self):
        for platform, ref in [("windows", f"refs/tags/{TAG}"), ("macos", f"refs/heads/{TAG}-macos"),
                              ("macos", f"refs/heads/{TAG}-macos-arm64")]:
            self.assertEqual(nv.check_ref(platform, ref, VERSION), TAG)
            for bad in [ref.replace("NV-", ""), ref.replace("4.2", "4.3"), ref + "-another",
                        ref.replace("tags/", "heads/") if platform == "windows" else ref.replace("heads/", "tags/")]:
                with self.assertRaises(SystemExit):
                    nv.check_ref(platform, bad, VERSION)
        for v in ["4.2.0", "4.2.0.0", "4.02.0.1", "4.2.0.65536", "4.2.0.1-beta"]:
            with self.assertRaises(SystemExit):
                nv.check_ref("windows", "refs/tags/NV-Hardened-v" + v, v)

    def test_build_only_retry(self):
        branch = f"refs/heads/{TAG}-windows-build1"
        self.assertEqual(nv.check_ref("windows", branch, VERSION), TAG)
        nv.check_build_changes(["core/CMakeLists.txt", "windows/Installer/build_nv_release.ps1"])
        nv.check_build_changes(["macos/scripts/build_nv_release.sh", ".github/workflows/nv-macos.yml"])
        nv.check_build_changes(["windows/SuzuSettings.Tests/GalleryTests.cs",
                                "windows/SuzuSettings.Tests/ReleaseNotesTests.cs"])
        for suffix in ("", "-arm64", "-xcode27"):
            retry = f"refs/heads/{TAG}-macos-build2{suffix}"
            self.assertEqual(nv.check_ref("macos", retry, VERSION), TAG)
            with self.assertRaises(SystemExit):
                nv.check_ref("windows", retry, VERSION)
        for path in ("windows/SuzuSettings/ViewModels/GalleryViewModel.cs", "windows/SuzuSettings/Services/ReleaseNotes.cs",
                     "macos/Shared/Sources/AppUpdater.swift", "windows/SuzuServer/src/main.cpp", "core/voice/voice_service.cpp",
                     "windows/Installer/version.txt", "macos/scripts/package_ci.sh"):
            with self.assertRaises(SystemExit):
                nv.check_build_changes([path])
        with self.assertRaises(SystemExit):
            nv.check_ref("macos", branch, VERSION)

    def test_separate_mac_source_does_not_change_windows_or_bypass_source_check(self):
        self.assertNotIn(("windows", "4.2.0.2"), nv.PLATFORM_SOURCES)
        tag, pinned = nv.PLATFORM_SOURCES["macos", "4.2.0.2"]
        self.assertEqual(tag, "NV-Hardened-macos-v4.2.0.2")
        self.assertEqual(len(pinned), 40)
        with self.assertRaises(SystemExit):
            nv.check_build_changes(["macos/SuzuSettings/Sources/Settings/ParametersView.swift"])
        with patch.object(nv, "api", return_value={"sha": COMMIT}):
            with self.assertRaisesRegex(SystemExit, "platform source tag changed"):
                nv.publish("NV-Hardened-v4.2.0.2", "4.2.0.2", COMMIT, {}, "b" * 40, "macos")

    def test_fail_closed(self):
        sidecar, installer = self.make("windows")
        installer.write_bytes(b"MZchanged")
        with self.assertRaises(SystemExit):
            nv.artifacts(installer.parent, "windows", VERSION)
        sidecar.write_text(f"{nv.digest(installer)}  another.exe\n")
        with self.assertRaises(SystemExit):
            nv.artifacts(installer.parent, "windows", VERSION)
        sidecar.write_text(f"{nv.digest(installer)}  {installer.name}\n")
        (installer.parent / "extra").touch()
        with self.assertRaises(SystemExit):
            nv.artifacts(installer.parent, "windows", VERSION)

    def exercise_release(self, first, second):
        releases = []
        uploads = []
        published = []

        def api(path, *args):
            if path == "commits/" + TAG:
                return {"sha": COMMIT}
            if path == "releases?per_page=100":
                return [releases]
            if path == "releases":
                self.assertIn("draft=true", args)
                self.assertIn("make_latest=false", args)
                self.assertFalse(releases)
                release = dict(id=1, assets=[], draft=True, prerelease=False, html_url="offline")
                release.update(arg.split("=", 1) for arg in args if arg.startswith(("tag_name=", "name=", "body=")))
                releases.append(release)
            else:
                self.assertEqual(path, "releases/1")
                if args:
                    self.assertIn("make_latest=false", args)
                    if releases[0]["draft"]:
                        self.assertIn("draft=false", args)
                        self.assertEqual(len(releases[0]["assets"]), 2)
                        releases[0]["draft"] = False
                        published.append(TAG)
                    for arg in args:
                        if arg.startswith("body="):
                            releases[0]["body"] = arg[5:]
            return json.loads(json.dumps(releases[0]))

        def upload(command, check):
            self.assertEqual(command[:4], ["gh", "release", "upload", TAG])
            self.assertNotIn("--clobber", command)
            self.assertTrue(check)
            path = Path(command[4])
            uploads.append(path.name)
            releases[0]["assets"].append(dict(name=path.name, size=path.stat().st_size, state="uploaded",
                                              digest="sha256:" + nv.digest(path)))

        with patch.object(nv, "api", api), patch.object(nv.subprocess, "run", upload), patch("builtins.print"):
            for platform in (first, second):
                files = self.make(platform)
                for _ in range(2):
                    nv.publish(TAG, VERSION, COMMIT, files, "b" * 40, platform)
            for label in ("Windows", "macOS"):
                self.assertEqual(releases[0]["body"].count(f"[{label} 构建配置]"), 1)
            self.assertEqual(len(set(uploads)), 4)
            self.assertEqual(len(uploads), 4)
            self.assertEqual(published, [TAG])
            releases[0]["assets"].pop()
            nv.publish(TAG, VERSION, COMMIT, files)
            self.assertEqual(len(uploads), 5)
            releases[0]["assets"][-1]["digest"] = "sha256:" + "f" * 64
            with self.assertRaises(SystemExit):
                nv.publish(TAG, VERSION, COMMIT, files)
            self.assertEqual(len(uploads), 5)

    def test_windows_first(self):
        self.exercise_release("windows", "macos")

    def test_mac_first(self):
        self.exercise_release("macos", "windows")


if __name__ == "__main__":
    unittest.main()
