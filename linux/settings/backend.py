"""Local-only data access. No Rime sessions are created by the settings process."""
import ctypes as c
import fcntl
import hashlib
import json
import os
import shutil
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path


def private(path):
    path.mkdir(mode=0o700, exist_ok=True, parents=True)
    st = path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077:
        raise ValueError(f"请检查 {path} 的所有者和权限，目录权限应为 0700。")
    return path


def atomic(path, text):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as tmp:
        try:
            tmp.write(text)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def verify(path, size, sha):
    if not path.is_file() or path.is_symlink() or path.stat().st_size != size:
        raise ValueError("文件大小与 Hardened 名录不符，未安装。")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
            raise ValueError("文件 SHA-256 校验失败，未安装。")


GRAMMAR = dict(id="wanxiang", title="万象 LTS", file="wanxiang-lts-zh-hans.gram", size=383924268,
               sha256="8faf066988a00fdd31e0d80f231e0b8db8ea78f3412b3214c700fd3ebb53af0e",
               url="https://github.com/amzxyz/rime-wanxiang-data/releases/download/LTS/wanxiang-lts-zh-hans.gram")
NETWORK = {"internet": False, "gallery": False, "unsigned": False, "source": 0, "mirror": 0}
GRAMMAR_OFF = 'patch:\n  grammar/language: ""\n  translator/contextual_suggestions: false\n  model_badge_filter/badge: ""\n'


