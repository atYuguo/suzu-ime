"""Exercise the extracted DEB with the real Fcitx daemon and a private D-Bus."""
from pathlib import Path
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import time


def run_package(deb):
    with tempfile.TemporaryDirectory(prefix="suzu-dbus-") as tmp:
        home = Path(tmp)
        if Path(deb).is_dir():
            subprocess.run(["cmake", "--install", deb], env={**os.environ, "DESTDIR": tmp}, check=True)
        else:
            subprocess.run(["dpkg-deb", "-x", deb, tmp], check=True)
        cfg = home / ".config/fcitx5"
        cfg.mkdir(parents=True)
        (cfg / "config").write_text("""[Hotkey]
ModifierOnlyKeyTimeout=250

[Hotkey/AltTriggerKeys]
0=Shift_L
""")
        (cfg / "profile").write_text("""[Groups/0]
Name=Default
Default Layout=us
DefaultIM=suzu

[Groups/0/Items/0]
Name=keyboard-us
Layout=

[Groups/0/Items/1]
Name=suzu
Layout=

[GroupOrder]
0=Default
""")
        addons = "/usr/lib/x86_64-linux-gnu/fcitx5"
        env = {
            "PATH": "/usr/bin:/bin",
            "XDG_RUNTIME_DIR": tmp,
            "HOME": tmp,
            "LANG": "C.UTF-8",
            "XDG_DATA_DIRS": tmp + "/usr/share:/usr/share",
            "FCITX_ADDON_DIRS": tmp + addons + ":" + addons,
        }
        subprocess.run(["dbus-run-session", "--", "python3", "-I", __file__, "--session", tmp],
                       env=env, check=True, timeout=150)


def stage_addon(backend):
    # Distinct from both the bundled vocabulary and the likely sentence output.
    sample = backend.data / "moegirl.dict.yaml"
    sample.write_text("---\nname: moegirl\n...\n铃喵星球\tling miao xing qiu\t17\n")
    preview = backend.call("dicts_preview_json", backend.data, backend.shared, sample)
    backend.update_dict("commit", preview["token"],
                        dict(id="moegirl", name="萌娘百科", mode="supplement", enabled=True))


