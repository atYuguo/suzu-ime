"""Explicit, cancellable Hardened downloads. The input worker never imports this module."""
import http.client
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from backend import atomic, verify

SOURCES = ("huggingface.co", "hf-mirror.com")
MIRRORS = ("download.suzu-ime.com", "mirror.suzu-ime.com")
HOSTS = (*SOURCES, *MIRRORS, "github.com", "githubusercontent.com", "hf.co", "xethub.hf.co",
         "raw.githubusercontent.com", "api.github.com")
GALLERY_ROOT = "https://raw.githubusercontent.com/1zumiii/suzu-gallery/main/"
GALLERY_SETTING = "gallery_source.hardened"


class Cancelled(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def endpoint(url):
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname or ""
    if (parsed.scheme != "https" or parsed.port not in (None, 443) or parsed.username is not None
            or not any(host == h or host.endswith("." + h) for h in HOSTS)):
        raise ValueError("拒绝连接到未授权的下载地址")
    return host


def gallery_relative(path):
    return (isinstance(path, str) and len(path) <= 500 and ".." not in path
            and re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*", path))


def gallery_base(url):
    """The only user-specified network endpoint. Never derive this from catalogue data."""
    if not isinstance(url, str) or not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::443)?/[a-zA-Z0-9_./-]+", url):
        raise ValueError("请填写不含凭据、查询参数和片段的 HTTPS 画廊地址")
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname
    if (not host or len(host) > 253 or "." not in host or host.endswith(".localhost")
            or not host.rsplit(".", 1)[1][0:1].isalpha()
            or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in host.split("."))
            or not gallery_relative(parsed.path[1:]) or not parsed.path.endswith("/catalog.json")):
        raise ValueError("请填写完整的 HTTPS 画廊地址，路径应以 /catalog.json 结尾")
    return "https://" + host + parsed.path.removesuffix("catalog.json")


def gallery_source(data):
    from theme_store import read_file
    try:
        return gallery_base(read_file(data / GALLERY_SETTING, 1024).decode("ascii"))
    except FileNotFoundError:
        return GALLERY_ROOT


def save_gallery_source(data, url):
    if not url or gallery_base(url) == GALLERY_ROOT:
        (data / GALLERY_SETTING).unlink(missing_ok=True)
    else:
        atomic(data / GALLERY_SETTING, url)


