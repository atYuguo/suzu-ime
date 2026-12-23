"""Exercise the extracted DEB with the real Fcitx daemon and a private D-Bus."""
from pathlib import Path
import os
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
        ic, _ = call(name, "/org/freedesktop/portal/inputmethod", "org.fcitx.Fcitx.InputMethod1",
                     "CreateInputContext", "(a(ss))", ([("program", "suzu-test"), ("display", "wayland:")],))
        iface = "org.fcitx.Fcitx.InputContext1"

        def invoke(method, *args):
            return call(name, ic, iface, method, *args)

        def key(c):
            return invoke("ProcessKeyEvent", "(uuubu)", (ord(c), 0, 0, False, 0))[0]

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
        invoke("FocusOut")
        invoke("DestroyIC")
        context = GLib.MainContext.default()
        while context.pending():
            context.iteration(False)
        assert commits == ["你好", "中国"], commits
        print("Suzu DEB passed, including the sensitive input transition")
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
