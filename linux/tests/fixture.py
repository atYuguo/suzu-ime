"""Minimal one-layer, zero-weight GPT-2 GGUF, for offline load/inference tests only."""
from math import prod
from struct import pack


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
