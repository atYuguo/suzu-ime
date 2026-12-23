"""Shared, headless candidate panel for the Fcitx helper and settings previews.

The caller owns the clock and the lifetime of the current candidates. A Renderer
is scoped to one appearance and retains only theme assets between calls.
"""
import math
from pathlib import Path
import re

from PIL import Image, ImageChops, ImageFilter

from render_art import Artwork
from render_text import Lettering, Text, rounded_mask


_PIXELS = 4 * 1024 * 1024  # also enforced by the Fcitx helper and shell protocol


# Match macos/Shared/Sources/AppearanceSettings.swift, including the fallback
# values for archives predating independent font weights and shadow controls.
DEFAULTS = dict(
    fontFamily="", fontSize=17, labelFontSize=12, boldHighlight=False, fontWeight=400,
    highlightFontWeight=0, labelFontWeight=0, panelBackgroundHex="#FFFFFF",
    highlightBackgroundHex="#7E55B4", textColorHex="#424242", highlightTextColorHex="#FFFFFF",
    labelColorHex="#7A7A7A", commentColorHex="#999999", cornerRadius=7, itemHeight=25,
    itemPaddingX=12, itemSpacing=3, panelPaddingX=5, panelPaddingY=3, showPagination=True,
    showCommentText=True, showModelBadge=True, showComment=True, horizontal=True,
    showPreedit=True, showAiBadge=True, aiBadgeColorHex="",
    borderColorHex="#C8C8CC", borderWidth=0, borderPerSide=False, borderTop=0, borderRight=0,
    borderBottom=0, borderLeft=0, shadowMode="system", shadowColorHex="#00000059",
    shadowRadius=8, shadowSpread=0, shadowOffsetX=0, shadowOffsetY=3, highlightShadow=False,
    highlightShadowColorHex="#00000040", highlightShadowRadius=3, highlightShadowSpread=0,
    highlightShadowOffsetX=0, highlightShadowOffsetY=1, badgeOffsetX=0, badgeOffsetY=0, badgeScale=1,
    decorationsEnabled=False, backgroundImage="", backgroundFit="height", backgroundMaskHex="#000000",
    backgroundMaskOpacity=0, backgroundSource="", backgroundRestorePixels=True, backgroundPixelated=False,
    backgroundAlign=0, backgroundRepeat=False, backgroundScroll=False, backgroundScrollSpeed=12,
    frameMode="whole", frameImage="", frameSource="", frameRemoveBackground=False,
    frameRestorePixels=True, framePixelated=False, frameSliceTop=0, frameSliceRight=0,
    frameSliceBottom=0, frameSliceLeft=0, framePieces={}, framePieceSources={}, frameParts={},
    frameEdge="tile", frameScale=2, framePadding=True, widgetImage="", widgetSource="",
    widgetRemoveBackground=True, widgetRestorePixels=True, widgetPixelated=False, widgetSize=40,
    widgetFlipped=False, widgetAnchor=0, widgetX=8, widgetY=0,
)

_RANGES = dict(
    fontSize=(11, 28), labelFontSize=(9, 24), fontWeight=(100, 900),
    highlightFontWeight=(0, 900), labelFontWeight=(0, 900), cornerRadius=(0, 16),
    itemHeight=(18, 44), itemPaddingX=(0, 28), itemSpacing=(0, 16),
    panelPaddingX=(0, 24), panelPaddingY=(0, 20), badgeOffsetX=(-8, 8),
    badgeOffsetY=(-8, 8), badgeScale=(.5, 2), backgroundMaskOpacity=(0, .95),
    backgroundAlign=(0, 1), backgroundScrollSpeed=(2, 80), frameScale=(.25, 8),
    widgetSize=(16, 160), widgetAnchor=(0, 1), widgetX=(-600, 600), widgetY=(-160, 160),
)
for _side in ("Top", "Right", "Bottom", "Left", "Width"):
    _RANGES["border" + _side] = (0, 8)
for _shadow in ("shadow", "highlightShadow"):
    _RANGES[_shadow + "Radius"] = (0, 30)
    _RANGES[_shadow + "Spread"] = (0, 20)
    _RANGES[_shadow + "OffsetX"] = _RANGES[_shadow + "OffsetY"] = (-20, 20)


_OPTIONS = dict(shadowMode=("system", "custom", "none"), backgroundFit=("height", "fill", "fit", "tile"),
                frameMode=("whole", "pieces"), frameEdge=("tile", "stretch"))


