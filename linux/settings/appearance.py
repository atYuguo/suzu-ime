"""Live previews and local themes for the native Fcitx Classic UI."""
import json
import re

from backend import atomic, encode
from gallery import Gallery
from controls import CLASSIC, GLib, Gtk, box, button, get_config, label, patch_config, row, spin
from gi.repository import Gdk, Pango

# background, text, selection, selected text
PALETTES = {
    "霁青": ["#ecf3ff", "#192c54", "#325ed0", "#ffffff"],
    "松烟": ["#1b2529", "#d4eae4", "#88dec8", "#12271f"],
    "暮樱": ["#fff0f2", "#492233", "#a44065", "#ffffff"],
    "竹月": ["#edf6e8", "#14342c", "#276351", "#ffffff"],
    "星夜": ["#24213b", "#eeeaff", "#c6b4fa", "#241648"],
    "琥珀": ["#fff7df", "#442510", "#874815", "#fffdf6"],
}


def theme(colors, padding):
    bg, text, accent, selected = colors
    return f"""[Metadata]
Name=Suzu
Version=1
Author=Suzu
ScaleWithDPI=True

[InputPanel]
NormalColor={text}
HighlightColor={selected}
HighlightBackgroundColor={accent}
HighlightCandidateColor={selected}

[InputPanel/Background]
Color={bg}
BorderColor={accent}
BorderWidth=1

[InputPanel/Highlight]
Color={accent}

[InputPanel/TextMargin]
Left={padding}
Right={padding}
Top={padding}
Bottom={padding}

[InputPanel/ContentMargin]
Left=4
Right=4
Top=4
Bottom=4
"""


