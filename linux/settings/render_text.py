"""Display-independent Cairo masks, text shaping and color glyphs.

Bind PangoCairo's public C API directly. This also works on systems with PyGObject
but without the optional gi-cairo bridge. All layouts die with the current frame.
"""
from contextlib import ExitStack
import ctypes as c
from math import pi
import sys

from PIL import Image


_lib = c.CDLL("libpangocairo-1.0.so.0")
_ptr, _int, _double = c.c_void_p, c.c_int, c.c_double
_UNIT = 1024  # PANGO_SCALE


def _bind(name, result, *args):
    func = getattr(_lib, name)
    func.restype, func.argtypes = result, args
    return func


_font_map = _bind("pango_cairo_font_map_get_default", _ptr)
_context = _bind("pango_font_map_create_context", _ptr, _ptr)
_language = _bind("pango_language_from_string", _ptr, c.c_char_p)
_set_lang = _bind("pango_context_set_language", None, _ptr, _ptr)
_new_font = _bind("pango_font_description_new", _ptr)
_free_font = _bind("pango_font_description_free", None, _ptr)
_family = _bind("pango_font_description_set_family", None, _ptr, c.c_char_p)
_font_size = _bind("pango_font_description_set_absolute_size", None, _ptr, _double)
_weight = _bind("pango_font_description_set_weight", None, _ptr, _int)
_layout = _bind("pango_layout_new", _ptr, _ptr)
_set_font = _bind("pango_layout_set_font_description", None, _ptr, _ptr)
_set_text = _bind("pango_layout_set_text", None, _ptr, c.c_char_p, _int)
_set_width = _bind("pango_layout_set_width", None, _ptr, _int)
_ellipsize = _bind("pango_layout_set_ellipsize", None, _ptr, _int)
_single_line = _bind("pango_layout_set_single_paragraph_mode", None, _ptr, _int)
_measure = _bind("pango_layout_get_pixel_size", None, _ptr, _ptr, _ptr)
_cursor = _bind("pango_layout_get_cursor_pos", None, _ptr, _int, _ptr, _ptr)
_show = _bind("pango_cairo_show_layout", None, _ptr, _ptr)
_unref = _bind("g_object_unref", None, _ptr)
_surface = _bind("cairo_image_surface_create_for_data", _ptr, _ptr, _int, _int, _int, _int)
_free_surface = _bind("cairo_surface_destroy", None, _ptr)
_flush = _bind("cairo_surface_flush", None, _ptr)
_create = _bind("cairo_create", _ptr, _ptr)
_destroy = _bind("cairo_destroy", None, _ptr)
_rgba = _bind("cairo_set_source_rgba", None, _ptr, _double, _double, _double, _double)
_move = _bind("cairo_move_to", None, _ptr, _double, _double)
_line = _bind("cairo_line_to", None, _ptr, _double, _double)
_close = _bind("cairo_close_path", None, _ptr)
_width = _bind("cairo_set_line_width", None, _ptr, _double)
_stroke = _bind("cairo_stroke", None, _ptr)
_fill = _bind("cairo_fill", None, _ptr)
_save = _bind("cairo_save", None, _ptr)
_restore = _bind("cairo_restore", None, _ptr)
_rect = _bind("cairo_rectangle", None, _ptr, _double, _double, _double, _double)
_clip = _bind("cairo_clip", None, _ptr)
_arc = _bind("cairo_arc", None, _ptr, _double, _double, _double, _double, _double)


def rounded_mask(size, radius, insets=(0, 0, 0, 0)):
    """Device-space coverage, including fractional border widths at 1x."""
    w, h = size
    top, right, bottom, left = insets
    right, bottom = w - right, h - bottom
    if right <= left or bottom <= top:
        return Image.new("L", size)
    stride = (w + 3) & ~3
    data = c.create_string_buffer(stride * h)
    surface = _surface(data, 2, w, h, stride)  # CAIRO_FORMAT_A8
    cr = _create(surface)
    try:
        r = min(radius, (right - left) / 2, (bottom - top) / 2)
        if r <= 0:
            _rect(cr, left, top, right - left, bottom - top)
        else:
            _arc(cr, right - r, top + r, r, -pi / 2, 0)
            _arc(cr, right - r, bottom - r, r, 0, pi / 2)
            _arc(cr, left + r, bottom - r, r, pi / 2, pi)
            _arc(cr, left + r, top + r, r, pi, 1.5 * pi)
            _close(cr)
        _fill(cr)
        _flush(surface)
        return Image.frombytes("L", size, data.raw, "raw", "L", stride)
    finally:
        _destroy(cr)
        _free_surface(surface)


