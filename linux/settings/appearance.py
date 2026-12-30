"""方寸绘境. Keep live Fcitx preferences separate from the editable skin draft."""
from copy import deepcopy
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from appearance_images import PIECES, SIDES, locations, options, prepare
from appearance_preview import Preview, sample
from backend import atomic, encode
from controls import (Adw, CLASSIC, GLib, Gtk, box, button, combo, get_config,
                      patch_config, row, spin, toggle)
from gallery import Gallery
from gi.repository import Gdk, Pango
from render import DEFAULTS, normalize
from theme_store import LIMIT, image_names, load_active, read_file, save_active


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


class Appearance(Gallery):
    def appearance_page(self):
        g = self.group("候选窗", "此处的输入设置自动保存，切换外观时保持不变。")
        self.frontend(g, "CustomPanel", "Suzu 自绘候选窗", "扩展不可用时自动回退到 Fcitx 面板")
        self.extension_controls(g)
        switches = [
            self.frontend(g, "Horizontal", "横排候选", "关闭后优先纵向排列"),
            self.frontend(g, "ClientPreedit", "在应用中显示输入码", "关闭后在候选窗内显示"),
            self.frontend(g, "Comments", "拼音注释", "注释总开关，关闭后同时隐藏拼音文字和候选词旁的 AI 标志"),
            self.frontend(g, "Badge", "显示 AI 状态", "控制面板上的「本地 AI」和模型加载提示"),
        ]
        file = self.b.data / "suzu_linux.yaml"
        found = re.search(r"menu/page_size: ([3-9])", file.read_text()) if file.exists() else None

        def change(value):
            atomic(file, f"patch:\n  menu/page_size: {int(value)}\n")
            self.redeploy()
        size = spin(g, "每页候选数", int(found[1]) if found else 5, 3, 9, 1, "修改后自动部署",
                    lambda v: self.guard(lambda: change(v), True))
        editor = Editor(self, size)
        for switch in switches:
            switch.connect("notify::active", editor.refresh)
        size.connect("notify::value", editor.refresh)
        self.fields_for_page()
        g = self.group("Fcitx 经典界面", "可选。仅同步基础颜色、间距和字体，影响其他使用经典界面的输入法。")
        row(g, "将草稿配色用于经典界面", "", button("应用配色", editor.classic))
        original = self.b.data / "original-theme.json"

        def restore():
            raw = json.loads(read_file(original, 8192))
            patch_config({k: raw[k] for k in ("Theme", "DarkTheme", "Font", "UseAccentColor")}, CLASSIC)
            self.toast("已恢复原主题")
        if original.exists():
            row(g, "使用 Suzu 之前的经典界面", "", button("恢复", lambda: self.guard(restore)))

    def apply_theme(self, colors, padding=6, font=None):
        def apply():
            conf = get_config(CLASSIC)
            root = self.b.data.parent / "fcitx5/themes/suzu-local"
            if any(p.is_symlink() for p in (root, root.parent, root.parent.parent)):
                raise ValueError("经典主题目录不能是符号链接")
            root.mkdir(parents=True, exist_ok=True)
            original = self.b.data / "original-theme.json"
            if not original.exists():
                atomic(original, encode({k: conf[k] for k in ("Theme", "DarkTheme", "Font", "UseAccentColor")}))
            atomic(root / "theme.conf", theme(colors, padding))
            atomic(self.b.data / "theme.json", encode(dict(colors=colors, padding=padding)))
            patch_config(dict(Theme="suzu-local", DarkTheme="suzu-local", Font=font or conf["Font"],
                              UseAccentColor=False), CLASSIC)
            self.show_page("appearance")
            self.toast("已应用到 Fcitx 经典界面")
        self.ask("应用到 Fcitx 经典界面？", "会改变其他使用经典界面的输入法外观。可在本页恢复原主题。", "应用", apply)


BASIC = {k for k in DEFAULTS if k.startswith(("font", "label", "bold", "text", "panel", "highlight", "item",
                                              "comment", "corner", "shadow", "border", "badge"))}