class Backend:
    def __init__(self, resources, data=None):
        base = Path(os.getenv("XDG_DATA_HOME", ""))
        if not base.is_absolute():
            base = Path.home() / ".local/share"
        self.data = private(data or base / "suzu-fcitx5")
        self.shared = resources / "rime"
        self.models = private(self.data / "models")
        self.extra = private(self.data / "pleroma")
        self.parts = private(self.data / "downloads")
        self.catalog = resources / "models.json"
        self.library = resources / "pleroma.json"
        self.routes = self.data / "network_routes.hardened.json"
        self.grammar = self.data / GRAMMAR["file"]
        self.patch = self.data / "suzu_grammar.yaml"
        self.lib = c.CDLL(str(resources / "libsuzu_input_core.so"))
        self.lib.suzu_string_free.restype = None
        self.fields = self.call("settings_describe_json")
        self.p_args = (self.data, self.library, self.models)
        self.base_ids = {x["id"].lower(): x["id"] for x in json.loads(self.catalog.read_text())["models"]}

    def call(self, name, *args):
        # All functions used here have a final char ** owned by input-core.
        def as_arg(x):
            if x is None or isinstance(x, int):
                return x
            value = os.fsencode(encode(x) if isinstance(x, dict) else x)
            if b"\0" in value:
                raise ValueError("不支持空字符")
            return value
        ptr = c.c_char_p()
        status = getattr(self.lib, "suzu_" + name)(*map(as_arg, args), c.byref(ptr))
        try:
            result = json.loads(ptr.value) if ptr.value else {}
        finally:
            self.lib.suzu_string_free(ptr)
        if status:
            error = result.get("message") or result.get("error") or " · ".join(map(str, result.values()))
            raise ValueError(error or f"核心未完成操作（{status}）")
        return result

    def read(self):
        return self.call("settings_read_json", self.data)

    def save(self, changes):
        self.call("settings_write_json", self.data, changes)
        if any(k.startswith(("suzu_shuangpin/", "suzu_fuzzy/")) or k == "llm_rerank/unified/fp"
               for k in changes):
            self.deploy()

    def deploy(self):
        atomic(self.data / ".deploy", "1\n")

    def network(self):
        # Only this build's dedicated local preference can grant permission.
        try:
            prefs = json.loads(self.routes.read_text())
            if type(prefs) is dict:
                return dict(internet=prefs.get("internet") is True, gallery=prefs.get("gallery") is True,
                            unsigned=prefs.get("unsigned") is True,
                            source=int(prefs.get("source") == 1), mirror=int(prefs.get("mirror") == 1))
        except (OSError, ValueError):
            pass
        return NETWORK.copy()

    def preferences(self, **changes):
        atomic(self.routes, encode(dict(self.network(), **changes)))

    def inventory(self):
        lib = self.call("pleroma_library_json_ex", *self.p_args)
        selection = self.call("pleroma_read_json_ex", *self.p_args)
        catalog = self.call("models_catalog_json", self.catalog, self.models, self.data)
        selection["base"] = catalog["active_id"].lower()
        return {m["id"]: m for m in lib["models"]}, lib["presets"], selection

    @contextmanager
    def lock(self):
        fd = os.open(self.data / ".model.lock", os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)

    @staticmethod
    def verify_pair(m, weights, vocab):
        verify(weights, m["size"], m["sha256"])
        if m["id"] != "wanxiang":
            verify(vocab, m["vocab_size"], m["vocab_sha256"])

    def install(self, m, weights, vocab=None):
        with self.lock():
            mid = m["id"]
            # Copy into the private directory first, then hash the exact bytes to be published.
            if not weights.is_file() or weights.stat().st_size != m["size"]:
                raise ValueError("模型大小与名录不符，未安装。")
            if mid != "wanxiang" and (not vocab or not vocab.is_file() or vocab.stat().st_size != m["vocab_size"]):
                raise ValueError("词表大小与名录不符，未安装。")
            with tempfile.TemporaryDirectory(dir=self.parts) as tmp:
                w, v = Path(tmp) / "model", Path(tmp) / "vocab"
                shutil.copyfile(weights, w)
                if mid != "wanxiang":
                    shutil.copyfile(vocab, v)
                if mid in self.base_ids:
                    self.call("models_install_staged", self.catalog, self.base_ids[mid], w, v, self.models, None)
                    return
                self.verify_pair(m, w, v)
                if mid == "wanxiang":
                    os.replace(w, self.grammar)
                    self.enable_grammar(True)
                else:
                    os.replace(v, self.extra / m["vocab"])
                    os.replace(w, self.extra / m["file"])

    def enable_grammar(self, enabled):
        if enabled:
            if not self.grammar.is_file():
                raise ValueError("请先安装万象语法模型")
            self.patch.unlink(missing_ok=True)
        else:
            atomic(self.patch, GRAMMAR_OFF)
        self.deploy()

    def select(self, a, b=None, weight=0.5, schedule=1):
        with self.lock():
            models, _, _ = self.inventory()
            if a == b:
                raise ValueError("请为组合选择两个不同模型")
            for mid in (a, b) if b else (a,):
                m = models[mid]
                if not m["available"]:
                    raise ValueError("请先下载或导入 " + m["title"])
                self.verify_pair(m, Path(m["model_path"]), Path(m["vocab_path"]))
            if b:
                change = dict(enabled=True, mode="fused", id_a=a, id_b=b, weight_a=weight, schedule=schedule)
            elif a in self.base_ids:
                self.call("models_activate", self.catalog, self.base_ids[a], self.models, self.data)
                change = dict(enabled=False, mode="single", id_single="")
            else:
                change = dict(enabled=True, mode="single", id_single=a)
            self.call("pleroma_write_json_ex", *self.p_args, change)

    def remove(self, mid):
        with self.lock():
            if mid == "wanxiang":
                self.enable_grammar(False)
                self.grammar.unlink(missing_ok=True)
            elif mid in self.base_ids:
                self.call("models_remove", self.catalog, self.base_ids[mid], self.models, self.data)
            else:
                self.call("pleroma_remove_json_ex", *self.p_args, mid)

    def dicts(self):
        return self.call("dicts_list_json", self.data)

    def dict_addons(self):
        # Use the packaged pins, never the remote Frost update response.
        return json.loads((self.shared.parent / "dicts.json").read_text())["addons"]

    def update_dict(self, op, key, changes):
        result = self.call("dicts_" + op + "_json", self.data, self.shared, key, changes)
        if result["compose"] != "ok":
            raise ValueError("词库已保存，合并失败，请检查主词库和目录权限。")
        self.deploy()

    def formula(self, text, save=False):
        result = self.call("formula_validate_json", text)
        if not result["ok"]:
            raise ValueError(" · ".join(str(e.get("message", e)) if isinstance(e, dict) else str(e)
                                        for e in result["errors"][:4]))
        if save:
            atomic(self.data / "suzu_variants.yaml", text)
        return result