def normalize(style):
    """Return known appearance fields with defaults and bounds for controls."""
    s = {}
    for key, fallback in DEFAULTS.items():
        v = style.get(key)
        if type(fallback) is int:
            if type(v) not in (int, float) or isinstance(v, float) and not math.isfinite(v):
                v = fallback
            lo, hi = _RANGES.get(key, (0, 4096))  # frame slice pixel indices
            v = min(hi, max(lo, v))
            if key.startswith("frameSlice"):
                v = round(v)
        elif not isinstance(v, type(fallback)) or isinstance(v, str) and len(v) > 256:
            v = fallback
        if isinstance(v, dict):
            v = v.copy()
        elif key in _OPTIONS and v not in _OPTIONS[key]:
            v = fallback
        elif key.endswith("Hex"):
            code = v.strip().lstrip("#")
            if not re.fullmatch("[a-fA-F0-9]{6}([a-fA-F0-9]{2})?", code):
                code = fallback[1:]
            v = "#" + code.upper() if code else ""
        s[key] = v
    for key in ("labelFontWeight", "highlightFontWeight"):
        if s[key]:
            s[key] = max(100, s[key])
    for key in ("widgetAnchor", "backgroundAlign"):
        v = s[key]
        s[key] = 0 if v < .25 else 1 if v > .75 else .5
    if "decorationsEnabled" not in style:
        s["decorationsEnabled"] = bool(s["backgroundImage"] or s["widgetImage"]
                                       or s["frameImage"] or s["framePieces"])
    return s


def _alpha(color, factor):
    return color[:3] + (round(color[3] * factor),)


def _fill(layer, color, mask, at=(0, 0)):
    ink = Image.new("RGBA", mask.size, color)
    if color[3] != 255:
        mask = mask.point(lambda x: x * color[3] / 255)
    ink.putalpha(mask)
    layer.alpha_composite(ink, at)


def _border(panel, s, scale, radius):
    widths = [scale * s["border" + (side if s["borderPerSide"] else "Width")]
              for side in ("Top", "Right", "Bottom", "Left")]
    if max(widths):
        inner = rounded_mask(panel.size, radius - max(widths), widths)
        _fill(panel, s["borderColorHex"], ImageChops.invert(inner))
    # Clip the full stack just once. This avoids a halo of the base color around art.
    if radius:
        panel.putalpha(ImageChops.multiply(panel.getchannel("A"), rounded_mask(panel.size, radius)))


def _shadow(s, scale, highlight=False):
    if highlight:
        if not s["highlightShadow"]:
            return None
        key = "highlightShadow"
    else:
        if s["shadowMode"] == "none":
            return None
        if s["shadowMode"] == "system":
            # The panel surface is composited by the shell, without window chrome.
            return (0, 0, 0, 50), round(6 * scale), 0, 0, round(2 * scale)
        key = "shadow"
    color = s[key + "ColorHex"]
    if color[3]:
        return (color, scale * s[key + "Radius"],
                *(round(scale * s[key + name]) for name in ("Spread", "OffsetX", "OffsetY")))
    return None


def _cast(dest, rect, radius, shadow):
    x, y, w, h = rect
    color, blur, spread, dx, dy = shadow
    pad = math.ceil(blur * 2) + 1
    w, h = w + spread * 2, h + spread * 2
    mask = Image.new("L", (w + 2 * pad, h + 2 * pad))
    mask.paste(rounded_mask((w, h), radius + spread), (pad, pad))
    if blur:
        mask = mask.filter(ImageFilter.GaussianBlur(blur * .72))
    _fill(dest, color, mask, (x + dx - spread - pad, y + dy - spread - pad))


def _string(value, length):
    return value[:length].replace("\0", " ").replace("\n", " ").replace("\r", " ") if isinstance(value, str) else ""


_MARKS = re.compile(r"❖\s*◇\ufe0e?|[◇◈❖]\ufe0e?")


