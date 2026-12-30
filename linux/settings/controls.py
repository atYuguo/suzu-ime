"""GTK controls and narrowly scoped communication with the local Fcitx controller."""
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

CONFIG = "fcitx://config/addon/suzu"
CLASSIC = "fcitx://config/addon/classicui"


def call(method, params):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    return bus.call_sync("org.fcitx.Fcitx5", "/controller", "org.fcitx.Fcitx.Controller1",
                         method, params, None, Gio.DBusCallFlags.NO_AUTO_START, 3000, None).unpack()


def get_config(uri):
    return call("GetConfig", GLib.Variant("(s)", (uri,)))[0]


def patch_config(values, uri=CONFIG):
    patch = GLib.Variant("a{sv}", {k: GLib.Variant("s", str(v)) for k, v in values.items()})
    call("SetConfig", GLib.Variant("(sv)", (uri, patch)))


def read_settings():
    return {k: v == "True" for k, v in get_config(CONFIG).items() if k in ("Simplified", "LocalAI",
            "Horizontal", "CustomPanel", "Comments", "Badge", "ClientPreedit", "Emoji", "AsciiPunct",
            "ReadContext", "CursorSwap")}


def write_setting(name, enabled):
    patch_config({name: enabled})


def box(vertical=False, spacing=8):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                   spacing=spacing)


def label(text, style="body"):
    return Gtk.Label(label=text, xalign=0, wrap=True, css_classes=[style])


def button(text, callback, style=None, icon=None):
    b = Gtk.Button(valign=Gtk.Align.CENTER)
    if icon:
        b.set_icon_name(icon)
        b.set_tooltip_text(text)
    else:
        b.set_label(text)
    if style:
        b.add_css_class(style)
    b.connect("clicked", lambda _: callback())
    return b


def row(group, title, subtitle="", *controls):
    r = Adw.ActionRow(title=title, subtitle=subtitle, use_markup=False)
    for child in controls:
        r.add_suffix(child)
    group.add(r)
    return r


def combo(group, title, items, index, changed=None, description=""):
    widget = Adw.ComboRow(title=title, subtitle=description, use_markup=False,
                          model=Gtk.StringList.new(items), selected=index)
    if changed:
        widget.connect("notify::selected", lambda w, _: changed(w.get_selected()))
    group.add(widget)
    return widget


def spin(group, title, value, start, end, step, description="", changed=None):
    adjustment = Gtk.Adjustment(value=value, lower=start, upper=end, step_increment=step, page_increment=step*4)
    widget = Adw.SpinRow(title=title, subtitle=description, use_markup=False, adjustment=adjustment,
                         digits=0 if step >= 1 else (1 if step >= .1 else 2))
    if changed:
        widget.connect("notify::value", lambda w, _: changed(round(w.get_value(), w.get_digits())))
    group.add(widget)
    return widget


def toggle(group, title, active, changed, description=""):
    w = Adw.SwitchRow(title=title, subtitle=description, active=active, use_markup=False)
    if changed:
        w.connect("notify::active", lambda w, _: changed(w.get_active()))
    group.add(w)
    return w


def text_editor(group, text, height=220):
    area = Gtk.TextView(monospace=True, left_margin=14, top_margin=12,
                        right_margin=14, bottom_margin=12, wrap_mode=Gtk.WrapMode.WORD_CHAR)
    buf = area.get_buffer()
    buf.set_text(text)
    group.add(Gtk.ScrolledWindow(child=area, min_content_height=height, css_classes=["card"]))
    return buf


def contents(buf):
    return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)


PANEL_UUID = "suzu-panel@local.suzu-ime"


def shell_extension(method="GetExtensionInfo"):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    return bus.call_sync("org.gnome.Shell", "/org/gnome/Shell", "org.gnome.Shell.Extensions",
                         method, GLib.Variant("(s)", (PANEL_UUID,)), None,
                         Gio.DBusCallFlags.NO_AUTO_START, 1000, None).unpack()[0]


