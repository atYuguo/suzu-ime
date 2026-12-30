"""Local editors, desktop-compatible backups, and reviewed dictionary changes."""
import json
import re
from backend import atomic, encode
from lan import Devices
from controls import (Adw, Gtk, box, button, combo, contents, patch_config, row, text_editor, toggle)

EXAMPLE = """version: 1
rules:
  - id: suzu
    form: 苏铃
    spelling: su ling
  - id: repeat
    inverse: AABB
    context: source
"""


def mapping(key, candidates):
    if not isinstance(key, str) or not isinstance(candidates, str):
        raise ValueError("映射格式不正确")
    key = key.strip()
    letters = key.replace("'", "").replace(" ", "")
    if re.fullmatch("[a-zA-Z]+", letters):
        key = letters.lower()
    candidates = " ".join(candidates.split())
    if not key or not candidates or key.startswith("#") or any(c in key for c in "\t\r\n\0"):
        raise ValueError("请填写有效的键和候选")
    return dict(key=key, candidates=candidates)


def mappings(text):
    return [mapping(*line.split("\t", 1)) for line in text.splitlines()
            if "\t" in line and not line.lstrip().startswith("#")]


def saved_rows(items):
    return "".join(x["key"] + "\t" + x["candidates"] + "\n" for x in items)


def transferable(front):
    # A backup cannot grant permission to inspect or modify an application's text.
    return {k: v for k, v in front.items() if k not in ("ReadContext", "CursorSwap")}


def read_backup(path, keys, front):
    if path.stat().st_size > 1024 * 1024:
        raise ValueError("备份文件超过 1 MB")
    value = json.loads(path.read_text())
    if (not isinstance(value, dict) or value.get("format") != "suzu-settings" or value.get("version") != 1
            or not isinstance(value.get("settings"), dict)):
        raise ValueError("无法识别这份 Suzu 设置备份")
    settings = {k: v for k, v in value["settings"].items() if k in keys}
    appearance = {}
    if value.get("platform") == "linux" and isinstance(value.get("appearance"), dict):
        appearance = transferable({k: v for k, v in value["appearance"].items() if k in front and type(v) is bool})
    items = None
    if isinstance(value.get("candidate_mapping"), list):
        items = [mapping(x.get("key"), x.get("candidates")) for x in value["candidate_mapping"] if isinstance(x, dict)]
    return settings, items, appearance


