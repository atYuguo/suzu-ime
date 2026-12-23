"""Explicit, bounded gallery operations on the existing Hardened transfer gate."""
import hashlib
import http.client
import re

from theme_store import HASH, IMAGE_FIELDS, LIMIT, check_image, clean, parse, read_theme, signed
from transfer import GALLERY_ROOT as ROOT, MIRRORS, Cancelled, gallery_relative as relative, gallery_source

APP_VERSION = (2, 3, 0, 1)
PREVIEW_LIMIT = 8 * 1024 * 1024


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,8}){0,3}", value):
        raise ValueError("无法识别外观版本")
    parts = tuple(map(int, value.split(".")))
    return parts + (0,) * (4 - len(parts))


def gallery_id(item):
    source = item.get("catalog", ROOT)
    if source == ROOT:
        return item["id"]
    return hashlib.sha256(source.encode()).hexdigest() + "/" + item["id"]


def _consent(t):
    prefs = t.backend.network()
    if not prefs["internet"] or not prefs["gallery"]:
        raise Cancelled("在线画廊尚未授权")
    t.check()
    return prefs


def _fetch(t, url, limit, title):
    _consent(t)
    with t.open_gallery(url) as response:
        length = int(response.headers.get("Content-Length", -1))
        if response.status != 200 or length > limit:
            raise ValueError("画廊服务器响应无效或内容过大")
        data = bytearray()
        while True:
            _consent(t)
            chunk = response.read(min(256 * 1024, limit + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > limit:
                raise ValueError("画廊数据超过大小限制")
            t.progress(title, len(data) / (length if length > 0 else limit))
        if length >= 0 and len(data) != length:
            raise ValueError("画廊数据不完整")
        _consent(t)
        return bytes(data)


def _sources(t, source, path, limit, title, validate):
    prefs = _consent(t)
    if source != ROOT:
        return validate(_fetch(t, source + path, limit, title), False)
    hosts = MIRRORS[::-1] if prefs["mirror"] else MIRRORS
    for base in (ROOT, *(f"https://{host}/gallery/" for host in hosts)):
        try:
            raw = _fetch(t, base + path, limit, title)
            return validate(raw, base != ROOT)
        except (ValueError, OSError, http.client.HTTPException) as exc:
            _consent(t)
            error = exc
    raise ValueError("无法获取画廊内容 · " + str(error))


def listing(item, unsigned):
    # Build a fresh record: a catalogue must never supply an absolute URL,
    # filesystem path, credentials or transfer options.
    if not isinstance(item, dict) or not isinstance(item.get("package"), dict):
        raise ValueError("名录条目无效")
    pkg = item["package"]
    path = pkg.get("path")
    digest = item.get("packageDigest")
    name = clean(item.get("name"))
    if (not name or not isinstance(item.get("id"), str) or not 1 <= len(item["id"]) <= 128
            or "/" in item["id"] or not item["id"].isprintable()
            or not relative(path) or not path.endswith(".zip")
            or not isinstance(pkg.get("sha256"), str) or not HASH.fullmatch(pkg["sha256"])
            or type(pkg.get("size")) is not int or not 0 < pkg["size"] <= LIMIT
            or not isinstance(digest, str) or not HASH.fullmatch(digest)):
        raise ValueError("名录地址、大小或指纹无效")
    signature = item.get("signature")
    if "signature" in item:
        if not isinstance(signature, str) or len(signature) > 4096:
            raise ValueError("名录签名无效")
        signature = signature.strip()
        signed(signature, digest)
    elif not unsigned:
        raise ValueError("外观未签名，需先单独授权")
    version(item.get("version"))
    version(item.get("minAppVersion", "0.0.0"))
    result = dict(id=item["id"], name=name, author="1zumiii" if signature else clean(item.get("author")),
                  version=item["version"], minAppVersion=item.get("minAppVersion", "0.0.0"),
                  packageDigest=digest, package=dict(path=path, size=pkg["size"], sha256=pkg["sha256"]),
                  description=clean(item.get("description"), 256), animated=item.get("animated") is True)
    if signature:
        result["signature"] = signature
    elif result["author"].casefold() == "1zumiii":
        result["author"] = ""
    for field in ("appearance", "previews"):
        result[field] = item.get(field) if isinstance(item.get(field), dict) else {}
    return result


def catalog(t):
    _consent(t)
    source = gallery_source(t.backend.data)

    def validate(raw, mirror):
        obj = parse(raw)
        if (type(obj.get("schemaVersion")) is not int or obj["schemaVersion"] != 1
                or not isinstance(obj.get("themes"), list) or len(obj["themes"]) > 2048):
            raise ValueError("画廊名录格式无效")
        unsigned = _consent(t)["unsigned"] and not mirror
        results = {}
        for item in obj["themes"]:
            try:
                theme = listing(item, unsigned)
                theme["catalog"] = source
                results.setdefault(theme["id"], theme)
            except ValueError:
                continue
        if mirror and not results:
            raise ValueError("镜像中没有已验签外观")
        return list(results.values())

    return _sources(t, source, "catalog.json", 4 * 1024 * 1024, "获取在线画廊", validate)


def _selected(t, item):
    prefs = _consent(t)
    source = gallery_source(t.backend.data)
    record = listing(item, prefs["unsigned"])
    if item.get("catalog", ROOT) != source:
        raise ValueError("画廊来源已变更，请先刷新")
    return source, record


def download(t, item):
    source, item = _selected(t, item)
    if version(item["minAppVersion"]) > APP_VERSION:
        raise ValueError("此外观需要更新 Suzu")
    pkg = item["package"]

    def validate(raw, mirror):
        if len(raw) != pkg["size"] or hashlib.sha256(raw).hexdigest() != pkg["sha256"]:
            raise ValueError("外观包下载不完整或已被修改")
        return raw

    raw = _sources(t, source, pkg["path"], pkg["size"], "下载 " + item["name"], validate)
    theme = read_theme(raw, _consent(t)["unsigned"], item["packageDigest"], item.get("signature"))
    if not _consent(t)["unsigned"] and theme.signature is None:
        raise Cancelled("未签名外观授权已关闭")
    return theme


def preview_style(item):
    style = dict(item.get("appearance", {}))
    # No catalogue image reference may reach local storage.
    for key in IMAGE_FIELDS:
        style[key] = ""
    style.update(framePieces={}, framePieceSources={}, frameParts={})
    return style


def fetch_preview(t, item, directory):
    source, item = _selected(t, item)
    style = preview_style(item)
    for key in ("background", "widget", "frameTop"):
        path = item["previews"].get(key)
        if not relative(path):
            continue
        # Thumbnail hashes are absent. Only contact the original host.
        raw = _fetch(t, source + path, PREVIEW_LIMIT, "获取外观预览")
        check_image(raw)
        name = key + ".png"
        with (directory / name).open("xb") as file:
            file.write(raw)
        if key == "frameTop":
            style.update(frameMode="pieces", framePieces={"top": name})
        else:
            style[key + "Image"] = name
    return style
