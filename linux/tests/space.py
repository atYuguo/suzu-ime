"""Exercise real Rime and fused inference with synthetic dictionaries and models."""
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

exe, shared = sys.argv[1:]
with tempfile.TemporaryDirectory(prefix="suzu-space-") as tmp:
    data = Path(tmp)
    runpy.run_path(str(Path(__file__).with_name("fixture.py")))["make_fusion"](data)
    # Reuse the packaged scheme, but keep deployment small for this timing test.
    scheme = data / "scheme"
    (scheme / "cn_dicts").mkdir(parents=True)
    for path in Path(shared).iterdir():
        if not path.name.endswith(".dict.yaml") and not path.name.startswith("cn_dicts"):
            (scheme / path.name).symlink_to(path)
    for name, body in {
        "melt_eng": "test\ttest\n",
        "radical_pinyin": "你\tni\n",
        "rime_ice": "你\tni\t10000\n泥\tni\t100\n拟\tni\t90\n好\thao\t10000\n"
                    "和\the\t10000\n河\the\t100\n你好\tni hao\t10000\n",
    }.items():
        (scheme / (name + ".dict.yaml")).write_text(f"---\nname: {name}\nversion: '1'\n...\n{body}")
    (scheme / "cn_dicts/base.dict.yaml").symlink_to(scheme / "rime_ice.dict.yaml")
    subprocess.run([exe, scheme, data], cwd=tmp, check=True, timeout=45,
                   env={"HOME": tmp, "LANG": "C.UTF-8", "PATH": "/usr/bin:/bin"})
