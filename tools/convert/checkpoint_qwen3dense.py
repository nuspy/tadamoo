"""A qwen3dense pack (Qwen3 as a decoder with no experts: grouped-query attention with per-head q/k norms, a SwiGLU MLP, tied
embeddings) straight from its BF16 safetensors checkpoint, for tools/convert/convert.py. The models it holds are the RAG's:
Qwen3-Embedding and Qwen3-Reranker (0.6B, 4B, 8B), which `basalt-embed` reads.

  gguf                every tensor under llama.cpp's names for qwen3, the weights as stored:
                        token_embd.weight (also the head: the models tie it), the projections: BF16 [K, rows]
                        norms (attn_norm, ffn_norm, attn_q_norm, attn_k_norm, output_norm): the BF16 values widened to F32
  tokenizer/*, meta   from tokenizer.json (NFC normalizer: the caller normalizes the text), tokenizer_config.json and the card;
                      meta.append_token_id is the token the tokenizer's post-processor appends to a text (the embedding
                      checkpoints' <|endoftext|>; none for a reranker)

An embedding checkpoint names its tensors without the leading `model.` (Qwen3Model), a reranker with it (Qwen3ForCausalLM).
`convert.py --verify PACK --checkpoint DIR` reads the pack back against the checkpoint.

Needs numpy.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import sys
import tempfile
import time

import numpy as np

import checkpoint as C
import model_sections as S

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from model_file import TENSOR_ALIGN  # noqa: E402

ARCH = "qwen3dense"
GGUF_ARCH = "qwen3"
TYPE_ID = {"F32": 0, "BF16": 30}
PRE_NAME = "qwen2"      # llama.cpp's pre-tokenizer name for this split (the engine's pretok_qwen3)
LAYER = {
    "input_layernorm.weight": ("attn_norm.weight", "F32"),
    "post_attention_layernorm.weight": ("ffn_norm.weight", "F32"),
    "self_attn.q_proj.weight": ("attn_q.weight", "BF16"),
    "self_attn.k_proj.weight": ("attn_k.weight", "BF16"),
    "self_attn.v_proj.weight": ("attn_v.weight", "BF16"),
    "self_attn.o_proj.weight": ("attn_output.weight", "BF16"),
    "self_attn.q_norm.weight": ("attn_q_norm.weight", "F32"),
    "self_attn.k_norm.weight": ("attn_k_norm.weight", "F32"),
    "mlp.gate_proj.weight": ("ffn_gate.weight", "BF16"),
    "mlp.up_proj.weight": ("ffn_up.weight", "BF16"),
    "mlp.down_proj.weight": ("ffn_down.weight", "BF16"),
}
GLOBAL = {
    "embed_tokens.weight": ("token_embd.weight", "BF16"),
    "norm.weight": ("output_norm.weight", "F32"),
}


class Checkpoint:
    """The safetensors files of a Qwen3 checkpoint directory and its config."""

    def __init__(self, d):
        self.dir = pathlib.Path(d)
        cfg = self.dir / "config.json"
        if not cfg.is_file():
            raise S.ConvertError(f"{cfg} not found")
        self.config = json.loads(cfg.read_text(encoding="utf-8"))
        self.text = self.config
        if self.config.get("model_type") != "qwen3":
            raise S.ConvertError(f"config.json: model_type {self.config.get('model_type')!r}, expected 'qwen3'")
        if self.config.get("rope_scaling") or self.config.get("use_sliding_window") or self.config.get("attention_bias"):
            raise S.ConvertError("config.json: rope scaling, sliding windows and attention bias are not run by this engine")
        if not self.config.get("tie_word_embeddings", True):
            raise S.ConvertError("config.json: an untied head is not run by this engine")
        self.shards = sorted(self.dir.glob("*.safetensors"))
        if not self.shards:
            raise S.ConvertError(f"{self.dir}: no .safetensors files")
        self.t: dict[str, tuple[pathlib.Path, int, str, list[int], int]] = {}
        for p in self.shards:
            head, base = S.read_safetensors_header(p)
            for k, v in head.items():
                if k == "__metadata__":
                    continue
                a, b = v["data_offsets"]
                name = k[len("model."):] if k.startswith("model.") else k
                if name in self.t:
                    raise S.ConvertError(f"{p.name}: duplicate tensor {name}")
                self.t[name] = (p, base + a, v["dtype"], list(v["shape"]), b - a)

    def raw(self, name: str) -> np.ndarray:
        p, off, _, _, n = self.t[name]
        return np.fromfile(p, dtype=np.uint8, count=n, offset=off)


def _req(d: dict, key: str):
    if d.get(key) is None:
        raise S.ConvertError(f"config.json: missing required key {key!r}")
    return d[key]


class Plan:
    """Every tensor of the pack: (pack name, type, ne [K, rows], source name)."""

    def __init__(self, ck: Checkpoint):
        self.ck = ck
        tx = ck.text
        self.n_layers = int(_req(tx, "num_hidden_layers"))
        self.items: list[tuple[str, str, list[int], str]] = []
        used = set()
        for src, (name, form) in GLOBAL.items():
            self._add(name, form, src, used)
        for l in range(self.n_layers):
            for suffix, (name, form) in LAYER.items():
                self._add(f"blk.{l}.{name}", form, f"layers.{l}.{suffix}", used)
        left = [k for k in ck.t if k not in used and k != "lm_head.weight"]
        if left:
            raise S.ConvertError(f"{len(left)} checkpoint tensors this converter does not know: " + ", ".join(left[:6]))
        if "lm_head.weight" in ck.t:
            self._tied(used)

    def _tied(self, used):
        """A head that is stored must be the embedding (the models tie it): checked byte for byte."""
        if not np.array_equal(self.ck.raw("lm_head.weight"), self.ck.raw("embed_tokens.weight")):
            raise S.ConvertError("lm_head.weight differs from embed_tokens.weight: an untied head is not run by this engine")

    def _add(self, name: str, form: str, src: str, used: set):
        if src not in self.ck.t:
            raise S.ConvertError(f"the checkpoint lacks {src}")
        _, _, dt, shape, _ = self.ck.t[src]
        if dt != "BF16":
            raise S.ConvertError(f"{src}: {dt}, expected BF16")
        self.items.append((name, form, list(reversed(shape)), src))
        used.add(src)

    def nbytes(self, form: str, ne: list[int]) -> int:
        return int(np.prod(ne)) * (2 if form == "BF16" else 4)

    def data(self, form: str, src: str) -> bytes:
        raw = self.ck.raw(src)
        if form == "BF16":
            return raw.tobytes()
        x = S._bf16_to_f32(raw.view("<u2"))
        if not np.isfinite(x).all():
            raise S.ConvertError(f"{src} has a non-finite value")
        return np.ascontiguousarray(x, dtype="<f4").tobytes()


def tokenizer_kv(ck: Checkpoint) -> tuple[dict, int | None]:
    """The byte-level BPE vocabulary in GGUF keys, and the token the post-processor appends (None: none)."""
    d = ck.dir
    tj = json.loads((d / "tokenizer.json").read_text(encoding="utf-8"))
    tcfg = json.loads((d / "tokenizer_config.json").read_text(encoding="utf-8"))
    model = tj.get("model", {})
    if model.get("type") != "BPE":
        raise S.ConvertError(f"tokenizer.json: a {model.get('type')} model; expected BPE")
    if (tj.get("normalizer") or {}).get("type") != "NFC":
        raise S.ConvertError("tokenizer.json: the normalizer is not NFC")
    n_vocab = int(_req(ck.text, "vocab_size"))
    rev = {int(i): t for t, i in model["vocab"].items()}
    added = {int(a["id"]): a for a in tj.get("added_tokens", [])}
    for i, a in added.items():
        rev[i] = a["content"]
    tokens, types = [], []
    for i in range(n_vocab):
        if i not in rev:
            tokens.append(f"[PAD{i}]")
            types.append(C.UNUSED)
            continue
        tokens.append(rev[i])
        types.append((C.CONTROL if added[i].get("special") else C.USER_DEFINED) if i in added else C.NORMAL)
    kv = {"tokenizer.ggml.model": "gpt2", "tokenizer.ggml.pre": PRE_NAME, "tokenizer.ggml.tokens": tokens,
          "tokenizer.ggml.token_type": types,
          "tokenizer.ggml.merges": [m if isinstance(m, str) else " ".join(m) for m in model["merges"]]}
    append = None
    pp = tj.get("post_processor") or {}
    for proc in (pp.get("processors") or [pp]):
        if proc.get("type") == "TemplateProcessing":
            single = proc.get("single") or []
            if len(single) == 2 and "Sequence" in single[0] and "SpecialToken" in single[1]:
                append = int(proc["special_tokens"][single[1]["SpecialToken"]["id"]]["ids"][0])
            elif len(single) != 1:
                raise S.ConvertError("tokenizer.json: a post-processing template this converter does not know")
    pad = tcfg.get("pad_token")
    pad = pad.get("content") if isinstance(pad, dict) else pad
    ids = {t: i for i, t in enumerate(tokens)}
    if pad in ids:
        kv["tokenizer.ggml.padding_token_id"] = ids[pad]
    return kv, append


def model_kv(ck: Checkpoint, name: str, tok_kv: dict) -> dict:
    tx = ck.text
    P = GGUF_ARCH + "."
    card = C.front_matter(ck.dir / "README.md")
    kv = {"general.architecture": GGUF_ARCH, "general.type": "model", "general.name": name}
    if card.get("license"):
        kv["general.license"] = card["license"]
    head = int(_req(tx, "head_dim"))
    kv.update({
        P + "block_count": int(_req(tx, "num_hidden_layers")),
        P + "context_length": int(_req(tx, "max_position_embeddings")),
        P + "embedding_length": int(_req(tx, "hidden_size")),
        P + "feed_forward_length": int(_req(tx, "intermediate_size")),
        P + "attention.head_count": int(_req(tx, "num_attention_heads")),
        P + "attention.head_count_kv": int(_req(tx, "num_key_value_heads")),
        P + "attention.key_length": head,
        P + "attention.value_length": head,
        P + "rope.freq_base": C.f32(_req(tx, "rope_theta")),
        P + "attention.layer_norm_rms_epsilon": C.f32(_req(tx, "rms_norm_eps")),
        P + "vocab_size": int(_req(tx, "vocab_size")),
        "general.file_type": TYPE_ID["BF16"],
        "general.quantization_version": 2,
    })
    kv.update(tok_kv)
    return kv


def build(a, Job, fingerprint, die) -> None:
    import tokenizer
    out = pathlib.Path(a.out)
    if out.exists() and not a.force:
        die(f"{out} exists (use --force to overwrite)")
    try:
        ck = Checkpoint(a.checkpoint)
        plan = Plan(ck)
        tok_kv, append = tokenizer_kv(ck)
        name = a.name or ck.dir.name
        kv = model_kv(ck, name, tok_kv)
    except S.ConvertError as e:
        die(str(e))
    partial, w = S.stage_pack(out)
    job = Job(w)
    ok = False
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tokenizer.extract_metadata(kv, pathlib.Path(tmp))
            print("writing sections:", flush=True)
            for p in sorted(q for q in (pathlib.Path(tmp) / "tokenizer").iterdir() if q.is_file()):
                job.file(f"tokenizer/{p.name}", p)
            t0 = time.time()
            parts = [plan.data(form, src) for _, form, _, src in plan.items]
            offs = w.add_parts("gguf", parts, TENSOR_ALIGN)
            job._report("gguf", w.entries[-1][2], time.time() - t0)
            tens = {n: {"type": form, "type_id": TYPE_ID[form], "shape": [int(x) for x in ne], "bytes": plan.nbytes(form, ne), "offset": off,
                        "how": "bf16_as_stored" if form == "BF16" else "bf16_to_f32"}
                    for (n, form, ne, _), off in zip(plan.items, offs)}
            P = GGUF_ARCH + "."
            geometry = {k[len(P):]: v for k, v in kv.items() if k.startswith(P)}
            meta = {
                "format": "basalt", "version": 2, "name": name, "arch": ARCH,
                "converter": {"tool": "tools/convert/convert.py"},
                "sources": [{"path": p.name, "size": p.stat().st_size,
                             "fingerprint_sha256_first_last_64mib_and_size": fingerprint(p)} for p in ck.shards],
                "gguf_kv": kv, "tensors": tens, "geometry": geometry, "append_token_id": append,
                "license": {"name": kv.get("general.license", "see the model card")},
                "hf_config": ck.config,
                "checkpoint": {
                    "dir": ck.dir.name,
                    "config_sha256": hashlib.sha256((ck.dir / "config.json").read_bytes()).hexdigest(),
                    "weights": "BF16 as stored; the norms widened to F32; a leading `model.` of the names dropped",
                    "text": "the tokenizer's normalizer is NFC: the engine's tokenizer does not normalize, the caller does",
                },
            }
            job.bytes("meta", json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        w.close()
        ok = True
    except S.ConvertError as e:
        die(str(e))
    finally:
        if not ok:
            try:
                w.f.close()
            except OSError:
                pass
            partial.unlink(missing_ok=True)
    S.publish_pack(partial, out, a.force)
    print(f"done: {len(job.rows)} sections, {out.stat().st_size / (1 << 30):.3f} GiB, {time.time() - job.t0:.1f} s -> {out}")


def verify(pack: str, checkpoint: str) -> bool:
    """Read a pack back against its checkpoint: every section's checksum, the source record, and every tensor's bytes."""
    from convert_job import fingerprint
    from model_file import ModelFile
    problems: list[str] = []

    def bad(msg):
        problems.append(msg)
        print("  FAIL", msg, flush=True)

    m = ModelFile(pack)
    meta = json.loads(m.read("meta"))
    if meta.get("arch") != ARCH:
        raise S.ConvertError(f"{pack}: arch {meta.get('arch')!r}, not {ARCH}")
    ck = Checkpoint(checkpoint)
    plan = Plan(ck)
    for n in m.names():
        if not m.verify(n):
            bad(f"section {n}: checksum differs")
    have = {s["path"]: s for s in meta.get("sources", [])}
    for p in ck.shards:
        s = have.pop(p.name, None)
        if s is None or s["size"] != p.stat().st_size or s["fingerprint_sha256_first_last_64mib_and_size"] != fingerprint(p):
            bad(f"{p.name}: differs from the source the pack records")
    off0, _ = m.section("gguf")
    with open(pack, "rb") as f:
        for name, form, ne, src in plan.items:
            ent = meta["tensors"].get(name)
            if ent is None:
                bad(f"{name}: not in the pack")
                continue
            f.seek(off0 + ent["offset"])
            if f.read(ent["bytes"]) != plan.data(form, src):
                bad(f"{name}: the bytes differ from the checkpoint's")
    print(f"{len(plan.items)} tensors compared; " + ("all agree" if not problems else f"{len(problems)} problems"))
    return not problems
