"""Offline candidate panel checks. Run with python3 -I linux/tests/test_render.py."""
from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
import zipfile

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "linux/settings"))
from render import Renderer, normalize


STATE = dict(preedit="山 hé", caret=3, highlighted=0, previous=False, next=True,
             horizontal=True, ai="本地 AI", candidates=[
                 dict(text="山河", label="1", comment="shān ❖ ◇"),
                 dict(text="山和", label="2", comment="◈"),
                 dict(text="山核", label="3", comment="◇"),
                 dict(text="善和"), dict(text="山荷")])
PLAIN = dict(shadowMode="none", cornerRadius=0, itemHeight=24, panelPaddingY=0)


class Panel(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name)
        self.skins = self.path / "skins"
        self.skins.mkdir()

    def renderer(self, **style):
        return Renderer({**PLAIN, **style}, self.skins)

    def check_geometry(self, result, limit):
        image = result["image"]
        self.assertEqual(image.mode, "RGBA")
        self.assertLessEqual(image.width, limit)
        self.assertLessEqual(image.width * image.height, 4 * 1024 * 1024)
        l, t, w, h = result["anchor"]
        self.assertTrue(0 <= l < l + w <= image.width and 0 <= t < t + h <= image.height)
        for i, (x, y, a, b, index) in enumerate(result["hits"]):
            self.assertTrue(l <= x < x + a <= l + w and t <= y < y + b <= t + h)
            for u, v, c, d, other in result["hits"][:i]:
                self.assertTrue(u + c <= x or x + a <= u or v + d <= y or y + b <= v,
                                f"Overlapping actions {index} and {other}")

    def test_layout_and_hits(self):
        r = Renderer({}, self.skins)
        for limit, scale, horizontal in [(900, 1, True), (240, 1.5, True), (240, 1, False),
                                         (70, 2, True), (1, .5, False)]:
            with self.subTest(width=limit):
                result = r.render(dict(STATE, horizontal=horizontal), max_width=limit, scale=scale)
                self.check_geometry(result, limit)
                self.assertEqual([hit[-1] for hit in result["hits"] if hit[-1] >= 0], list(range(5)))
                self.assertEqual(result["delay"], 0)
        normal = r.render(STATE)
        self.assertEqual([hit[-1] for hit in normal["hits"]], [0, 1, 2, 3, 4, -2])
        vertical = r.render(dict(STATE, horizontal=False, previous=True))
        self.assertGreater(vertical["anchor"][3], normal["anchor"][3])
        self.assertEqual([hit[-1] for hit in vertical["hits"]][-2:], [-1, -2])
        self.assertEqual(len(self.renderer(showPagination=False).render(STATE)["hits"]), 5)
        hovered = r.render(dict(STATE, hover=2))
        self.assertEqual(hovered["hits"], normal["hits"])
        self.assertNotEqual(hovered["image"], normal["image"])
        self.assertEqual(r.render(STATE)["image"], normal["image"])

    def test_preedit_and_badges(self):
        r = self.renderer()
        after = r.render(STATE)
        self.assertNotEqual(after["image"], r.render(dict(STATE, caret=0))["image"])
        self.assertEqual(r.render(dict(STATE, caret=2))["image"], r.render(dict(STATE, caret=0))["image"])
        no_text = self.renderer(showCommentText=False)
        no_marks = self.renderer(showModelBadge=False)
        def width(renderer, comment):
            return renderer.render(dict(candidates=[dict(text="词", comment=comment)]))["hits"][0][2]
        self.assertEqual(width(no_marks, "cí"), width(no_marks, "cí ❖ ◇\ufe0e"))
        self.assertEqual(width(no_text, "cí ❖ ◇"), width(no_text, "◇"))
        self.assertGreater(width(r, "cí ◇"), width(no_text, "cí ◇"))
        self.assertGreater(width(self.renderer(badgeScale=2), "◇"), width(r, "◇"))
        self.assertNotEqual(after["image"], self.renderer(showAiBadge=False).render(STATE)["image"])
        self.assertNotEqual(after["image"], self.renderer(highlightFontWeight=900).render(STATE)["image"])
        self.assertNotEqual(after["image"], self.renderer(showPreedit=False).render(STATE)["image"])

    def test_panel_composition(self):
        panel = self.renderer(panelBackgroundHex="#0000FF80", borderPerSide=True,
                              borderTop=2, borderLeft=3, borderColorHex="#FF0000").render({})["image"]
        self.assertEqual(panel.getpixel((2, 4)), (255, 0, 0, 255))
        self.assertEqual(panel.getpixel((20, 1)), (255, 0, 0, 255))
        self.assertEqual(panel.getpixel((20, 2)), (0, 0, 255, 128))
        thin = self.renderer(borderWidth=.5, borderColorHex="#000000").render({})["image"]
        self.assertTrue(0 < thin.getpixel((20, 0))[0] < 255)
        rounded = self.renderer(cornerRadius=9).render({})["image"]
        self.assertEqual(rounded.getpixel((0, 0))[3], 0)
        custom = self.renderer(shadowMode="custom", shadowOffsetX=4, shadowOffsetY=-2, shadowSpread=2)
        shadow = custom.render({})
        self.assertGreater(shadow["anchor"][1], shadow["anchor"][0])
        self.assertGreater(shadow["image"].width, panel.width)
        self.assertNotEqual(self.renderer(highlightShadow=True).render(STATE)["image"],
                            self.renderer().render(STATE)["image"])

    def test_background_modes_and_clock(self):
        tile = Image.new("RGBA", (2, 1), "red")
        tile.putpixel((1, 0), (0, 0, 255, 255))
        tile.save(self.skins / "art.png")
        style = dict(backgroundImage="art.png", backgroundPixelated=True)
        def row(**options):
            image = self.renderer(**style, **options).render({})["image"]
            return [image.getpixel((x, 12))[:3] for x in (0, 1, 30, 59)]
        red, blue, white = (255, 0, 0), (0, 0, 255), (255, 255, 255)
        self.assertEqual(row(backgroundFit="tile"), [red, blue, red, blue])
        self.assertEqual(row(backgroundFit="fill"), [red, red, blue, blue])
        self.assertEqual(row(backgroundFit="fit"), [white, white, blue, white])
        self.assertEqual(row(backgroundAlign=1), [white, white, red, blue])
        self.assertEqual(row(backgroundRepeat=True), [red, red, blue, red])
        self.assertEqual(row(backgroundMaskOpacity=.5)[0], (127, 0, 0))
        r = self.renderer(**style, backgroundScroll=True, backgroundScrollSpeed=10)
        self.assertEqual(r.render({}, 0)["delay"], 100)
        self.assertEqual(r.render({}, 25)["delay"], 75)
        self.assertNotEqual(r.render({}, 0)["image"], r.render({}, 2400)["image"])
        self.assertEqual(r.render({}, 0)["image"], r.render({}, 4800)["image"])

    def test_frame_slicing_and_parts(self):
        image = Image.new("RGBA", (3, 3))
        image.putdata([(i, 10, 20, 255) for i in range(9)])
        image.save(self.skins / "frame.png")
        r = self.renderer(frameImage="frame.png", frameSliceLeft=1, frameSliceTop=1,
                          frameSliceBottom=1, frameSliceRight=1, frameScale=2)
        result = r.render({})
        self.assertEqual(result["anchor"], [2, 2, 60, 24])
        image = result["image"]
        values = [image.getpixel((x, y))[0] for y in (0, 13, 27) for x in (0, 30, 63)]
        self.assertEqual(values, [0, 1, 2, 3, 255, 5, 6, 7, 8])
        r = self.renderer(frameMode="pieces", framePieces={"top": "frame.png"},
                          frameParts={"top": dict(x=2, y=3, scale=1, edge="tile", pixelated=True)})
        result = r.render({})
        self.assertEqual(result["anchor"], [0, 6, 60, 24])
        self.assertEqual(result["image"].getpixel((2, 0))[0], 0)
        self.assertEqual(result["image"].getpixel((61, 0))[0], 2)

    def test_widgets(self):
        for suffix in ("gif", "png"):
            with self.subTest(suffix=suffix):
                name = "widget." + suffix
                a = Image.new("RGB", (2, 2), "red")
                b = Image.new("RGB", (2, 2), "green")
                a.putpixel((0, 0), (0, 0, 255))
                a.save(self.skins / name, save_all=True, append_images=[b], duration=[80, 160], loop=0)
                r = self.renderer(widgetImage=name, widgetPixelated=True, widgetSize=20, widgetFlipped=True,
                                  widgetAnchor=1, widgetX=-4, widgetY=2)
                first = r.render(STATE, 0)
                x, y, w, h = first["widget"]
                self.assertEqual([x, y, w, h], [first["image"].width - 24, 0, 20, 20])
                self.assertEqual(first["anchor"][1], 22)
                self.assertEqual(first["image"].getpixel((x + w - 1, y))[:3], (0, 0, 255))
                self.assertEqual(r.render(STATE, 20)["delay"], 60)
                self.assertEqual(r.render(STATE, 80)["delay"], 160)
                self.assertNotEqual(first["image"], r.render(STATE, 80)["image"])
                self.assertEqual(first["image"], r.render(STATE, 240)["image"])
                self.assertIsNone(r.render({})["widget"])

    def test_local_files_and_bounds(self):
        Image.new("RGB", (1, 1), "red").save(self.path / "outside.png")
        (self.skins / "redirect.png").symlink_to(self.path / "outside.png")
        (self.skins / "broken.png").write_bytes(b"broken")
        os.mkfifo(self.skins / "pipe.png")
        Image.new("RGB", (4097, 1), "red").save(self.skins / "wide.png")
        base = self.renderer().render({})["image"]
        for name in ("../outside.png", str(self.path / "outside.png"), "redirect.png",
                     "broken.png", "pipe.png", "wide.png", ".hidden", "file:///tmp/not-used", []):
            self.assertEqual(self.renderer(backgroundImage=name).render({})["image"], base)
        clean = normalize(dict(fontSize=1e9, frameScale=None, badgeScale=float("nan"),
                               borderTop=[], panelBackgroundHex="invalid", shadowMode="url"))
        self.assertEqual((clean["fontSize"], clean["frameScale"], clean["badgeScale"]), (28, 2, 1))
        self.assertEqual((clean["borderTop"], clean["panelBackgroundHex"], clean["shadowMode"]),
                         (0, "#FFFFFF", "system"))
        r = self.renderer(fontSize=28, itemHeight=44, itemSpacing=16)
        result = r.render(dict(STATE, candidates=[dict(text="长" * 1024)] * 20), scale=3, max_width=3000)
        self.assertEqual(len(result["hits"]), 17)
        self.check_geometry(result, 3000)

    def test_bundled_themes(self):
        archives = [ROOT / "assets/default-theme/cream-studio.zip",
                    *(ROOT / "macos/SuzuSettings/Resources").glob("*.zip")]
        self.assertGreaterEqual(len(archives), 4)
        for path in archives:
            with self.subTest(theme=path.stem), zipfile.ZipFile(path) as archive:
                style = json.loads(archive.read("appearance.json"))
                for name in [style["widgetImage"], style["backgroundImage"], *style["framePieces"].values()]:
                    (self.skins / Path(name).name).write_bytes(archive.read("skins/" + name))
                r = Renderer(style, self.skins)
                first = r.render(STATE)
                self.check_geometry(first, 900)
                self.assertIn(first["delay"], range(1, 201))
                self.assertEqual(first["widget"][3], style["widgetSize"])
                later = r.render(STATE, 600)
                self.assertEqual(first["hits"], later["hits"])
                self.assertNotEqual(first["image"], later["image"])
                plain = Renderer(dict(style, decorationsEnabled=False), self.skins).render(STATE)
                self.assertIsNone(plain["widget"])
                self.assertEqual(plain["delay"], 0)
                self.assertEqual(first["anchor"][2:], plain["anchor"][2:])


if __name__ == "__main__":
    unittest.main()
