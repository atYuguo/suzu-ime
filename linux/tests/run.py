"""Stage the built package in an isolated home. Never use the desktop session."""
from pathlib import Path
import os
import runpy
import subprocess
import sys
import tempfile

build, prefix, libdir, datadir = sys.argv[1:]
with tempfile.TemporaryDirectory(prefix="suzu-fcitx5-") as tmp:
    home = Path(tmp)
    subprocess.run(["cmake", "--install", build], check=True, env={**os.environ, "DESTDIR": tmp})
    stage = home / prefix.lstrip("/")
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": tmp,
        "LANG": "C.UTF-8",
        "XDG_RUNTIME_DIR": tmp,
        "XDG_DATA_DIRS": str(stage / datadir) + ":/usr/share",
        "FCITX_ADDON_DIRS": str(stage / libdir / "fcitx5"),
    }
    data = home / ".local/share/suzu-fcitx5"
    data.mkdir(mode=0o700, parents=True)
    runpy.run_path(str(Path(__file__).with_name("fixture.py")))["make_model"](data)
    worker = stage / libdir / "fcitx5/suzu/suzu-worker"
    invalid = subprocess.run([worker, "--import-model", "PG200", data / "suzu.gguf",
                              data / "suzu.vocab.txt"], env=env, capture_output=True)
    assert invalid.returncode == 1 and b"size_mismatch" in invalid.stderr, invalid.stderr
    assert not (data / "suzu_active_model.json").exists()
    for marker in ("select_stats.enabled", "select_corpus.enabled", "input_log.enabled"):
        (data / marker).touch()
    subprocess.run([str(Path(build) / "suzu-integration"), "--disable=all", "--enable=suzu,keyboard"],
                   env=env, check=True, timeout=35)
    assert data.is_dir() and data.stat().st_mode & 0o077 == 0
    assert not (home / ".local/share/fcitx5/rime").exists()
    for pattern in ["input_log*", "select_replay*", "select_corpus*", "select_stats*",
                    "logs/*", "rime_llm_log*", "suzu_diag*"]:
        assert not [p for p in data.glob(pattern) if p.suffix != ".enabled"], pattern
