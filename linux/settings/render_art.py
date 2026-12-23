"""Read processed local skin files and composite them in panel coordinates."""
from bisect import bisect_right
from dataclasses import dataclass
from io import BytesIO
import math
import os
import stat
import zlib

from PIL import Image


_MAX_BYTES = 32 * 1024 * 1024
_MAX_AREA = 8_000_000
_MAX_FRAMES = 240
_MAX_ANIMATION = 24_000_000
_PARTS = (("topLeft", "top", "topRight"), ("left", "", "right"),
          ("bottomLeft", "bottom", "bottomRight"))
# Pillow's codecs can report malformed streams during either open or seek.
_BAD_IMAGE = (OSError, ValueError, EOFError, SyntaxError, IndexError, OverflowError,
              TypeError, RuntimeError, zlib.error, Image.DecompressionBombError)


def _load(directory, name):
    """Read a regular file directly inside skins. Never resolve theme-supplied paths."""
    if (not isinstance(name, str) or not name or len(name) > 255 or name.startswith(".")
            or ".." in name or "/" in name or "\\" in name or "\0" in name):
        return None
    try:
        root = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root)
        finally:
            os.close(root)
        with os.fdopen(fd, "rb") as file:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_BYTES:
                return None
            data = file.read(info.st_size + 1)
        if len(data) != info.st_size:
            return None
        image = Image.open(BytesIO(data), formats=("PNG", "GIF", "WEBP", "JPEG", "BMP"))
        if max(image.size) <= 4096 and 0 < image.width * image.height <= _MAX_AREA:
            return image
        image.close()
    except _BAD_IMAGE:
        pass
    return None


def _resize(image, size, pixelated, box=None):
    if size == image.size and box is None:
        return image
    method = Image.Resampling.NEAREST if pixelated else Image.Resampling.LANCZOS
    return image.resize(size, method, box, reducing_gap=2)


