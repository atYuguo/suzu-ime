"""Portable Suzu v1 archives and immutable snapshots shared with the offline panel."""
import base64
from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import uuid
import zipfile
import zlib

from PIL import Image

from backend import atomic, encode, private

PUBLIC_KEY = "5IdJBExt2HtCR6Ua21qovgh4j5sNs4YjdrxnnbhMz30="
LIMIT = 64 * 1024 * 1024
JSON_LIMIT = 256 * 1024
IMAGE_FIELDS = ("backgroundImage", "backgroundSource", "widgetImage", "widgetSource", "frameImage", "frameSource")
PIECES = {"topLeft", "top", "topRight", "left", "right", "bottomLeft", "bottom", "bottomRight"}
COLORS = ("panelBackgroundHex", "textColorHex", "highlightBackgroundHex", "highlightTextColorHex")
LOCAL_FIELDS = {"horizontal", "layout", "pageSize", "showPreedit", "showComment", "showCommentText",
                "showModelBadge", "showAiBadge", "showAIBadge", "otherBasicStyle"}
HASH = re.compile("[a-f0-9]{64}")
ID = re.compile("[a-f0-9]{32}")


def clean(text, size=40):
    if not isinstance(text, str):
        return ""
    return "".join(c for c in text if c.isprintable()).strip()[:size]


def read_file(path, limit=LIMIT):
    # No FIFOs or symbolic links, including for standalone image imports.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("文件类型无效或超过大小限制")
        raw = stream.read(info.st_size + 1)
        if len(raw) != info.st_size:
            raise ValueError("读取期间文件发生变化")
        return raw


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("JSON 包含重复字段")
    return obj


def parse(raw):
    try:
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        if not isinstance(obj, dict):
            raise ValueError
        # Reject lone surrogates, NaN and non-finite numbers, including 1e999.
        encode(obj).encode("utf-8")
        return obj
    except (ValueError, RecursionError):
        raise ValueError("无法识别外观数据") from None


def valid_name(name):
    return (isinstance(name, str) and ".." not in name
            and re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,179}", name))


def image_names(style):
    if not isinstance(style, dict):
        raise ValueError("外观参数无效")
    names = [style.get(k, "") for k in IMAGE_FIELDS]
    for key in ("framePieces", "framePieceSources", "frameParts"):
        pieces = style.get(key, {})
        if not isinstance(pieces, dict) or pieces.keys() - PIECES:
            raise ValueError("边框分块无效")
        if key != "frameParts":
            names.extend(pieces.values())
        else:
            for part in pieces.values():
                if (not isinstance(part, dict) or part.get("edge", "tile") not in ("tile", "stretch")
                        or any(type(part[k]) not in (float, int) or abs(part[k]) > 16384
                               for k in ("x", "y", "scale") if k in part)
                        or any(type(part[k]) is not bool
                               for k in ("pixelated", "restorePixels", "removeBackground") if k in part)):
                    raise ValueError("边框参数无效")
    if any(n != "" and not valid_name(n) for n in names):
        raise ValueError("外观引用的图片文件名无效")
    return set(names) - {""}


def validate_style(obj):
    names = image_names(obj)
    if (type(obj.get("suzuThemeVersion")) not in (int, float) or obj["suzuThemeVersion"] != 1
            or type(obj.get("fontSize")) not in (int, float) or obj.get("frameMode") not in ("pieces", "whole")
            or not {"backgroundImage", "widgetImage"} <= obj.keys()
            or not all(isinstance(obj.get(k), str) and re.fullmatch("#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", obj[k])
                       for k in COLORS)):
        raise ValueError("请选择 Suzu 导出的 v1 外观 ZIP 文件")
    for key, value in obj.items():
        if key in ("framePieces", "framePieceSources", "frameParts") or key in LOCAL_FIELDS:
            continue
        if isinstance(value, str):
            if len(value) > 256 or "\x00" in value:
                raise ValueError("外观文字无效")
        elif type(value) not in (int, float, bool) or abs(value) > 16384:
            raise ValueError("外观参数无效")
    return names


