"""GTK preview shared by the editor and gallery. Only synthetic input is used."""
from controls import GLib, Gtk
from gi.repository import Gdk
from render import Renderer


def sample(front, count=5, selected=0):
    preedit = "" if front.get("ClientPreedit", True) else "shan he"
    words = ("山河", "山和", "山核", "善和", "山荷", "山鹤", "扇盒", "山", "善")
    candidates = [dict(label=str(i + 1), text=word, comment="shān hé ❖" if i == 0 and front.get("Comments", True)
                       else "") for i, word in enumerate(words[:count])]
    return dict(preedit=preedit, caret=len(preedit.encode()), candidates=candidates, highlighted=selected % count,
                previous=False, next=True, horizontal=front.get("Horizontal", True),
                ai="本地 AI" if front.get("Badge", True) and front.get("LocalAI", True) else "", hover=-1)


class Preview(Gtk.Overlay):
    """Render at natural size, shrinking oversized panels to fit the available space."""
    def __init__(self, style, skins, *, height=136, animate=True):
        super().__init__(height_request=height, hexpand=True, overflow=Gtk.Overflow.HIDDEN, css_classes=["card"])
        self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.SCALE_DOWN, can_shrink=True,
                                   alternative_text="候选窗预览 · 山河")
        self.error = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
        self.add_overlay(self.picture)
        self.add_overlay(self.error)
        self.css = Gtk.CssProvider()
        self.get_style_context().add_provider(self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.backdrop(0)
        self.timer = 0
        self.animation = animate
        self.state = sample({})
        self.style, self.skins = style, skins
        self.renderer = None
        self.bounds = None
        self.connect("map", lambda *_: self.refresh())
        self.connect("unmap", self.stop)

    def backdrop(self, index):
        bg = ("@window_bg_color", "#F3F5FA", "#232635")[index]
        self.css.load_from_string(f"""
            * {{
                background-color: {bg};
                background-image: radial-gradient(ellipse at 15% 20%, alpha(#E2A089, .32), transparent 74%),
                                  radial-gradient(ellipse at 90% 90%, alpha(#7EACE8, .37), transparent 70%);
            }}
        """)

    def stop(self, *_):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        self.renderer = None

    def refresh(self, style=None, state=None):
        self.stop()
        if style is not None:
            self.style = style
        if state is not None:
            self.state = state
        if self.get_mapped():
            self.timer = GLib.idle_add(self.draw_panel)

    def draw_panel(self):
        self.timer = 0
        try:
            if self.renderer is None:
                self.renderer = Renderer(self.style, self.skins)
                self.start = GLib.get_monotonic_time()
            elapsed = (GLib.get_monotonic_time() - self.start) // 1000
            result = self.renderer.render(self.state, elapsed_ms=elapsed, scale=1.0, max_width=900)
            image = result["image"]
            self.bounds = result.get("widget")
            data = GLib.Bytes.new(image.tobytes())
            self.picture.set_paintable(Gdk.MemoryTexture.new(
                image.width, image.height, Gdk.MemoryFormat.R8G8B8A8, data, image.width * 4))
            self.error.set_text("")
            if self.animation and result["delay"]:
                self.timer = GLib.timeout_add(max(33, result["delay"]), self.draw_panel)
            else:
                self.renderer = None
        except (OSError, ValueError, RuntimeError, GLib.Error) as exc:
            self.picture.set_paintable(None)
            self.error.set_text("无法预览 · " + str(exc))
        return GLib.SOURCE_REMOVE

    def widget_scale(self, x, y):
        image = self.picture.get_paintable()
        if not self.bounds or not image:
            return None
        w, h = image.get_width(), image.get_height()
        scale = min(1, self.get_width() / w, self.get_height() / h)
        left, top, width, height = self.bounds
        px = (x - (self.get_width() - w * scale) / 2) / scale
        py = (y - (self.get_height() - h * scale) / 2) / scale
        return scale if left <= px < left + width and top <= py < top + height else None


def preview(style, skins, *, height=136, animate=True):
    return Preview(style, skins, height=height, animate=animate)