class DataPages(Devices):
    def mapping_page(self):
        path = self.b.data / "emoji_custom.txt"
        text = path.read_text() if path.exists() else ""
        g = self.group("自定义候选", "键可以是拼音或中文词。多个候选用空格分隔，保存后几秒内生效。")
        key = Adw.EntryRow(title="拼音或词语，例如 lingdang")
        values = Adw.EntryRow(title="候选，例如 🔔 铃铛")
        g.add(key)
        g.add(values)

        def save(data):
            if (path.read_text() if path.exists() else "") != text:
                raise ValueError("映射已被其他程序修改，请刷新后重试")
            atomic(path, data)
            self.show_page("mapping")

        def add():
            item = mapping(key.get_text(), values.get_text())
            save(text + ("\n" if text and not text.endswith("\n") else "") + saved_rows([item]))
        row(g, "添加一条映射", "", button("添加", lambda: self.guard(add), "suggested-action"))
        items = mappings(text)
        g = self.group(f"候选列表  ·  {len(items)} 条", "编辑后按回车保存")
        lines = text.splitlines(keepends=True)
        for i, line in enumerate(lines):
            if not mappings(line):
                continue
            item = mappings(line)[0]
            w = Adw.EntryRow(title=item["key"], text=item["candidates"], show_apply_button=True, use_markup=False)

            def edit(raw, idx=i, k=item["key"]):
                replacement = saved_rows([mapping(k, raw)]) if raw is not None else ""
                save("".join(lines[:idx] + [replacement] + lines[idx+1:]))
            w.connect("apply", lambda w, fn=edit: self.guard(lambda: fn(w.get_text())))
            w.add_suffix(button("删除映射", lambda fn=edit, k=item["key"]: self.ask(
                "删除这条映射？", k, "删除", lambda: fn(None), True), "flat", "user-trash-symbolic"))
            g.add(w)

    def workshop_page(self):
        path = self.b.data / "suzu_variants.yaml"
        initial = path.read_text() if path.exists() else ""
        g = self.group("造词规则", "编辑 suzu_variants.yaml。示例只用于预览，点击保存后才会参与输入。")
        buf = text_editor(g, initial or EXAMPLE, 320)
        preview = row(self.group("核心校验与预览"), "尚未校验", "校验通过后可以保存。")

        def validate(save):
            text = contents(buf)
            if save and (path.read_text() if path.exists() else "") != initial:
                raise ValueError("文件已变化，请刷新后重试")
            valid = self.b.formula(text, save)
            if save:
                self.notify_core()
                self.show_page("workshop")
                self.toast("已保存造词规则")
                return
            stats = valid["stats"]
            preview.set_title(f"{stats['compiled_items']} 条候选  ·  {stats['inverse_rules']} 条反向规则")
            preview.set_subtitle("\n".join(f"{p['spelling']}   →   {p['surface']}" for p in valid["previews"][:12])
                                or "规则校验通过")
        row(g, "规则操作", "", button("校验预览", lambda: self.guard(lambda: validate(False))),
            button("保存", lambda: self.guard(lambda: validate(True)), "suggested-action"))

    def dicts_page(self):
        state = self.b.call("dict_pack_status_json", self.b.data, self.b.shared)
        g = self.group("主词库", "检查更新只读取 Hardened 名录，选择更新后才下载白霜词库。")
        row(g, "白霜拼音", "当前版本 " + state["commit"][:12],
            button("检查更新", lambda: self.check_dictionary(state)))
        data = self.b.dicts()
        imported = {d["id"]: d for d in data["dicts"]}
        g = self.group("附加词库", "首次下载需要联网，安装后可离线启用或停用。更改在下次激活 Suzu 时生效。")
        for addon in self.b.dict_addons():
            self.addon_row(g, addon, imported.pop(addon["id"], None))
        g = self.group("导入词库", "支持 Rime dict.yaml、TXT 与搜狗 SCEL，可先预览读音和重复词。")
        row(g, "添加本地词库", data["build"]["message"] or "合并后下次激活输入法时部署",
            button("导入…", lambda: self.choose("选择词库文件", self.preview_dictionary), "suggested-action"))
        for d in imported.values():
            key = d["id"]
            g = self.group(d["name"])
            def update(changes, k=key):
                self.apply_dictionary("update", k, changes)
            toggle(g, "启用", d["enabled"], lambda v, cb=update: cb({"enabled": v}),
                   f"{d['counts']['total']} 条词语  ·  {d['counts']['low_confidence']} 条待确认读音")
            combo(g, "合并模式", ["补充生词", "常用词优先", "使用原权重"],
                  ["supplement", "common", "source"].index(d["mode"]),
                  lambda idx, cb=update: cb({"mode": ["supplement", "common", "source"][idx]}))
            row(g, "管理词条", "", button("查看与校音", lambda k=key: self.guard(lambda: self.entries(k))),
                button("删除", lambda cb=update, name=d["name"]: self.ask("移除词库？", name, "移除",
                                                                          lambda: cb({"delete": True}), True)))

    def addon_row(self, group, addon, installed):
        key, title = addon["id"], addon["title"]
        detail = addon["source"] + "\n" + addon["license"] + "  ·  "
        if installed:
            def remove():
                self.ask("移除" + title + "？", "将删除本机副本，再次使用时需要重新下载。", "移除",
                         lambda: self.apply_dictionary("update", key, {"delete": True}), True)

            item = toggle(group, title, installed["enabled"],
                          lambda on: self.apply_dictionary("update", key, {"enabled": on}),
                          detail + f"{installed['counts']['total']:,} 条词语")
            item.add_suffix(button("移除" + title, remove, "flat", "user-trash-symbolic"))
            return

        size = addon["size"]
        amount = f"{size/1e6:.1f} MB" if size >= 1e6 else f"{size/1e3:.1f} KB"

        def download():
            self.authorized(f"将从 GitHub 下载「{title}」（{amount}），原站失败时尝试备用镜像。下载后校验大小和 SHA-256。",
                            lambda: self.run("下载" + title, lambda t: t.addon(addon),
                                             lambda _: self.notify_core(), network=True))

        row(group, title, detail + amount, button("下载并启用", download))

    def preview_dictionary(self, path):
        def ready(report):
            counts = report["counts"]
            summary = (f"共 {counts['total']} 条，主词库重复 {counts['dup_main']} 条，"
                       f"待确认读音 {counts['low_confidence']} 条。\n\n" +
                       "\n".join(f"{s['word']}   {s['reading']}" for s in report["samples"][:5]))
            options = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
            name = Adw.EntryRow(title="词库名称", text=report["name"])
            options.append(name)
            common = Adw.SwitchRow(title="常用词优先")
            options.append(common)
            uncertain = Adw.SwitchRow(title="包含待确认的读音")
            options.append(uncertain)
            self.ask("导入词库？", summary, "导入", lambda: self.apply_dictionary("commit", report["token"],
                     dict(name=name.get_text(), mode="common" if common.get_active() else "supplement",
                          pending="include" if uncertain.get_active() else "skip", enabled=True)), child=options)
        self.run("解析词库", lambda: self.b.call("dicts_preview_json", self.b.data, self.b.shared, path), ready,
                 refresh=False)

    def apply_dictionary(self, op, key, changes):
        self.run("合并词库", lambda: self.b.update_dict(op, key, changes), lambda _: self.notify_core())

    def entries(self, key, query="", offset=0):
        report = self.b.call("dicts_entries_json", self.b.data, key, "all", query, offset, 30)
        self.page = Adw.PreferencesPage()
        self.content.set_child(self.page)
        g = self.group("查看与校音", "修改读音后按回车确认，使用空格分隔音节。")
        entry = Adw.EntryRow(title="搜索词语或读音", text=query, show_apply_button=True)
        entry.connect("apply", lambda w: self.guard(lambda: self.entries(key, w.get_text())))
        g.add(entry)
        buttons = [button("返回", lambda: self.show_page("dicts"))]
        for name, start in (("上一页", offset-30), ("下一页", offset+30)):
            if 0 <= start < report["matched"]:
                buttons.append(button(name, lambda i=start: self.guard(lambda: self.entries(key, query, i))))
        row(g, f"共 {report['matched']} 条", "", *buttons)
        for e in report["entries"]:
            w = Adw.EntryRow(title=e["word"], text=e["reading"], show_apply_button=True, use_markup=False)
            def save(widget, old=e):
                self.b.call("dicts_set_reading_json", self.b.data, self.b.shared, key,
                            old["word"], old["reading"], widget.get_text())
                self.apply_dictionary("update", key, {})
            w.connect("apply", lambda w, cb=save: self.guard(lambda: cb(w)))
            g.add(w)


    def check_dictionary(self, state):
        def show(m):
            if m["commit"] == state["commit"]:
                self.toast("已是名录中的最新版")
                return
            self.ask("更新白霜拼音？", f"{m['commit'][:12]}  ·  {m['size']/1e6:.1f} MB\n下载后验证大小、哈希和版本。",
                     "更新", lambda: self.run("更新词库", lambda t: t.dictionary(m),
                                             lambda _: self.notify_core(), network=True))
        self.authorized("将从 GitHub 获取 Hardened 分支的词库名录。",
                        lambda: self.run("检查白霜更新", lambda t: t.frost(), show, network=True, refresh=False))

    def migration_page(self):
        self.devices()
        g = self.group("设置备份", "与 Windows 和 macOS 共用 JSON 格式。备份包含核心设置和候选映射，请妥善保管。"
                       "联网、回读与换词授权、用户词频、模型文件和输入记录均不写入。")
        row(g, "导出到本机", "", button("导出…", lambda: self.choose(
            "导出设置", self.export, "save", "suzu-settings.json")))
        row(g, "导入备份", "其他平台的外观和设备相关配置不会覆盖 Linux 设置。",
            button("导入…", lambda: self.choose("选择设置备份", self.restore)))
        g = self.group("本地同步与迁移", "由 Rime 在本机合并用户词典快照。局域网同步前可先生成新的快照，然后切换到 Suzu 完成合并。")
        row(g, "迁移小狼毫、鼠须管或 Rime 词频", "选择含有 .userdb.txt 快照的目录，原目录保持不变。",
            button("选择目录…", lambda: self.choose("选择快照目录", self.migrate, "select_folder")))
        row(g, "同步本机快照", str(self.b.data / "sync"),
            button("同步", lambda: self.guard(self.sync_local)))

    def sync_local(self):
        atomic(self.b.data / ".sync-local", "1\n")
        self.notify_core()
        self.toast("下次激活 Suzu 时同步本机词典快照")

    def migrate(self, source):
        args = (source, self.b.data, self.b.models)
        preview = self.b.call("migration_preview_json", *args)
        if not preview["total_files"]:
            raise ValueError("没有 .userdb.txt 快照，请先在原输入法中进行本地同步。")
        def execute():
            report = self.b.call("migration_execute_json", *args, self.b.data / "migration", {})
            if report["copied_files"]:
                self.sync_local()
            else:
                self.toast("没有新增的词典快照")
        self.ask("迁移用户词典？", f"找到 {preview['total_files']} 份快照，跳过 {preview['conflict_files']} 份冲突文件。"
                 "不会导入程序、模型或配置文件。", "迁移", execute)

    def export(self, path):
        file = self.b.data / "emoji_custom.txt"
        values = self.b.read()
        backup = encode(dict(format="suzu-settings", version=1, platform="linux",
                             settings={f["key"]: values[f["key"]] for f in self.fields},
                             appearance=transferable(self.front),
                             candidate_mapping=mappings(file.read_text() if file.exists() else "")))
        if len(backup.encode()) > 1024*1024:
            raise ValueError("备份超过 1 MB")
        atomic(path, backup)
        self.toast("设置已导出")

    def restore(self, path):
        values, items, front = read_backup(path, {f["key"] for f in self.fields}, self.front)
        def apply():
            if "LocalAI" in front:
                self.b.require_manual()
            self.b.save(values)
            if items is not None:
                file = self.b.data / "emoji_custom.txt"
                previous = file.read_text() if file.exists() else ""
                atomic(file, "".join(line + "\n" for line in previous.splitlines() if line.startswith("#"))
                       + saved_rows(items))
            if front:
                patch_config(front)
            self.notify_core()
            self.show_page("migration")
            self.toast("设置已导入")
        detail = f"替换 {len(values)} 项核心设置和 {len(front)} 项前端设置。"
        if items is not None:
            detail += f"现有映射会被备份中的 {len(items)} 条映射替换。"
        self.ask("恢复 Suzu 设置？", detail, "恢复", apply)