class Text:
    def __init__(self, frame, value, font):
        self.layout = _layout(frame.context)
        frame.callback(_unref, self.layout)
        _set_font(self.layout, font)
        _single_line(self.layout, True)
        self.data = value.encode("utf-8", "replace")
        _set_text(self.layout, self.data, len(self.data))
        w, h = _int(), _int()
        _measure(self.layout, c.byref(w), c.byref(h))
        self.width, self.height = w.value, h.value

    def draw(self, frame, x, cy, color, limit=None, caret=None):
        """Draw centered at cy, with optional scrolling to a UTF-8 byte offset."""
        limit = self.width if limit is None else limit
        if limit <= 0:
            return
        cr = frame.cr
        frame.color(color)
        _save(cr)
        _rect(cr, x, 0, limit, frame.size[1])
        _clip(cr)
        if caret is not None:
            pos = max(0, min(len(self.data), int(caret)))
            while 0 < pos < len(self.data) and self.data[pos] & 0xc0 == 0x80:
                pos -= 1
            cursor = (_int * 4)()
            _cursor(self.layout, pos, cursor, None)
            offset = round(cursor[0] / _UNIT)
            pen = max(1, round(frame.scale))
            x -= min(max(0, self.width + pen - limit), max(0, offset + pen - limit))
            height = min(self.height, frame.font_size)
            _rect(cr, x + offset, round(cy - height / 2), pen, height)
            _fill(cr)
        elif self.width > limit:
            _ellipsize(self.layout, 3)  # PANGO_ELLIPSIZE_END
            _set_width(self.layout, limit * _UNIT)
        _move(cr, x, round(cy - self.height / 2))
        _show(cr, self.layout)
        _restore(cr)


class Lettering(ExitStack):
    def __init__(self, style, scale):
        super().__init__()
        self.context = _context(_font_map())
        self.callback(_unref, self.context)
        _set_lang(self.context, _language(b"zh-cn"))
        self.scale = scale
        self.font_size = round(style["fontSize"] * scale)
        self.label_size = round(style["labelFontSize"] * scale)
        family = (style["fontFamily"].strip() or "Sans").encode("utf-8", "replace")
        weight = style["fontWeight"]
        selected = style["highlightFontWeight"] or (max(600, weight) if style["boldHighlight"] else weight)

        def font(size, weight):
            desc = _new_font()
            self.callback(_free_font, desc)
            _family(desc, family)
            _font_size(desc, size * _UNIT)
            _weight(desc, round(weight))
            return desc

        self.body = font(self.font_size, weight)
        self.selected = font(self.font_size, selected)
        self.label = font(self.label_size, style["labelFontWeight"] or weight)

    def start(self, size):
        self.size = w, h = size
        self.data = c.create_string_buffer(w * h * 4)
        self.surface = _surface(self.data, 0, w, h, w * 4)  # CAIRO_FORMAT_ARGB32
        self.callback(_free_surface, self.surface)
        self.cr = _create(self.surface)
        self.callback(_destroy, self.cr)

    def image(self):
        _flush(self.surface)
        mode = "BGRa" if sys.byteorder == "little" else "aRGB"
        return Image.frombytes("RGBa", self.size, self.data.raw, "raw", mode).convert("RGBA")

    def color(self, rgba):
        _rgba(self.cr, *(v / 255 for v in rgba))

    def arrow(self, x, y, direction, color):
        self.color(color)
        s = self.scale
        _width(self.cr, 1.6 * s)
        _move(self.cr, x - direction * 1.7 * s, y - 3.8 * s)
        _line(self.cr, x + direction * 1.7 * s, y)
        _line(self.cr, x - direction * 1.7 * s, y + 3.8 * s)
        _stroke(self.cr)

    def badge(self, mark, x, y, size, color):
        """A paired ❖ ◇ occupies a single diamond, as in BadgeGlyph.swift."""
        def rhombus(cx, cy, r):
            _move(self.cr, cx, cy - r)
            _line(self.cr, cx + r, cy)
            _line(self.cr, cx, cy + r)
            _line(self.cr, cx - r, cy)
            _close(self.cr)

        self.color(color)
        radius = size * .43
        stroke = max(1, size * .075)
        if "◇" in mark or "◈" in mark:
            rhombus(x, y, radius)
            _width(self.cr, stroke)
            _stroke(self.cr)
        if "◈" in mark:
            rhombus(x, y, radius * .55)
            _fill(self.cr)
        if "❖" in mark:
            petal = radius * (.28 if "◇" in mark else .54)
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                rhombus(x + dx * petal, y + dy * petal, max(.5, petal - stroke * .28))
            _fill(self.cr)
