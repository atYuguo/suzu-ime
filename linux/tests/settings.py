"""Offline regression tests for the staged settings app, using synthetic model bytes."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Event
import json
import os
import sys
import tempfile
import zipfile

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "linux/settings"))
from backend import Backend, atomic, encode
from data_pages import mapping, read_backup, saved_rows
from gallery import palette
from transfer import Transfer, Cancelled, endpoint


class Response(BytesIO):
    def __init__(self, data, offset=0):
        super().__init__(data[offset:])
        self.status = 206 if offset else 200
        self.headers = {"Content-Range": f"bytes {offset}-{len(data)-1}/{len(data)}"}


def rejected(error, f):
    try:
        f()
    except error:
        return
    raise AssertionError("Operation should have been rejected")


def test(b):
    assert len(b.fields) >= 44
    initial = b.read()
    b.save({"llm_rerank/max_candidates": 12, "suzu_personal/recent": False})
    assert b.read()["llm_rerank/max_candidates"] == 12 and not b.read()["suzu_personal/recent"]
    rejected(ValueError, lambda: b.save({"llm_rerank/max_candidates": 500, "suzu_personal/recent": True}))
    assert not b.read()["suzu_personal/recent"]
    b.save({"llm_rerank/max_candidates": None})
    assert b.read()["llm_rerank/max_candidates"] == initial["llm_rerank/max_candidates"]
    b.save({"suzu_shuangpin/scheme": 1})
    assert (b.data / ".deploy").exists() and "speller/algebra" in (b.data / "suzu_settings.yaml").read_text()
    t = Transfer(b, Event(), lambda *_: None)
    models, presets, _ = b.inventory()
    assert len(models) == 7 and len(presets) == 5
    assert not b.network()["internet"] and not b.network()["gallery"] and not b.network()["unsigned"]
    t.opener.open = lambda *a, **kw: sys.exit("unexpected network access")
    rejected(Cancelled, lambda: t.install(models["pg200"]))
    rejected(Cancelled, t.probe)
    rejected(Cancelled, t.frost)
    rejected(Cancelled, t.version)
    for host in ("http://huggingface.co", "https://localhost", "https://huggingface.co.example.com",
                 "https://user@github.com", "file:///tmp/example"):
        rejected(ValueError, lambda: endpoint(host))
    b.routes.write_text('{"internet": "true"}')
    rejected(Cancelled, t.probe)
    b.preferences(internet=True)
    m = dict(models["sophia"])
    weights, vocab = b"private fixture 123", b"synthetic vocab"
    m.update(size=len(weights), sha256=sha256(weights).hexdigest(), vocab_size=len(vocab),
             vocab_sha256=sha256(vocab).hexdigest())
    part = b.parts / (m["sha256"] + ".part")
    part.write_bytes(weights[:4])
    offsets = []
    def source(url, offset=0):
        offsets.append(offset)
        return Response(vocab if url.endswith(m["vocab_remote"]) else weights, offset)
    t.open = source
    t.install(m)
    assert offsets == [4, 0] and not part.exists()
    assert (b.extra / m["file"]).read_bytes() == weights
    bad = b.data / "bad"
    bad.write_bytes(b"!" * len(weights))
    rejected(ValueError, lambda: b.install(m, bad, b.extra / m["vocab"]))
    rejected(ValueError, lambda: b.install(models["pg200"], bad, b.extra / m["vocab"]))
    assert (b.extra / m["file"]).read_bytes() == weights
    assert not (b.data / "suzu_active_model.json").exists()
    t.open = lambda *args: Response(b"X" * len(weights))
    rejected(ValueError, lambda: t.install(m))
    assert not part.exists()
    t.cancel.set()
    rejected(Cancelled, lambda: t.install(m))
    t.cancel.clear()
    def revoke(*_):
        b.preferences(internet=False)
        return Response(weights)
    t.open = revoke
    rejected(Cancelled, lambda: t.install(m))
    assert not b.network()["internet"]
    archive = root / "assets/default-theme/cream-studio.zip"
    digest, colors = palette(archive)
    assert colors[0] == "#FCF7EE"
    rejected(ValueError, lambda: palette(archive, True, "wrong"))
    altered = b.data / "modified.zip"
    with zipfile.ZipFile(altered, "w") as dest, zipfile.ZipFile(archive) as src:
        for name in src.namelist():
            dest.writestr(name, src.read(name) + (b" " if name == "appearance.json" else b""))
    rejected(ValueError, lambda: palette(altered, True))
    sample = root / "windows/SuzuSettings.Tests/Resources/WinOctopet.zip"
    rejected(ValueError, lambda: palette(sample))
    assert palette(sample, True)[0] != digest
    backup = b.data / "backup.json"
    atomic(backup, encode(dict(format="suzu-settings", version=1, platform="windows",
                              settings={"suzu_personal/recent": True, "internet": True},
                              candidate_mapping=[mapping("ni Hao", "你好  你好呀")], appearance={"LocalAI": True})))
    values, items, front = read_backup(backup, set(b.read()), {"LocalAI": False})
    assert values == {"suzu_personal/recent": True} and not front
    assert saved_rows(items) == "nihao\t你好 你好呀\n"
    assert not b.network()["internet"]
    from data_pages import EXAMPLE
    assert b.formula(EXAMPLE, True)["ok"]
    rejected(ValueError, lambda: b.formula("version: 99", True))
    assert (b.data / "suzu_variants.yaml").read_text() == EXAMPLE
    txt = b.data / "demo.txt"
    txt.write_text("星河云海\txing he yun hai\t300\n")
    preview = b.call("dicts_preview_json", b.data, b.shared, txt)
    assert preview["counts"]["total"] == 1
    b.update_dict("commit", preview["token"], dict(name="示例", enabled=True))
    item = b.dicts()["dicts"][0]
    assert item["enabled"]
    b.update_dict("update", item["id"], dict(enabled=False))
    assert not b.dicts()["dicts"][0]["enabled"]


os.umask(0o077)
with tempfile.TemporaryDirectory() as d:
    test(Backend(Path(sys.argv[1]).resolve(), Path(d)))
print("Settings, offline policy, resume, cancellation, integrity, gallery, backups and dictionaries passed")
