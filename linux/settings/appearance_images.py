"""Prepare local artwork in the editor's private draft, never in the live skin."""
import ctypes as c
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image
from theme_store import check_image, image_names, read_file


PIECES = dict(topLeft="左上角", top="上边", topRight="右上角", left="左边", right="右边",
              bottomLeft="左下角", bottom="下边", bottomRight="右下角")
SIDES = dict(Top="上", Right="右", Bottom="下", Left="左")
PART = dict(scale=.5, x=0, y=0, edge="stretch", pixelated=False, removeBackground=False, restorePixels=False)


class SkinImage(c.Structure):
    """SuzuSkinImage in input-core/include/suzu_core.h."""
    _fields_ = [("struct_size", c.c_uint32), ("width", c.c_int32), ("height", c.c_int32),
                ("count", c.c_int32), ("rgba", c.c_void_p), ("svg", c.c_void_p),
                ("pixel_art", c.c_bool), ("background_removed", c.c_bool), ("cell", c.c_float)]


def process(lib, raw, remove, restore, animate):
    """Share a single crop and pixel grid across all frames, as on macOS."""
    check_image(raw)
    with Image.open(BytesIO(raw), formats=("PNG", "GIF", "JPEG", "WEBP", "BMP")) as src:
        w, h = src.size
        start = int(animate and src.info.get("default_image", False))
        count = getattr(src, "n_frames", 1) - start if animate else 1
        pixels = bytearray()
        delays = []
        for i in range(start, start + count):
            src.seek(i)
            if src.size != (w, h):
                raise ValueError("动画各帧的尺寸必须一致")
            pixels.extend(src.convert("RGBA").tobytes())
            delays.append(max(10, min(60000, round(src.info.get("duration") or 100))))
        suffix = {"JPEG": "jpg", "GIF": "gif", "PNG": "png", "WEBP": "webp", "BMP": "bmp"}[src.format]
    out = SkinImage(struct_size=c.sizeof(SkinImage))
    flags = int(remove) | int(restore) << 1
    buf = (c.c_ubyte * len(pixels)).from_buffer(pixels)
    if lib.suzu_skin_process(buf, w, h, count, flags, c.byref(out)):
        raise ValueError("图片处理后为空，请检查图片或关闭去背景")
    frames = []
    try:
        n = out.width * out.height * 4
        for i in range(out.count):
            rgba = c.string_at(out.rgba + i * n, n)
            frame = Image.frombytes("RGBA", (out.width, out.height), rgba)
            if animate and not out.pixel_art:
                frame.thumbnail((512, 512), Image.Resampling.LANCZOS)
            frames.append(frame)
    finally:
        lib.suzu_skin_image_free.restype = None
        lib.suzu_skin_image_free(c.byref(out))
    target = BytesIO()
    # Clear between frames. The native output contains complete images, not
    # partial updates, and repeated GIF frames carry their own timing.
    frames[0].save(target, "PNG", save_all=len(frames) > 1, append_images=frames[1:],
                   duration=delays, loop=0, disposal=1)
    check_image(target.getvalue())
    return target.getvalue(), suffix, out.pixel_art


def slices(image):
    """Scan the middle third of each edge and keep corner ornaments intact."""
    px = image.convert("RGBA").load()
    w, h = image.size
    center = px[w // 2, h // 2]

    def inside(x, y):
        rgba = px[x, y]
        if center[3] < 16:
            return rgba[3] < 16
        return rgba[3] >= 16 and sum(abs(a - b) for a, b in zip(center[:3], rgba[:3])) < 40

    def depth(size, across, sample):
        span = range(across // 3, max(across // 3 + 1, 2 * across // 3))
        for distance in range(size // 2):
            if sum(sample(distance, p) for p in span) >= .9 * len(span):
                return distance
        return size // 3

    left = depth(w, h, inside)
    right = depth(w, h, lambda x, y: inside(w - 1 - x, y))
    top = depth(h, w, lambda y, x: inside(x, y))
    bottom = depth(h, w, lambda y, x: inside(x, h - 1 - y))

    def reach(size, sample):
        d = 0
        while d < size // 2 - 1 and not sample(d):
            d += 1
        return d

    rows, cols = (top, h - 1 - bottom), (left, w - 1 - right)
    return dict(frameSliceTop=max(top, *(reach(h, lambda y: inside(x, y)) for x in cols)),
                frameSliceRight=max(right, *(reach(w, lambda x: inside(w - 1 - x, y)) for y in rows)),
                frameSliceBottom=max(bottom, *(reach(h, lambda y: inside(x, h - 1 - y)) for x in cols)),
                frameSliceLeft=max(left, *(reach(w, lambda x: inside(x, y)) for y in rows)))


def locations(style, slot):
    if slot in PIECES:
        return ((style.setdefault("framePieces", {}), slot), (style.setdefault("framePieceSources", {}), slot))
    return ((style, slot + "Image"), (style, slot + "Source"))


def options(style, slot):
    if slot in PIECES:
        # Opening the controls for an empty slot must not create a dirty draft.
        params = style.get("frameParts", {}).get(slot, {}).copy()
        for key, fallback in PART.items():
            if style.get("framePieces", {}).get(slot) and key not in ("x", "y"):
                fallback = style["frame" + key[0].upper() + key[1:]]
            value = params.get(key)
            if type(fallback) in (float, int):
                lo, hi = (.25, 8) if key == "scale" else (-64, 64)
                if type(value) not in (float, int) or not lo <= value <= hi:
                    params[key] = fallback
            elif type(value) != type(fallback) or key == "edge" and value not in ("tile", "stretch"):
                params[key] = fallback
        return params, lambda k: k
    return style, lambda k: slot + k[0].upper() + k[1:]


def prepare(lib, skins, style, slot, path=None, change=None):
    """Return a new style only after both the original and processed files exist."""
    result = deepcopy(style)
    (images, key), (sources, src) = locations(result, slot)
    opts, opt = options(result, slot)
    if change:
        opts.update(change)
    if slot in PIECES:
        result.setdefault("frameParts", {})[slot] = opts
    if path is None:
        name = sources.get(src) or images.get(key)
        if not name or name not in image_names(result):
            raise ValueError("没有可用的原图")
        path = skins / name
    raw = read_file(path)
    png, suffix, pixelated = process(lib, raw, opts.get(opt("removeBackground"), slot == "widget"),
                                      opts.get(opt("restorePixels"), True), slot == "widget")
    if slot == "frame":
        with Image.open(BytesIO(png)) as frame:
            result.update(slices(frame))

    def write(data, ext):
        with NamedTemporaryFile(dir=skins, suffix="." + ext, delete=False) as f:
            f.write(data)
            return Path(f.name).name

    if not change or not sources.get(src):
        sources[src] = write(raw, suffix)
    images[key] = write(png, "png")
    opts[opt("pixelated")] = pixelated
    return result
