"""Offline source checks for a small set of auditable platform boundaries.

The native, Swift, Kotlin and C# suites cover behavior. These checks catch new
entry points that those suites might not reach. No user directory is read.
"""
from pathlib import Path
import re
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
ANDROID = "android/trime/app/src/main/java/com/osfans/trime"
UPDATE = "https://api.github.com/repos/atYuguo/suzu-ime/releases?per_page=100"
TREES = (
    ANDROID, "android/trime/app/src/main/jni/suzu_jni",
    "macos/Shared/Sources", "macos/SuzuInput/Sources", "macos/SuzuSettings/Sources",
    "windows/SuzuServer/src", "windows/SuzuTIP/src", "windows/SuzuSettings", "windows/SuzuSetup/src",
    "core/client", "core/logic", "core/runtime", "core/session", "input-core/src",
)


def sources():
    for tree in TREES:
        for path in (ROOT / tree).rglob("*"):
            if path.suffix not in {".kt", ".java", ".swift", ".cs", ".cc", ".cpp", ".h", ".m", ".mm"}:
                continue
            if any(p in {"tests", "obj", "bin", "build"} for p in path.relative_to(ROOT).parts):
                continue
            yield path.relative_to(ROOT).as_posix(), path.read_text(encoding="utf-8-sig")


class Boundaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code = dict(sources())

    def test_android_downloads_and_permissions(self):
        subprocess.run([sys.executable, "-B", str(ROOT / "android/trime/script/check_privacy.py")], check=True)

    def test_clipboard_apis_absent(self):
        api = re.compile(
            r"\b(?:NSPasteboard|UIPasteboard|OpenClipboard|GetClipboardData|SetClipboardData|"
            r"AddClipboardFormatListener|OleGetClipboard|OleSetClipboard|ClipboardManager|CLIPBOARD_SERVICE|"
            r"getPrimaryClip|setPrimaryClip|Clipboard\s*\.\s*(?:GetContent|SetContent|Clear|GetText|SetText))\b"
        )
        for file, source in self.code.items():
            self.assertNotRegex(source, api, file)

    def test_update_origins(self):
        for file in (ANDROID + "/suzu/AppUpdater.kt", "macos/Shared/Sources/AppUpdater.swift",
                     "windows/SuzuSettings/Services/UpdateService.cs"):
            source = self.code[file]
            endpoint = self.code["macos/Shared/Sources/NetworkAccess.swift"] if file.endswith(".swift") else source
            self.assertIn(UPDATE, endpoint, file)
            self.assertIn("NV-Hardened-v", source, file)
            self.assertNotIn("/releases/latest", source, file)
            self.assertNotRegex(source, r"(?:1zumiii/suzu-ime|(?:mirror|download)\.suzu-ime\.com)", file)

    def test_local_migration_and_installer(self):
        archive = self.code[ANDROID + "/suzu/migration/RimeMigrationArchive.kt"]
        for item in ("llm_errors.txt", "rime_llm_log.txt", ".nv-tmp", ".archive."):
            self.assertIn(item, archive)
        installer = self.code["windows/SuzuSettings/Services/InstallerDownloads.cs"]
        self.assertLess(installer.index("NetworkPolicy.LocalInstallerProgress("), installer.index("new ProgressFile("))
        self.assertIn("FileMode.CreateNew", installer)

    def test_reviewed_transports(self):
        swift = {"NetworkAccess.swift", "RemoteHTTP.swift", "RangeDownloader.swift",
                 "AppUpdater.swift", "ModelLibrary.swift"}
        for file, source in self.code.items():
            if file.endswith(".swift"):
                self.assertNotRegex(source, r"\bURLSession\.shared\b|\bwebSocketTask\s*\(", file)
                if re.search(r"\bURLSession\s*\(", source):
                    self.assertIn(Path(file).name, swift, file)
                    self.assertTrue("ReadOnlyHTTP" in source or "NetworkAccess.current.webDAV" in source, file)
            if file.endswith(".cs"):
                if re.search(r"\b(?:SocketsHttpHandler|HttpClientHandler|HttpMessageInvoker)\b", source):
                    self.assertIn(Path(file).name, {"NetworkPolicy.cs", "RemoteHttp.cs"}, file)
                self.assertNotRegex(source, r"\b(?:PostAsync|UploadFile|UploadData|PostAsJsonAsync)\s*\(", file)
            if file.endswith((".cpp", ".h")) and file.startswith("windows/"):
                self.assertNotRegex(source, r"\b(?:WinHttpSendRequest|InternetOpenUrl[WA]?|HttpSendRequest[WA]?)\s*\(", file)

    def test_no_legacy_recorders_or_credential_frames(self):
        for file, source in self.code.items():
            if file.startswith(("core/", "input-core/src/")):
                self.assertNotRegex(source, r"(?:input_log|select_stats|select_corpus)\.enabled|llm_errors\.txt", file)
        protocol = self.code["input-core/src/sync/session.cpp"]
        self.assertNotRegex(protocol, r"\.send\('S'|case 'S':")
        probe = self.code["input-core/src/sync/remote/probe.cpp"]
        self.assertEqual(re.findall(r"\bstore\.(\w+)\(", probe), ["list"])


if __name__ == "__main__":
    unittest.main()
