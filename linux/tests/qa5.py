"""Optional offline QA5 test. Copy only the three model assets and two vocabularies."""
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time

resources, source = (Path(p).resolve() for p in sys.argv[1:])
sys.path.insert(0, str(resources / "settings"))
from backend import Backend, GRAMMAR


def exercise(b, channel):
    def request(op, value=0):
        channel.sendall(struct.pack("=5i", op, value, 1 if op == 0 else 0, 1, 0))
        reply = channel.recv(65536)
        status, _, _, _, _, _, count, ai = struct.unpack_from("=8i", reply)
        assert status in (1, 2) and 0 <= count <= 16, (status, count)
        return status, count, ai

    def activate(local_ai, expected):
        deadline = time.monotonic() + 90
        while request(0, int(local_ai))[0] == 1:
            assert time.monotonic() < deadline, "deployment timed out"
            time.sleep(.1)
        deadline = time.monotonic() + 10
        while True:
            for c in "nihao":
                _, count, ai = request(2, ord(c))
            assert count
            request(2, 0xff1b)
            if not expected:
                assert ai == 0, ai
                return
            loaded = b.selection().get("status", {}).get("loaded", {})
            if ai == 3 and loaded.get("mode") == expected:
                return loaded
            assert time.monotonic() < deadline, (ai, loaded, expected)
            time.sleep(.05)

    schema = b.data / "build/rime_ice.schema.yaml"
    activate(False, None)
    assert "contextual_suggestions: false" in schema.read_text()
    saved = {p: p.read_bytes() for p in (b.patch, b.data / "suzu_pleroma.yaml", b.data / "suzu_settings.yaml")}
    original = activate(True, "fused")
    activate(False, None)
    b.set_qa5(True)
    single = activate(False, "single")
    assert Path(single["model"]).name == b.inventory()[0]["pg100"]["file"]
    compiled = schema.read_text()
    assert 'language: "wanxiang-lts-zh-hans"' in compiled and "contextual_suggestions: true" in compiled
    assert 'collocation_penalty: "-12"' in compiled and "max_sentences: 16" in compiled
    for mid in ("pg100", "pg200"):
        try:
            b.remove(mid)
        except ValueError:
            continue
        raise AssertionError("QA5 must protect the current and previous models")
    b.set_qa5(False)
    activate(False, None)
    assert "contextual_suggestions: false" in schema.read_text()
    restored = activate(True, "fused")
    assert all(restored[key] == original[key] for key in ("model", "model_b", "schedule"))
    assert b.selection()["weight_a"] == .4
    assert all(p.read_bytes() == contents for p, contents in saved.items())
    assert not b.network()["internet"]


os.umask(0o077)
with tempfile.TemporaryDirectory(prefix="suzu-qa5-") as tmp:
    b = Backend(resources, Path(tmp) / "suzu-fcitx5")
    models = b.inventory()[0]
    for mid in ("pg100", "pg200"):
        for name in (models[mid]["file"], mid.upper() + ".vocab.txt"):
            shutil.copyfile(source / "models" / name, b.models / name)
    shutil.copyfile(source / GRAMMAR["file"], b.grammar)
    b.enable_grammar(False)
    b.select("pg200", "pg100", .4, 1)
    b.save({"llm_rerank/unified/top_gate": 1.9, "llm_rerank/typo": True})
    parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    parent.settimeout(15)
    with subprocess.Popen([resources / "suzu-worker"], stdin=child, cwd=tmp,
                          env=dict(HOME=tmp, XDG_DATA_HOME=tmp, LANG="C.UTF-8")) as worker:
        child.close()
        with parent:
            exercise(b, parent)
        assert worker.wait(timeout=10) == 0
print("QA5 offline worker passed: PG100, Wanxiang, LocalAI off and dual model restoration")
