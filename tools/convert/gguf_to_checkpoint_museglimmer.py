"""A Muse Glimmer 1.5 GGUF (llama.cpp's `muse-glimmer`, any mix of its K and IQ quantizations) as a BF16 checkpoint folder that `convert.py --checkpoint` reads.

    python3 tools/convert/gguf_to_checkpoint_museglimmer.py --gguf MODEL.gguf --like META_BF16_DIR --out DIR

Every quantized matrix is read back to the values the GGUF stands for (ggufq.dequantize, the reference of ggml's own dequantizers) and written as BF16
under Meta's names. `--like` is a folder with Meta's small files (config.json, generation_config.json, the tokenizer, the chat template and
model.safetensors.index.json): they are copied, and the index names the tensors the GGUF has to carry. The checkpoint is then rounded to MXFP8 by
`convert.py --checkpoint DIR` like any BF16 checkpoint of the model: the pack holds the GGUF's values, not its 3 bits a weight, so its quality is the
GGUF's and its size and speed are those of an 8-bit pack.

What llama.cpp's converter did to Meta's tensors is undone: the rows of q and k are in the interleaved order of ggml's rotation (back to
Meta's half-split order), and the four norms of a layer carry the +1 the engine of llama.cpp adds (Meta stores the centered weight, as the pack does).
The GGUF's q and k norms (`attn_q_norm`, `attn_k_norm`) are not read: the checkpoint has no such tensors, the model's q/k norms have no weights."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import struct
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from gguf_reader import GGUFFile  # noqa: E402
import ggufq  # noqa: E402

TEXT = "model.language_model."
SMALL = ("config.json", "generation_config.json", "tokenizer.json", "tokenizer_config.json", "chat_template.jinja", "processor_config.json")
ROW_CHUNK = 1 << 22                  # values dequantized at once
NORM_KINDS = {"attn_norm": "input_layernorm", "post_attention_norm": "post_attention_layernorm", "ffn_norm": "pre_feedforward_layernorm", "post_ffw_norm": "post_feedforward_layernorm"}
MATRIX_KINDS = {"attn_q": "self_attn.q_proj", "attn_gate": "self_attn.gate_proj", "attn_k": "self_attn.k_proj", "attn_v": "self_attn.v_proj", "attn_output": "self_attn.o_proj",
                "ffn_gate": "mlp.gate_proj", "ffn_up": "mlp.up_proj", "ffn_down": "mlp.down_proj"}
SKIPPED = ("attn_q_norm", "attn_k_norm")
PERMUTED = {"attn_q": "n_head", "attn_k": "n_head_kv"}


class GgufError(Exception):
    pass


def hf_name(gguf_name: str) -> str | None:
    """Meta's name of a GGUF tensor; None for one the checkpoint does not have."""
    fixed = {"token_embd.weight": TEXT + "embed_tokens.weight", "output.weight": "lm_head.weight", "output_norm.weight": TEXT + "norm.weight"}
    if gguf_name in fixed:
        return fixed[gguf_name]
    parts = gguf_name.split(".")
    if len(parts) != 4 or parts[0] != "blk" or not parts[1].isdigit() or parts[3] != "weight":
        raise GgufError(f"a tensor the converter does not know: {gguf_name}")
    kind, L = parts[2], f"{TEXT}layers.{int(parts[1])}."
    if kind in SKIPPED:
        return None
    if kind in NORM_KINDS:
        return L + NORM_KINDS[kind] + ".weight"
    if kind in MATRIX_KINDS:
        return L + MATRIX_KINDS[kind] + ".weight"
    raise GgufError(f"a tensor the converter does not know: {gguf_name}")


