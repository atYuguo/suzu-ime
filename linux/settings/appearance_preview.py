"""GTK preview shared by the editor and gallery. Only synthetic input is used."""
from controls import GLib, Gtk
from gi.repository import Gdk, Graphene, Gsk
from render import Renderer


def sample(front, count=5, selected=0):
    preedit = "" if front.get("ClientPreedit", True) else "shan he"
    words = ("山河", "山和", "山核", "善和", "山荷", "山鹤", "扇盒", "山", "善")
    candidates = [dict(label=str(i + 1), text=word, comment="shān hé ❖" if i == 0 and front.get("Comments", True)
                       else "") for i, word in enumerate(words[:count])]
    return dict(preedit=preedit, caret=len(preedit.encode()), candidates=candidates, highlighted=selected % count,
                previous=False, next=True, horizontal=front.get("Horizontal", True),
                ai="本地 AI" if front.get("Badge", True) and front.get("LocalAI", True) else "", hover=-1)


class PanelPicture(Gtk.Widget):
    """Display a device-pixel texture at its intended logical dimensions."""
    texture = None
    density = 1

    def update(self, texture, density):
        self.texture = texture
        self.density = density
        self.queue_draw()

    def placement(self):
        width, height = self.get_width(), self.get_height()
        w, h = self.texture.get_width(), self.texture.get_height()
        ratio = min(1 / self.density, width / w, height / h)
        # A centered texture can start halfway through a device pixel.
        # Round in surface coordinates so the text and the drag target agree.
        ok, pos = self.compute_point(self.get_native(), Graphene.Point().init(0, 0))

        def align(offset, origin):
            return round((offset + origin) * self.density) / self.density - origin

        return (align((width - w * ratio) / 2, pos.x if ok else 0),
                align((height - h * ratio) / 2, pos.y if ok else 0), ratio)

    def do_snapshot(self, snapshot):
        if not self.texture:
            return
        x, y, r = self.placement()
        rect = Graphene.Rect().init(x, y, self.texture.get_width() * r, self.texture.get_height() * r)
        sampling = Gsk.ScalingFilter.NEAREST if r == 1 / self.density else Gsk.ScalingFilter.LINEAR
        snapshot.append_scaled_texture(self.texture, sampling, rect)


class Preview(Gtk.Overlay):
    """Render at natural size, shrinking oversized panels to fit the available space."""
    def __init__(self, style, skins, *, height=136, animate=True):
        super().__init__(height_request=height, hexpand=True, overflow=Gtk.Overflow.HIDDEN, css_classes=["card"])
        self.picture = PanelPicture(accessible_role=Gtk.AccessibleRole.IMG)
        self.picture.update_property([Gtk.AccessibleProperty.LABEL], ["候选窗预览 · 山河"])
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
        self.connect("map", self.mapped)
        self.connect("unmap", self.unmapped)

    def mapped(self, *_):
        self.surface = self.get_native().get_surface()
        self.scale_id = self.surface.connect("notify::scale", lambda *_: self.refresh())
        self.refresh()

    def unmapped(self, *_):
        self.surface.disconnect(self.scale_id)
        self.surface = None
        self.stop()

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
            density = min(3, max(1, self.surface.get_scale()))
            result = self.renderer.render(self.state, elapsed_ms=elapsed, scale=density,
                                          max_width=round(900 * density))
            image = result["image"]
            self.bounds = result.get("widget")
            data = GLib.Bytes.new(image.tobytes())
            self.picture.update(Gdk.MemoryTexture.new(
                image.width, image.height, Gdk.MemoryFormat.R8G8B8A8, data, image.width * 4), density)
            self.error.set_text("")
            if self.animation and result["delay"]:
                self.timer = GLib.timeout_add(max(33, result["delay"]), self.draw_panel)
            else:
                self.renderer = None
        except (OSError, ValueError, RuntimeError, GLib.Error) as exc:
            self.picture.update(None, 1)
            self.error.set_text("无法预览 · " + str(exc))
        return GLib.SOURCE_REMOVE

    def widget_scale(self, x, y):
        if not self.bounds or not self.picture.texture:
            return None
        ox, oy, ratio = self.picture.placement()
        if not ratio:
            return None
        left, top, width, height = self.bounds
        px, py = (x - ox) / ratio, (y - oy) / ratio
        if left <= px < left + width and top <= py < top + height:
            return ratio * self.picture.density
        return None


def preview(style, skins, *, height=136, animate=True):
    return Preview(style, skins, height=height, animate=animate)