def window_test(settings):
    from gi.repository import Adw, GLib, Gtk
    from unittest.mock import patch
    app = Adw.Application(application_id="org.suzu.Fcitx5Settings")
    assert app.register()
    settings["activate"](app)
    win = app.get_active_window()
    assert win and win.get_title() == "Suzu 设置"
    assert not win.b.network()["internet"]
    from gallery_library import Library
    from theme_store import load_active
    style, images = load_active(win.b.data)
    assert (images / style["widgetImage"]).is_file() and style["backgroundScroll"]
    library = Library(win.b.data)
    assert library.active() == library.entries()[0].digest

    def tree(widget):
        yield widget
        child = widget.get_first_child()
        while child:
            yield from tree(child)
            child = child.get_next_sibling()

    def preference(title, kind=Adw.SwitchRow):
        return next(w for w in tree(win.page) if isinstance(w, kind) and w.get_title() == title)

    def switch_qa5(enabled):
        preference("中文优先").set_active(enabled)
        deadline = time.monotonic() + 10
        while win.busy:
            assert time.monotonic() < deadline
            GLib.MainContext.default().iteration(False)
            time.sleep(.01)
        assert preference("中文优先").get_active() == enabled, errors
        assert len(errors) == 1 and "重新部署" in errors.pop()
        assert not any(settings["read_settings"]()[k] for k in ("LocalAI", "ReadContext", "CursorSwap"))

    def test_qa5():
        assert "qa5" in win.rows["models"].words and not preference("中文优先").get_active()
        with patch.object(win, "ask") as ask:
            preference("中文优先").set_active(True)
            ask.assert_called_once()
            assert "PG100" in ask.call_args.args[1] and "万象" in ask.call_args.args[1]
            ask.call_args.kwargs["reject"]()
            assert not preference("中文优先").get_active() and not win.busy
        assets = runpy.run_path(str(Path(__file__).with_name("fixture.py")))["qa5_assets"]
        with tempfile.TemporaryDirectory() as tmp, patch.object(win, "b", settings["Backend"](
                settings["resources"], Path(tmp))), assets(win.b) as (weights, vocab, gram):
            pg = win.b.inventory()[0]["pg100"]
            (win.b.models / pg["file"]).write_bytes(weights)
            (win.b.models / "PG100.vocab.txt").write_bytes(vocab)
            win.b.grammar.write_bytes(gram)
            win.b.enable_grammar(False)
            win.b.save({"llm_rerank/typo": True, "llm_rerank/unified/top_gate": 2.1})
            win.show_page("models")
            switch_qa5(True)
            for title in ("上下文语法建议", "本地 AI 重排"):
                assert preference(title).get_active() and not preference(title).get_sensitive()
            win.show_page("features")
            assert not preference("误触纠错").get_active() and not preference("误触纠错").get_sensitive()
            win.show_page("ranking")
            assert not preference("本地 AI 重排").get_sensitive() and not preference("读取光标前文").get_sensitive()
            gate = preference("首位门控", Adw.SpinRow)
            assert gate.get_value() == .3 and not gate.get_sensitive()
            backup = Path(tmp) / "settings.json"
            with patch.object(win, "toast"):
                win.export(backup)
            original = json.loads(backup.read_text())
            assert original["settings"]["llm_rerank/unified/top_gate"] == 2.1
            assert original["settings"]["llm_rerank/typo"] and not original["appearance"]["LocalAI"]
            assert "accuracy_preset" not in original["settings"]
            with patch.object(win, "ask") as ask:
                reset = next(w for w in tree(win.page) if isinstance(w, Gtk.Button) and w.get_label() == "恢复默认")
                reset.emit("clicked")
                ask.call_args.args[3]()
                assert win.b.read()["llm_rerank/unified/top_gate"] == 2.1
            win.show_page("appearance")
            limit = preference("整句候选上限", Adw.SpinRow)
            assert limit.get_value() == 5 and not limit.get_sensitive()
            assert preference("模糊音候选上限", Adw.SpinRow).get_sensitive()
            win.show_page("models")
            switch_qa5(False)
            assert not preference("上下文语法建议").get_active()
            assert not preference("本地 AI 重排").get_active() and preference("本地 AI 重排").get_sensitive()
            assert win.b.read()["llm_rerank/typo"] and win.b.read()["llm_rerank/unified/top_gate"] == 2.1
            assert not win.b.routes.exists()
        win.show_page("models")

    errors = []
    win.toast = errors.append
    for tag in win.rows:
        win.show_page(tag)
        while GLib.MainContext.default().pending():
            GLib.MainContext.default().iteration(False)
        assert not errors, (tag, errors)
        if tag == "models":
            assert len(win.b.inventory()[0]) == 7
            test_qa5()
        if tag == "ranking":
            assert not preference("读取光标前文").get_active()
            assert not preference("光标换词").get_sensitive()
            preference("本地 AI 重排").set_active(True)
            with patch.object(win, "ask") as ask:
                preference("读取光标前文").set_active(True)
                ask.assert_called_once()
                ask.call_args.kwargs["reject"]()
                assert not settings["read_settings"]()["ReadContext"]
                preference("读取光标前文").set_active(True)
                ask.call_args.args[3]()
                assert settings["read_settings"]()["ReadContext"]
                preference("光标换词").set_active(True)
                ask.call_args.args[3]()
                assert settings["read_settings"]()["CursorSwap"]
            preference("读取光标前文").set_active(False)
            assert not settings["read_settings"]()["CursorSwap"]
            preference("本地 AI 重排").set_active(False)
        if tag == "dicts":
            for title in ("萌娘百科", "口语句式"):
                item, = (w for w in tree(win.page) if isinstance(w, Adw.ActionRow) and w.get_title() == title)
                download, = (w for w in tree(item) if isinstance(w, Gtk.Button) and w.get_label() == "下载并启用")
                with patch.object(win, "ask") as ask:
                    download.emit("clicked")
                    ask.assert_called_once()
                    assert title in ask.call_args.args[1]
                    ask.call_args.kwargs["reject"]()
            assert not win.b.dicts()["dicts"] and not win.busy
            stage_addon(win.b)
            win.show_page("dicts")
            switch, = (w for w in tree(win.page) if isinstance(w, Adw.SwitchRow) and w.get_title() == "萌娘百科")
            assert switch.get_active()
            assert not any(isinstance(w, Adw.PreferencesGroup) and w.get_title() == "萌娘百科" for w in tree(win.page))
        if tag == "gallery":
            assert len(library.entries()) == 3 and all(e.signature for e in library.entries())
        if tag == "appearance":
            tabs = next(w for w in tree(win) if isinstance(w, Adw.ToggleGroup))
            assert tabs.get_n_toggles() == 7
            for index in range(6, -1, -1):
                tabs.set_active(index)
                while GLib.MainContext.default().pending():
                    GLib.MainContext.default().iteration(False)
            assert not errors, errors
            custom = next(w for w in tree(win) if isinstance(w, Adw.SwitchRow)
                          and w.get_title() == "Suzu 自绘候选窗")
            custom.set_active(False)
            assert not settings["read_settings"]()["CustomPanel"]
            custom.set_active(True)
            switch = next(w for w in tree(win) if isinstance(w, Adw.SwitchRow) and w.get_title() == "拼音注释")
            switch.set_active(False)
            assert not settings["read_settings"]()["Comments"]
            switch.set_active(True)
    assert not win.b.routes.exists()
    win.close()
    print("All settings pages passed")