class _Widget:
    """Decode sequentially on demand. Cache scaled frames instead of full-size APNGs."""
    def __init__(self, source, style):
        self.source, self.style = source, style
        self.first = int(bool(source.info.get("default_image")))
        # GIF has no frame count in its header. Avoid an unbounded scan at open.
        if source.format == "GIF":
            count = _MAX_FRAMES if source.is_animated else 1
        else:
            count = getattr(source, "n_frames", 1) - self.first
        self.count = min(_MAX_FRAMES, _MAX_ANIMATION // (source.width * source.height), count)
        self.size = source.size
        self.ends = []
        self.frames = {}
        self.target = None

    def _frame(self, n, size):
        if n in self.frames:
            return self.frames[n]
        self.source.seek(self.first + n)
        if self.source.size != self.size:
            raise ValueError("Changing widget extent")
        frame = self.source.convert("RGBA")
        if n == len(self.ends):
            ms = round(self.source.info.get("duration", 100))
            self.ends.append((self.ends[-1] if n else 0) + (100 if ms < 20 else min(ms, 60000)))
        frame = _resize(frame, size, self.style["widgetPixelated"])
        if self.style["widgetFlipped"]:
            frame = frame.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if (len(self.frames) + 1) * frame.width * frame.height > 3_000_000:
            self.frames.pop(next(iter(self.frames)))
        self.frames[n] = frame
        return frame

    def at(self, scale, ms):
        h = round(self.style["widgetSize"] * scale)
        w = max(1, round(h * self.size[0] / self.size[1]))
        if w > 2048 or self.count <= 0:
            return None, 0
        if self.target != (w, h):
            self.frames.clear()
            self.target = (w, h)
        while len(self.ends) < self.count and (not self.ends or ms >= self.ends[-1]):
            try:
                self._frame(len(self.ends), self.target)
            except EOFError:
                if not self.ends:
                    raise
                self.count = len(self.ends)
                break
        if len(self.ends) == self.count:
            ms %= self.ends[-1]
        i = bisect_right(self.ends, ms)
        return self._frame(i, self.target), self.ends[i] - ms if self.count > 1 else 0


def _slice(image, s):
    w, h = image.size
    l = min(w, s["frameSliceLeft"])
    t = min(h, s["frameSliceTop"])
    xs = (0, l, max(l, w - s["frameSliceRight"]), w)
    ys = (0, t, max(t, h - s["frameSliceBottom"]), h)
    for j, row in enumerate(_PARTS):
        for i, name in enumerate(row):
            if name and xs[i] < xs[i + 1] and ys[j] < ys[j + 1]:
                yield name, image.crop((xs[i], ys[j], xs[i + 1], ys[j + 1]))


def _repeat(tile, size):
    """Repeat from the top left in logarithmic steps, even for single-pixel tiles."""
    w, h = size
    result = Image.new("RGBA", size)
    result.paste(tile, (0, 0))
    x, y = tile.size
    while x < w:
        result.paste(result.crop((0, 0, min(x, w - x), min(y, h))), (x, 0))
        x *= 2
    while y < h:
        result.paste(result.crop((0, 0, w, min(y, h - y))), (0, y))
        y *= 2
    return result


def _edge(image, target, tile_size, horizontal, pixelated):
    axis = 0 if horizontal else 1
    span, step = target[axis], tile_size[axis]
    if not pixelated:
        count = max(1, round(span / step))
        if count == 1:
            return _resize(image, target, False)
        # Distribute rounding across the full edge, with no seam at the corners.
        step = round(span / count)
        size = (step, target[1]) if horizontal else (target[0], step)
        tile = _resize(image, size, False)
        runs = (step * count, target[1]) if horizontal else (target[0], step * count)
        return _resize(_repeat(tile, runs), target, False)
    # Pixel art keeps integer tiles at both corners. The two runs meet in the middle.
    tile = _resize(image, tile_size, True)
    length = math.ceil(span / (2 * step)) * step
    half = _repeat(tile, (length, target[1]) if horizontal else (target[0], length))
    result = Image.new("RGBA", target)
    result.paste(half)
    result.alpha_composite(half, (span - length, 0) if horizontal else (0, span - length))
    return result


def _number(v, default, low, high):
    return min(high, max(low, v)) if type(v) in (int, float) else default


@dataclass
class _Part:
    name: str
    image: Image.Image
    settings: dict
    cache: tuple = ()

    def box(self, w, h, scale):
        part = self.settings
        factor = part["scale"] * scale
        tw = max(1, round(self.image.width * factor))
        th = max(1, round(self.image.height * factor))
        name = self.name.lower()
        x = -tw if "left" in name else w if "right" in name else 0
        y = -th if "top" in name else h if "bottom" in name else 0
        horizontal, vertical = name in ("top", "bottom"), name in ("left", "right")
        size = (w if horizontal else tw, h if vertical else th)
        tiled = (horizontal or vertical) and part["edge"] == "tile"
        if (max(size) > 4096 or size[0] * size[1] > 1_000_000
                or tiled and (max(tw, th) > 4096 or tw * th > 1_000_000)):
            return None
        return (x + round(part["x"] * scale), y - round(part["y"] * scale),
                size, (tw, th), horizontal, tiled)

    def pixels(self, box):
        _, _, size, tile, horizontal, tiled = box
        if not self.cache or self.cache[0] != box:
            pixelated = self.settings["pixelated"]
            layer = (_edge(self.image, size, tile, horizontal, pixelated)
                     if tiled else _resize(self.image, size, pixelated))
            self.cache = box, layer
        return self.cache[1]


class Artwork:
    def __init__(self, style, directory):
        self.s = style
        self.background = self.widget = self.strip = None
        self.parts = []
        if not style["decorationsEnabled"]:
            return
        budget = 12_000_000

        def first(name):
            nonlocal budget
            image = _load(directory, name)
            if image is None:
                return None
            with image:
                area = image.width * image.height
                if area <= budget:
                    budget -= area
                    try:
                        return image.convert("RGBA")
                    except _BAD_IMAGE:
                        pass
            return None

        self.background = first(style["backgroundImage"])
        widget = _load(directory, style["widgetImage"])
        if widget is not None:
            try:
                self.widget = _Widget(widget, style)
            except _BAD_IMAGE:
                widget.close()

        pieces = style["frameMode"] == "pieces"
        if pieces:
            images = ((part, first(style["framePieces"].get(part))) for row in _PARTS
                      for part in row if part)
        else:
            source = first(style["frameImage"])
            images = _slice(source, style) if source else ()
        for name, image in images:
            if image is None:
                continue
            p = style["frameParts"].get(name) if pieces else None
            if not isinstance(p, dict):
                p = {}
            pixelated = p.get("pixelated", style["framePixelated"]) is True
            factor = _number(p.get("scale"), style["frameScale"], .25, 8)
            if pieces:
                factor = max(1, round(factor)) if pixelated else min(2, factor)
            settings = dict(pixelated=pixelated, scale=factor, edge=p.get("edge", style["frameEdge"]),
                            x=_number(p.get("x"), 0, -64, 64), y=_number(p.get("y"), 0, -64, 64))
            self.parts.append(_Part(name, image, settings))
        # Overlay the four corners after the edges.
        self.parts.sort(key=lambda part: part.name not in ("top", "bottom", "left", "right"))

    def widget_at(self, scale, ms):
        if self.widget is not None:
            try:
                return self.widget.at(scale, ms)
            except _BAD_IMAGE:
                self.widget.source.close()
                self.widget = None
        return None, 0

    def decorations(self, w, h, scale, widget):
        for part in self.parts:
            box = part.box(w, h, scale)
            if box:
                yield part, box
        if widget:
            x = round((w - widget.width) * self.s["widgetAnchor"] + self.s["widgetX"] * scale)
            y = -widget.height - round(self.s["widgetY"] * scale)
            yield None, (x, y, widget.size)

    def paint(self, panel, scale, ms):
        """Composite the first background frame and return time to the next scroll pixel."""
        image = self.background
        if image is None:
            return 0
        s = self.s
        mode = s["backgroundFit"]
        pixelated = s["backgroundPixelated"]
        w, h = panel.size
        iw, ih = image.size
        delay = 0
        if mode == "tile":
            panel.alpha_composite(_repeat(image, panel.size))
        elif mode == "fill":
            # Resize only the visible crop, never the entire zoomed image.
            ratio = max(w / iw, h / ih)
            dx, dy = max(0, (iw - w / ratio) / 2), max(0, (ih - h / ratio) / 2)
            panel.alpha_composite(_resize(image, panel.size, pixelated, (dx, dy, iw - dx, ih - dy)))
        elif mode == "fit":
            ratio = min(w / iw, h / ih)
            size = max(1, round(iw * ratio)), max(1, round(ih * ratio))
            tile = _resize(image, size, pixelated)
            panel.alpha_composite(tile, ((w - tile.width) // 2, (h - tile.height) // 2))
        else:
            th = ih * math.ceil(h / ih) if pixelated else h
            tw = max(1, round(iw * th / ih))
            x = round(s["backgroundAlign"] * (w - tw))
            if s["backgroundScroll"]:
                speed = s["backgroundScrollSpeed"] * scale
                phase = ms * speed / 1000
                delay = max(1, math.ceil((math.floor(phase) + 1 - phase) * 1000 / speed))
                x = -(math.floor(phase) % tw)
            if s["backgroundScroll"] or s["backgroundRepeat"]:
                x = -((-x) % tw)
            if tw * th <= 2_000_000:
                if self.strip is None or self.strip.size != (tw, th):
                    self.strip = _resize(image, (tw, th), pixelated)
                tile = self.strip
                if tw + x < w and (s["backgroundScroll"] or s["backgroundRepeat"]):
                    y = (th - h) // 2
                    tile = _repeat(tile.crop((0, y, tw, y + h)), (w - x, h))
                # Avoid compositing a long strip's off-screen pixels for vertical lists.
                left = max(0, -x)
                top = (tile.height - h) // 2
                view = tile.crop((left, top, min(w - x, tile.width), top + h))
                panel.alpha_composite(view, (max(x, 0), 0))
            else:
                # Extremely wide source strips need at most two visible crops.
                top = (th - h) * ih / (2 * th)
                for start in (x, x + tw):
                    a, b = max(0, start), min(w, start + tw)
                    if a < b:
                        box = ((a - start) * iw / tw, top, (b - start) * iw / tw, ih - top)
                        panel.alpha_composite(_resize(image, (b - a, h), pixelated, box), (a, 0))
                    if not (s["backgroundScroll"] or s["backgroundRepeat"]):
                        break
        opacity = round(s["backgroundMaskOpacity"] * 255)
        if opacity:
            mask = s["backgroundMaskHex"][:3] + (opacity,)
            panel.alpha_composite(Image.new("RGBA", panel.size, mask))
        return delay
