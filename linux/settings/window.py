"""Suzu Hardened for GNOME. One navigation tree for all desktop settings."""
import threading
from controls import (Adw, GLib, Gtk, Controls, box, button, combo, label, patch_config, read_settings, row,
                      spin, toggle)
from data_pages import DataPages
from default_theme import install_default
from models import ModelPages
from appearance import Appearance

PAGES = (
    ("features", "输入功能", "input-keyboard-symbolic", "全拼 双拼 简繁体 模糊音 表情 标点"),
    ("models", "模型", "folder-download-symbolic", "推荐方案 中文优先 QA5 下载 导入 组合 PG200 PG100 Pleroma 万象"),
    ("ranking", "AI 与排序", "view-sort-descending-symbolic", "重排 分数 习惯 回读 光标换词 上下文 隐私"),
    ("shortcuts", "快捷键", "preferences-desktop-keyboard-shortcuts-symbolic", "热键"),
    ("dicts", "词库", "accessories-dictionary-symbolic", "白霜 附加词库 萌娘百科 口语句式 moegirl colloquial SCEL 拼音 导入"),
    ("mapping", "候选映射", "face-smile-symbolic", "自定义 表情 emoji"),
    ("workshop", "造词工坊", "document-edit-symbolic", "规则 YAML"),
    ("appearance", "方寸绘境", "applications-graphics-symbolic", "候选窗 GNOME 自绘 扩展 外观 字体 配色 背景 挂件 边框"),
    ("gallery", "方寸画廊", "view-grid-symbolic", "主题 皮肤 签名 导入 导出"),
    ("migration", "同步与迁移", "mail-send-receive-symbolic", "本地 导入 备份 恢复 用户词"),
    ("status", "状态与诊断", "preferences-system-symbolic", "隐私 联网 互联网 镜像 线路 重新部署"),
    ("about", "关于", "help-about-symbolic", "版本 更新 Hardened"),
)


def section(field):
    if field["type"] == "key":
        return "shortcuts"
    if field["group"] == "候选显示":
        return "appearance"
    return "features" if field.get("safe", False) else "ranking"