def preview(colors, padding=8):
    bg, fg, accent, selected = colors
    card = box(True, 8)
    card.set_margin_bottom(8)
    card.append(label("shān   hé", "caption"))
    line = box(spacing=12)
    line.append(label("1  山河", "heading"))
    line.append(label("2  山和     3  善和", "body"))
    card.append(line)
    for widget, css in ((card, f"background: {bg}; color: {fg}; padding: 18px; border-radius: 14px;"),
                        (line.get_first_child(), f"background: {accent}; color: {selected}; "
                         f"padding: {padding}px; border-radius: 7px;")):
        style = Gtk.CssProvider()
        style.load_from_string("* { " + css + " }")
        widget.get_style_context().add_provider(style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    return card


class Appearance(Gallery):
    def appearance_page(self):
        g = self.group("Suzu 候选窗", "布局提示由桌面输入法面板实现。")
        self.frontend(g, "Horizontal", "横排候选", "关闭后优先纵向排列")
        self.frontend(g, "ClientPreedit", "在应用中显示输入码", "关闭后在候选窗内显示")
        self.frontend(g, "Comments", "拼音注释")
        self.frontend(g, "Badge", "显示 AI 状态")
        file = self.b.data / "suzu_linux.yaml"
        found = re.search(r"menu/page_size: ([1-9])", file.read_text()) if file.exists() else None

        def change(v):
            atomic(file, f"patch:\n  menu/page_size: {int(v)}\n")
            self.redeploy()
        spin(g, "每页候选数", int(found[1]) if found else 5, 3, 9, 1, "修改后自动部署",
             lambda v: self.guard(lambda: change(v), True))
        self.fields_for_page()

        g = self.group("经典界面配色", "下方选项作用于所有使用 Fcitx 经典界面的输入法。GNOME 自绘面板可能忽略配色和字体。")
        try:
            current = get_config(CLASSIC)
        except GLib.Error:
            current = {}
        style = self.b.data / "theme.json"
        prefs = json.loads(style.read_text()) if style.exists() else {}
        colors = prefs.get("colors", PALETTES["霁青"]).copy()
        if len(colors) != 4 or not all(re.fullmatch("#[a-fA-F0-9]{6}", c) for c in colors):
            raise ValueError("本机调色板格式错误")
        holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        g.add(holder)

        def refresh(*_):
            if holder.get_first_child():
                holder.remove(holder.get_first_child())
            holder.append(preview(colors, int(padding.get_value())))

        def set_color(w, _, index):
            color = w.get_rgba()
            colors[index] = "#" + "".join(f"{round(x*255):02x}" for x in (color.red, color.green, color.blue))
            refresh()
        for i, name in enumerate(["面板背景", "候选文字", "高亮背景", "高亮文字"]):
            color = Gdk.RGBA()
            color.parse(colors[i])
            chooser = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False),
                                            rgba=color, valign=Gtk.Align.CENTER)
            chooser.connect("notify::rgba", set_color, i)
            row(g, name, "", chooser)
        padding = spin(g, "文字间距", prefs.get("padding", 6), 2, 16, 1)
        padding.connect("notify::value", refresh)
        refresh()
        font = Gtk.FontDialogButton(dialog=Gtk.FontDialog(), valign=Gtk.Align.CENTER,
                                    font_desc=Pango.FontDescription.from_string(current.get("Font", "Sans 11")))
        row(g, "候选字体", "", font)
        row(g, "主题设置", "", button("浏览画廊", lambda: self.show_page("gallery")),
            button("应用到经典界面", lambda: self.apply_theme(colors, int(padding.get_value()),
                   font.get_font_desc().to_string()), "suggested-action"))

    def apply_theme(self, colors, padding=6, font=None):
        def apply():
            conf = get_config(CLASSIC)
            root = self.b.data.parent / "fcitx5/themes/suzu-local"
            root.mkdir(parents=True, exist_ok=True)
            original = self.b.data / "original-theme.json"
            if not original.exists():
                atomic(original, encode({k: conf[k] for k in ("Theme", "DarkTheme", "Font", "UseAccentColor")}))
            atomic(root / "theme.conf", theme(colors, padding))
            atomic(self.b.data / "theme.json", encode(dict(colors=colors, padding=padding)))
            patch_config(dict(Theme="suzu-local", DarkTheme="suzu-local", Font=font or conf["Font"],
                              UseAccentColor=False), CLASSIC)
            self.toast("已应用到 Fcitx 经典界面")
        self.ask("应用到 Fcitx 经典界面？", "会改变其他使用经典界面的输入法外观。原主题可在方寸画廊中恢复。", "应用", apply)

    def gallery_page(self):
        g = self.group("本机画廊", "以下配色使用本机 Fcitx 主题格式。你也可以在「方寸绘境」微调颜色和间距。")
        original = self.b.data / "original-theme.json"
        def restore():
            raw = json.loads(original.read_text())
            patch_config({k: raw[k] for k in ("Theme", "DarkTheme", "Font", "UseAccentColor")}, CLASSIC)
            self.toast("已恢复原主题")
        if original.exists():
            row(g, "使用 Suzu 主题之前的外观", "", button("恢复", lambda: self.guard(restore)))
        grid = Gtk.FlowBox(min_children_per_line=1, max_children_per_line=2, homogeneous=True,
                           selection_mode=Gtk.SelectionMode.NONE, column_spacing=14, row_spacing=14)
        choices = list(PALETTES.items())
        for path in (self.b.data / "palettes").glob("*.json"):
            saved = json.loads(path.read_text())
            colors = saved["colors"]
            if len(colors) == 4 and all(re.fullmatch("#[a-fA-F0-9]{6}", c) for c in colors):
                choices.append((saved["name"], colors))
        for name, colors in choices:
            item = box(True)
            item.append(preview(colors))
            line = box()
            title = label(name, "heading")
            title.set_hexpand(True)
            line.append(title)
            line.append(button("应用", lambda c=colors: self.apply_theme(c)))
            item.append(line)
            grid.append(item)
        g.add(grid)
        self.gallery_options()
