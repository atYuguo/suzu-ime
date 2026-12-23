"""Offline draft, image processing and preview tests. No GTK display required."""
import ctypes
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest

import gi
gi.disable_legacy_autoinit()  # Pure layout tests must never attach to the current Wayland session.

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "linux/settings"))
from appearance import Draft, complete, decorations
from appearance_images import PART, PIECES, options, prepare, slices
from appearance_preview import sample
from render import Renderer
from theme_store import load_active, read_theme, save_active, snapshot


LIB = ROOT / "tmp/linux-build/input-core/libsuzu_input_core.so"
WIN = ROOT / "windows/SuzuSettings.Tests/Resources/WinOctopet.zip"
CREAM = ROOT / "assets/default-theme/cream-studio.zip"


class AppearanceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data = Path(directory.name)

    def draft(self, path):
        read_theme(path, True).apply(self.data)
        draft = Draft(*load_active(self.data))
        self.addCleanup(draft.directory.cleanup)
        return draft

    def test_switching_styles_preserves_separate_preferences(self):
        style = complete({"fontSize": 19, "showModelBadge": False})
        decorations(style, True)
        self.assertEqual(style["fontSize"], 19)
        style.update(fontSize=23, shadowMode="none", widgetImage="a.png")
        decorations(style, False)
        self.assertEqual(style["fontSize"], 19)
        self.assertEqual(style["shadowMode"], "system")
        self.assertEqual(style["widgetImage"], "a.png")
        style["fontSize"] = 21
        decorations(style, True)
        self.assertEqual(style["fontSize"], 23)
        self.assertFalse(style["showModelBadge"])
        self.assertEqual(style["otherBasicStyle"]["fontSize"], 21)

    def test_draft_isolated_from_live_theme(self):
        d = self.draft(CREAM)
        name = d.style["widgetImage"]
        original = (d.skins / name).read_bytes()
        (d.skins / name).write_bytes(b"draft")
        self.assertEqual((d.source / name).read_bytes(), original)
        d.style["widgetImage"] = ""
        d.prune()
        self.assertTrue((d.skins / name).is_file())  # cancel can still restore it
        self.assertEqual(d.original["widgetImage"], name)
        self.assertEqual(load_active(self.data)[0]["widgetImage"], name)
        with self.assertRaises(ValueError):
            Draft(dict(d.style, widgetSource="../a.png"), d.source)
        path = self.data / "link"
        path.symlink_to(d.source)
        with self.assertRaises(ValueError):
            Draft(d.original, path)

    def test_piece_controls_are_lazy(self):
        d = self.draft(WIN)
        for piece in PIECES:
            settings, _ = options(d.style, piece)
            if piece == "top":
                self.assertEqual(settings["y"], -2.5)
            else:
                self.assertEqual(settings, PART)
        self.assertEqual(d.style, d.original)

    def test_preview_does_not_use_actual_input(self):
        state = sample(dict(Comments=False, Badge=False, Horizontal=False, ClientPreedit=False), 7, 8)
        self.assertFalse(any(c["comment"] for c in state["candidates"]))
        self.assertEqual(state["ai"], "")
        self.assertFalse(state["horizontal"])
        self.assertEqual(state["highlighted"], 1)
        self.assertEqual(state["caret"], len(state["preedit"].encode()))
        d = self.draft(WIN)
        result = Renderer(d.style, d.skins).render(state)
        self.assertTrue(result["widget"])
        self.assertGreater(result["delay"], 0)
        self.assertEqual(result["image"].mode, "RGBA")

    def test_independent_annotations(self):
        state = sample({})
        pictures = set()
        for texts in (False, True):
            for badges in (False, True):
                style = complete(dict(showCommentText=texts, showModelBadge=badges))
                frame = Renderer(style, self.data).render(state)
                pictures.add(frame["image"].tobytes())
        self.assertEqual(len(pictures), 4)

    def test_nine_slice(self):
        image = Image.new("RGBA", (24, 24))
        ImageDraw.Draw(image).rectangle((0, 0, 23, 23), outline="red", width=3)
        self.assertEqual(slices(image), dict(frameSliceTop=3, frameSliceBottom=3, frameSliceLeft=3,
                                             frameSliceRight=3))
        self.assertEqual(sum(slices(Image.new("RGBA", (1, 1))).values()), 0)

    def test_bad_image_is_rejected_before_processing(self):
        d = self.draft(CREAM)
        source = self.data / "bad.png"
        source.write_bytes(b"not an image")
        with self.assertRaises(ValueError):
            prepare(None, d.skins, d.style, "widget", source)
        link = self.data / "link.png"
        link.symlink_to(d.skins / d.style["widgetImage"])
        with self.assertRaises(OSError):
            prepare(None, d.skins, d.style, "widget", link)
        self.assertEqual(d.style, d.original)

    def test_native_processing_and_roundtrip(self):
        if not LIB.is_file():
            self.skipTest("Pass the built libsuzu_input_core.so as an argument")
        lib = ctypes.CDLL(str(LIB))
        d = self.draft(WIN)
        source = d.skins / d.style["widgetSource"]
        reference = d.skins / d.style["widgetImage"]
        d.style = prepare(lib, d.skins, d.style, "widget", source)
        self.assertTrue(d.style["widgetPixelated"])
        self.assertEqual((d.skins / d.style["widgetSource"]).read_bytes(), source.read_bytes())
        with Image.open(reference) as original, Image.open(d.skins / d.style["widgetImage"]) as image:
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.n_frames, original.n_frames)
            self.assertGreater(image.n_frames, 1)
            for index in range(image.n_frames):
                image.seek(index)
                original.seek(index)
                self.assertEqual(image.info["duration"], original.info["duration"])
                self.assertEqual(image.convert("RGBA").tobytes(), original.convert("RGBA").tobytes())
        d.style = prepare(lib, d.skins, d.style, "widget", change={"widgetRestorePixels": False})
        self.assertFalse(d.style["widgetPixelated"])
        frame = self.data / "edge.png"
        image = Image.new("RGBA", (24, 24))
        ImageDraw.Draw(image).rectangle((0, 0, 23, 23), outline="red", width=3)
        image.save(frame)
        d.style = prepare(lib, d.skins, d.style, "frame", frame)
        self.assertEqual(d.style["frameSliceLeft"], 3)
        d.style["frameParts"]["top"]["removeBackground"] = False
        for piece in PIECES:
            d.style = prepare(lib, d.skins, d.style, piece, frame)
        self.assertEqual(set(d.style["framePieces"]), set(PIECES))
        d.prune()
        save_active(self.data, d.style, d.skins)
        style, skins = load_active(self.data)
        self.assertEqual(style, d.style)
        path = self.data / "theme.zip"
        snapshot(style, skins).export(path)
        edited = read_theme(path, True)
        self.assertEqual(edited.style["frameParts"], style["frameParts"])
        with Image.open(BytesIO(edited.images[style["widgetImage"]])) as animation:
            self.assertTrue(animation.is_animated)
        for fmt in ("JPEG", "BMP", "PNG", "WEBP"):
            still = self.data / ("still." + fmt)
            image.convert("RGB").save(still, fmt)
            result = prepare(lib, d.skins, dict(style, widgetRemoveBackground=False), "widget", still)
            with Image.open(d.skins / result["widgetImage"]) as processed:
                self.assertEqual(processed.n_frames, 1)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1].endswith(".so"):
        LIB = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
