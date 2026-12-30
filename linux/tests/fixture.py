"""Minimal one-layer, zero-weight GPT-2 GGUF, for offline load/inference tests only."""
from contextlib import contextmanager
from hashlib import sha256
import json
from math import prod
from struct import pack
from unittest.mock import patch


@contextmanager
def qa5_assets(b):
    """Use the packaged names and real verifier with small, temporary files."""
    from backend import GRAMMAR
    weights, vocab, gram = b"PG100 fixture", b"tiny vocab", b"tiny grammar"
    library, catalog = b.data / "pleroma.json", b.data / "models.json"
    for src, dst in ((b.library, library), (b.catalog, catalog)):
        data = json.loads(src.read_text())
        model = next(m for m in data["models"] if m["id"].lower() == "pg100")
        model.update(size=len(weights), sha256=sha256(weights).hexdigest(),
                     vocab_size=len(vocab), vocab_sha256=sha256(vocab).hexdigest())
        dst.write_text(json.dumps(data, ensure_ascii=False))
    with (patch.object(b, "library", library), patch.object(b, "catalog", catalog),
          patch.object(b, "p_args", (b.data, library, b.models)),
          patch.dict(GRAMMAR, size=len(gram), sha256=sha256(gram).hexdigest())):
        yield weights, vocab, gram


def make_model(directory):
    tokens = ["<pad>", "<unk>", "<s>", "</s>", *"你好那呢能年拟尼泥会和还中国种过钟古"]
    (directory / "suzu.vocab.txt").write_text("\n".join(tokens) + "\n", encoding="utf-8")

    def string(s):
        raw = s.encode("utf-8")
        return pack("<Q", len(raw)) + raw

    # GGUF v3 string, uint32, float and string-array metadata.
    meta = {
        "general.architecture": pack("<I", 8) + string("gpt2"),
        "tokenizer.ggml.model": pack("<I", 8) + string("llama"),
        "tokenizer.ggml.tokens": pack("<IIQ", 9, 8, len(tokens)) + b"".join(map(string, tokens)),
        "gpt2.attention.layer_norm_epsilon": pack("<If", 6, 1e-5),
    }
    for name, value in {"context_length": 512, "embedding_length": 32, "feed_forward_length": 64,
                        "block_count": 1, "attention.head_count": 1}.items():
        meta["gpt2." + name] = pack("<II", 4, value)

    tensors = {"token_embd.weight": (32, len(tokens)), "position_embd.weight": (32, 512)}
    for name, dims in {"output_norm": (32,), "blk.0.attn_norm": (32,), "blk.0.attn_qkv": (32, 96),
                       "blk.0.attn_output": (32, 32), "blk.0.ffn_norm": (32,),
                       "blk.0.ffn_up": (32, 64), "blk.0.ffn_down": (64, 32)}.items():
        tensors[name + ".weight"] = dims
        tensors[name + ".bias"] = dims[-1:]
    with (directory / "suzu.gguf").open("wb") as f:
        f.write(pack("<4sIQQ", b"GGUF", 3, len(tensors), len(meta)))
        for key, value in meta.items():
            f.write(string(key) + value)
        offset = 0
        for key, dims in tensors.items():
            f.write(string(key) + pack("<I", len(dims)))
            f.write(pack("<" + "Q" * len(dims), *dims) + pack("<IQ", 0, offset))
            offset += prod(dims) * 4
        f.write(bytes(-f.tell() % 32 + offset))


def make_fusion(directory):
    """Two independent tiny models, using the normal size and vocab checks."""
    patch = ['patch:', '  "pleroma/enabled": true', '  "pleroma/mode": fused',
             '  "pleroma/weight_a": 0.4', '  "pleroma/schedule": 1']
    for slot in ("a", "b"):
        folder = directory / slot
        folder.mkdir()
        make_model(folder)
        for kind, filename in (("model", "suzu.gguf"), ("vocab", "suzu.vocab.txt")):
            path = folder / filename
            key = f"pleroma/{kind}_{slot}"
            patch.extend([f'  "{key}": "{path}"', f'  "{key}_size": "{path.stat().st_size}"'])
            if kind == "vocab":
                patch.append(f'  "{key}_sha256": "{sha256(path.read_bytes()).hexdigest()}"')
    (directory / "suzu_pleroma.yaml").write_text("\n".join(patch) + "\n")
    (directory / "suzu_settings.yaml").write_text('patch:\n  "llm_rerank/typo": true\n')