class Source:
    """The GGUF's tensors read one at a time, as float32 rows."""

    def __init__(self, path: Path):
        self.g = GGUFFile(path)
        self.mm = np.memmap(path, mode="r", dtype=np.uint8)
        self.by = {t.name: t for t in self.g.tensors}
        arch = self.g.metadata.get("general.architecture")
        if arch != "muse-glimmer":
            raise GgufError(f"{path.name}: architecture {arch!r}, expected 'muse-glimmer'")

    def shape(self, t) -> tuple[int, int]:
        """(rows, K) of a matrix; (1, n) of a vector."""
        K = int(t.shape[0])
        return (int(t.shape[1]) if len(t.shape) > 1 else 1), K

    def rows(self, t, r0: int, n: int) -> np.ndarray:
        """Rows [r0, r0 + n) as float32 [n, K]."""
        R, K = self.shape(t)
        qt = ggufq.GGMLQuantizationType(t.type_id)
        if qt in (ggufq.GGMLQuantizationType.F32, ggufq.GGMLQuantizationType.F16, ggufq.GGMLQuantizationType.BF16):
            width = {ggufq.GGMLQuantizationType.F32: 4, ggufq.GGMLQuantizationType.F16: 2, ggufq.GGMLQuantizationType.BF16: 2}[qt]
            row_bytes = K * width
        else:
            block, size = ggufq.GGML_QUANT_SIZES[qt]
            if K % block:
                raise GgufError(f"{t.name}: {K} values a row is not whole {qt.name} blocks")
            row_bytes = K // block * size
        start = self.g.data_start + t.offset + r0 * row_bytes
        raw = np.asarray(self.mm[start:start + n * row_bytes]).reshape(n, row_bytes)
        if qt == ggufq.GGMLQuantizationType.BF16:
            return (raw.view("<u2").astype(np.uint32) << 16).view(np.float32).reshape(n, K)
        return np.ascontiguousarray(ggufq.dequantize(raw, qt)).reshape(n, K).astype(np.float32, copy=False)

    def matrix(self, name: str) -> np.ndarray:
        """The tensor as Meta stores it: the rows of q and k back in half-split order, a layer's norms without llama.cpp's +1."""
        t = self.by[name]
        R, K = self.shape(t)
        step = max(1, ROW_CHUNK // K)
        m = np.concatenate([self.rows(t, r, min(step, R - r)) for r in range(0, R, step)]) if R > step else self.rows(t, 0, R)
        kind = name.split(".")[2] if name.startswith("blk.") else ""
        if kind in PERMUTED:
            heads = int(self.g.metadata["muse-glimmer.attention.head_count" + ("_kv" if PERMUTED[kind] == "n_head_kv" else "")])
            m = m.reshape(heads, R // heads // 2, 2, K).swapaxes(1, 2).reshape(R, K)
        elif kind in NORM_KINDS:
            m = m - np.float32(1)
        return m


def bf16_bytes(x: np.ndarray) -> bytes:
    """float32 as BF16, rounded to nearest even."""
    u = np.ascontiguousarray(x, dtype=np.float32).view(np.uint32)
    r = (u + np.uint32(0x7FFF) + ((u >> np.uint32(16)) & np.uint32(1))) >> np.uint32(16)
    return r.astype("<u2").tobytes()


def write_shard(path: Path, tensors: list[tuple[str, tuple[int, ...], bytes]]) -> None:
    """One safetensors file of BF16 tensors."""
    header, at = {}, 0
    for name, shape, data in tensors:
        header[name] = {"dtype": "BF16", "shape": list(shape), "data_offsets": [at, at + len(data)]}
        at += len(data)
    head = json.dumps(header, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 8)
    with open(path, "wb") as f:
        f.write(struct.pack("<Q", len(head)) + head)
        for _, _, data in tensors:
            f.write(data)


def _shard(args) -> tuple[str, list[tuple[str, str]]]:
    """One shard, made in a process of its own: (its file name, [(tensor, GGUF type)])."""
    gguf, out, shard, pairs = args
    src = Source(Path(gguf))
    items, done = [], []
    for n, gname in pairs:
        m = src.matrix(gname)
        shape = (m.shape[1],) if len(src.by[gname].shape) == 1 else (m.shape[0], m.shape[1])
        items.append((n, shape, bf16_bytes(m)))
        done.append((n, src.by[gname].type_name))
    write_shard(Path(out) / shard, items)
    return shard, done


def convert(gguf: Path, like: Path, out: Path, force: bool = False, workers: int = 0) -> dict:
    src = Source(gguf)
    index = json.loads((like / "model.safetensors.index.json").read_text(encoding="utf-8"))["weight_map"]
    wanted = {k for k in index if k.startswith(TEXT) or k == "lm_head.weight"}
    have = {}
    for t in src.g.tensors:
        n = hf_name(t.name)
        if n is not None:
            have[n] = t.name
    missing, extra = sorted(wanted - set(have)), sorted(set(have) - wanted)
    if missing or extra:
        raise GgufError(f"the GGUF and Meta's checkpoint do not name the same tensors; missing {missing[:5]}, not in the checkpoint {extra[:5]}")
    if out.exists() and any(out.iterdir()) and not force:
        raise GgufError(f"{out} is not empty (--force)")
    out.mkdir(parents=True, exist_ok=True)
    for f in SMALL:
        if (like / f).is_file():
            shutil.copy2(like / f, out / f)
    layers = sorted({int(n.split(".layers.")[1].split(".")[0]) for n in wanted if ".layers." in n})
    head = sorted(n for n in wanted if ".layers." not in n)
    groups = [[n] for n in head] + [[n for n in sorted(wanted) if f".layers.{l}." in n] for l in layers]
    jobs = [(str(gguf), str(out), f"model-{i:05d}-of-{len(groups):05d}.safetensors", [(n, have[n]) for n in names]) for i, names in enumerate(groups, 1)]
    workers = workers or max(1, (os.cpu_count() or 2) // 2)
    weight_map, kinds = {}, {}
    with concurrent.futures.ProcessPoolExecutor(workers) as pool:
        for shard, done in pool.map(_shard, jobs):
            for n, kind in done:
                weight_map[n] = shard
                kinds[kind] = kinds.get(kind, 0) + 1
            print(f"{shard}: {len(done)} tensors", flush=True)
    (out / "model.safetensors.index.json").write_text(json.dumps({"metadata": {}, "weight_map": weight_map}, indent=1), encoding="utf-8")
    return kinds


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gguf", type=Path, required=True)
    ap.add_argument("--like", type=Path, required=True, help="Meta's small files: config.json, tokenizer, chat template, model.safetensors.index.json")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--workers", type=int, default=0, help="processes (default: half the cores)")
    a = ap.parse_args()
    try:
        kinds = convert(a.gguf, a.like, a.out, a.force, a.workers)
    except GgufError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print("read back from:", ", ".join(f"{k} x{v}" for k, v in sorted(kinds.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