class Window(Adw.ApplicationWindow, Controls, ModelPages, DataPages, Appearance):
    def __init__(self, app, backend):
        super().__init__(application=app, title="Suzu 设置", default_width=1020, default_height=765)
        self.set_icon_name("fcitx-suzu")
        provider = Gtk.CssProvider()
        provider.load_from_string("""
            .syzygy {
              padding: 18px;
              background-image: radial-gradient(ellipse at 79% 24%, alpha(#f5ca78, .38), transparent 6%),
                                radial-gradient(ellipse at 72% 60%, alpha(#72b1f4, .30), transparent 55%),
                                linear-gradient(120deg, alpha(#83b2ff, .09), alpha(#6f94eb, .18));
            }
            .syzygy scale { padding: 5px 0 9px; }
            .syzygy scale trough, .syzygy scale highlight { min-height: 7px; }
            .syzygy scale highlight { background-color: #3283e3; }
            .syzygy scale slider { background: #fff; border: 2px solid #3283e3; }
            .syzygy dropdown > button { background-color: alpha(@window_bg_color, .78); }
            .syzygy .suggested-action { background: #226bce; color: white; }
        """)
        Gtk.StyleContext.add_provider_for_display(self.get_display(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.b = backend
        self.fields = [f for f in backend.fields if f["key"] != "suzu_fix/cursor_swap"]
        self.results = {}
        self.cancel = threading.Event()
        self.busy = False
        self.current = "features"
        self.overlay = Adw.ToastOverlay()
        self.set_content(self.overlay)
        self.split = Adw.OverlaySplitView(min_sidebar_width=222, max_sidebar_width=252, sidebar_width_fraction=.245)
        self.overlay.set_child(self.split)
        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 770sp"))
        bp.add_setter(self.split, "collapsed", True)
        self.add_breakpoint(bp)
        self.set_size_request(380, 450)
        sidebar = Adw.ToolbarView()
        header = Adw.HeaderBar(show_end_title_buttons=False,
                               title_widget=Adw.WindowTitle(title="Suzu 设置", subtitle="Hardened  ·  Fcitx 5"))
        header.pack_start(Gtk.Image(icon_name="fcitx-suzu", pixel_size=30))
        sidebar.add_top_bar(header)
        self.split.set_sidebar(sidebar)
        left = box(True, 4)
        sidebar.set_content(left)
        self.search = Gtk.SearchEntry(placeholder_text="搜索设置", margin_start=12, margin_end=12, margin_top=6)
        left.append(self.search)
        self.nav = Gtk.ListBox(css_classes=["navigation-sidebar"])
        left.append(Gtk.ScrolledWindow(child=self.nav, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.rows = {}
        for tag, title, icon, keywords in PAGES:
            item = box(spacing=12)
            item.set_margin_start(8)
            item.append(Gtk.Image(icon_name=icon))
            item.append(Gtk.Label(label=title, xalign=0, hexpand=True))
            nav = Gtk.ListBoxRow(child=item, height_request=41)
            nav.tag = tag
            nav.words = (title + keywords + " ".join(f["label"] + f["group"] for f in self.fields
                                                     if section(f) == tag)).lower()
            self.rows[tag] = nav
            self.nav.append(nav)
        self.network = Gtk.Label(margin_bottom=16, margin_top=8, css_classes=["dim-label", "caption"])
        left.append(self.network)

        body = Adw.ToolbarView(css_classes=["background"])
        self.split.set_content(body)
        self.title_widget = Adw.WindowTitle()
        head = Adw.HeaderBar(title_widget=self.title_widget)
        menu = button("导航", lambda: self.split.set_show_sidebar(True), "flat", "sidebar-show-symbolic")
        self.split.bind_property("collapsed", menu, "visible", 2)
        head.pack_start(menu)
        head.pack_end(button("刷新本页", lambda: self.show_page(self.current), "flat", "view-refresh-symbolic"))
        body.add_top_bar(head)
        self.content = Adw.Bin()
        body.set_content(self.content)
        self.progress = box()
        self.progress.set_margin_start(18)
        self.progress.set_margin_end(18)
        self.progress.set_margin_bottom(12)
        stack = box(True, 6)
        stack.set_hexpand(True)
        self.task = label("", "caption")
        self.bar = Gtk.ProgressBar()
        stack.append(self.task)
        stack.append(self.bar)
        self.progress.append(stack)
        self.stop = button("取消", lambda: self.cancel.set())
        self.progress.append(self.stop)
        body.add_bottom_bar(self.progress)
        self.progress.set_visible(False)
        self.nav.connect("row-activated", self.navigate)
        self.search.connect("search-changed", self.filter)
        self.search.connect("activate", lambda _: self.first_match())
        self.connect("close-request", self.close_requested)
        self.guard(lambda: install_default(self.b.data, self.b.shared.parent / "themes"))
        self.show_page(self.current)

    def close_requested(self, *_):
        if self.sync:
            self.stop_sync()
        if self.busy:
            self.cancel.set()
            self.toast("正在结束任务，请稍后关闭窗口")
            return True
        return False

    def navigate(self, _, item):
        self.show_page(item.tag)
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)

    def filter(self, entry):
        word = entry.get_text().lower().strip()
        for item in self.rows.values():
            item.set_visible(word in item.words)

    def first_match(self):
        for item in self.rows.values():
            if item.get_visible():
                self.navigate(None, item)
                break

    def refresh_status(self):
        net = "允许联网" if self.b.network()["internet"] else "互联网已关闭"
        if self.sync:
            net += "  ·  局域网已开"
        self.network.set_label(("Fcitx 已连接" if self.front else "Fcitx 未连接") + "  ·  " + net)

    def show_page(self, tag):
        self.current = tag
        self.content.set_sensitive(not self.busy or tag in ("status", "migration"))
        self.nav.select_row(self.rows[tag])
        self.title_widget.set_title(next(p[1] for p in PAGES if p[0] == tag))
        self.page = Adw.PreferencesPage()
        self.content.set_child(self.page)
        try:
            self.front = read_settings()
        except (GLib.Error, KeyError):
            self.front = {}
        self.refresh_status()
        if "CustomPanel" not in self.front:
            g = self.group()
            row(g, "请升级并重启 Fcitx 5" if self.front else "无法连接 Fcitx 5",
                "本机文件仍可管理。前端设置需要已启动的新版 Suzu 插件。",
                button("重试", lambda: self.show_page(self.current)))
        def load():
            self.accuracy = self.b.qa5_values() if tag in ("features", "ranking", "appearance") else {}
            getattr(self, tag + "_page")()
        self.guard(load)

    def fields_for_page(self):
        fields = [f for f in self.fields if section(f) == self.current]
        values = self.b.read()
        values.update(self.accuracy)
        defaults = {f["key"]: None for f in fields if f["key"] not in self.accuracy}
        groups = {}

        def reset():
            self.b.save(defaults)
            self.notify_core()
            self.show_page(self.current)

        for f in fields:
            name, key, title, info = f["group"], f["key"], f["label"], f["help"]
            if name not in groups:
                groups[name] = self.group(name)
            group, value = groups[name], values[key]

            def changed(v, k=key):
                def apply():
                    self.b.save({k: v})
                    self.notify_core()
                    if k.startswith(("suzu_fuzzy/", "suzu_shuangpin/")) or k == "llm_rerank/unified/fp":
                        self.toast("已保存，下次激活 Suzu 时自动部署")
                self.guard(apply, True)
            kind = f["type"]
            if kind == "bool":
                w = toggle(group, title, value, changed, info)
            elif kind == "choice":
                w = combo(group, title, f["options"], value, changed, info)
                if f.get("option_help"):
                    w.set_subtitle(f["option_help"][value])
                    w.connect("notify::selected", lambda w, _, opts=f["option_help"]:
                              w.set_subtitle(opts[w.get_selected()]))
            elif kind == "key":
                w = Adw.EntryRow(title=title, text=value, show_apply_button=True, use_markup=False)
                w.set_tooltip_text(info)
                w.connect("apply", lambda w, cb=changed: cb(w.get_text().strip()))
                group.add(w)
            else:
                w = spin(group, title, value, f["min"], f["max"], f["step"], info,
                         lambda v, cb=changed, as_int=kind == "int": cb(int(v) if as_int else v))
            if key in self.accuracy:
                w.set_sensitive(False)
                w.set_subtitle("由「中文优先」管理 · " + info)
        row(self.group(), "恢复核心参数", f"仅恢复本页的 {len(defaults)} 个可编辑核心设置",
            button("恢复默认", lambda: self.ask("恢复本页核心参数？", "其他页面和已安装的模型会保留。", "恢复", reset)))

    def features_page(self):
        g = self.group("基础输入", "修改会自动保存。切换拼音方案、模糊音时需要重新部署。")
        self.frontend(g, "Simplified", "简体中文", "关闭后使用繁体中文")
        self.frontend(g, "AsciiPunct", "英文标点")
        self.frontend(g, "Emoji", "表情候选")
        self.fields_for_page()

    def ranking_page(self):
        g = self.group("本地推理", "调整参数会影响候选顺序和响应速度。没有模型时仍可使用白霜拼音。")
        ai = self.local_ai_row(g)
        row(g, "模型与组合权重", "", button("管理模型", lambda: self.show_page("models")))
        self.context_controls(ai)
        self.fields_for_page()

    def context_controls(self, ai):
        detail = "需启用本地 AI，并由应用向 Fcitx 提供文字。密码、敏感和终端输入框不读取。"
        if self.accuracy and not self.front.get("LocalAI"):
            detail = "中文优先仅临时开启排序。回读和换词需先关闭方案并单独开启本地 AI。"
        group = self.group("光标与上文", detail)

        def change(key, active):
            def save():
                values = {key: active}
                if key == "ReadContext" and not active:
                    values["CursorSwap"] = False
                patch_config(values)
                self.show_page("ranking")

            if not active:
                self.guard(save, True)
                return
            if key == "ReadContext":
                title = "允许本地 AI 读取光标前文？"
                detail = ("只在当前输入框获得焦点时读取光标前最多 160 个 UTF-16 单位，用于区分同音词和预先计算。"
                          "读到的文字只在内存中处理，不写入日志，不上传。应用未标记的敏感内容也可能被读取。")
            else:
                title = "允许光标换词？"
                detail = ("移动光标到汉字前，或按 Ctrl+Alt+. 时，会取光标前最多 40 字、后最多 24 字供本机模型比较。"
                          "只有按数字或点击候选才会替换原文。请在支持周围文本删除的应用中使用。")
            self.ask(title, detail, "允许", lambda: self.guard(save, True),
                     reject=lambda: self.show_page("ranking"))

        read = toggle(group, "读取光标前文", self.front.get("ReadContext", False),
                      lambda v: change("ReadContext", v), "关闭时使用本次输入已上屏的文字，并同时关闭光标换词。")
        swap = toggle(group, "光标换词", self.front.get("CursorSwap", False),
                      lambda v: change("CursorSwap", v), "在汉字前停顿或按 Ctrl+Alt+. 查看同音词，按 Esc 取消。")

        def sensitivity(*_):
            enabled = self.front.get("LocalAI", False)
            read.set_sensitive("ReadContext" in self.front and (enabled or read.get_active()))
            swap.set_sensitive("CursorSwap" in self.front and (swap.get_active() or (enabled and read.get_active())))

        ai.connect("notify::active", sensitivity)
        sensitivity()
        if self.front and "ReadContext" not in self.front:
            row(group, "请升级并重启 Fcitx 5 以启用回读选项")

    def shortcuts_page(self):
        g = self.group("编辑快捷键", "填写 Rime 键名，例如 Control+Shift+5。按回车保存，核心会检查按键冲突。")
        row(g, "组字期间", "空格选词，回车提交英文，Esc 取消，Page Up / Page Down 翻页。")
        row(g, "光标换词", "在「AI 与排序」授权后，将光标放在汉字前按 Ctrl+Alt+.，用数字或鼠标选词。")
        self.fields_for_page()

    def status_page(self):
        self.network_controls()
        g = self.group("输入服务")
        row(g, "Suzu 拼音", "Fcitx 5 已连接" if self.front else "等待 Fcitx 5 服务",
            button("重新部署", self.redeploy))
        row(g, "本地数据目录", str(self.b.data))
        count = sum(x.stat().st_size for x in self.b.parts.glob("*.part") if x.is_file())
        if count:
            def clean():
                if self.busy:
                    raise ValueError("有任务正在执行")
                for x in self.b.parts.glob("*.part"):
                    x.unlink()
                self.show_page("status")
            row(g, "未完成的下载", f"{count/1e6:.1f} MB",
                button("清理", lambda: self.ask("清理未完成的下载？", "已安装的模型会保留。", "清理", clean, True)))
        g = self.group("隐私保护")
        row(g, "输入进程隔离", "禁止创建网络套接字、执行外部程序和生成核心转储。局域网监听仅可在设置程序中单独授权。")
        row(g, "本地个性化", "用户词频和选词习惯保存在本机。可在「输入功能」分别关闭最近使用、个人词对和纠错记忆。")
        row(g, "不记录输入日志", "不读取剪贴板或应用名称。已标记的敏感输入框直接透传按键。")
        row(g, "光标前文回读", "已授权，仅在本地 AI 开启时生效。" if self.front.get("ReadContext")
            else "默认关闭。授权只在本机生效，不随备份迁移。",
            button("管理权限", lambda: self.show_page("ranking")))

    def redeploy(self):
        self.b.deploy()
        self.notify_core()
        self.toast("已请求重新部署，请切换到 Suzu")

    def about_page(self):
        g = self.group()
        status = Adw.StatusPage(title="Suzu 拼音", icon_name="fcitx-suzu",
                                description="Hardened 2.3.0.5+local13  ·  Fcitx 5\nLinux x86_64")
        g.add(status)
        g = self.group("版本与许可")
        row(g, "Suzu IME", "GPL-3.0  ·  本机构建，通过本地 DEB 升级", button("检查版本", self.check_version))
        row(g, "输入方案", (self.b.shared / "rime_config.source").read_text().strip())
        row(g, "白霜拼音", self.b.call("dict_pack_status_json", self.b.data, self.b.shared)["commit"])
        row(g, "许可与第三方声明", "/usr/share/doc/fcitx5-suzu/")

    def check_version(self):
        def result(tag):
            self.toast(f"最新 Hardened 桌面版为 {tag}。Linux 本机构建需自行升级。")
        self.authorized("将查询 GitHub 上的 Hardened 正式版。不会下载或执行安装程序。",
                        lambda: self.run("检查版本", lambda t: t.version(), result, network=True, refresh=False))
