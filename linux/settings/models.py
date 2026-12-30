"""Model library, explicit authorization, and background work shared with data tools."""
import threading

from backend import GRAMMAR
from controls import GLib, Gtk, box, button, combo, label, row, toggle, write_setting
from transfer import Cancelled, Transfer


class ModelPages:
    def run(self, title, work, done=None, network=False, refresh=True):
        if self.busy:
            self.toast("请等待当前任务结束")
            return
        self.busy = True
        self.cancel = threading.Event()
        self.bar.set_fraction(0)
        self.task.set_label(title)
        self.stop.set_visible(network)
        self.progress.set_visible(True)
        self.content.set_sensitive(self.current in ("status", "migration"))

        def finish(result, error):
            self.busy = False
            self.progress.set_visible(False)
            self.content.set_sensitive(True)
            if error:
                self.toast(error)
            elif done:
                self.guard(lambda: done(result))
            else:
                self.toast(title + "完成")
            if refresh:
                self.show_page(self.current)

        def report(text, ratio):
            def update():
                self.task.set_label(text)
                self.bar.set_fraction(ratio)
            GLib.idle_add(update)

        def execute():
            try:
                result = work(Transfer(self.b, self.cancel, report)) if network else work()
            except (ValueError, OSError, KeyError, RuntimeError, Cancelled) as exc:
                GLib.idle_add(finish, None, str(exc))
            except Exception:
                GLib.idle_add(finish, None, "操作失败，请检查文件和目录权限")
            else:
                GLib.idle_add(finish, result, None)

        threading.Thread(target=execute, daemon=True).start()

    def authorized(self, reason, action):
        if self.b.network()["internet"]:
            action()
            return

        def allow():
            self.b.preferences(internet=True)
            self.refresh_status()
            action()
        self.ask("允许 Suzu 设置访问互联网？",
                 reason + "\n\n仅保存本机授权。输入进程仍离线，不会上传输入内容、词库或设置。"
                 "可在「状态与诊断」随时关闭。", "允许并继续", allow,
                 reject=lambda: self.show_page(self.current))

    def download(self, models, after=None):
        names = "、".join(m["title"] for m in models)
        mb = sum(m["size"] + m.get("vocab_size", 0) for m in models) / 1e6

        def work(transfer):
            for m in models:
                transfer.install(m)
            if after:
                transfer.check()
                after()

        def done(_):
            if after:
                self.enabled()
            else:
                if GRAMMAR in models:
                    self.notify_core()
                self.toast("已安装并启用万象语法模型" if GRAMMAR in models else "已安装，可点击「使用」启用模型")
        self.authorized(f"下载 {names}，约 {mb:.1f} MB。将访问 Hugging Face、HF-Mirror 或 GitHub，原站失败时尝试备用镜像。",
                        lambda: self.run("下载模型", work, done, network=True))

    def enabled(self):
        try:
            write_setting("LocalAI", True)
            self.front["LocalAI"] = True
            self.toast("模型已选中，下一次输入时加载")
        except GLib.Error:
            self.toast("已保存模型选择，请启动 Fcitx 5 并开启本地 AI 重排")

    def change_qa5(self, enabled, pg):
        def done(_):
            self.notify_core()
            self.toast(("已开启中文优先" if enabled else "已恢复原模型和排序设置") + "，下次激活 Suzu 时重新部署")

        missing = []
        if enabled:
            if not pg:
                raise ValueError("模型名录中缺少 PG100，请检查安装包。")
            if not pg["available"]:
                missing.append(pg)
            if not self.b.grammar.exists() and not self.b.grammar.is_symlink():
                missing.append(GRAMMAR)
        if not missing:
            self.run("校验中文优先模型" if enabled else "恢复原设置", lambda: self.b.set_qa5(enabled), done)
            return

        def prepare(transfer):
            for m in missing:
                transfer.install(m, for_qa5=True)
            transfer.check()
            self.b.set_qa5(True, transfer.check)

        names = "、".join(m["title"] for m in missing)
        mb = sum(m["size"] + m.get("vocab_size", 0) for m in missing) / 1e6
        reason = f"下载 {names}，约 {mb:.1f} MB。校验通过后自动启用并重新部署。"
        self.ask("下载缺少的模型并开启中文优先？", reason, "继续",
                 lambda: self.authorized(reason, lambda: self.run("下载中文优先模型", prepare, done, network=True)),
                 reject=lambda: self.show_page(self.current))

    def local_ai_row(self, group, detail=""):
        if not self.accuracy:
            return self.frontend(group, "LocalAI", "本地 AI 重排", detail)
        ai = toggle(group, "本地 AI 重排", True, None, "由「中文优先」管理，关闭方案后恢复原设置")
        ai.set_sensitive(False)
        return ai

    def import_model(self, m):
        def install(w, v=None):
            def done(_):
                if m == GRAMMAR:
                    self.notify_core()
                self.toast("本地文件校验通过，已安装")
            self.run("导入 " + m["title"], lambda: self.b.install(m, w, v), done)
        self.choose("选择 " + m["file"], lambda w: install(w) if m == GRAMMAR else
                    self.choose("选择配套词表 " + m["vocab_remote"], lambda v: install(w, v)))

    def models_page(self):
        models, presets, selected = self.b.inventory()
        self.accuracy = selected.get("accuracy_values", {})
        qa5 = selected.get("accuracy_preset") == "qa5"
        g = self.group("推荐方案", "适合通常能按准拼音的用户。关闭后恢复原模型、语法开关和排序参数，保留下载的文件。")
        toggle(g, "中文优先", qa5, lambda v: self.guard(lambda: self.change_qa5(v, models.get("pg100")), True),
               "QA5 · 使用 PG100 和万象 LTS，调整中文候选排序并关闭误触纠错")
        fused = selected["enabled"] and selected["mode"] == "fused"
        current = [selected["id_a"], selected["id_b"]] if fused else [
            selected["id_single"] if selected["enabled"] else selected["base"]]
        active = " + ".join(models[mid]["title"] for mid in current if mid in models)
        detail = "关闭中文优先后可切换其他模型或组合。" if qa5 else "首次使用可先下载 PG200，再点击「使用」。"
        g = self.group("推理方式", "在本机 CPU 运行。" + detail)
        self.local_ai_row(g, active or "尚未选择模型")
        if active:
            row(g, "组合推理" if fused else "单模型", active + ("  ·  A 占 %.0f%%" % (selected["weight_a"]*100)
                                                             if fused else ""))
        g = self.group()
        ids = list(models)
        names = [k.upper() if k.startswith("pg") else k.title() for k in ids]
        card = box(True, 8)
        card.set_sensitive(not qa5)
        card.add_css_class("syzygy")
        card.add_css_class("card")
        g.add(card)
        top = box()
        top.append(Gtk.Image(icon_name="insert-link-symbolic"))
        title = label("Syzygy  联合推理  ·  实验性", "heading")
        title.set_hexpand(True)
        top.append(title)
        p = Gtk.DropDown.new_from_strings(["自定义"] + [x["name"] for x in presets])
        top.append(p)
        card.append(top)
        caption = box()
        left = label("", "caption")
        left.set_hexpand(True)
        right = label("", "caption")
        caption.append(left)
        caption.append(right)
        card.append(caption)
        weight = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        weight.set_round_digits(0)
        weight.set_margin_start(3)
        weight.set_margin_end(3)
        weight.set_tooltip_text("拖动以设置模型 A 的占比")
        card.append(weight)
        line = box()
        a = Gtk.DropDown.new_from_strings(names)
        b = Gtk.DropDown.new_from_strings(names)
        for picker in (a, b):
            picker.set_hexpand(True)
            line.append(picker)
        card.append(line)
        schedule = Gtk.DropDown.new_from_strings(["依次使用全部线程", "并行平分线程", "并行各用全部线程"])
        schedule.set_selected(selected["schedule"])
        actions = box()
        schedule.set_hexpand(True)
        actions.append(schedule)
        card.append(actions)
        adjusting = False

        def changed(*_):
            nonlocal adjusting
            if adjusting:
                return
            adjusting = True
            x, y, w = a.get_selected(), b.get_selected(), round(weight.get_value())
            left.set_label(f"{names[x]}   ·   {w}%")
            right.set_label(f"{100-w}%   ·   {names[y]}")
            idx = next((i for i, v in enumerate(presets, 1) if
                        (v["a"], v["b"], round(v["weight_a"]*100)) == (ids[x], ids[y], w)), 0)
            p.set_selected(idx)
            adjusting = False

        def preset(*_):
            nonlocal adjusting
            if adjusting or not p.get_selected():
                return
            adjusting = True
            v = presets[p.get_selected()-1]
            a.set_selected(ids.index(v["a"]))
            b.set_selected(ids.index(v["b"]))
            weight.set_value(v["weight_a"]*100)
            adjusting = False
            changed()
        p.connect("notify::selected", preset)
        if selected["id_a"] in ids and selected["id_b"] in ids:
            a.set_selected(ids.index(selected["id_a"]))
            b.set_selected(ids.index(selected["id_b"]))
            weight.set_value(selected["weight_a"]*100)
            changed()
        else:
            p.set_selected(1)
        for picker in (a, b):
            picker.connect("notify::selected", changed)
        weight.connect("value-changed", changed)

        def apply():
            x, y = ids[a.get_selected()], ids[b.get_selected()]
            if x == y:
                self.toast("请使用两个不同的模型")
                return
            w, s = weight.get_value()/100, schedule.get_selected()

            def select():
                self.b.select(x, y, w, s)
            missing = [models[k] for k in (x, y) if not models[k]["available"]]
            if missing:
                self.ask("安装缺少的模型并使用组合？", "\n".join(m["title"] for m in missing),
                         "继续", lambda: self.download(missing, select))
            else:
                self.run("应用组合", select, lambda _: self.enabled())
        actions.append(button("应用组合", apply, "suggested-action"))

        for mid, m in models.items():
            if mid == "pg200":
                g = self.group("Suzu 通用模型", "下载或导入时同时校验权重和词表。")
            elif mid == "sophia":
                g = self.group("Pleroma 模型库", "每个模型都可以单独使用，也可以加入下方的双模型组合。")
            self.model_row(g, m, m["available"], mid in current,
                           qa5 and (mid == selected["base"] or mid in selected["restore_ids"]))

        g = self.group("语法模型", "万象 LTS 由本地 Rime Octagram 加载，可独立于 AI 排序使用。")
        installed = self.b.grammar.is_file()
        self.model_row(g, GRAMMAR, installed, qa5)
        if installed:
            def change(v):
                self.b.enable_grammar(v)
                self.notify_core()
            grammar = toggle(g, "上下文语法建议", qa5 or not self.b.patch.exists(),
                             lambda v: self.guard(lambda: change(v), True),
                             "由「中文优先」管理" if qa5 else "修改后重新部署输入方案")
            grammar.set_sensitive(not qa5)

    def model_row(self, group, m, available, active, restore=False):
        mid = m["id"]
        info = m.get("note", "中文语法建议") + f"  ·  {m['size']/1e6:.1f} MB"
        buttons = []
        if available:
            info += "  ·  已选中" if active else ("  ·  为原设置保留" if restore else "  ·  已安装")
            if mid != "wanxiang" and not self.accuracy:
                buttons.append(button("使用", lambda: self.run("切换模型", lambda: self.b.select(mid),
                                                             lambda _: self.enabled()), "suggested-action"))
            if not active and not restore:
                def remove():
                    self.b.remove(mid)
                    self.notify_core()
                    self.show_page(self.current)
                buttons.append(button("删除模型", lambda: self.ask("删除本地模型？", m["title"], "删除", remove, True),
                                      "flat", "user-trash-symbolic"))
        else:
            part = self.b.parts / (m["sha256"] + ".part")
            buttons.append(button("继续下载" if part.exists() else "下载",
                                  lambda: self.download([m]), "suggested-action" if mid == "pg200" else None))
        if not self.accuracy or not (active or restore):
            buttons.append(button("导入本地文件", lambda: self.import_model(m), "flat", "document-open-symbolic"))
        r = row(group, m["title"], info, *buttons)
        r.set_tooltip_text(m["file"] + "\nSHA-256  " + m["sha256"])

    def network_controls(self):
        g = self.group("互联网访问", "默认关闭。只在主动下载、检查更新或探测线路时发送请求。")
        prefs = self.b.network()

        def switch(v):
            self.b.preferences(internet=v)
            if not v:
                self.cancel.set()
            self.refresh_status()

        toggle(g, "允许访问互联网", prefs["internet"], lambda v: self.guard(lambda: switch(v), True),
               "只授权设置程序。关闭会取消当前传输，并阻止后续请求。")
        combo(g, "模型首选下载源", ["Hugging Face", "HF-Mirror"], prefs["source"],
              lambda v: self.guard(lambda: self.b.preferences(source=v), True))
        combo(g, "备用镜像优先级", ["Cloudflare 优先", "EdgeOne 优先"], prefs["mirror"],
              lambda v: self.guard(lambda: self.b.preferences(mirror=v), True))

        def probe():
            def run(t):
                t.probe()
                return t.results
            self.authorized("将向 GitHub、Hugging Face、HF-Mirror、Cloudflare 和 EdgeOne 各发一次 HEAD 请求。",
                            lambda: self.run("探测线路", run, lambda r: setattr(self, "results", r), network=True))
        row(g, "网络线路", "不跟随重定向，结果仅在本次会话中保留", button("探测线路", probe))
        for host, value in self.results.items():
            row(g, host, value)
