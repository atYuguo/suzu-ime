"""Exercise the extracted DEB with the real Fcitx daemon and a private D-Bus."""
from pathlib import Path
import os
import runpy
import subprocess
import sys
import tempfile
import time


def run_package(deb):
    with tempfile.TemporaryDirectory(prefix="suzu-dbus-") as tmp:
        home = Path(tmp)
        subprocess.run(["dpkg-deb", "-x", deb, tmp], check=True)
        cfg = home / ".config/fcitx5"
        cfg.mkdir(parents=True)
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
                       env=env, check=True, timeout=45)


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
        settings = runpy.run_path(str(launcher), run_name="suzu_settings")
        initial = settings["read_settings"]()
        assert initial == dict(LocalAI=False, Simplified=True, Horizontal=True, Comments=True)
        settings["write_setting"]("Comments", False)
        settings["write_setting"]("Horizontal", False)
        assert settings["read_settings"]() == dict(initial, Comments=False, Horizontal=False)
        settings["write_setting"]("Horizontal", True)
        assert settings["read_settings"]() == dict(initial, Comments=False)
        settings["write_setting"]("Comments", True)
        assert settings["read_settings"]() == initial

        ic, _ = call(name, "/org/freedesktop/portal/inputmethod", "org.fcitx.Fcitx.InputMethod1",
                     "CreateInputContext", "(a(ss))", ([("program", "suzu-test"), ("display", "wayland:")],))
        iface = "org.fcitx.Fcitx.InputContext1"

        def invoke(method, *args):
            return call(name, ic, iface, method, *args)

        def key(c, state=0):
            sym = ord(c) if isinstance(c, str) else c
            handled = invoke("ProcessKeyEvent", "(uuubu)", (sym, 0, state, False, 0))[0]
            invoke("ProcessKeyEvent", "(uuubu)", (sym, 0, state, True, 0))
            return handled

        commits = []
        conn.signal_subscribe(name, iface, "CommitString", ic, None, 0,
                              lambda *a: commits.append(a[5].unpack()[0]))
        invoke("SetCapability", "(t)", (2,))
        invoke("FocusIn")
        subprocess.run(["fcitx5-remote", "-s", "suzu"], check=True)
        assert subprocess.check_output(["fcitx5-remote", "-n"]).strip() == b"suzu"
        deadline = time.monotonic() + 20
        while not key("n"):
            if time.monotonic() > deadline:
                raise RuntimeError("No input after initial deployment")
            time.sleep(0.05)
        for c in "ihao ":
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
        invoke("FocusOut")
        invoke("DestroyIC")
        context = GLib.MainContext.default()
        while context.pending():
            context.iteration(False)
        assert commits == ["你好", "中国", "hello", "test"], commits
        print("Suzu DEB passed: settings, sensitive fields, Num Lock editing and English commits")
        subprocess.run(["fcitx5-remote", "-e"], check=True)
        proc.wait(timeout=5)
    finally:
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