class _Item:
    def __init__(self, frame, s, candidate, index, selected):
        self.selected = selected
        label = _string(candidate.get("label"), 32).strip() or str(index + 1)
        value = _string(candidate.get("text"), 1024)
        comment = _string(candidate.get("comment"), 256) if s["showComment"] else ""
        self.marks = _MARKS.findall(comment)[:8] if s["showModelBadge"] else []
        words = _MARKS.sub("", comment).strip() if s["showCommentText"] else ""
        self.label = Text(frame, label + " ", frame.label)
        self.body = Text(frame, value, frame.selected if selected else frame.body)
        self.comment = Text(frame, " " + words, frame.label) if words else None
        self.mark_size = max(1, round(frame.label_size * s["badgeScale"]))
        self.mark_gap = (4 + s["badgeOffsetX"]) * frame.scale
        width = self.label.width + self.body.width
        if self.comment:
            width += self.comment.width
        if self.marks:
            width += math.ceil(self.mark_gap) + self.mark_size * len(self.marks)
        self.padding = round(s["itemPaddingX"] * frame.scale)
        self.width = max(1, width + self.padding)

    def draw(self, frame, s, rect):
        x, y, w, h = rect
        x += self.padding // 2
        right = x + w - self.padding
        cy = y + h / 2
        fg = s["highlightTextColorHex"] if self.selected else s["textColorHex"]
        label = _alpha(fg, .85) if self.selected else s["labelColorHex"]
        comment = _alpha(fg, .85) if self.selected else s["commentColorHex"]
        if x + self.label.width + min(frame.font_size, self.body.width) <= right:
            self.label.draw(frame, x, cy, label)
            x += self.label.width
        self.body.draw(frame, x, cy, fg, right - x)
        x += self.body.width
        if self.comment:
            self.comment.draw(frame, x, cy, comment, right - x)
            x += self.comment.width
        x += self.mark_gap
        for mark in self.marks:
            if x + self.mark_size > right:
                break
            frame.badge(mark, x + self.mark_size / 2, cy - s["badgeOffsetY"] * frame.scale,
                        self.mark_size, _alpha(comment, .6) if mark.endswith("\ufe0e") else comment)
            x += self.mark_size


