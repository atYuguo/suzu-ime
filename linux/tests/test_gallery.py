"""Offline gallery tests. All filesystem effects stay inside a temporary home."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import zipfile

from PIL import Image

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "linux/settings"))
from gallery_library import Library
from default_theme import install_default
from gallery_online import ROOT, catalog, download, fetch_preview, gallery_id
from theme_store import check_image, load_active, read_theme, save_active, snapshot
from transfer import Cancelled, MIRRORS, Transfer, endpoint, gallery_source, save_gallery_source

CREAM = REPO / "assets/default-theme/cream-studio.zip"
MAC = REPO / "macos/SuzuSettings/Resources"
WIN = REPO / "windows/SuzuSettings.Tests/Resources/WinOctopet.zip"


def archive(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, raw in files.items():
            z.writestr(name, raw)
    return buf.getvalue()


def contents(path):
    with zipfile.ZipFile(path) as z:
        return {name: z.read(name) for name in z.namelist()}


class GalleryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.library = Library(self.data)
        self.item = json.loads(CREAM.with_suffix(".json").read_text())
        self.prefs = dict(internet=False, gallery=False, unsigned=False, mirror=0)
        self.t = Transfer(self, threading.Event(), lambda *_: None)
        self.t.open = self.fetch
        self.t.opener.open = lambda request, timeout: self.fetch(request.full_url, redirect=False)
        self.calls, self.responses = [], {}

    def network(self):
        return self.prefs

    def fetch(self, url, *, redirect):
        self.assertFalse(redirect)
        self.calls.append(url)
        if url not in self.responses:
            raise OSError("offline")
        response = io.BytesIO(self.responses[url])
        response.status, response.headers = 200, {}
        return response

    def test_new_users_and_upgrades(self):
        deployed = self.data / "installation.yaml"
        active = self.data / "appearance.json"
        deployed.touch()
        install_default(self.data, CREAM.parent)
        self.assertFalse(active.exists())  # Existing user keeps their choices.
        marker = self.data / ".default-theme-pending"
        marker.touch()
        install_default(self.data, CREAM.parent)
        self.assertFalse(marker.exists())
        self.assertEqual(self.library.active(), self.item["packageDigest"])
        read_theme(MAC / "SakuraNap.zip").apply(self.data)
        chosen = active.read_bytes()
        marker.touch()
        install_default(self.data, CREAM.parent)
        self.assertEqual(chosen, active.read_bytes())
        self.assertFalse(marker.exists())

    def test_preserve_signed_assets_and_active_copy(self):
        self.assertEqual(load_active(self.data), ({}, self.data / "skins"))
        for path in [CREAM, MAC / "SakuraNap.zip", MAC / "StarlitSnow.zip"]:
            with self.subTest(theme=path.name):
                theme = read_theme(path)
                entry = self.library.install(theme, "测试", "已导入")
                self.assertTrue(entry.signature)
                self.assertEqual(entry.author, "1zumiii")
                package = entry.read()
                package.export(self.data / "export.zip")
                self.assertEqual(read_theme(self.data / "export.zip").digest, theme.digest)
                package.apply(self.data)
                entry.delete()
                style, skins = load_active(self.data)
                self.assertEqual(style, theme.style)
                self.assertEqual({p.name: p.read_bytes() for p in skins.iterdir()}, theme.images)
                self.assertEqual(self.library.active(), theme.digest)
                self.assertFalse(self.library.entries())

    def test_unsigned_edit_and_update(self):
        with self.assertRaises(ValueError):
            read_theme(WIN)
        theme = read_theme(WIN, True)
        self.assertFalse(theme.signature)
        old = self.library.install(theme, "我的收藏", "已导入").save(favorite=True)
        old.read().apply(self.data)
        style, skins = load_active(self.data)
        self.assertEqual(snapshot(style, skins, "甲").style["author"], "甲")
        save_active(self.data, dict(style, fontSize=20), skins)
        self.assertEqual(load_active(self.data)[0]["fontSize"], 20)
        self.assertIsNone(self.library.active())
        updated = self.library.install(read_theme(CREAM), "新版本", "画廊", existing=old,
                                       gallery_id="cream-studio", version="1.1.0")
        self.assertEqual(self.library.entries(), [updated])
        self.assertTrue(updated.favorite)
        self.assertEqual(updated.name, old.name)
        self.assertFalse(old.skins.exists())
        (updated.skins / "01-background.png").write_bytes(b"modified")
        with self.assertRaises(ValueError):
            updated.read()
        self.assertEqual(load_active(self.data)[0]["fontSize"], 20)

    def test_linux_palette_migration(self):
        palettes = self.data / "palettes"
        palettes.mkdir()
        colors = ["#ffcc88", "#001122", "#1133aa", "#ffffff"]
        (palettes / "old.json").write_text(json.dumps(dict(name="旧配色", colors=colors)))
        (palettes / "bad.json").write_bytes(b"bad")
        self.library.bundled(self.data / "themes")
        self.library.bundled(self.data / "themes", True)
        entry, = self.library.entries()
        self.assertEqual(entry.name, "旧配色")
        self.assertIsNone(entry.signature)
        self.assertEqual(entry.read().style["panelBackgroundHex"], colors[0])
        self.assertTrue((palettes / "old.json").exists())

    def test_order_and_author(self):
        theme = read_theme(WIN, True)
        first = self.library.install(theme, "甲", "已导入", author="作者")
        second = self.library.install(theme, "乙", "已导入", author="1zumiii")
        self.assertEqual(first.author, "作者")
        self.assertEqual(second.author, "")
        self.library.move(first, -1)
        self.assertEqual([e.name for e in self.library.entries()], ["甲", "乙"])
        self.library.move(self.library.entries()[0], 1)
        self.assertEqual([e.name for e in self.library.entries()], ["乙", "甲"])

    def test_custom_gallery_is_bound_to_user_source(self):
        root = "https://gallery.example.org/themes/"
        url = root + "catalog.json"
        for bad in ("file:///tmp/catalog.json", "http://gallery.example.org/catalog.json",
                    "https://user:pass@gallery.example.org/catalog.json", "https://localhost/catalog.json",
                    "https://127.0.0.1/catalog.json", url + "?foo", url + "#a", root + "../catalog.json",
                    root + "%2e%2e/catalog.json", root + "x.json"):
            with self.subTest(url=bad), self.assertRaises(ValueError):
                save_gallery_source(self.data, bad)
        save_gallery_source(self.data, url)
        self.assertEqual(gallery_source(self.data), root)
        with self.assertRaises(ValueError):
            endpoint(url)
        with self.assertRaises(Cancelled):
            catalog(self.t)
        self.prefs.update(internet=True, gallery=True)
        for bad in (ROOT + "catalog.json", "https://gallery.example.org/other.zip",
                    root + "../theme.zip", root + "/evil.zip", root + "http://other.example/file.zip"):
            with self.assertRaises(ValueError):
                self.t.open_gallery(bad)
        self.assertFalse(self.calls)
        with self.assertRaises(OSError):
            catalog(self.t)
        self.assertEqual(self.calls, [url])
        self.responses[url] = json.dumps(dict(schemaVersion=1, themes=[self.item])).encode()
        item, = catalog(self.t)
        self.assertNotEqual(gallery_id(item), gallery_id(self.item))
        self.responses[root + item["package"]["path"]] = CREAM.read_bytes()
        self.assertTrue(download(self.t, item).signature)
        with self.assertRaises(OSError):
            fetch_preview(self.t, item, self.data)
        self.assertTrue(all(u.startswith(root) for u in self.calls))
        with patch.object(self.t.opener, "open", side_effect=HTTPError(
                url, 302, "redirect", {"Location": ROOT + "catalog.json"}, None)) as send:
            with self.assertRaises(HTTPError):
                catalog(self.t)
            send.assert_called_once()
        save_gallery_source(self.data, "")
        self.assertEqual(gallery_source(self.data), ROOT)
        with self.assertRaises(ValueError):
            download(self.t, item)

    def test_reject_paths_and_invalid_assets(self):
        files = contents(WIN)
        obj = json.loads(files["appearance.json"])
        for key, value in [("widgetImage", "../path"), ("framePieces", {"bad": "01.png"}),
                           ("backgroundSource", "/tmp/asset.png"), ("frameImage", None),
                           ("suzuThemeVersion", True), ("fontSize", 1e30)]:
            bad = dict(files, **{"appearance.json": json.dumps(dict(obj, **{key: value}))})
            with self.subTest(key=key), self.assertRaises(ValueError):
                read_theme(archive(bad), True)
        for name in ("../escape", "skins/../escape.png", "SIGNATURE.TXT", "signature.txt", "skins/evil.svg",
                     "skins/" + obj["widgetImage"]):
            with self.subTest(name=name), self.assertRaises(ValueError):
                read_theme(archive(dict(files, **{name: b""})), True)
        link = zipfile.ZipInfo("skins/" + obj["widgetImage"])
        link.external_attr = 0o120777 << 16
        raw = files.pop(link.filename)
        files[link] = raw
        with self.assertRaises(ValueError):
            read_theme(archive(files), True)
        oversize = io.BytesIO()
        Image.new("RGB", (4097, 1)).save(oversize, "PNG")
        with self.assertRaises(ValueError):
            check_image(oversize.getvalue())

    def test_failed_publication_is_atomic(self):
        save_active(self.data, {"fontSize": 15}, self.data)
        before = load_active(self.data)
        with patch("theme_store.atomic", side_effect=OSError("out of space")), self.assertRaises(OSError):
            save_active(self.data, {"fontSize": 16}, self.data)
        self.assertEqual(load_active(self.data), before)
        self.assertEqual(list((self.data / "skins").iterdir()), [before[1]])
        (self.data / "link.png").symlink_to(CREAM)
        with self.assertRaises((ValueError, OSError)):
            save_active(self.data, {"widgetImage": "link.png"}, self.data)
        self.assertEqual(load_active(self.data), before)

    def test_signature_sources_independent(self):
        files = contents(CREAM)
        signature = files.pop("signature.txt").decode()
        unsigned = archive(files)
        with self.assertRaises(ValueError):
            read_theme(unsigned)
        self.assertTrue(read_theme(unsigned, signature=signature).signature)
        for replacement in (b"", b"wrong", b" "):
            with self.assertRaises(ValueError):
                read_theme(archive(dict(files, **{"signature.txt": replacement})), True, signature=signature)
        files["signature.txt"] = signature
        files["appearance.json"] += b" "
        with self.assertRaises(ValueError):
            read_theme(archive(files), True)

    def test_no_implicit_requests(self):
        for internet, gallery in ((False, False), (True, False), (False, True)):
            self.prefs.update(internet=internet, gallery=gallery)
            with self.assertRaises(Cancelled):
                catalog(self.t)
            with self.assertRaises(Cancelled):
                download(self.t, self.item)
            with self.assertRaises(Cancelled):
                fetch_preview(self.t, self.item, self.data)
        self.assertEqual(self.calls, [])

    def test_origin_mirrors_and_signed_download(self):
        self.prefs.update(internet=True, gallery=True, unsigned=True, mirror=1)
        other = dict(self.item, id="unsigned")
        del other["signature"]
        raw = json.dumps(dict(schemaVersion=1, themes=[other, self.item])).encode()
        base = f"https://{MIRRORS[1]}/gallery/"
        self.responses[base + "catalog.json"] = raw
        item, = catalog(self.t)
        self.assertEqual(self.calls, [ROOT + "catalog.json", base + "catalog.json"])
        self.assertEqual(item["id"], "cream-studio")
        self.responses[ROOT + item["package"]["path"]] = b"bad"
        self.responses[base + item["package"]["path"]] = CREAM.read_bytes()
        self.assertEqual(download(self.t, item).digest, item["packageDigest"])
        self.responses[ROOT + "catalog.json"] = raw
        self.assertEqual(len(catalog(self.t)), 2)
        with self.assertRaises(OSError):
            fetch_preview(self.t, item, self.data)
        self.assertEqual(self.calls[-1], ROOT + item["previews"]["background"])
        self.t.cancel.set()
        with self.assertRaises(Cancelled):
            catalog(self.t)

    def test_invalid_listing_and_download(self):
        self.prefs.update(internet=True, gallery=True, unsigned=True)
        for path in ("../x.zip", "/x.zip", "a//b.zip", "https://example.org/x.zip", "a%20.zip"):
            with self.assertRaises(ValueError):
                download(self.t, dict(self.item, package=dict(self.item["package"], path=path)))
        for value in (None, "", "bogus"):
            with self.assertRaises(ValueError):
                download(self.t, dict(self.item, signature=value))
        with self.assertRaises(ValueError):
            download(self.t, dict(self.item, minAppVersion="99.9.9"))
        self.assertEqual(self.calls, [])
        raw = WIN.read_bytes()
        self.responses[ROOT + self.item["package"]["path"]] = raw
        for size, sha in [(len(raw), "0"*64), (len(raw) - 1, hashlib.sha256(raw).hexdigest()),
                          (len(raw), hashlib.sha256(raw).hexdigest())]:
            with self.assertRaises(ValueError):
                download(self.t, dict(self.item, package=dict(self.item["package"], size=size, sha256=sha)))


if __name__ == "__main__":
    unittest.main()