BASIC.update(("showPagination", "aiBadgeColorHex"))
HEX = re.compile(r"#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?")
ANCHORS = {0: "左侧", .5: "居中", 1: "右侧"}
EDGES = {"tile": "平铺", "stretch": "拉伸"}
PRESETS = {
    "Suzu 默认": {},
    "微信键盘": dict(highlightBackgroundHex="#00B175", cornerRadius=5, itemHeight=24, itemSpacing=2,
                  panelPaddingX=4, panelPaddingY=2, showPagination=False),
    "浅色极简": dict(panelBackgroundHex="#FBFBFB", highlightBackgroundHex="#0A84FF", textColorHex="#1D1D1F",
                  labelColorHex="#86868B", commentColorHex="#86868B"),
    "深色极简": dict(panelBackgroundHex="#242528", highlightBackgroundHex="#00B175", textColorHex="#EAECEF",
                  labelColorHex="#9A9FA8", commentColorHex="#8E949E"),
}


def complete(style):
    result = deepcopy(style)
    result.update(normalize(result))
    result["suzuThemeVersion"] = 1
    return result


def basic(style):
    return {k: style[k] for k in BASIC}


def decorations(style, enabled):
    if enabled == style["decorationsEnabled"]:
        return
    current = basic(style)
    other = style.get("otherBasicStyle")
    if not isinstance(other, dict):
        other = current if enabled else {}
    style.update(basic(complete(other)), otherBasicStyle=current, decorationsEnabled=enabled)


class Draft:
    """A private, disposable working copy. Navigation preserves drafts until a theme is applied."""
    def __init__(self, style, source):
        if source.is_symlink():
            raise ValueError("图片目录不能是符号链接")
        names = image_names(style)
        self.source = source
        self.original = complete(style)
        self.style = deepcopy(self.original)
        self.directory = TemporaryDirectory(prefix="suzu-appearance-")
        self.skins = Path(self.directory.name)
        remaining = LIMIT
        for name in names:
            raw = read_file(source / name, remaining)
            remaining -= len(raw)
            (self.skins / name).write_bytes(raw)

    def prune(self):
        keep = image_names(self.original) | image_names(self.style)
        for path in self.skins.iterdir():
            if path.name not in keep:
                path.unlink()


