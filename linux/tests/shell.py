"""Exercise the real GNOME extension on a private headless Wayland display.

No desktop process, extension, config or active user's input is used. The
instrumentation below is inserted ONLY into the temporary test installation.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

UUID = "suzu-panel@local.suzu-ime"
ADDONS = "/usr/lib/x86_64-linux-gnu/fcitx5"

PROBE = """
        const path = GLib.get_home_dir() + '/';
        this.frameCount = (this.frameCount || 0) + 1;
        GLib.file_set_contents(path + 'probe', JSON.stringify([this.seq, this.left,
            this.top, this.width, this.height, this.units, r, this.frameCount, this.hits.map(h => h[4])]));
        if (GLib.file_test(path + 'select', GLib.FileTest.EXISTS)) {
            const index = Number(fileText(path + 'select'));
            const hit = this.hits.find(h => h[4] === (index === -3 ? 0 : index));
            if (hit) {
                GLib.unlink(path + 'select');
                const [a, b, cw, ch] = hit;
                const coords = [this.left + (a + cw / 2) * r, this.top + (b + ch / 2) * r];
                // This virtual pointer exists only in the disposable headless compositor.
                this.pointer = testPointer;
                this.pointer.notify_absolute_motion(GLib.get_monotonic_time(), ...coords);
                GLib.timeout_add(GLib.PRIORITY_DEFAULT, 75, () => {
                    const now = GLib.get_monotonic_time();
                    if (index === -3) {
                        this.pointer.notify_discrete_scroll(now, Clutter.ScrollDirection.UP, Clutter.ScrollSource.WHEEL);
                    } else {
                        this.pointer.notify_button(now, 1, Clutter.ButtonState.PRESSED);
                        this.pointer.notify_button(now + 1000, 1, Clutter.ButtonState.RELEASED);
                    }
                    return GLib.SOURCE_REMOVE;
                });
            }
        }
