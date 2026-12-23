"""Native local and online galleries for the Suzu candidate panel."""
from pathlib import Path
import tempfile

from appearance_preview import preview, sample
from controls import Adw, Gio, GLib, Gtk, box, button, label, row, shell_extension, toggle
from gallery_library import Library
from gallery_online import APP_VERSION, catalog, download, fetch_preview, gallery_id, preview_style, version
from gi.repository import Gdk, Pango
from render import normalize
from theme_store import COLORS, clean, load_active, read_theme, snapshot
from transfer import GALLERY_ROOT, gallery_source, save_gallery_source


def palette(path, allow_unsigned=False, expected=None):
    """Compatibility with earlier Linux palette imports and offline self-checks."""
    theme = read_theme(path, allow_unsigned, expected)
    colors = [theme.style[k][:7] for k in COLORS]

    def lightness(color):
        return sum(int(color[j:j+2], 16)*weight for j, weight in [(1,.3), (3,.59), (5,.11)])

    for i in [0, 2]:
        if abs(lightness(colors[i])-lightness(colors[i+1])) < 72:
            colors[i] = "#242337" if lightness(colors[i+1]) > 128 else "#f8f8fa"
    return theme.digest, colors


def current(data):
    style, skins = load_active(data)
    return {**style, **normalize(style)}, skins


def caption(text, style):
    return Gtk.Label(label=text, xalign=0, hexpand=True, css_classes=[style],
                     ellipsize=Pango.EllipsizeMode.END, max_width_chars=10, tooltip_text=text)


def menu(actions):
    popover = Gtk.Popover()
    options = box(True, 2)
    for title, callback in actions:
        def invoke(cb=callback):
            popover.popdown()
            cb()
        b = button(title, invoke, "flat")
        b.get_child().set_xalign(0)
        options.append(b)
    popover.set_child(options)
    return Gtk.MenuButton(icon_name="view-more-symbolic", popover=popover, tooltip_text="更多操作",
                          css_classes=["flat"], valign=Gtk.Align.CENTER)