def check_image(raw):
    """Bound decoded data, including originals and every animation frame."""
    if len(raw) > 32 * 1024 * 1024:
        raise ValueError("单张图片不能超过 32 MiB")
    try:
        with Image.open(io.BytesIO(raw), formats=("PNG", "GIF", "JPEG", "WEBP", "BMP")) as image:
            total = 0
            size = image.size
            for i in range(241):
                try:
                    image.seek(i)
                except EOFError:
                    if i and (image.format == "GIF" or i == getattr(image, "n_frames", 1)):
                        return total
                    raise
                area = image.width * image.height
                total += area
                if (i == 240 or image.size != size or max(image.size) > 4096 or not 0 < area <= 8_000_000
                        or total > 24_000_000):
                    raise ValueError("图片尺寸、帧数或像素数超过限制")
                image.load()
    except (OSError, SyntaxError, EOFError, Image.DecompressionBombError, IndexError, zlib.error,
            RuntimeError, OverflowError, TypeError):
        raise ValueError("无法读取外观图片，请使用 PNG、JPEG、GIF、WebP 或 BMP") from None


def signed(signature, digest):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY))
        key.verify(base64.b64decode(signature.strip(), validate=True), digest.encode("ascii"))
    except (InvalidSignature, ValueError, AttributeError, TypeError):
        raise ValueError("外观签名无效，已拒绝导入") from None


def fingerprint(raw, images):
    files = {"appearance.json": raw, **{"skins/" + name: value for name, value in images.items()}}
    lines = "suzu-theme-sig-v1\n" + "".join(
        f"{name} {hashlib.sha256(files[name]).hexdigest()}\n" for name in sorted(files))
    return hashlib.sha256(lines.encode()).hexdigest()


def _images(names, read, remaining):
    images = {}
    for name in sorted(names):
        raw = read(name, remaining)
        remaining -= len(raw)
        if remaining < 0:
            raise ValueError("外观包超过 64 MiB")
        images[name] = raw
    return images


def _validate(images):
    total = 0
    for raw in images.values():
        total += check_image(raw)
        if total > 48_000_000:
            raise ValueError("外观包内图片总像素数超过限制")


@dataclass
class Theme:
    raw: bytes
    style: dict
    images: dict
    digest: str
    signature: str | None

    def export(self, path):
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            try:
                with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                    archive.writestr("appearance.json", self.raw)
                    for name, raw in self.images.items():
                        archive.writestr("skins/" + name, raw)
                    if self.signature:
                        archive.writestr("signature.txt", self.signature)
                if tmp.tell() > LIMIT:
                    raise ValueError("外观包超过 64 MiB")
                tmp.close()
                os.replace(tmp.name, path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)

    def apply(self, data, *, previous_basic=None):
        current, _ = load_active(data)
        style = {k: v for k, v in self.style.items() if k not in LOCAL_FIELDS}
        style.update({k: v for k, v in current.items() if k in LOCAL_FIELDS})
        if previous_basic and style.get("decorationsEnabled", False) != current.get("decorationsEnabled", False):
            style["otherBasicStyle"] = previous_basic
        _publish(data, style, self.images, self.digest)