class Controls:
    def extension_controls(self, group):
        def refresh():
            try:
                info = shell_extension()
            except GLib.Error:
                info = None
            state = info.get("state") if info else None
            enabled = state == 1
            can_enable = state in (2, 6) and info.get("type") == 1
            status = {
                1: "已启用。仅 Suzu 使用，其他输入法保持原样。",
                2: "未启用。启用后可显示方寸绘境主题。",
                3: "加载失败，请检查扩展管理器并重新登录。",
                4: "当前扩展支持 GNOME Shell 50。",
                6: "等待启用。若已开启，请检查 GNOME 扩展总开关。",
                8: "正在启用…",
            }.get(state, "安装后请注销并重新登录，让 GNOME 识别扩展。" if info is not None
                  else "未连接 GNOME Shell 50，将使用 Fcitx 候选窗。")
            if info and info.get("version") == 1:
                status = "GNOME 仍在使用旧版扩展，请注销并重新登录以加载新版候选窗。"
                can_enable = enabled = False
            item.set_subtitle(status)
            enable.set_visible(can_enable)
            retry.set_visible(not enabled)

        def activate():
            if not shell_extension("EnableExtension"):
                raise ValueError("无法启用，请检查 GNOME 扩展总开关。")
            def activated():
                refresh()
                self.notify_core()
            GLib.timeout_add(500, activated)

        enable = button("启用扩展", lambda: self.guard(activate), "suggested-action")
        retry = button("检查扩展状态", refresh, "flat", "view-refresh-symbolic")
        item = row(group, "GNOME 桌面扩展", "", enable, retry)
        refresh()

    def group(self, title="", description=""):
        g = Adw.PreferencesGroup(title=title, description=description)
        self.page.add(g)
        return g

    def toast(self, text):
        self.overlay.add_toast(Adw.Toast(title=GLib.markup_escape_text(str(text)), timeout=4))

    def ask(self, title, body, action, callback, danger=False, child=None, reject=None):
        dialog = Adw.AlertDialog(heading=title, body=body)
        dialog.add_response("no", "取消")
        dialog.add_response("yes", action)
        dialog.set_close_response("no")
        dialog.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE if danger
                                       else Adw.ResponseAppearance.SUGGESTED)
        if child:
            dialog.set_extra_child(child)
        dialog.connect("response", lambda _, r: self.guard(callback if r == "yes" else reject))
        dialog.present(self)

    def guard(self, action, reload_on_error=False):
        try:
            if action:
                return action()
        except (OSError, ValueError, KeyError, GLib.Error, RuntimeError) as exc:
            if reload_on_error:
                self.show_page(self.current)
            self.toast(exc.message if isinstance(exc, GLib.Error) else str(exc))

    def choose(self, title, callback, mode="open", initial=None):
        dialog = Gtk.FileDialog(title=title)
        if initial:
            dialog.set_initial_name(initial)

        def finish(d, result):
            try:
                path = getattr(d, mode + "_finish")(result).get_path()
            except GLib.Error:
                return
            if not path or path.startswith("/run/user/") and "/gvfs/" in path:
                self.toast("请选择本机文件")
                return
            from pathlib import Path
            self.guard(lambda: callback(Path(path)))

        getattr(dialog, mode)(self, None, finish)

    def notify_core(self):
        # A partial update ends the old session. The next activation loads
        # overrides and consumes a pending deployment, including after restart.
        try:
            patch_config({})
        except GLib.Error:
            self.toast("设置已保存在本机，Fcitx 5 启动后生效")

    def frontend(self, group, key, title, detail=""):
        def save(value):
            write_setting(key, value)
            self.front[key] = value
            self.refresh_status()
        switch = toggle(group, title, self.front.get(key, False), lambda v: self.guard(lambda: save(v), True), detail)
        switch.set_sensitive(key in self.front)
        return switch