def session(tmp):
    from gi.repository import Gio, GLib

    if os.environ.get("HOME") != tmp or os.environ.get("XDG_RUNTIME_DIR") != tmp:
        raise RuntimeError("Missing test home")
    conn = Gio.bus_get_sync(Gio.BusType.SESSION)
    name = "org.fcitx.Fcitx5"
    proc = subprocess.Popen(["fcitx5", "-D", "-k", "--disable=all",
                             "--enable=keyboard,dbus,dbusfrontend,suzu"])

    def call(dest, path, interface, method, signature=None, args=()):
        params = GLib.Variant(signature, args) if signature else None
        return conn.call_sync(dest, path, interface, method, params, None, 0, 5000, None).unpack()

    display = None
    try:
        # Never control an existing desktop daemon.
        deadline = time.monotonic() + 5
        while True:
            try:
                pid, = call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                            "GetConnectionUnixProcessID", "(s)", (name,))
                break
            except GLib.Error:
                if time.monotonic() > deadline or proc.poll() is not None:
                    raise
                time.sleep(0.05)
        if pid != proc.pid:
            raise RuntimeError("Fcitx service does not belong to the test process")
        # The launcher must work even before the first activation of the IM.
        desktop = Path(tmp) / "usr/share/applications/org.suzu.Fcitx5Settings.desktop"
        assert "Exec=suzu-settings" in desktop.read_text()
        launcher = Path(tmp) / "usr/bin/suzu-settings"
        assert os.access(launcher, os.X_OK)
        if shutil.which("gtk4-broadwayd"):
            os.environ.update(GDK_BACKEND="broadway", BROADWAY_DISPLAY=":17", GTK_A11Y="none",
                              GSETTINGS_BACKEND="memory", GSK_RENDERER="cairo")
            display = subprocess.Popen(["gtk4-broadwayd", "--unixsocket", tmp + "/ui.sock", ":17"])
            for _ in range(40):
                if (Path(tmp) / "ui.sock").exists():
                    break
                time.sleep(.05)
            settings = runpy.run_path(str(launcher), run_name="suzu_settings")
            window_test(settings)
        else:
            settings = runpy.run_path(str(launcher), run_name="suzu_settings")
            stage_addon(settings["Backend"](settings["resources"]))
        initial = settings["read_settings"]()
        assert initial == dict(LocalAI=False, ReadContext=False, CursorSwap=False,
                               Simplified=True, Horizontal=True, Comments=True,
                               Badge=True, CustomPanel=True, ClientPreedit=True, Emoji=True, AsciiPunct=False)
        settings["write_setting"]("Comments", False)
        settings["write_setting"]("Horizontal", False)
        assert settings["read_settings"]() == dict(initial, Comments=False, Horizontal=False)
        settings["write_setting"]("Horizontal", True)
        assert settings["read_settings"]() == dict(initial, Comments=False)
        settings["write_setting"]("Comments", True)
        assert settings["read_settings"]() == initial
        backend = settings["Backend"](settings["resources"])
        runpy.run_path(str(Path(__file__).with_name("fixture.py")))["make_model"](backend.data)

        ic, _ = call(name, "/org/freedesktop/portal/inputmethod", "org.fcitx.Fcitx.InputMethod1",
                     "CreateInputContext", "(a(ss))", ([("program", "suzu-test"), ("display", "wayland:")],))
        iface = "org.fcitx.Fcitx.InputContext1"

        def invoke(method, *args):
            return call(name, ic, iface, method, *args)

        def event(c, state, release):
            sym = ord(c) if isinstance(c, str) else c
            return invoke("ProcessKeyEvent", "(uuubu)", (sym, 0, state, release, 0))[0]

        def key(c, state=0):
            handled = event(c, state, False)
            event(c, state, True)
            return handled

        commits = []
        conn.signal_subscribe(name, iface, "CommitString", ic, None, 0,
                              lambda *a: commits.append(a[5].unpack()[0]))
        invoke("SetCapability", "(t)", (2,))
        invoke("FocusIn")
        subprocess.run(["fcitx5-remote", "-s", "suzu"], check=True)
        assert subprocess.check_output(["fcitx5-remote", "-n"]).strip() == b"suzu"
        deadline = time.monotonic() + 95
        while not key("n"):
            if time.monotonic() > deadline:
                raise RuntimeError("No input after initial deployment")
            time.sleep(0.05)
        for c in "ihao ":
            assert key(c)
        for c in "lingmiaoxingqiu ":
            assert key(c)
        invoke("SetCapability", "(t)", (2 | (1 << 36),))
        assert not key("x")
        invoke("SetCapability", "(t)", (2,))
        for c in "zhongguo ":
            assert key(c)
        num_lock = 1 << 4
        backspace, escape, enter, kp_enter = 0xff08, 0xff1b, 0xff0d, 0xff8d
        for c in ("n", "i", escape, "h", "e", "l", "x", backspace, "l", "o", enter,
                  "a", backspace, "t", "e", "s", "t", kp_enter):
            assert key(c, num_lock), c
        for sym in (backspace, escape, enter, kp_enter):
            assert not key(sym, num_lock), sym

        # Left Shift belongs to Fcitx. Overlapping modifiers can deliver a
        # different sequence to Rime than a normal switch in either direction.
        shift_l, shift_r, caps_lock = 0xffe1, 0xffe2, 0xffe5
        for expected in ("keyboard-us", "suzu"):
            event(shift_l, 0, False)
            event(shift_l, 1, True)
            assert call(name, "/controller", "org.fcitx.Fcitx.Controller1", "CurrentInputMethod") == (expected,)
        assert key("n") and key(escape)
        event(shift_l, 0, False)
        event(shift_r, 1, False)
        event(shift_l, 1, True)
        event(shift_r, 1, True)
        assert key("n") and key(escape)
        key(caps_lock)
        key(caps_lock, 2)
        assert key("n") and key(escape)
        # A deliberate switch via F4 still works until the input loses focus.
        assert key(0xffc1) and key("2") and key("2")
        assert not key("n")
        invoke("FocusOut")
        invoke("FocusIn")
        assert key("n") and key(escape)
        # The modifier bits on shortcuts are still delivered to the engine.
        assert key("4", 4 | 1)
        for c in "zhongguo ":
            assert key(c)
        assert key("4", 4 | 1)

        # Settings app and worker must share a deployed schema, not just JSON.
        build = backend.dicts()["build"]
        assert build["active_entries"] == 1 and build["active_user_entries"] == 0, build
        from controls import patch_config
        backend.save({"suzu_shuangpin/scheme": 1, "suzu_shuangpin/raw_preedit": True})
        (backend.data / "suzu_linux.yaml").write_text("patch:\n  menu/page_size: 7\n")
        patch_config({"Simplified": False})
        deadline = time.monotonic() + 60
        while not key("v"):
            if time.monotonic() > deadline:
                raise RuntimeError("No input after changing schema")
            time.sleep(0.1)
        assert not (backend.data / ".deploy").exists()
        deployed = (backend.data / "build/rime_ice.schema.yaml").read_text()
        assert "page_size: 7" in deployed
        for c in "sgo ":  # 小鹤双拼 zhong guo
            assert key(c), c
        # Exercise the Fcitx D-Bus frontend too. Its delete and commit are
        # asynchronous, unlike the synchronous mock in surrounding.cpp.
        context = GLib.MainContext.default()
        while context.pending():
            context.iteration(False)
        assert commits == ["你好", "铃喵星球", "中国", "hello", "test", "中國", "中國"], commits
        commits.clear()
        menus, deletes = [], []
        conn.signal_subscribe(name, iface, "UpdateClientSideUI", ic, None, 0,
                              lambda *a: menus.append(a[5].unpack()))
        conn.signal_subscribe(name, iface, "DeleteSurroundingText", ic, None, 0,
                              lambda *a: deletes.append(a[5].unpack()))
        invoke("SetCapability", "(t)", (2 | (1 << 6) | (1 << 39),))
        patch_config(dict(LocalAI=True, CustomPanel=False, ReadContext=True, CursorSwap=True))
        assert key("n") and key(escape)
        invoke("SetSurroundingText", "(suu)", ("你", 1, 1))
        invoke("SetSurroundingTextPosition", "(uu)", (0, 0))
        deadline = time.monotonic() + 5
        retry = time.monotonic() + 1
        while not menus or "光标换词" not in str(menus[-1]):
            if time.monotonic() > deadline:
                raise RuntimeError("Missing cursor replacement menu")
            if time.monotonic() >= retry:
                assert key(".", 4 | 8)  # Ctrl+Alt+.
                retry = time.monotonic() + 1
            context.iteration(False)
            time.sleep(.01)
        assert not deletes and not commits
        assert key("1")
        invoke("FocusOut")
        invoke("DestroyIC")
        while context.pending():
            context.iteration(False)
        assert deletes == [(0, 1)] and len(commits) == 1 and commits[0] != "你", (deletes, commits)
        print("Suzu DEB passed: settings, dictionaries, sensitive fields, editing, English and cursor replacement")
        subprocess.run(["fcitx5-remote", "-e"], check=True)
        proc.wait(timeout=5)
    finally:
        if display is not None:
            display.terminate()
            display.wait(timeout=3)
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--session":
        session(sys.argv[2])
    elif len(sys.argv) == 2:
        run_package(sys.argv[1])
    else:
        sys.exit("usage: python3 -I package.py path/to/fcitx5-suzu.deb")
