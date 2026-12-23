"""Local gallery metadata and immutable package contents, independent of the active skin."""
from dataclasses import asdict, dataclass, replace
from pathlib import Path
import shutil
import time
import uuid

from backend import atomic, encode, private
from theme_store import (COLORS, HASH, ID, JSON_LIMIT, LIMIT, Theme, _active_record, _images,
                         _validate, _write_images, clean, fingerprint, parse, read_file, read_theme,
                         signed, snapshot, validate_style)

BUNDLED = (("cream-studio", "奶油画室"), ("SakuraNap", "樱下小憩"), ("StarlitSnow", "星夜初雪"))


@dataclass(frozen=True)
class Entry:
    directory: Path
    revision: str
    digest: str
    signature: str | None
    name: str
    author: str
    origin: str
    position: int
    favorite: bool = False
    gallery_id: str = ""
    version: str = ""

    @property
    def skins(self):
        return self.directory / self.revision / "skins"

    def read(self, decode=True):
        if self.directory.is_symlink() or self.skins.parent.is_symlink() or self.skins.is_symlink():
            raise ValueError("外观目录无效")
        raw = read_file(self.skins.parent / "appearance.json", JSON_LIMIT)
        obj = parse(raw)
        images = _images(validate_style(obj), lambda name, size: read_file(self.skins / name, size),
                         LIMIT - len(raw))
        if fingerprint(raw, images) != self.digest:
            raise ValueError("外观文件已被修改，无法校验")
        if self.signature is not None:
            signed(self.signature, self.digest)
        if decode:
            _validate(images)
        return Theme(raw, obj, images, self.digest, self.signature)

    def save(self, **changes):
        entry = replace(self, **changes)
        meta = asdict(entry)
        del meta["directory"]
        atomic(private(entry.directory) / "meta.json", encode(meta))
        return entry

    def delete(self):
        shutil.rmtree(self.directory)


class Library:
    def __init__(self, data):
        self.data = data
        self.root = private(data / "gallery")

    def active(self):
        try:
            return _active_record(self.data).get("source")
        except (OSError, ValueError):
            return None

    def entries(self):
        items = []
        for path in self.root.iterdir():
            if not ID.fullmatch(path.name) or path.is_symlink() or not path.is_dir():
                continue
            try:
                item = Entry(path, **parse(read_file(path / "meta.json", 8192)))
                if (ID.fullmatch(item.revision) and HASH.fullmatch(item.digest)
                        and isinstance(item.position, int) and isinstance(item.favorite, bool)
                        and all(isinstance(s, str) for s in (item.name, item.origin, item.author,
                                                           item.gallery_id, item.version))):
                    items.append(item)
            except (OSError, ValueError, TypeError):
                continue
        return sorted(items, key=lambda e: -e.position)

    def move(self, entry, offset):
        entries = self.entries()
        if entry not in entries:
            raise ValueError("外观列表已改变，请刷新后再试")
        index = entries.index(entry)
        other = index + offset
        if 0 <= other < len(entries):
            neighbor = entries[other]
            entry.save(position=neighbor.position)
            neighbor.save(position=entry.position)

    def install(self, theme, name, origin, *, existing=None, gallery_id="", version="", author=""):
        """Publish the metadata last, preserving the old revision if staging fails."""
        directory = private(existing.directory if existing else self.root / uuid.uuid4().hex)
        revision = uuid.uuid4().hex
        staging = directory / revision
        author = clean(theme.style.get("author")) or clean(author)
        if theme.signature:
            author = "1zumiii"
        elif author.casefold() == "1zumiii":
            author = ""
        entry = Entry(directory, revision, theme.digest, theme.signature,
                      existing.name if existing else clean(name) or "未命名外观", author, origin,
                      existing.position if existing else time.time_ns(),
                      existing.favorite if existing else False, gallery_id, version)
        try:
            _write_images(private(entry.skins), theme.images)
            (staging / "appearance.json").write_bytes(theme.raw)
            entry.save()
        except Exception:
            shutil.rmtree(staging if existing else directory, ignore_errors=True)
            raise
        if existing:
            shutil.rmtree(existing.skins.parent, ignore_errors=True)
        return entry

    def bundled(self, themes, force=False):
        marker = self.root / ".bundled"
        if marker.exists() and not force:
            return
        known = {e.digest for e in self.entries()}
        if not marker.exists():
            self._migrate_palettes(known)
        for stem, name in reversed(BUNDLED):
            path = themes / (stem + ".zip")
            if not path.is_file():
                continue
            theme = read_theme(path)
            if theme.digest not in known:
                if stem == "cream-studio":
                    self.install(theme, name, "内置", gallery_id=stem, version="1.1.0")
                else:
                    self.install(theme, name, "内置")
        atomic(marker, "1\n")

    def _migrate_palettes(self, known):
        """Retain previously installed Linux palettes without trusting old official badges."""
        from render import normalize

        directory = self.data / "palettes"
        if directory.is_symlink():
            return
        for path in directory.glob("*.json"):
            try:
                palette = parse(read_file(path, 4096))
                colors = palette.get("colors")
                if not isinstance(colors, list) or len(colors) != 4:
                    continue
                theme = snapshot({**normalize({}), **dict(zip(COLORS, colors))}, directory)
            except (OSError, ValueError):
                continue
            if theme.digest not in known:
                self.install(theme, palette.get("name"), "已导入")
                known.add(theme.digest)