class Editor:
    """Pinned preview and actions above independently scrollable preference pages."""
    def __init__(self, win, size):
        self.win = win
        self.size = size
        self.selection = 0
        self.piece = "topLeft"
        style, source = load_active(win.b.data)
        draft = getattr(win, "appearance_draft", None)
        if not draft or draft.source != source:
            draft = win.appearance_draft = Draft(style, source)
        self.draft = draft
        self.skins = draft.skins
        group = win.group("自绘候选注释", "打开「拼音注释」后，可分别选择要显示的内容。点击「应用」保存。")
        self.annotations = {}
        for key, title, note in (("showCommentText", "显示文字注释", "拼音和其他文字说明"),
                                 ("showModelBadge", "显示候选标志", "候选词旁的 ◇、◈ 和 ❖")):
            self.annotations[key] = toggle(group, title, self.style[key], lambda v, k=key: self.edit(k, v), note)
        self.preview = Preview(self.style, self.skins, height=154)
        self.preview.state = self.state()
        self.add_preview_tools()
        self.forms = [None, self.text, self.layout, self.shadows, self.background, self.widget, self.frame]
        self.tabs = Adw.ToggleGroup(homogeneous=True, can_shrink=True)
        for name in ("候选", "文字", "布局", "阴影", "背景", "挂件", "边框"):
            self.tabs.add(Adw.Toggle(label=name))
        self.tabs.connect("notify::active", lambda *_: self.rebuild())
        top = box(True, 10)
        top.set_margin_start(16)
        top.set_margin_end(16)
        top.set_margin_top(6)
        top.append(self.preview)
        top.append(self.actions())
        top.append(self.tabs)
        body = box(True, 0)
        body.append(Adw.Clamp(child=top, maximum_size=780))
        self.stack = Gtk.Stack(vexpand=True, vhomogeneous=False, hhomogeneous=False)
        body.append(self.stack)
        win.content.set_child(None)
        self.stack.add_child(win.page)
        self.form = Adw.Bin()
        self.stack.add_child(self.form)
        win.content.set_child(body)
        body.connect("notify::root", self.detached)
        self.refresh()

    @property
    def style(self):
        return self.draft.style

    def detached(self, widget, _):
        if not widget.get_root():
            # Break GTK signal-reference cycles and release the old render cache.
            self.preview.stop()
            self.draft = self.preview = self.stack = self.form = self.tabs = None
            self.apply = self.discard = self.decor = self.size = None
            self.annotations = None
            self.offsets = None

    def state(self):
        front = dict(self.win.front, LocalAI=True) if self.win.accuracy else self.win.front
        return sample(front, int(self.size.get_value()), self.selection)

    def refresh(self, *_):
        if not self.draft:
            return
        dirty = self.style != self.draft.original
        self.discard.set_sensitive(dirty)
        self.apply.set_sensitive(dirty)
        self.preview.refresh(self.style, self.state())

    def rebuild(self):
        if not self.draft:
            return
        self.refresh()
        index = self.tabs.get_active()
        if not index or index >= len(self.forms):
            self.stack.set_visible_child(self.win.page)
            return
        self.offsets = None
        page = Adw.PreferencesPage()
        self.forms[index](page)
        if index >= 4:
            page.set_sensitive(self.style["decorationsEnabled"])
        self.form.set_child(page)
        self.stack.set_visible_child(self.form)

    def replace(self, style):
        self.draft.style = style
        self.draft.prune()
        for key, control in self.annotations.items():
            control.set_active(style[key])
        self.decor.set_active(style["decorationsEnabled"])
        self.rebuild()

    def save(self):
        save_active(self.win.b.data, self.style, self.skins)
        self.draft.source = load_active(self.win.b.data)[1]
        self.draft.original = deepcopy(self.style)
        self.draft.prune()
        self.refresh()
        self.win.toast("已保存并应用候选窗外观")

    def classic(self):
        s = self.style
        colors = [s[k][:7] for k in ("panelBackgroundHex", "textColorHex", "highlightBackgroundHex",
                                      "highlightTextColorHex")]
        font = Pango.FontDescription()
        font.set_family(s["fontFamily"] or "Sans")
        font.set_size(round(.75 * s["fontSize"] * Pango.SCALE))
        self.win.apply_theme(colors, int(s["itemPaddingX"]), font.to_string())

    def actions(self):
        bar = box(spacing=6)
        self.decor = Gtk.Switch(active=self.style["decorationsEnabled"], valign=Gtk.Align.CENTER,
                                tooltip_text="关闭后隐藏背景、挂件和边框，并切换到单独保存的基础样式")

        def switch(widget, _):
            decorations(self.style, widget.get_active())
            self.rebuild()
        self.decor.connect("notify::active", switch)
        bar.append(Gtk.Label(label="个性装饰", css_classes=["caption-heading"]))
        bar.append(self.decor)
        bar.append(Gtk.Box(hexpand=True))
        bar.append(button("打开方寸画廊", lambda: self.win.show_page("gallery"), "flat", "view-grid-symbolic"))
        pop = Gtk.Popover()
        items = box(True, 2)
        pop.set_child(items)

        def item(title, callback):
            def run():
                pop.popdown()
                self.win.guard(callback)
            items.append(button(title, run, "flat"))
        item("保存到本机画廊…", lambda: self.win.save_to_gallery(self.style, self.skins))
        item("导出外观 ZIP…", lambda: self.win.export_theme(self.style, self.skins))
        items.append(Gtk.Separator())
        item("恢复默认外观", lambda: self.win.ask("重置外观草稿？", "恢复默认颜色、字体、尺寸并移除装饰。"
             "点击「应用」前仍可取消。", "重置", lambda: self.replace(complete({}))))
        bar.append(Gtk.MenuButton(icon_name="view-more-symbolic", tooltip_text="画廊、导出和重置", popover=pop))
        self.discard = button("取消", lambda: self.replace(deepcopy(self.draft.original)))
        self.discard.set_tooltip_text("撤销尚未应用的外观修改")
        self.apply = button("应用", lambda: self.win.guard(self.save), "suggested-action")
        self.apply.set_tooltip_text("保存并应用候选窗外观")
        bar.append(self.discard)
        bar.append(self.apply)
        return bar

    def add_preview_tools(self):
        tools = box(spacing=0)
        tools.set_halign(Gtk.Align.END)
        tools.set_valign(Gtk.Align.START)

        def pause():
            self.preview.animation = not self.preview.animation
            icon = "pause" if self.preview.animation else "start"
            play.set_icon_name(f"media-playback-{icon}-symbolic")
            play.set_tooltip_text("暂停预览" if self.preview.animation else "播放预览")
            if self.preview.animation:
                self.refresh()
            else:
                self.preview.stop()

        def advance():
            self.selection += 1
            self.refresh()
        play = button("暂停预览", pause, "flat", "media-playback-pause-symbolic")
        tools.append(play)
        tools.append(button("切换高亮词", advance, "flat", "go-next-symbolic"))
        palette = Gtk.DropDown.new_from_strings(["系统", "浅色", "深色"])
        palette.add_css_class("flat")
        palette.set_tooltip_text("预览底色")
        palette.connect("notify::selected", lambda w, _: self.preview.backdrop(w.get_selected()))
        tools.append(palette)
        self.preview.add_overlay(tools)

        def start(gesture, x, y):
            scale = self.preview.widget_scale(x, y)
            if not scale:
                gesture.set_state(Gtk.EventSequenceState.DENIED)
                return
            self.drag = (scale, self.style["widgetX"], self.style["widgetY"])

        def move(_, dx, dy):
            scale, x, y = self.drag
            self.style.update(widgetX=max(-600, min(600, round(x + dx / scale, 1))),
                              widgetY=max(-160, min(160, round(y - dy / scale, 1))))
            if getattr(self, "offsets", None):
                for control, key in zip(self.offsets, ("widgetX", "widgetY")):
                    control.set_value(self.style[key])
            self.refresh()
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", start)
        drag.connect("drag-update", move)
        self.preview.add_controller(drag)

    @staticmethod
    def group(page, name, desc=""):
        g = Adw.PreferencesGroup(title=name, description=desc)
        page.add(g)
        return g

    def edit(self, key, value, target=None):
        obj = self.style if target is None else target
        obj[key] = value
        if obj is not self.style:
            self.style["frameParts"][self.piece] = obj
        self.refresh()

    def number(self, group, name, key, lo, hi, step=1, note="", target=None):
        obj = self.style if target is None else target
        return spin(group, name, obj[key], lo, hi, step, note, lambda v: self.edit(key, v, obj))

    def flag(self, group, name, key, note="", target=None):
        obj = self.style if target is None else target
        return toggle(group, name, obj[key], lambda value: self.edit(key, value, obj), note)

    def choice(self, group, name, key, items, target=None):
        obj = self.style if target is None else target
        keys = list(items)
        return combo(group, name, list(items.values()), keys.index(obj[key]),
                     lambda index: self.edit(key, keys[index], obj))

    def color(self, group, name, key):
        def parse(text):
            color = Gdk.RGBA()
            color.parse(text)
            return color

        value = self.style[key]
        entry = Gtk.Entry(text=value, placeholder_text="自动", width_chars=10, max_width_chars=10,
                          max_length=9, valign=Gtk.Align.CENTER, css_classes=["monospace"])
        picker = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=True), valign=Gtk.Align.CENTER,
                                       rgba=parse(value or self.style["labelColorHex"]))

        def from_text(w):
            text = w.get_text().upper()
            if HEX.fullmatch(text) or not text and key == "aiBadgeColorHex":
                w.remove_css_class("error")
                self.edit(key, text)
                if text:
                    picker.set_rgba(parse(text))
            else:
                w.add_css_class("error")

        def from_picker(w, _):
            c = w.get_rgba()
            parts = [round(x * 255) for x in (c.red, c.green, c.blue, c.alpha)]
            if parts[-1] == 255:
                parts.pop()
            text = "#" + "".join(f"{n:02X}" for n in parts)
            if text != entry.get_text().upper():
                entry.set_text(text)
        entry.connect("changed", from_text)
        picker.connect("notify::rgba", from_picker)
        row(group, name, "", entry, picker)

    def text(self, page):
        g = self.group(page, "基础样式预设", "替换当前字体、配色、尺寸与阴影，保留图片。")
        choices = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                              min_children_per_line=2, max_children_per_line=4)
        for title, preset in PRESETS.items():
            def pick(value=preset):
                self.style.update(basic(complete(value)))
                self.rebuild()
            choices.append(button(title, pick))
        g.add(choices)

        g = self.group(page, "字体与字号")
        families = self.preview.get_pango_context().list_families()
        names = {f.get_name() for f in families}
        names.add(self.style["fontFamily"])
        choices = {"": "系统默认"}
        choices.update({n: n for n in sorted(names) if n})
        font = self.choice(g, "候选字体", "fontFamily", choices)
        font.set_enable_search(True)
        self.number(g, "候选字号", "fontSize", 11, 28)
        self.number(g, "序号字号", "labelFontSize", 9, 24)
        self.number(g, "文字字重", "fontWeight", 100, 900, 100)
        self.number(g, "序号字重", "labelFontWeight", 0, 900, 100, "0 跟随候选文字")
        weight = self.number(g, "高亮字重", "highlightFontWeight", 0, 900, 100, "0 使用下方加粗开关")
        bold = self.flag(g, "高亮加粗", "boldHighlight")

        def sync(w, _):
            bold.set_sensitive(not w.get_value())
            if w.get_value():
                bold.set_active(w.get_value() >= 600)
        bold.set_sensitive(not weight.get_value())
        weight.connect("notify::value", sync)

        g = self.group(page, "配色", "可输入 #RRGGBB 或 #RRGGBBAA，末两位表示不透明度。")
        for title, key in [("面板背景", "panelBackgroundHex"), ("候选文字", "textColorHex"),
                           ("高亮背景", "highlightBackgroundHex"), ("高亮文字", "highlightTextColorHex"),
                           ("序号", "labelColorHex"), ("注释", "commentColorHex"), ("AI 标志", "aiBadgeColorHex")]:
            self.color(g, title, key)

    def layout(self, page):
        g = self.group(page, "尺寸与间距")
        self.number(g, "面板圆角", "cornerRadius", 0, 16)
        self.number(g, "候选高度", "itemHeight", 18, 44)
        self.number(g, "候选左右留白", "itemPaddingX", 0, 28)
        self.number(g, "候选间距", "itemSpacing", 0, 16)
        self.number(g, "面板左右留白", "panelPaddingX", 0, 24)
        self.number(g, "面板上下留白", "panelPaddingY", 0, 20)
        self.flag(g, "显示翻页按钮", "showPagination")

        g = self.group(page, "面板描边")
        self.color(g, "描边颜色", "borderColorHex")
        separate = self.flag(g, "分别设置四边", "borderPerSide")
        width = self.number(g, "统一粗细", "borderWidth", 0, 8, .5)
        separate.bind_property("active", width, "visible", 6)
        for side, title in SIDES.items():
            field = self.number(g, title + "边粗细", "border" + side, 0, 8, .5)
            separate.bind_property("active", field, "visible", 2)

        g = self.group(page, "候选标志", "在「候选」中可单独开启或关闭候选标志。")
        self.number(g, "缩放倍数", "badgeScale", .5, 2, .05)
        self.number(g, "水平偏移", "badgeOffsetX", -8, 8, .5)
        self.number(g, "垂直偏移", "badgeOffsetY", -8, 8, .5, "正值向上")

    def shadows(self, page):
        for key, title in (("shadow", "面板阴影"), ("highlightShadow", "高亮阴影")):
            g = self.group(page, title)
            fine = self.group(page, title + "参数")
            if key == "shadow":
                mode = self.choice(g, "阴影方式", "shadowMode", {"system": "系统", "custom": "自定义", "none": "无"})
                mode.connect("notify::selected", lambda w, _, f=fine: f.set_visible(w.get_selected() == 1))
                fine.set_visible(mode.get_selected() == 1)
            else:
                self.flag(g, "启用高亮阴影", key).bind_property("active", fine, "visible", 2)
            self.color(fine, "阴影颜色", key + "ColorHex")
            self.number(fine, "模糊半径", key + "Radius", 0, 30, .5)
            self.number(fine, "扩展范围", key + "Spread", 0, 20, .5)
            self.number(fine, "水平偏移", key + "OffsetX", -20, 20, .5)
            self.number(fine, "垂直偏移", key + "OffsetY", -20, 20, .5, "正值向下")

    def artwork(self, page, slot, title):
        (images, key), (sources, src) = locations(self.style, slot)
        opts, opt = options(self.style, slot)
        name = images.get(key)
        desc = "支持 PNG、JPEG、WebP、GIF 和 BMP。"
        desc += "动图最多 240 帧。" if slot == "widget" else "动图使用首帧。"
        g = self.group(page, title, desc)

        def load(path=None, change=None):
            draft = self.draft

            def work():
                return prepare(self.win.b.lib, draft.skins, draft.style, slot, path, change)

            def done(style):
                if self.draft:
                    self.replace(style)
            self.win.run("正在处理" + title, work, done, refresh=False)

        def clear():
            for group, field in ((images, key), (sources, src)):
                if slot in PIECES:
                    group.pop(field, None)
                else:
                    group[field] = ""
            self.replace(self.style)

        remove = button("移除图片", clear, "flat", "user-trash-symbolic")
        remove.set_sensitive(bool(name))
        row(g, "当前图片" if name else "尚未添加", name or "",
            button("替换…" if name else "选择图片…", lambda: self.win.choose("选择" + title, load)), remove)
        for field, text in (("removeBackground", "自动去背景"), ("restorePixels", "还原像素画")):
            if slot == "background" and field == "removeBackground":
                continue
            def adjust(w, value, k=opt(field)):
                if value == opts[k]:
                    return False
                if name:
                    # Keep the previous state on file or processing errors.
                    w.set_active(opts[k])
                    load(change={k: value})
                    return True
                self.edit(k, value, opts)
                return False
            switch = Gtk.Switch(active=opts[opt(field)], valign=Gtk.Align.CENTER)
            switch.connect("state-set", adjust)
            row(g, text, "", switch).set_activatable_widget(switch)
        self.flag(g, "像素画缩放", opt("pixelated"), "保留锐利的像素边缘", opts)
        return opts

    def background(self, page):
        self.artwork(page, "background", "背景图片")
        g = self.group(page, "填充与蒙版")
        fit = self.choice(g, "适应方式", "backgroundFit",
                          {"height": "按高度裁切", "fill": "铺满", "fit": "完整显示", "tile": "平铺"})
        self.color(g, "蒙版颜色", "backgroundMaskHex")
        self.number(g, "蒙版不透明度", "backgroundMaskOpacity", 0, .95, .01)
        g = self.group(page, "裁切与滚动")
        g.set_sensitive(fit.get_selected() == 0)
        fit.connect("notify::selected", lambda w, _: g.set_sensitive(w.get_selected() == 0))
        self.choice(g, "水平对齐", "backgroundAlign", ANCHORS)
        self.flag(g, "宽度不足时重复拼接", "backgroundRepeat")
        scroll = self.flag(g, "循环滚动", "backgroundScroll")
        speed = self.number(g, "滚动速度", "backgroundScrollSpeed", 2, 80, 1, "每秒移动的像素数")
        scroll.bind_property("active", speed, "sensitive", 2)

    def widget(self, page):
        self.artwork(page, "widget", "挂件与动图")
        g = self.group(page, "挂件位置", "在上方预览中拖动挂件可以直接调整偏移。")
        self.choice(g, "贴靠位置", "widgetAnchor", ANCHORS)
        self.number(g, "挂件高度", "widgetSize", 16, 160)
        self.offsets = [self.number(g, "水平偏移", "widgetX", -600, 600, .5),
                        self.number(g, "垂直偏移", "widgetY", -160, 160, .5, "正值向上")]
        self.flag(g, "水平翻转", "widgetFlipped")

    def frame(self, page):
        g = self.group(page, "边缘装饰")
        mode = self.choice(g, "边框方式", "frameMode", {"whole": "整图九宫格", "pieces": "分块边框"})
        mode.connect("notify::selected", lambda *_: GLib.idle_add(self.rebuild))
        if self.style["frameMode"] == "whole":
            self.artwork(page, "frame", "九宫格图片")
            g = self.group(page, "切线与缩放", "导入时自动识别切线。数值为处理后图片中距各边的像素数。")
            self.choice(g, "边缘填充", "frameEdge", EDGES)
            self.number(g, "缩放倍数", "frameScale", .25, 8, .05)
            for side, title in SIDES.items():
                self.number(g, title + "切线", "frameSlice" + side, 0, 4096)
            return
        pieces = self.style["framePieces"]
        choices = [title + ("  •" if pieces.get(key) else "") for key, title in PIECES.items()]

        def select(index):
            self.piece = list(PIECES)[index]
            GLib.idle_add(self.rebuild)
        combo(g, "编辑位置", choices, list(PIECES).index(self.piece), select, "圆点表示已添加图片")
        params = self.artwork(page, self.piece, PIECES[self.piece] + "图片")
        g = self.group(page, "分块参数")
        if self.piece in ("top", "bottom", "left", "right"):
            self.choice(g, "边缘填充", "edge", EDGES, params)
        self.number(g, "缩放倍数", "scale", .25, 8, .05, target=params)
        self.number(g, "水平偏移", "x", -64, 64, .5, target=params)
        self.number(g, "垂直偏移", "y", -64, 64, .5, "正值向上", params)
