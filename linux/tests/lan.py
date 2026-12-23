"""Optional loopback-only test. Never uses a desktop profile or LAN listener."""
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "settings"))
from backend import Backend
from lan import GLib, Sync


def wait_for(condition):
    deadline = time.monotonic() + 12
    while not condition():
        if time.monotonic() > deadline:
            raise TimeoutError("Timed out waiting for the local peer")
        GLib.MainContext.default().iteration(False)
        time.sleep(.01)


def test(home):
    library = Path(sys.argv[1]).resolve()
    left, right = [Backend(library, home / name) for name in ("left", "right")]
    left.save({"suzu_personal/recent": False})
    (left.data / "emoji_custom.txt").write_text("nihao\t你好呀\n")
    codes, synced = {}, []

    def event(owner, name, payload):
        if name == "pair_code":
            codes[owner] = payload
        elif name == "synced":
            synced.append(payload)
    a, b = Sync(left, "left", event, 0), Sync(right, "right", event, 0)
    try:
        a.pair("127.0.0.1", b.port.value, True)
        wait_for(lambda: len(codes) == 2)
        assert codes[a]["code"] == codes[b]["code"]
        for peer in (a, b):
            peer.action("confirm", codes[peer]["peer"], True)
        wait_for(lambda: a.peers() and b.peers())
        for peer in (a, b):
            assert not peer.peers()[0]["mapping"]
        def sync():
            synced.clear()
            a.action("now", codes[a]["peer"], b"127.0.0.1", b.port.value)
            wait_for(lambda: len(synced) == 2)
            assert all(x["ok"] for x in synced), synced
        sync()
        assert not right.read()["suzu_personal/recent"]
        assert not (right.data / "emoji_custom.txt").exists()
        for peer in (a, b):
            peer.action("set_peer", codes[peer]["peer"], b'{"mapping":true}')
        sync()
        assert "你好呀" in (right.data / "emoji_custom.txt").read_text()
        assert not left.network()["internet"] and not right.network()["internet"]
    finally:
        a.close()
        b.close()


os.umask(0o077)
with tempfile.TemporaryDirectory() as tmp:
    test(Path(tmp))
print("Loopback pair, sync, and per-peer mapping permissions passed")