class _Layout:
    """Lay out once, then use exactly the same rectangles for pixels and clicks."""
    def __init__(self, frame, s, state, limit):
        scale = frame.scale
        px = min(round(s["panelPaddingX"] * scale), limit // 5)
        py = round(s["panelPaddingY"] * scale)
        available = limit - 2 * px
        spacing = round(s["itemSpacing"] * scale)
        height = max(round(s["itemHeight"] * scale), frame.font_size + round(3 * scale),
                     frame.label_size + round(2 * scale))
        inset = round(s["itemPaddingX"] * scale / 2)
        horizontal = state.get("horizontal", s["horizontal"])
        candidates = state.get("candidates", [])[:16]
        self.hover = state.get("hover")
        self.items = [_Item(frame, s, c, i, i == state.get("highlighted", 0))
                      for i, c in enumerate(candidates)]
        preedit = _string(state.get("preedit"), 4096) if s["showPreedit"] else ""
        ai = _string(state.get("ai"), 128) if s["showAiBadge"] else ""
        self.preedit = Text(frame, preedit, frame.body) if preedit else None
        self.caret = state.get("caret", len(preedit.encode("utf-8", "replace")))
        self.ai = Text(frame, ai, frame.label) if ai else None
        self.ai_width = min(available // 2, self.ai.width + 2 * inset) if self.ai else 0
        self.enabled = state.get("previous", False), state.get("next", False)
        show_pager = self.items and s["showPagination"] and any(self.enabled)
        pager = min(available // 2, round(scale * 22)) * 2 if show_pager else 0
        suffix = pager + (self.ai_width if not preedit else 0)
        if suffix > available:
            self.ai_width = available - pager
            suffix = available

        y, extent = py, 0
        if self.preedit:
            extent = self.preedit.width + self.ai_width + 2 * inset + max(1, round(scale))
            if self.items:
                y += height + round(2 * scale)
        self.rects = []
        used = 0
        for item in self.items:
            width = min(available, item.width)
            if used and (not horizontal or used + spacing + width > available):
                used = 0
                y += height + spacing
            if used:
                used += spacing
            self.rects.append([px + used, y, width, height])
            used += width
            extent = max(extent, used)
        if suffix and used + suffix > available:
            y += height + spacing
            used = 0
        extent = max(extent, used + suffix)
        w = min(limit, max(round(60 * scale), extent + 2 * px))
        self.size = w, y + height + py
        if not horizontal:
            for rect in self.rects:
                rect[2] = w - 2 * px - (suffix if rect[1] == y else 0)
        self.pagers = [[w - px - pager + i * (pager // 2), y, pager // 2, height]
                       for i in range(2) if pager]
        self.ai_x = w - px - (0 if preedit else pager) - self.ai_width
        self.ai_y = (py if preedit else y) + height / 2
        self.inset = inset
        self.start = px + inset

    def draw(self, frame, panel, s, radius):
        frame.start(panel.size)
        hits = []
        if self.preedit:
            self.preedit.draw(frame, self.start, self.ai_y, s["textColorHex"],
                              self.ai_x - self.start - self.inset, self.caret)
        if self.ai:
            color = s["aiBadgeColorHex"] or s["labelColorHex"]
            self.ai.draw(frame, self.ai_x + self.inset, self.ai_y, color, self.ai_width - self.inset * 2)
        for i, (item, rect) in enumerate(zip(self.items, self.rects)):
            x, y, w, h = rect
            if item.selected:
                shadow = _shadow(s, frame.scale, True)
                if shadow:
                    _cast(panel, rect, radius, shadow)
            if item.selected or i == self.hover:
                fill = s["highlightBackgroundHex"]
                _fill(panel, fill if item.selected else _alpha(fill, .22), rounded_mask((w, h), radius), (x, y))
            item.draw(frame, s, rect)
            hits.append(rect + [i])
        for i, rect in enumerate(self.pagers):
            x, y, w, h = rect
            color = s["labelColorHex"]
            if self.enabled[i]:
                hits.append(rect + [-1 - i])
            else:
                color = _alpha(color, .32)
            frame.arrow(x + w / 2, y + h / 2, 2 * i - 1, color)
        panel.alpha_composite(frame.image())
        return hits


def _margins(decorations, w, h, shadow, max_width, scale):
    l = t = r = b = 0
    if shadow:
        _, radius, spread, dx, dy = shadow
        pad = math.ceil(2 * radius) + spread + 1
        l, t, r, b = max(0, pad - dx), max(0, pad - dy), max(0, pad + dx), max(0, pad + dy)
    for _, (x, y, (dw, dh), *_) in decorations:
        l, t = max(l, -x), max(t, -y)
        r, b = max(r, x + dw - w), max(b, y + dh - h)
    if l + r > max_width - w:
        l = round((max_width - w) * l / (l + r))
        r = max_width - w - l
    t, b = min(t, round(320 * scale)), min(b, round(320 * scale))
    room = max(0, _PIXELS // max(1, w + l + r) - h)
    if t + b > room:
        t = round(room * t / (t + b))
        b = room - t
    return l, t, r, b


class Renderer:
    """A theme instance. All coordinates, including max_width, are device pixels."""
    def __init__(self, style: dict, skins: Path):
        self.style = normalize(style)
        for key, value in self.style.items():
            if key.endswith("Hex") and value:
                self.style[key] = tuple(bytes.fromhex(value[1:] + ("FF" if len(value) == 7 else "")))
        self.art = Artwork(self.style, skins)

    def render(self, state: dict, elapsed_ms: int = 0, scale: float = 1.0, max_width: int = 900):
        s = self.style
        scale = min(3., max(.5, scale))
        ms = max(0, int(elapsed_ms))
        max_width = min(2048, max(1, int(max_width)))
        shadow = _shadow(s, scale)
        radius = s["cornerRadius"] * scale
        widget, delay = self.art.widget_at(scale, ms) if state.get("candidates") else (None, 0)
        # Reserve room for the outside edges before wrapping candidates.
        nominal = min(max_width, round(100 * scale))
        extras = self.art.decorations(nominal, nominal, scale, widget)
        l, _, r, _ = _margins(extras, nominal, nominal, shadow, max_width, scale)
        with Lettering(s, scale) as frame:
            layout = _Layout(frame, s, state, max_width - l - r)
            if layout.size[1] * max_width > _PIXELS:
                # Even if every word, the preedit and pager each take a row,
                # preserve all hit targets inside the transport's pixel limit.
                max_height = math.ceil(scale * (60 * (len(layout.items) + 2) + 40)) + 36
                max_width = min(max_width, _PIXELS // max_height)
                layout = _Layout(frame, s, state, max_width)
            panel = Image.new("RGBA", layout.size, s["panelBackgroundHex"])
            scroll = self.art.paint(panel, scale, ms)
            hits = layout.draw(frame, panel, s, radius)
        _border(panel, s, scale, radius)
        w, h = panel.size
        extras = list(self.art.decorations(w, h, scale, widget))
        l, t, r, b = _margins(extras, w, h, shadow, max_width, scale)
        image = Image.new("RGBA", (l + w + r, t + h + b))
        anchor = [l, t, w, h]
        if shadow:
            _cast(image, anchor, radius, shadow)
        image.alpha_composite(panel, (l, t))
        bounds = None
        for part, box in extras:
            x, y, (dw, dh) = box[:3]
            if part is None:
                bounds = [x + l, y + t, dw, dh]
            image.alpha_composite(part.pixels(box) if part else widget, (x + l, y + t))
        for hit in hits:
            hit[0] += l
            hit[1] += t
        return dict(image=image, hits=hits, anchor=anchor, widget=bounds,
                    delay=min(filter(bool, (delay, scroll)), default=0))