class Gallery:
    online = ()
    gallery_filter = 0
    gallery_search = ""

    def save_to_gallery(self, style, skins):
        fields = box(True)
        name = Gtk.Entry(placeholder_text="外观名称", max_length=40)
        author = Gtk.Entry(placeholder_text="作者（可选）", max_length=40)
        fields.append(name)
        fields.append(author)

        def save():
            title, creator = clean(name.get_text()), clean(author.get_text())
            if not title:
                raise ValueError("请填写外观名称")
            self.gallery_filter, self.gallery_search = 0, ""
            self.run("保存外观", lambda: Library(self.b.data).install(snapshot(style, skins, creator), title, "自制"),
                     lambda _: self.toast("已保存到方寸画廊"), refresh=self.current == "gallery")

        self.ask("保存到方寸画廊", "保存当前样式与图片的独立副本。", "保存", save, child=fields)

    def export_theme(self, style, skins):
        self.choose("导出外观包", lambda path: self.run("导出外观包", lambda: snapshot(style, skins).export(path),
                                                       refresh=False), "save", "Suzu 外观.zip")

    def choose_themes(self):
        archives = Gtk.FileFilter(name="Suzu 外观 ZIP")
        archives.add_suffix("zip")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(archives)
        dialog = Gtk.FileDialog(title="选择一个或多个 Suzu 外观", filters=filters)

        def finish(widget, result):
            try:
                self.import_files(widget.open_multiple_finish(result))
            except GLib.Error:
                return

        dialog.open_multiple(self, None, finish)

    def import_files(self, files):
        paths = [file.get_path() for file in files]
        if not paths or any(not p or "/gvfs/" in p or not p.lower().endswith(".zip") for p in paths):
            self.toast("请选择本机 ZIP 文件")
            return False
        self.import_themes([Path(p) for p in paths])
        return True

    def import_themes(self, paths):
        def work():
            library = Library(self.b.data)
            failures = []
            count = 0
            for path in paths:
                try:
                    package = read_theme(path, self.b.network()["unsigned"])
                    if not package.signature and not self.b.network()["unsigned"]:
                        raise ValueError("未签名外观授权已关闭")
                    library.install(package, path.stem, "已导入")
                    count += 1
                except (OSError, ValueError) as exc:
                    failures.append(str(exc))
            return count, failures

        def done(result):
            count, failures = result
            self.gallery_filter, self.gallery_search = 0, ""
            message = f"已导入 {count} 个外观"
            if failures:
                message += f"，{len(failures)} 个失败 · {failures[0]}"
            self.toast(message)

        self.run("校验并导入外观", work, done)

    def apply_entry(self, entry):
        def apply():
            from appearance import basic, complete

            old = basic(complete(load_active(self.b.data)[0]))

            def done(_):
                text = "已应用「" + entry.name + "」"
                try:
                    enabled = self.front.get("CustomPanel") and shell_extension().get("state") == 1
                except GLib.Error:
                    enabled = False
                if not enabled:
                    text += "，请在「方寸绘境」开启自绘候选窗与扩展"
                self.toast(text)
            self.run("应用外观", lambda: entry.read().apply(self.b.data, previous_basic=old), done)

        draft = getattr(self, "appearance_draft", None)
        if draft and draft.original != draft.style:
            self.ask("替换未保存的草稿？", "应用外观会替换「方寸绘境」中的草稿。", "替换", apply, True)
        else:
            self.guard(apply)

    def load_gallery(self):
        def done(items):
            self.online = items
            # Recognize manually imported copies without making a second download.
            known = {item["packageDigest"]: item for item in items}
            for entry in Library(self.b.data).entries():
                found = known.get(entry.digest)
                if found and not entry.gallery_id and (found.get("signature") or not entry.signature):
                    try:
                        entry.read(decode=False)
                        entry.save(gallery_id=gallery_id(found), version=found["version"],
                                   signature=found.get("signature"),
                                   author="1zumiii" if found.get("signature") else entry.author or found["author"])
                    except (OSError, ValueError):
                        continue
            if not items:
                self.toast("没有符合当前授权的外观")

        self.run("获取画廊", catalog, done, network=True)

    def get_theme(self, item, existing=None):
        def install(t):
            theme = download(t, item)
            if existing and existing.signature and not theme.signature:
                raise ValueError("不能用未签名的外观更新官方版本")
            return Library(self.b.data).install(theme, item["name"], "画廊", existing=existing,
                                                gallery_id=gallery_id(item), version=item["version"],
                                                author=item["author"])

        def done(entry):
            self.gallery_filter, self.gallery_search = 0, ""
            self.toast(f"「{entry.name}」已加入本机画廊，点击「应用」即可切换")

        self.run("更新外观" if existing else "下载外观", install, done, network=True)

    def choose_gallery_source(self, source):
        url = Gtk.Entry(text=source + "catalog.json" if source and source != GALLERY_ROOT else "",
                        placeholder_text="留空恢复官方源", max_length=1024)

        def change():
            save_gallery_source(self.b.data, url.get_text().strip())
            self.online = ()
            self.show_page("gallery")

        self.ask("更改画廊来源", "填写完整的 HTTPS 地址，路径以 /catalog.json 结尾。"
                 "自定义源仅访问该目录下的文件，不使用官方镜像。保存后请手动刷新。",
                 "保存", change, child=url)

    def gallery_options(self, prefs, source):
        g = self.group("来源与授权", "官方外观使用内置公钥验签。关闭授权后，已安装的外观仍可使用。")

        def change(key, value):
            def set_value():
                self.b.preferences(**{key: value})
                self.online = ()
                self.show_page("gallery")

            if value and key == "gallery":
                reason = ("手动刷新时会访问 GitHub 官方画廊，原站失败时尝试备用镜像。"
                          if source == GALLERY_ROOT else "手动刷新时会访问已保存的自定义画廊。")
                self.authorized(reason, set_value)
            elif value:
                self.ask("允许安装未签名的外观？", "仅安装可信来源的外观。签名无效的文件仍会被拒绝。",
                         "允许", set_value, reject=lambda: self.show_page("gallery"))
            else:
                self.cancel.set()
                set_value()

        toggle(g, "允许安装未签名外观", prefs["unsigned"],
               lambda v: self.guard(lambda: change("unsigned", v), True), "适用于本地导入和在线下载")
        toggle(g, "在线画廊", prefs["gallery"], lambda v: self.guard(lambda: change("gallery", v), True),
               "仅在手动刷新、预览或下载时访问所选来源")
        if prefs["gallery"] and prefs["internet"]:
            title = "官方源" if source == GALLERY_ROOT else "自定义源"
            row(g, title, source + "catalog.json" if source else "无效的来源，请重新设置",
                button("更改…", lambda: self.choose_gallery_source(source)))
        if prefs["gallery"] and not prefs["internet"]:
            row(g, "互联网访问已关闭", "", button("前往设置", lambda: self.show_page("status")))
        row(g, "内置外观", "恢复已删除的内置外观", button("恢复", lambda: self.run(
            "恢复内置外观", lambda: Library(self.b.data).bundled(self.b.shared.parent / "themes", True))))

    def gallery_actions(self, entry):
        def change(**values):
            entry.save(**values)
            self.show_page("gallery")

        def rename():
            name = Gtk.Entry(text=entry.name, max_length=40)
            self.ask("重命名外观", "仅更改本机显示名称。", "保存",
                     lambda: change(name=clean(name.get_text()) or entry.name), child=name)

        def overwrite():
            def replace():
                package = snapshot(*current(self.b.data), author=entry.author)
                Library(self.b.data).install(package, entry.name, "自制", existing=entry)
            self.ask("用当前外观覆盖？", "将以正在使用的外观替换原有样式和图片，名称与收藏状态保留。",
                     "覆盖", lambda: self.run("覆盖外观", replace), True)

        def delete():
            entry.delete()
            self.show_page("gallery")

        def export():
            self.choose("导出外观包", lambda path: self.run("导出外观包", lambda: entry.read().export(path),
                                                        refresh=False), "save", entry.name.replace("/", "-") + ".zip")

        def move(offset):
            self.guard(lambda: Library(self.b.data).move(entry, offset))
            self.show_page("gallery")

        return menu([("重命名…", rename), ("上移", lambda: move(-1)), ("下移", lambda: move(1)),
                     ("移到最前", lambda: self.move_first(entry)),
                     ("用当前外观覆盖", overwrite), ("导出外观包…", export),
                     ("删除…", lambda: self.ask("删除外观？", f"将移除「{entry.name}」，正在使用的外观不受影响。",
                                               "删除", delete, True))])

    def move_first(self, entry):
        import time
        self.guard(lambda: entry.save(position=time.time_ns()))
        self.show_page("gallery")

    def show_preview(self, entry, item, style, skins):
        def show(obj, directory, cleanup=None):
            dialog = Adw.AlertDialog(heading=entry.name if entry else item["name"],
                                     body=item["description"] if item else "", body_use_markup=False)
            widget = preview(obj, directory, height=198)
            widget.set_size_request(310, 198)
            dialog.set_extra_child(widget)
            dialog.add_response("close", "关闭")
            dialog.set_close_response("close")
            dialog.add_response("apply", "应用" if entry else "下载")
            dialog.set_response_appearance("apply", Adw.ResponseAppearance.SUGGESTED)
            if not entry and version(item["minAppVersion"]) > APP_VERSION:
                dialog.set_response_enabled("apply", False)

            def finish(_, action):
                if cleanup:
                    cleanup()
                if action == "apply":
                    self.apply_entry(entry) if entry else self.get_theme(item)

            dialog.connect("response", finish)
            dialog.present(self)

        if entry or not item["previews"]:
            show(style, skins)
        else:
            tmp = tempfile.TemporaryDirectory(prefix="suzu-preview-")
            directory = Path(tmp.name)
            self.run("获取预览", lambda t: fetch_preview(t, item, directory),
                     lambda obj: show(obj, directory, tmp.cleanup), network=True, refresh=False)

    def gallery_card(self, entry, item, active):
        card = box(True, 0)
        card.add_css_class("card")
        card.set_overflow(Gtk.Overflow.HIDDEN)
        card.set_size_request(257, -1)
        line = box(spacing=4)
        line.set_margin_start(12)
        line.set_margin_end(8)
        line.set_margin_top(8)
        line.set_margin_bottom(8)
        names = box(True, 2)
        names.append(caption(entry.name if entry else item["name"], "heading"))
        line.append(names)
        if entry:
            try:
                style, skins = entry.read(decode=False).style, entry.skins
            except (ValueError, OSError):
                card.append(label("无法读取或校验外观"))
                line.append(self.gallery_actions(entry))
                card.append(line)
                return card
            selected = active == entry.digest
            detail = ["当前使用" if selected else entry.origin, entry.author, entry.version]

            def favorite():
                entry.save(favorite=not entry.favorite)
                self.show_page("gallery")

            line.append(button("取消收藏" if entry.favorite else "收藏", lambda: self.guard(favorite),
                               "flat", "starred-symbolic" if entry.favorite else "non-starred-symbolic"))
            line.append(button("重新应用" if selected else "应用", lambda: self.apply_entry(entry),
                               "suggested-action" if selected else None,
                               "object-select-symbolic" if selected else None))
            line.append(self.gallery_actions(entry))
            signed = bool(entry.signature)
        else:
            style, skins = preview_style(item), self.b.data
            detail = ["在线", item["author"], item["version"], f'{item["package"]["size"]/1e6:.1f} MB']
            signed = "signature" in item
        if signed:
            detail.insert(1, "官方")
            if detail[2] == "1zumiii":
                detail.pop(2)
            badge = Gtk.Image(icon_name="security-high-symbolic", pixel_size=14,
                              css_classes=["accent"], tooltip_text="已验证 Suzu 官方签名 · 1zumiii")
            line.insert_child_after(badge, names)
        names.append(caption(" · ".join(filter(None, detail)), "caption"))
        thumb = preview(style, skins, height=114, animate=False)
        # Keep the type legible on narrow cards. Full previews show all five.
        thumb.state = sample(dict(Badge=False, Comments=False), count=3)
        thumb.remove_css_class("card")
        click = Gtk.Button(child=thumb, css_classes=["flat"], tooltip_text="查看动态预览" if entry else "获取在线预览")
        click.connect("clicked", lambda _: self.guard(lambda: self.show_preview(entry, item, style, skins)))
        card.append(click)
        card.append(line)
        if item and (not entry or version(item["version"]) > version(entry.version or "0")):
            if version(item["minAppVersion"]) > APP_VERSION:
                action = label("需要 Suzu " + item["minAppVersion"], "caption")
            else:
                action = button("更新至 " + item["version"] if entry else "下载",
                                lambda: self.get_theme(item, entry), "flat")
            (card if entry else line).append(action)
        return card

    def gallery_page(self):
        prefs = self.b.network()
        library = Library(self.b.data)
        if not (library.root / ".bundled").exists():
            library.bundled(self.b.shared.parent / "themes")
        local = library.entries()
        network = prefs["internet"] and prefs["gallery"]
        try:
            source = gallery_source(self.b.data)
        except (OSError, ValueError):
            source = None
        if not network or any(item.get("catalog") != source for item in self.online):
            self.online = ()
        group = self.group("外观库")
        actions = box()
        actions.append(button("保存当前", lambda: self.guard(lambda: self.save_to_gallery(*current(self.b.data)))))
        actions.append(button("导入 ZIP…", self.choose_themes, "suggested-action"))
        if network:
            actions.append(button("刷新画廊", self.load_gallery, "flat", "view-refresh-symbolic"))
        group.set_header_suffix(actions)
        top = box()
        search = Gtk.SearchEntry(placeholder_text="按名称或作者搜索", text=self.gallery_search, hexpand=True)
        top.append(search)
        filters = ["全部", "官方", "收藏", "已导入", "自制", "在线"]
        select = Gtk.DropDown(model=Gtk.StringList.new(filters), selected=self.gallery_filter)
        top.append(select)
        group.add(top)
        if network and source and not self.online:
            row(group, "官方画廊" if source == GALLERY_ROOT else "自定义画廊",
                "手动刷新，查找新外观与可用更新。", button("刷新", self.load_gallery))
        container = box(True)
        group.add(container)
        by_id = {gallery_id(item): item for item in self.online}
        by_digest = {item["packageDigest"]: item for item in self.online}
        pairs = [(e, by_id.get(e.gallery_id) or by_digest.get(e.digest)) for e in local]
        matched = {item["id"] for _, item in pairs if item}
        pairs.extend((None, item) for item in self.online if item["id"] not in matched)
        active = library.active()

        def display(*_):
            self.gallery_filter, self.gallery_search = select.get_selected(), search.get_text()
            query = self.gallery_search.strip().casefold()
            selected = filters[self.gallery_filter]
            visible = []
            for entry, item in pairs:
                fields = (entry.name, entry.author) if entry else (item["name"], item["author"])
                tags = {"全部", entry.origin if entry else "在线"}
                if entry and entry.favorite:
                    tags.add("收藏")
                signed = entry.signature if entry else item.get("signature")
                if signed:
                    tags.add("官方")
                if selected in tags and query in " ".join(fields).casefold():
                    visible.append((entry, item))
            while child := container.get_first_child():
                container.remove(child)
            if not visible:
                container.append(label("没有匹配的外观", "dim-label"))
                return
            grid = Gtk.FlowBox(min_children_per_line=1, max_children_per_line=2, homogeneous=True,
                               selection_mode=Gtk.SelectionMode.NONE, column_spacing=10, row_spacing=10)
            container.append(grid)
            more = button("显示更多", lambda: batch())
            container.append(more)

            def batch():
                for entry, item in visible[:12]:
                    grid.append(self.gallery_card(entry, item, active))
                del visible[:12]
                more.set_visible(bool(visible))

            batch()

        search.connect("search-changed", display)
        select.connect("notify::selected", display)
        display()

        target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        target.connect("drop", lambda _, files, *_args: self.import_files(files.get_files()))
        self.page.add_controller(target)
        self.gallery_options(prefs, source)
