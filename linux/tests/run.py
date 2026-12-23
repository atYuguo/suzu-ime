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
    subprocess.run([str(Path(build) / "suzu-cursor-swap"), "--disable=all", "--enable=keyboard"],
                   env=env, check=True, timeout=10)
    data = home / ".local/share/suzu-fcitx5"
    data.mkdir(mode=0o700, parents=True)
    fixture = runpy.run_path(str(Path(__file__).with_name("fixture.py")))
    fixture["make_model"](data)
    worker = stage / libdir / "fcitx5/suzu/suzu-worker"
    subprocess.run([sys.executable, "-I", "-B", Path(__file__).with_name("settings.py"), worker.parent],
                   env=env, check=True, timeout=45)
    invalid = subprocess.run([worker, "--import-model", "PG200", data / "suzu.gguf",
                              data / "suzu.vocab.txt"], env=env, capture_output=True)
    assert invalid.returncode == 1 and b"size_mismatch" in invalid.stderr, invalid.stderr
    assert not (data / "suzu_active_model.json").exists()
    # Exercise the stock local1/local2 patch migration without touching a live profile.
    legacy = (worker.parent / "default.custom.yaml").read_bytes()
    (data / "default.custom.yaml").write_bytes(legacy)
    (data / "luna_pinyin.userdb").mkdir()
    (data / "luna_pinyin.userdb/legacy").write_bytes(b"preserve")
    for marker in ("select_stats.enabled", "select_corpus.enabled", "input_log.enabled"):
        (data / marker).touch()
    integration = [str(Path(build) / "suzu-integration"), "--disable=all", "--enable=suzu,keyboard"]
    subprocess.run(integration, env=env, check=True, timeout=125)
    assert "max_sentences: 16" in (data / "build/rime_ice.schema.yaml").read_text()
    # Simulate local10 with a future last_build_time. The version change
    # must force a check even when every source file appears up to date.
    installation = data / "installation.yaml"
    metadata = installation.read_text()
    assert "rime_version: 1.18.0" in metadata
    installation.write_text(metadata.replace("rime_version: 1.18.0", "rime_version: 1.16.1"))
    (data / "user.yaml").write_text("var:\n  last_build_time: 2147000000\n")
    prism = data / "build/rime_ice.prism.bin"
    current = b"Rime::Prism/5.0"
    with prism.open("r+b") as f:
        assert f.read(len(current)) == current
        f.seek(0)
        f.write(b"Rime::Prism/4.0")
    fixture["make_fusion"](data)
    subprocess.run(integration, env={**env, "SUZU_TEST_FUSION": "1",
                                     "XDG_CONFIG_HOME": str(home / "config-fused")},
                   check=True, timeout=125)
    assert "rime_version: 1.18.0" in installation.read_text()
    with prism.open("rb") as f:
        assert f.read(len(current)) == current
    subprocess.run([str(Path(build) / "suzu-surrounding"), "--disable=all", "--enable=suzu,keyboard"],
                   env={**env, "XDG_CONFIG_HOME": str(home / "config-surrounding")},
                   check=True, timeout=45)
    assert data.is_dir() and data.stat().st_mode & 0o077 == 0
    assert (data / "default.custom.yaml.local2").read_bytes() == legacy
    assert (data / "luna_pinyin.userdb/legacy").read_bytes() == b"preserve"
    assert not (home / ".local/share/fcitx5/rime").exists()
    for pattern in ["input_log*", "select_replay*", "select_corpus*", "select_stats*",
                    "logs/*", "rime_llm_log*", "suzu_diag*"]:
        assert not [p for p in data.glob(pattern) if p.suffix != ".enabled"], pattern