def read_theme(path, allow_unsigned=False, expected=None, signature=None):
    """Verify catalogue and embedded signatures independently, before image decoding."""
    source = path if isinstance(path, bytes) else read_file(path)
    if len(source) > LIMIT:
        raise ValueError("外观包超过 64 MiB")
    try:
        with zipfile.ZipFile(io.BytesIO(source)) as z:
            entries = z.infolist()
            if (len(entries) > 64 or len({i.filename.lower() for i in entries}) != len(entries)
                    or sum(i.file_size for i in entries) > LIMIT
                    or z.getinfo("appearance.json").file_size > JSON_LIMIT):
                raise ValueError("外观包内容过大或存在重复文件")
            for info in entries:
                if (info.orig_filename != info.filename or info.flag_bits & 1
                        or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                        or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG)):
                    raise ValueError("外观包包含不安全路径或压缩方式")
            raw = z.read("appearance.json")
            style = parse(raw)
            names = validate_style(style)
            allowed = {"appearance.json", "signature.txt", "skins/", "README.md"}
            allowed.update("skins/" + name for name in names)
            # Older macOS packages included an optional generated sidecar.
            # It isn't signed and must never be opened, copied or rendered.
            if style["widgetImage"]:
                allowed.add("skins/" + Path(style["widgetImage"]).stem + ".svg")
            if set(z.namelist()) - allowed:
                raise ValueError("外观包包含未知文件或不安全路径")
            images = _images(names, lambda name, _: z.read("skins/" + name), LIMIT - len(raw))
            digest = fingerprint(raw, images)
            if expected is not None and digest != expected:
                raise ValueError("外观包指纹与名录不符")
            if signature is not None:
                signed(signature, digest)
            if "signature.txt" in z.namelist():
                if z.getinfo("signature.txt").file_size > 4096:
                    raise ValueError("外观签名无效")
                signature = z.read("signature.txt").decode("ascii").strip()
                signed(signature, digest)
            if signature is None and not allow_unsigned:
                raise ValueError("外观未签名，需先单独授权")
            _validate(images)
            return Theme(raw, style, images, digest, signature)
    except (KeyError, TypeError, zipfile.BadZipFile, RuntimeError, zlib.error, EOFError):
        raise ValueError("不支持的 Suzu 外观包") from None


def _local_images(style, skins, remaining):
    if skins.is_symlink():
        raise ValueError("图片目录不能是符号链接")
    images = _images(image_names(style), lambda name, limit: read_file(skins / name, limit), remaining)
    _validate(images)
    return images


def snapshot(style, skins, author=""):
    obj = {k: v for k, v in style.items() if k not in LOCAL_FIELDS and k != "author"}
    obj["suzuThemeVersion"] = 1
    if clean(author):
        obj["author"] = clean(author)
    validate_style(obj)
    raw = encode(obj).encode()
    if len(raw) > JSON_LIMIT:
        raise ValueError("外观参数过大")
    images = _local_images(obj, skins, LIMIT - len(raw))
    return Theme(raw, obj, images, fingerprint(raw, images), None)


def _write_images(directory, images):
    for name, raw in images.items():
        with (directory / name).open("xb") as out:
            out.write(raw)


def _active_record(data):
    try:
        value = parse(read_file(data / "appearance.json", JSON_LIMIT))
    except FileNotFoundError:
        return {}
    if not isinstance(value.get("skins"), str) or not ID.fullmatch(value["skins"]):
        raise ValueError("当前外观路径无效")
    image_names(value.get("style"))
    return value


def load_active(data: Path) -> tuple[dict, Path]:
    record = _active_record(data)
    directory = data / "skins"
    if not record:
        return {}, directory
    if directory.is_symlink() or (directory / record["skins"]).is_symlink():
        raise ValueError("图片目录不能是符号链接")
    return record["style"], directory / record["skins"]


def _publish(data, style, images, source):
    # A reader always sees the previous snapshot or a fully materialized new one.
    # Retain the previous generation for a renderer already handling the event.
    skins = private(data / "skins")
    generation = uuid.uuid4().hex
    target = skins / generation
    try:
        previous = _active_record(data)
    except ValueError:
        previous = {}
    record = encode(dict(style=style, skins=generation, source=source, previous=previous.get("skins")))
    if len(record.encode()) > JSON_LIMIT:
        raise ValueError("外观参数过大")
    target.mkdir(mode=0o700)
    try:
        _write_images(target, images)
        atomic(data / "appearance.json", record)
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise
    old = previous.get("previous")
    if isinstance(old, str) and ID.fullmatch(old) and old not in (generation, previous.get("skins")):
        shutil.rmtree(skins / old, ignore_errors=True)


def save_active(data: Path, style: dict, skins: Path):
    _publish(data, style, _local_images(style, skins, LIMIT - len(encode(style).encode())), None)
