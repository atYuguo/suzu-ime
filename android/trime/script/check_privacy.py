#!/usr/bin/env python3
"""Offline Android privacy boundary checks. Run with python3 script/check_privacy.py.

These source checks complement the JVM policy tests. They do not simulate Android,
network traffic, system document providers, GATT or a physical input method.
"""
from pathlib import Path
import re
from xml.etree import ElementTree

MAIN = Path(__file__).resolve().parents[1] / "app/src/main"
ROOT = MAIN / "java/com/osfans/trime"
SOURCES = {p.relative_to(ROOT).as_posix(): p.read_text() for p in ROOT.rglob("*.kt")}
ANDROID = "{http://schemas.android.com/apk/res/android}"
errors = []


def check(ok, reason):
    if not ok:
        errors.append(reason)


def require(path, *markers):
    for item in markers:
        check(item in SOURCES[path], f"{path} missing {item}")


gate = "suzu/NetworkAccess.kt"
read = "suzu/ReadHttp.kt"
dav = "suzu/sync/webdav/RemoteHttp.kt"
for name, source in SOURCES.items():
    for unsafe in (
        r"ClipboardManager|CLIPBOARD_SERVICE|PrimaryClip|primaryClip",
        r"android\.R\.id\.(?:paste|copy|cut)|TextToSpeech",
        r"Intent\.ACTION_(?:SEND|WEB_SEARCH|PROCESS_TEXT)|Timber\.plant|subprocess\(.logcat",
        r"openConnection\(|openStream\(|DownloadManager|\.newWebSocket\(",
        r"nativeSendOffer|OfflineOffer|input_log\.enabled|select_corpus\.enabled",
    ):
        check(not re.search(unsafe, source), f"{name} has disallowed API {unsafe}")
    if re.search(r"\b(?:Socket|DatagramSocket|ServerSocket)\(", source):
        check(name == "suzu/ai/PortProbe.kt" and source.count("Socket()") ==
              source.count('InetSocketAddress("127.0.0.1", PORT)') == 2, f"non-local socket in {name}")
    if ".newCall(" in source or "OkHttpClient" in source:
        check(name in (read, dav), f"unreviewed HTTP client in {name}")
        require(name, ".followRedirects(false)", ".followSslRedirects(false)", "NetworkAccess.register(call,")
        check(source.index("NetworkAccess.register(") < source.index("call.execute()"), f"unguarded request in {name}")
    if "Intent.ACTION_VIEW" in source:
        require(name, "NetworkAccess.requireOnline(")
    if "Intent.ACTION_OPEN_DOCUMENT" in source or "Intent.ACTION_CREATE_DOCUMENT" in source:
        check(name == "suzu/LocalDocuments.kt", f"document picker bypass in {name}")

require(gate, 'getBoolean(channel.name, false)', "enum class Channel { DOWNLOADS, BLUETOOTH, WEBDAV }",
        "owner?.isActive == true", "epoch == NetworkAccess.modelEpoch", "it.cancel()")
require(read, "if (head) this.head() else this.get()", "model?.valid != true", "if (!url.isHttps",
        'host == "release-assets.githubusercontent.com"', "accepts(url, source, hop != 0)")
check(not re.search(r"\.(?:post|put|patch|delete|method)\(", SOURCES[read]), "ordinary downloads may only read")
require("suzu/SuzuAssets.kt", "ModelPermit.ask(", "permit?.bind(", "coroutineContext[ModelPermit]", "update = true")
require("suzu/ai/PleromaDownloads.kt", "permit.bind(", "scope.launch(permit)")
require("suzu/ai/PleromaTransfer.kt", "coroutineContext[ModelPermit]", "ReadHttp.Source.MODEL")
require("suzu/voice/VoiceModels.kt", "permit.bind(", "scope.launch(permit)")
for screen in ("ui/setup/SetupFragment", "suzu/settings/PleromaPrefs", "suzu/settings/VoiceModelPreference"):
    require(screen + ".kt", "ModelPermit.ask(")
require("suzu/AppUpdater.kt", "api.github.com/repos/atYuguo/suzu-ime/", "github.com/atYuguo/suzu-ime/",
        "SuzuAssets.downloadUpdate(", 'it.str("browser_download_url") == url')
require("suzu/AppUpdater.kt", 'TAG_PREFIX = "NV-Hardened-v"', 'it.str("state") == "uploaded"')
require(read, "Source.UPDATE -> AppUpdater.acceptsApkUrl(url.toString())")
check(not re.search("ReleaseMirror|1zumiii|mirror.suzu|Suzu-ime-v|/latest", SOURCES["suzu/AppUpdater.kt"]), "unexpected APK source")
check("/latest" not in SOURCES[read], "cross-channel latest redirect in HTTP policy")
require(dav, "if (!NetworkAccess.webdav)", "if (!root.isHttps", "isRedirect(res.code)", "RemoteAddress.isInside(",
        'setOf("PROPFIND", "GET", "PUT", "MKCOL", "DELETE")')
require("suzu/sync/webdav/OfflineActions.kt", 'if (!runningSync && verb != "PROPFIND")')
require("suzu/sync/webdav/OfflineFiles.kt", 'optBoolean("nv_auto", false)')
require("suzu/sync/webdav/OfflineAutoSync.kt", "!NetworkAccess.webdav")
require("suzu/sync/SuzuSync.kt", "NetworkAccess.Channel.BLUETOOTH", "if (!NetworkAccess.bluetooth || !pageOpen)")
require("suzu/sync/SyncBluetooth.kt", "!revoked && NetworkAccess.bluetooth", "if (!allowed) return -1")
require("suzu/LocalDocuments.kt", "Intent.EXTRA_LOCAL_ONLY", "it in authorities")
require("suzu/kbd/InputSession.kt", "delay(CONTEXT_TTL_MS)", "engineQueue.invalidate()", "observer.onContextExpired()",
        'engine.setOption("ai_ctx_reset", true)', "if (spec.isRestricted)")
require("ime/core/TrimeInputMethodService.kt", "SuzuAppContext.start(true)", "VoiceInput.cancel()")
manifest = ElementTree.parse(MAIN / "AndroidManifest.xml").getroot()
check(manifest.find("application").get(ANDROID + "allowBackup") == "false", "automatic backup enabled")
res = MAIN / "res"
for p in (res / "xml").glob("*.xml"):
    tree = ElementTree.parse(p).getroot()
    if p.name == "network_security_config.xml":
        check(tree.find("base-config").get("cleartextTrafficPermitted") == "false", "cleartext enabled")
    if p.name in ("backup_rules.xml", "data_extraction_rules.xml"):
        for section in [tree] if p.name == "backup_rules.xml" else tree:
            excluded = {e.get("domain") for e in section.findall("exclude") if e.get("path") == "."}
            check({"root", "file", "database", "sharedpref", "external", "device_database", "device_sharedpref"}
                  <= excluded, f"missing exclusions in {section.tag}")
keys = {element.get("name") for p in (res / "values").glob("*.xml")
        for element in ElementTree.parse(p).getroot()}
keys.add("trime_app_name")  # generated by Gradle
for p in res.rglob("*.xml"):
    ElementTree.parse(p)
for name, source in SOURCES.items():
    for key in set(re.findall(r"(?<!\.)\bR\.string\.(\w+)", source)) - keys:
        errors.append(f"{name} missing string resource {key}")
if errors:
    raise SystemExit("\n".join(errors))
print(f"Android privacy checks passed ({len(SOURCES)} Kotlin sources and XML resources)")