class Transfer:
    def __init__(self, backend, cancel, progress):
        self.backend, self.cancel, self.progress = backend, cancel, progress
        self.opener = urllib.request.build_opener(NoRedirect)
        self.results = {}

    def check(self):
        if self.cancel.is_set() or not self.backend.network()["internet"]:
            raise Cancelled("网络访问已关闭或操作已取消")

    def open_gallery(self, url):
        """Allow relative paths only under the selected source, with no redirects."""
        self.check()
        if not self.backend.network()["gallery"]:
            raise Cancelled("在线画廊尚未授权")
        source = gallery_source(self.backend.data)
        bases = [source]
        if source == GALLERY_ROOT:
            bases.extend(f"https://{host}/gallery/" for host in MIRRORS)
        if not any(url.startswith(base) and gallery_relative(url[len(base):]) for base in bases):
            raise ValueError("画廊地址与所选来源不符")
        if source == GALLERY_ROOT:
            return self.open(url, redirect=False)
        headers = {"User-Agent": "Suzu-Hardened/Fcitx5", "Accept-Encoding": "identity"}
        return self.opener.open(urllib.request.Request(url, headers=headers), timeout=15)

    def open(self, url, offset=0, method="GET", *, redirect=True):
        headers = {"User-Agent": "Suzu-Hardened/Fcitx5", "Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        for _ in range(7):
            endpoint(url)
            self.check()
            try:
                return self.opener.open(urllib.request.Request(url, headers=headers, method=method), timeout=15)
            except urllib.error.HTTPError as e:
                with e:
                    if (not redirect or method == "HEAD" or e.code not in (301, 302, 303, 307, 308)
                            or not e.headers.get("Location")):
                        raise
                    url = urllib.parse.urljoin(url, e.headers["Location"])
        raise ValueError("下载地址重定向次数过多")

    def probe(self):
        for i, host in enumerate(("github.com", *SOURCES, *MIRRORS)):
            self.check()
            start = time.monotonic()
            try:
                with self.open("https://" + host + "/", method="HEAD") as answer:
                    code = answer.status
            except urllib.error.HTTPError as e:
                code = e.code
            except OSError:
                code = 0
            self.results[host] = f"{(time.monotonic()-start)*1000:.0f} ms · HTTP {code}" if code else "不可达"
            self.progress(host, (i + 1) / 5)

    def version(self):
        import json
        import re
        with self.open("https://api.github.com/repos/atYuguo/suzu-ime/releases?per_page=20") as response:
            releases = json.loads(response.read(2*1024*1024))
        versions = []
        for release in releases:
            tag = release.get("tag_name", "")
            if (not release["draft"] and not release["prerelease"] and
                    re.fullmatch(r"Hardened-v\d+\.\d+\.\d+\.\d+", tag) and
                    release["html_url"] == "https://github.com/atYuguo/suzu-ime/releases/tag/" + tag):
                versions.append(tuple(map(int, tag.split("-v")[1].split("."))))
        if not versions:
            raise ValueError("未找到匹配的 Hardened 正式版")
        return ".".join(map(str, max(versions)))

    def urls(self, m, remote, digest):
        prefs = self.backend.network()
        if "url" in m:
            yield m["url"]
        else:
            hosts = SOURCES[::-1] if prefs["source"] else SOURCES
            for host in hosts:
                yield f"https://{host}/{m['repo']}/resolve/{m['revision']}/{remote}"
        if m.get("url", "").startswith("https://raw.githubusercontent.com/"):
            return
        for host in MIRRORS[::-1] if prefs["mirror"] else MIRRORS:
            yield f"https://{host}/blob/{digest}"

    def file(self, m, prefix, name, total, before):
        size, digest = m[prefix + "size"], m[prefix + "sha256"]
        unit, scale = ("KB", 1e3) if total < 1e6 else ("MB", 1e6)
        path = self.backend.parts / (digest + ".part")
        for url in self.urls(m, name, digest):
            self.check()
            if path.is_symlink():
                raise ValueError("暂存路径无效")
            offset = path.stat().st_size if path.exists() else 0
            if offset > size:
                path.unlink()
                offset = 0
            try:
                if offset < size:
                    self.progress("正在连接 " + endpoint(url), (before + offset) / total)
                    with self.open(url, offset) as response:
                        if response.status == 200:
                            offset = 0
                        elif (response.status != 206 or
                              response.headers.get("Content-Range") != f"bytes {offset}-{size-1}/{size}"):
                            raise ValueError("服务器不支持本次续传")
                        if int(response.headers.get("Content-Length", size-offset)) != size-offset:
                            raise ValueError("服务器提供的文件长度错误")
                        with path.open("ab" if offset else "wb") as f:
                            while block := response.read(256 * 1024):
                                self.check()
                                offset += len(block)
                                if offset > size:
                                    raise ValueError("下载内容超出名录大小")
                                f.write(block)
                                self.progress(f"{m['title']}  ·  {(before+offset)/scale:.1f} / {total/scale:.1f} {unit}",
                                              (before + offset) / total)
                    if offset < size:
                        continue
                self.check()
                try:
                    verify(path, size, digest)
                except ValueError:
                    path.unlink(missing_ok=True)
                    raise
                return path
            except (OSError, ValueError, http.client.HTTPException):
                self.check()
        raise ValueError("下载未完成或文件校验失败，可切换线路后继续下载。")

    def install(self, m, *, for_qa5=False):
        total = m["size"] + m.get("vocab_size", 0)
        w = self.file(m, "", m["file"], total, 0)
        v = self.file(m, "vocab_", m["vocab_remote"], total, m["size"]) if "vocab_size" in m else None
        self.check()
        self.progress("校验并安装 " + m["title"], 1)
        self.backend.install(m, w, v, for_qa5=for_qa5)
        w.unlink(missing_ok=True)
        if v:
            v.unlink(missing_ok=True)

    def addon(self, m):
        import tempfile
        from pathlib import Path
        b = self.backend
        name = "addon.dict.yaml"
        path = self.file(m, "", name, m["size"], 0)
        self.check()
        self.progress("解析并合并 " + m["title"], 1)
        with tempfile.TemporaryDirectory(dir=b.parts) as tmp:
            source = path.rename(Path(tmp) / name)
            report = b.call("dicts_preview_json", b.data, b.shared, source)
        self.check()
        mode = "source" if m["weight"] == "preserve" else "supplement"
        b.update_dict("commit", report["token"], dict(id=m["id"], name=m["title"], enabled=True, mode=mode))

    def frost(self):
        import json
        import re
        url = "https://raw.githubusercontent.com/atYuguo/suzu-ime/Hardened/dicts.json"
        with self.open(url) as response:
            manifest = json.loads(response.read(512*1024))
        for m in manifest["packs"]:
            if m.get("id") != "frost":
                continue
            if (re.fullmatch(r"[a-f0-9]{40}", m["commit"]) and re.fullmatch(r"[a-f0-9]{64}", m["sha256"])
                    and 0 < m["size"] < 100_000_000 and m["url"] ==
                    "https://github.com/1zumiii/rime-suzu/releases/download/dict-packs/frost-" + m["commit"][:12] + ".zip"):
                return dict(m, file="frost.zip")
        raise ValueError("无法验证 Hardened 白霜名录")

    def dictionary(self, m):
        import re
        import shutil
        import tempfile
        import zipfile
        from pathlib import Path
        path = self.file(m, "", m["file"], m["size"], 0)
        with tempfile.TemporaryDirectory(dir=self.backend.parts) as tmp, zipfile.ZipFile(path) as z:
            if sum(info.file_size for info in z.infolist()) > 512*1024*1024:
                raise ValueError("词库解压后过大")
            for info in z.infolist():
                self.check()
                if info.is_dir():
                    continue
                if not re.fullmatch(r"cn_dicts_frost(?:_cell)?/(?:[a-zA-Z0-9_.-]+\.dict\.yaml|pack\.main\.yaml|pack\.lock)",
                                    info.filename):
                    raise ValueError("词库包包含未知文件")
                dest = Path(tmp) / info.filename
                dest.parent.mkdir(exist_ok=True)
                with z.open(info) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out)
            if "commit\t" + m["commit"] not in (Path(tmp) / "cn_dicts_frost/pack.lock").read_text().splitlines():
                raise ValueError("词库版本与 Hardened 名录不符")
            self.check()
            self.backend.call("dict_pack_install_json", self.backend.data, self.backend.shared, tmp)
            self.backend.deploy()
        path.unlink(missing_ok=True)