"""


def run(package):
    with tempfile.TemporaryDirectory(prefix="suzu-shell-") as root:
        home = Path(root)
        if package.is_dir():
            subprocess.run(["cmake", "--install", package], env={**os.environ, "DESTDIR": root},
                           check=True, stdout=subprocess.DEVNULL)
        else:
            subprocess.run(["dpkg-deb", "-x", package, root], check=True)
        extension = home / "usr/share/gnome-shell/extensions" / UUID / "extension.js"
        script = "let testPointer;\n" + extension.read_text()
        script = script.replace("            const updated = ", """
            const delay = GLib.get_home_dir() + '/delay';
            if (GLib.file_test(delay, GLib.FileTest.EXISTS)) {
                GLib.unlink(delay);
                await new Promise(resolve => GLib.timeout_add(GLib.PRIORITY_DEFAULT, 420, () => {
                    resolve();
                    return GLib.SOURCE_REMOVE;
                }));
            }
            const updated = """)
        script = script.replace("        this.seq = null;", """
        GLib.file_set_contents(GLib.get_home_dir() + '/probe', '[]');
        this.seq = null;""").replace("            actor.show();\n        }",
                                      "            actor.show();\n        }\n" + PROBE)
        script = script.replace("    enable() {", """    enable() {
        const seat = global.stage.get_context().get_backend().get_default_seat();
        testPointer = seat.create_virtual_device(Clutter.InputDeviceType.POINTER_DEVICE);
        testPointer.notify_absolute_motion(GLib.get_monotonic_time(), 640, 420);
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1500, () => {
            Main.overview.hide();
            const windows = global.get_window_actors().map(a => a.meta_window);
            const app = windows.find(w => w.get_title() === 'Suzu synthetic test');
            if (app)
                Main.activateWindow(app);
            return GLib.SOURCE_REMOVE;
        });""")
        extension.write_text(script)
        cfg = home / ".config/fcitx5"
        cfg.mkdir(parents=True)
        (cfg / "profile").write_text(
            "[Groups/0]\nName=Default\nDefault Layout=us\nDefaultIM=suzu\n\n"
            "[Groups/0/Items/0]\nName=keyboard-us\n\n[Groups/0/Items/1]\nName=suzu\n\n"
            "[GroupOrder]\n0=Default\n")
        env = dict(PATH="/usr/bin:/bin", HOME=root, LANG="C.UTF-8", XDG_RUNTIME_DIR=root,
                   XDG_DATA_DIRS=root + "/usr/share:/usr/share", XDG_SESSION_TYPE="wayland",
                   GSETTINGS_BACKEND="keyfile", GTK_A11Y="none", GSK_RENDERER="cairo",
                   LIBGL_ALWAYS_SOFTWARE="1", WAYLAND_DISPLAY="wayland-suzu",
                   FCITX_ADDON_DIRS=root + ADDONS + ":" + ADDONS)
        subprocess.run(["dbus-run-session", "--", "python3", "-I", __file__, "--session", root],
                       env=env, check=True, timeout=130)


def session(home):
    assert Path.home() == home == Path(os.environ["XDG_RUNTIME_DIR"])
    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import GLib, Gio
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    context = GLib.MainContext.default()
    name = "org.fcitx.Fcitx5"

    def call(dest, path, iface, method, signature=None, args=()):
        params = GLib.Variant(signature, args) if signature else None
        return bus.call_sync(dest, path, iface, method, params, None,
                             Gio.DBusCallFlags.NO_AUTO_START, 3000, None).unpack()

    def wait(test, seconds=5):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            while context.pending():
                context.iteration(False)
            if test():
                return
            time.sleep(.03)
        raise TimeoutError

    def owner(dest, proc):
        if proc.poll() is not None:
            raise RuntimeError("Service exited early")
        try:
            return call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                        "GetConnectionUnixProcessID", "(s)", (dest,))[0] == proc.pid
        except GLib.Error:
            return False

    Gio.Settings.new("org.gnome.shell").set_string("welcome-dialog-last-shown-version", "99.0")
    shell = subprocess.Popen(["gnome-shell", "--wayland", "--headless", "--no-x11",
                              "--virtual-monitor", "1600x1000", "--wayland-display", "wayland-suzu"])
    fcitx = None
    try:
        wait(lambda: owner("org.gnome.Shell", shell), 16)
        from gi.repository import Gtk
        sys.path.insert(0, str(home / ADDONS[1:] / "suzu/settings"))
        from controls import shell_extension
        wait(lambda: shell_extension().get("state") in (1, 2, 6))
        print("Detected extension", shell_extension()["state"], flush=True)
        assert shell_extension("EnableExtension")
        wait(lambda: shell_extension().get("state") in (1, 3))
        assert shell_extension()["state"] == 1, shell_extension().get("error")
        window = Gtk.Window(title="Suzu synthetic test", default_width=500, default_height=300)
        from appearance_preview import Preview
        preview = Preview({}, home, animate=False)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content.append(Gtk.Entry())
        content.append(preview)
        window.set_child(content)
        window.present()
        wait(lambda: preview.picture.texture is not None)
        preview_width = preview.picture.texture.get_width()
        time.sleep(2.0)
        fcitx = subprocess.Popen(["fcitx5", "-D", "-k", "--disable=all",
                                  "--enable=keyboard,dbus,dbusfrontend,suzu"])
        wait(lambda: owner(name, fcitx))
        ic, _ = call(name, "/org/freedesktop/portal/inputmethod", "org.fcitx.Fcitx.InputMethod1",
                     "CreateInputContext", "(a(ss))", ([("program", "suzu-test"), ("display", "wayland:")],))
        iface = "org.fcitx.Fcitx.InputContext1"

        def invoke(method, *args):
            return call(name, ic, iface, method, *args)

        def key(letter):
            code = ord(letter) if isinstance(letter, str) else letter
            ok = invoke("ProcessKeyEvent", "(uuubu)", (code, 0, 0, False, 0))[0]
            invoke("ProcessKeyEvent", "(uuubu)", (code, 0, 0, True, 0))
            return ok

        def probe():
            path = home / "probe"
            return json.loads(path.read_bytes()) if path.exists() else []

        commits = []
        bus.signal_subscribe(name, iface, "CommitString", ic, None, 0,
                             lambda *args: commits.append(args[5].unpack()[0]))
        native = []
        bus.signal_subscribe(name, iface, "UpdateClientSideUI", ic, None, 0,
                             lambda *args: native.append(len(args[5].unpack()[4])))
        capabilities = (1 << 24) | (1 << 39) | 2
        invoke("SetCapability", "(t)", (capabilities,))
        invoke("FocusIn")
        invoke("SetCursorRect", "(iiii)", (40, 30, 1, 20))
        subprocess.run(["fcitx5-remote", "-s", "suzu"], check=True)
        wait(lambda: key("n"), 80)
        for letter in "ihao":
            assert key(letter)
        wait(lambda: probe() and -2 in probe()[-1])
        before = probe()
        assert before[3] > 100 and before[4] > 20
        assert before[5:7] == [120, 1]
        invoke("SetCursorRect", "(iiii)", (80, 60, 1, 20))
        wait(lambda: probe() and probe()[1:3] == [before[1] + 40, before[2] + 30])
        # Missing geometry temporarily uses the native list. The old page
        # must reappear with a fresh serial without another key event.
        invoke("SetCursorRect", "(iiii)", (0, 0, 0, 0))
        wait(lambda: not probe() and native and native[-1] > 0)
        invoke("SetCursorRect", "(iiii)", (80, 60, 1, 20))
        wait(lambda: probe() and not native[-1])
        assert probe()[0] != before[0] and probe()[-1] == before[-1]
        before = probe()

        # Only the disposable compositor can own this display. Change its
        # scale temporarily while the same static composition is visible.
        display = "org.gnome.Mutter.DisplayConfig"
        if not owner(display, shell):
            raise RuntimeError("Refusing to change an unrelated display")

        def monitor(method, *args):
            return call(display, "/org/gnome/Mutter/DisplayConfig", display, method, *args)

        serial, outputs, _, _ = monitor("GetCurrentState")
        identity, modes, _ = outputs[0]
        mode = next(m for m in modes if m[-1].get("is-current"))
        assert len(outputs) == 1 and 1.25 in mode[5]
        monitor("ApplyMonitorsConfig", "(uua(iiduba(ssa{sv}))a{sv})",
                (serial, 1, [(0, 0, 1.25, 0, True, [(identity[0], mode[0], {})])], {}))
        wait(lambda: probe() and probe()[5] == 150)
        wait(lambda: preview.picture.density == 1.25)
        assert preview.picture.texture.get_width() > preview_width
        scaled = probe()
        assert scaled[0] == before[0] and scaled[3] > before[3] and scaled[6] == .8
        for v in scaled[1:3]:
            assert abs(v * 1.25 - round(v * 1.25)) < .001
        print("125% native pixels, panel and preview", before[3:5], scaled[3:5], flush=True)

        (home / "select").write_text("-2")
        invoke("SetCursorRect", "(iiii)", (80, 62, 1, 20))
        wait(lambda: probe() and -1 in probe()[-1])
        (home / "select").write_text("-3")  # scroll back up
        invoke("SetCursorRect", "(iiii)", (80, 63, 1, 20))
        wait(lambda: probe() and -1 not in probe()[-1])
        (home / "select").write_text("0")
        invoke("SetCursorRect", "(iiii)", (80, 64, 1, 20))
        wait(lambda: commits == ["你好"] and not probe())
        from theme_store import read_theme
        themes = home / ADDONS[1:] / "suzu/themes"
        for stem in ("SakuraNap", "StarlitSnow", "cream-studio"):
            read_theme(themes / (stem + ".zip")).apply(home / ".local/share/suzu-fcitx5")
            for letter in "nihao":
                assert key(letter)
            wait(probe)
            first = probe()
            wait(lambda: probe() and probe()[-2] >= first[-2] + 3)
            print("Animated", stem, probe()[3:5], flush=True)
            assert key(0xff1b)
            wait(lambda: not probe())
        assert key("n")
        wait(probe)
        invoke("FocusOut")
        wait(lambda: not probe())
        time.sleep(.2)
        assert not probe()
        invoke("FocusIn")
        assert key("n")
        wait(probe)
        invoke("SetCapability", "(t)", (2 | (1 << 36),))
        wait(lambda: not probe())
        assert not key("a")
        invoke("SetCapability", "(t)", (capabilities,))
        assert key("a")
        wait(probe)
        assert key(0xff1b)
        wait(lambda: not probe())
        native.clear()
        (home / "delay").touch()
        slow = time.monotonic()
        assert key("n")
        wait(probe)
        assert time.monotonic() - slow >= .4 and not any(native)
        assert shell_extension("DisableExtension")
        wait(lambda: shell_extension()["state"] != 1)
        wait(lambda: not probe() and native and native[-1] > 0)
        assert key("i") and key("h") and key("a") and key("o") and key(" ")
        wait(lambda: commits == ["你好", "你好"])
        for letter in "nihao":
            assert key(letter)
        wait(lambda: native[-1] > 0)
        time.sleep(1)  # let the helper attempt Attach while the object is absent
        assert not probe()
        started = time.monotonic()
        assert shell_extension("EnableExtension")
        wait(lambda: probe() and not native[-1], 3)
        print("Restored without a key in %.2fs" % (time.monotonic() - started), flush=True)
        assert owner(name, fcitx) and -2 in probe()[-1]
        assert key(" ")
        wait(lambda: commits == ["你好"] * 3 and not probe())
        # Losing focus while the panel is hidden must discard the page.
        assert key("n")
        wait(probe)
        invoke("SetCursorRect", "(iiii)", (0, 0, 0, 0))
        wait(lambda: not probe() and native[-1] > 0)
        invoke("FocusOut")
        invoke("SetCursorRect", "(iiii)", (80, 60, 1, 20))
        time.sleep(.2)
        assert not probe() and commits == ["你好"] * 3
        invoke("DestroyIC")
        subprocess.run(["fcitx5-remote", "-e"], check=True)
        fcitx.wait(timeout=5)
        window.destroy()
        print("GNOME Shell passed: display, cursor, paging, mouse, wheel, animation, focus, sensitive, delay, reconnect")
    finally:
        for proc in (fcitx, shell):
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


if __name__ == "__main__":
    if sys.argv[1] == "--session":
        session(Path(sys.argv[2]))
    else:
        run(Path(sys.argv[1]))
