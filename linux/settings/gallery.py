"""Read the desktop theme format without extracting archives or executing artwork."""
import base64
import hashlib
import json
import re
import zipfile
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from backend import atomic, encode, private
from controls import button, row, toggle

ROOT = "https://raw.githubusercontent.com/1zumiii/suzu-gallery/main/"
PUBLIC_KEY = "5IdJBExt2HtCR6Ua21qovgh4j5sNs4YjdrxnnbhMz30="
LIMIT = 64 * 1024 * 1024


def signed(signature, digest):
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY))
        key.verify(base64.b64decode(signature.strip(), validate=True), digest.encode("ascii"))
    except (InvalidSignature, ValueError, AttributeError, TypeError):
        raise ValueError("外观签名无效，已拒绝导入") from None


def theme_file_digest(z, raw, appearance):
    names = {"appearance.json": raw}
    for image in re.findall(r'"([a-zA-Z0-9._-]+\.(?:png|jpg|webp|gif|jpeg|apng|svg))"', encode(appearance)):
        path = "skins/" + image
        if path not in names:
            names[path] = z.read(path)
    lines = "suzu-theme-sig-v1\n" + "".join(
        f"{name} {hashlib.sha256(names[name]).hexdigest()}\n" for name in sorted(names))
    return hashlib.sha256(lines.encode()).hexdigest()


def palette(path, allow_unsigned=False, expected=None):
    if path.stat().st_size > LIMIT:
        raise ValueError("外观包超过 64 MiB")
    try:
        with zipfile.ZipFile(path) as z:
            if (len(z.infolist()) > 512 or len(set(z.namelist())) != len(z.namelist())
                    or sum(i.file_size for i in z.infolist()) > LIMIT
                    or z.getinfo("appearance.json").file_size > 256*1024):
                raise ValueError("外观包内容过大或存在重复文件")
            raw = z.read("appearance.json")
            obj = json.loads(raw)
            digest = theme_file_digest(z, raw, obj)
            if expected and digest != expected:
                raise ValueError("外观包指纹与名录不符")
            if "signature.txt" in z.namelist():
                signed(z.read("signature.txt"), digest)
            elif not allow_unsigned:
                raise ValueError("外观未签名，需先单独授权")
            colors = [obj[k] for k in ("panelBackgroundHex", "textColorHex", "highlightBackgroundHex",
                                       "highlightTextColorHex")]
            if not all(re.fullmatch("#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", x) for x in colors):
                raise ValueError("外观配色无效")
            # A desktop skin may have relied on a dark bitmap behind light text.
            colors = [x[:7] for x in colors]
            for i in [0, 2]:
                def lightness(color):
                    return sum(int(color[j:j+2], 16)*weight for j, weight in [(1,.3), (3,.59), (5,.11)])
                if abs(lightness(colors[i])-lightness(colors[i+1])) < 72:
                    colors[i] = "#242337" if lightness(colors[i+1]) > 128 else "#f8f8fa"
            return digest, colors
    except (KeyError, TypeError, zipfile.BadZipFile, RuntimeError, RecursionError):
        raise ValueError("不支持的 Suzu 外观包") from None


def catalog(t):
    if not t.backend.network()["gallery"]:
        raise ValueError("在线画廊尚未授权")
    with t.open(ROOT + "catalog.json") as resp:
        data = json.loads(resp.read(2*1024*1024))
    results = []
    if data["schemaVersion"] != 1:
        raise ValueError("无法识别画廊版本")
    for item in data["themes"]:
        pkg = item["package"]
        if (not re.fullmatch(r"[A-Za-z0-9_./-]+\.zip", pkg["path"]) or ".." in pkg["path"]
                or not re.fullmatch("[a-f0-9]{64}", pkg["sha256"]) or not 0 < pkg["size"] <= LIMIT
                or not re.fullmatch("[a-f0-9]{64}", item.get("packageDigest") or "")):
            continue
        if item.get("signature"):
            signed(item["signature"], item["packageDigest"])
        elif not t.backend.network()["unsigned"]:
            continue
        results.append(item)
    return results


class Gallery:
    online = ()

    def import_palette(self, path, name, expected=None):
        digest, colors = palette(path, self.b.network()["unsigned"], expected)
        atomic(private(self.b.data / "palettes") / (digest + ".json"), encode(dict(name=name, colors=colors)))
        self.toast("已导入本地配色")
        self.show_page("gallery")

    def load_gallery(self):
        def done(items):
            self.online = items
            if not items:
                self.toast("没有符合当前授权的外观")
        self.run("获取画廊", catalog, done, network=True)

    def get_theme(self, item):
        def fetch(t):
            if not self.b.network()["gallery"]:
                raise ValueError("在线画廊尚未授权")
            m = dict(item["package"], title=item["name"], url=ROOT + item["package"]["path"])
            return t.file(m, "", "", m["size"], 0)
        def done(path):
            try:
                if self.b.network()["gallery"]:
                    self.import_palette(path, str(item["name"]), item["packageDigest"])
            finally:
                path.unlink(missing_ok=True)
        self.run("获取外观", fetch, done, network=True)

    def gallery_options(self):
        prefs = self.b.network()
        g = self.group("桌面外观包", "从 Suzu ZIP 导入背景、候选和高亮配色。Fcitx 经典界面不显示动态挂件，"
                       "缺少背景图片时自动调整文字对比度。")
        row(g, "从本地导入", "只保存配色，不解压图片。",
            button("选择 ZIP…", lambda: self.choose("选择 Suzu 外观", lambda path: self.import_palette(path, path.stem))))

        def change(key, value):
            def set_value():
                self.b.preferences(**{key: value})
                self.online = ()
                self.show_page("gallery")
            if value and key == "gallery":
                self.authorized("启用后可手动获取 GitHub 官方画廊。", set_value)
            elif value:
                self.ask("允许导入未签名的外观？", "仅导入自己信任的来源。签名无效的文件仍会被拒绝。",
                         "允许", set_value, reject=lambda: self.show_page("gallery"))
            else:
                self.cancel.set()
                set_value()
        for k, title in (("unsigned", "允许导入未签名外观"), ("gallery", "在线画廊")):
            toggle(g, title, prefs[k], lambda v, key=k: self.guard(lambda: change(key, v), True))
        if prefs["gallery"] and prefs["internet"]:
            row(g, "官方画廊", "手动刷新后选择外观，校验通过后加入本机画廊。",
                button("刷新", self.load_gallery))
            for item in self.online:
                row(g, item["name"], str(item["author"]) + "  ·  " + str(item["version"]),
                    button("导入配色", lambda m=item: self.get_theme(m)))
