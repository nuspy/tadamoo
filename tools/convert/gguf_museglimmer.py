"""A museglimmer pack from a Muse Glimmer 1.5 GGUF (llama.cpp's `muse-glimmer`, any mix of its K and IQ quantizations), for
tools/convert/convert.py:

    python3 tools/convert/convert.py --gguf MODEL.gguf --checkpoint META_SMALL_DIR --out MODEL.basalt [--drafter DIR] [--vision-from DIR]
                                     [--requant mxfp8]
    python3 tools/convert/convert.py --verify MODEL.basalt --gguf MODEL.gguf --checkpoint META_SMALL_DIR

META_SMALL_DIR holds Meta's small files (config.json, generation_config.json, the tokenizer files and chat template); the GGUF's
own tensors are the weights.

Every matrix is written in the type the GGUF holds it in, its blocks as stored (type ids are ggml's; ne [K, rows], rows
at the GGUF's row size), under the GGUF's names: token_embd, output, and per layer attn_q, attn_gate, attn_k, attn_v,
attn_output, ffn_gate, ffn_up, ffn_down (not stacked: each has its own type). The embedding and the head are padded with
zero rows to the 128-row multiple an NVFP4 pack has. What llama.cpp's converter did to Meta's tensors is undone where it
only moves whole rows (the rows of q and k are back in Meta's half-split order); the four norms of a layer are
written as Meta stores them (llama.cpp's +1 taken off, BF16). The GGUF's q and k norms are not read: the model's q/k norms
have no weights.

A type the engine does not read (src/models/museglimmer/text_formats.txt) stops the conversion with the tensor's name and
type. `--requant mxfp8` rounds every matrix to MXFP8 instead (the GGUF's values dequantized, the 8-bit pack of
checkpoint_museglimmer.py) and the pack records it.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import sys
import tempfile
import time

import numpy as np

import checkpoint as C
import checkpoint_museglimmer as MG
import checkpoint_museglimmer_drafter as D
import checkpoint_museglimmer_vision as V
import gguf_to_checkpoint_museglimmer as OLD
import model_sections as S

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from gguf_reader import BLOCK_GEOMETRY, GGUFFile  # noqa: E402
from model_file import TENSOR_ALIGN  # noqa: E402

FORMATS = HERE.parent.parent / "src" / "models" / "museglimmer" / "text_formats.txt"
CHUNK = 64 << 20          # bytes of rows read at once
MATRICES = {"attn_q": ("attn_q", "n_head"), "attn_gate": ("attn_gate", None), "attn_k": ("attn_k", "n_head_kv"), "attn_v": ("attn_v", None),
            "attn_output": ("attn_output", None), "ffn_gate": ("ffn_gate", None), "ffn_up": ("ffn_up", None), "ffn_down": ("ffn_down", None)}
NORMS = {"attn_norm": "attn_norm.weight", "post_attention_norm": "post_attention_norm.weight", "ffn_norm": "ffn_norm.weight",
         "post_ffw_norm": "post_ffw_norm.weight"}


def engine_formats() -> set[str]:
    """The ggml types the engine reads in a text matrix, from its own table."""
    for line in FORMATS.read_text(encoding="utf-8").splitlines():
        if line.startswith("text:"):
            return set(line.split(":", 1)[1].split())
    raise S.ConvertError(f"{FORMATS}: no `text:` line")


class Gguf:
    """The GGUF's tensors, their blocks as stored."""

    def __init__(self, path: pathlib.Path):
        self.path = pathlib.Path(path)
        self.g = GGUFFile(self.path)
        self.mm = np.memmap(self.path, mode="r", dtype=np.uint8)
        self.by = {t.name: t for t in self.g.tensors}
        arch = self.g.metadata.get("general.architecture")
        if arch != "muse-glimmer":
            raise S.ConvertError(f"{self.path.name}: architecture {arch!r}, expected 'muse-glimmer'")

    def meta(self, key: str):
        return self.g.metadata["muse-glimmer." + key]

    def shape(self, t) -> tuple[int, int]:
        """(rows, K); a vector is (1, n)."""
        return (int(t.shape[1]) if len(t.shape) > 1 else 1), int(t.shape[0])

    def row_bytes(self, t) -> int:
        elems, size = BLOCK_GEOMETRY[t.type_name]
        _, K = self.shape(t)
        if K % elems:
            raise S.ConvertError(f"{t.name}: {K} values a row is not whole {t.type_name} blocks")
        return K // elems * size

    def blocks(self, t) -> np.ndarray:
        """[rows, row_bytes] bytes, a view of the file."""
        R, _ = self.shape(t)
        rb = self.row_bytes(t)
        start = self.g.data_start + t.offset
        return np.asarray(self.mm[start:start + R * rb]).reshape(R, rb)

    def permutation(self, name: str, rows: int):
        """llama.cpp's rotation of the rows of q and k undone: output row o takes input row `src[o]` (None: not permuted)."""
        kind = name.split(".")[2] if name.startswith("blk.") else ""
        which = MATRICES.get(kind, (None, None))[1]
        if which is None:
            return None
        heads = int(self.meta("attention.head_count" + ("_kv" if which == "n_head_kv" else "")))
        hs = rows // heads
        o = np.arange(rows)
        h, r = o // hs, o % hs
        half = hs // 2
        return h * hs + (r % half) * 2 + r // half


def refuse(src: Gguf, allowed: set[str]) -> None:
    """The outcome of a type the engine cannot read: a stop that names the tensor, the type and the architecture."""
    for t in src.g.tensors:
        kind = t.name.split(".")[2] if t.name.startswith("blk.") else t.name
        if kind in MATRICES or t.name in ("token_embd.weight", "output.weight"):
            if t.type_name not in allowed:
                raise S.ConvertError(f"{t.name} is {t.type_name}: museglimmer's engine reads {', '.join(sorted(allowed))} in a text "
                                     f"matrix; --requant mxfp8 rounds the GGUF to MXFP8 instead")


class GgufCk:
    """The GGUF as a checkpoint of BF16 tensors under Meta's names, for the 8-bit plan (--requant mxfp8): rows dequantized."""

    def __init__(self, src: Gguf, like: pathlib.Path):
        self.src, self.dir = src, pathlib.Path(like)
        self.config = json.loads((self.dir / "config.json").read_text(encoding="utf-8"))
        self.text = self.config.get("text_config", self.config)
        self.shards = [src.path]
        self.hf, self.t = {}, {}
        for t in src.g.tensors:
            n = OLD.hf_name(t.name)
            if n is None:
                continue
            R, K = src.shape(t)
            self.hf[n] = t.name
            self.t[n] = (src.path, 0, "BF16", [K] if len(t.shape) == 1 else [R, K], R * K * 2)

    def need(self, name: str, dtype: str, shape: list[int] | None = None):
        if name not in self.t:
            raise S.ConvertError(f"{self.src.path.name}: no tensor for {name}")
        _, _, dt, sh, _ = self.t[name]
        if dt != dtype or (shape is not None and sh != shape):
            raise S.ConvertError(f"{name} is {dt} {sh}, expected {dtype} {shape}")

    def values(self, name: str, r0: int, rows: int) -> np.ndarray:
        """Rows [r0, r0 + rows) of the tensor as Meta stores it, float32."""
        src, g = self.src, self.hf[name]
        t = src.by[g]
        R, K = src.shape(t)
        perm = src.permutation(g, R)
        idx = np.arange(r0, r0 + rows) if perm is None else perm[r0:r0 + rows]
        raw = src.blocks(t)[idx]
        return np.ascontiguousarray(OLD.ggufq.dequantize(raw, OLD.ggufq.GGMLQuantizationType(t.type_id))).reshape(rows, K).astype(np.float32, copy=False)

    def raw_rows(self, name: str, r0: int, rows: int, row_bytes: int) -> np.ndarray:
        """The rows as BF16 bytes."""
        u = np.ascontiguousarray(self.values(name, r0, rows), dtype=np.float32).view(np.uint32)
        bf = ((u + np.uint32(0x7FFF) + ((u >> np.uint32(16)) & np.uint32(1))) >> np.uint32(16)).astype("<u2")
        return bf.view(np.uint8).reshape(rows, row_bytes)

    def raw(self, name: str) -> bytes:
        """A norm as BF16: the GGUF's F32 weight less llama.cpp's 1."""
        g = self.hf[name]
        t = self.src.by[g]
        if t.type_name != "F32":
            raise S.ConvertError(f"{g} is {t.type_name}, expected F32")
        start = self.src.g.data_start + t.offset
        x = np.frombuffer(self.src.mm[start:start + 4 * int(t.shape[0])].tobytes(), dtype="<f4") - np.float32(1)
        return OLD.bf16_bytes(x)

    def f32(self, name: str) -> float:
        raise S.ConvertError("a GGUF has no tensor scales")


class KqPlan(MG.Plan):
    """The pack's tensors in order, the GGUF's blocks kept."""

    def __init__(self, src: Gguf, ck: GgufCk, g: MG.Geometry, dck=None, vck=None):
        self.ck, self.g, self.src = ck, g, src
        self.items = []
        self.text_kq()
        self.dg = None
        if dck is not None:
            D.add(self, dck)
        self.vck = MG.tower(ck, g, vck)
        if self.vck is not None:
            V.add(self, self.vck)

    def gnorm(self, name: str, gname: str):
        src = self.src
        t = src.by[gname]
        if t.type_name != "F32" or src.shape(t) != (1, self.g.h):
            raise S.ConvertError(f"{gname} is {t.type_name} {list(t.shape)}, expected F32 [{self.g.h}]")
        start = src.g.data_start + t.offset

        def fn():
            x = np.frombuffer(src.mm[start:start + 4 * self.g.h].tobytes(), dtype="<f4") - np.float32(1)
            return OLD.bf16_bytes(x)
        self.add(name, "BF16", [self.g.h], fn, "bf16_minus_one", [gname])

    def kq(self, name: str, gname: str, pad_to: int | None = None):
        src = self.src
        t = src.by[gname]
        R, K = src.shape(t)
        rb = src.row_bytes(t)
        rows = max(R, pad_to or 0)
        perm = src.permutation(gname, R)
        blocks = src.blocks(t)
        elems, size = BLOCK_GEOMETRY[t.type_name]

        def chunks():
            step = max(1, CHUNK // rb)
            for r0 in range(0, R, step):
                n = min(step, R - r0)
                yield (blocks[r0:r0 + n] if perm is None else blocks[perm[r0:r0 + n]]).tobytes()
            if rows > R:
                yield bytes((rows - R) * rb)         # zero blocks: a zero scale, every value 0
        self.add(name, t.type_name, [K, rows], chunks, "ggml_as_stored" if perm is None else "ggml_rows_unrotated", [gname])

    def text_kq(self):
        g, src = self.g, self.src
        if src.shape(src.by["token_embd.weight"]) != (g.n_vocab, g.h):
            raise S.ConvertError(f"token_embd.weight is {src.shape(src.by['token_embd.weight'])}, config.json says {g.n_vocab} x {g.h}")
        self.kq("token_embd.weight", "token_embd.weight", MG.pad128(g.n_vocab))
        self.kq("output.weight", "output.weight", MG.pad128(g.n_vocab))
        self.gnorm("output_norm.weight", "output_norm.weight")
        for l in range(g.n_layers):
            b = f"blk.{l}."
            self.gnorm(b + "attn_norm.weight", b + "attn_norm.weight")
            for k in ("attn_q", "attn_gate", "attn_k", "attn_v", "attn_output"):
                self.kq(b + k + ".weight", b + k + ".weight")
            self.gnorm(b + "post_attention_norm.weight", b + "post_attention_norm.weight")
            self.gnorm(b + "ffn_norm.weight", b + "ffn_norm.weight")
            for k in ("ffn_gate", "ffn_up", "ffn_down"):
                self.kq(b + k + ".weight", b + k + ".weight")
            self.gnorm(b + "post_ffw_norm.weight", b + "post_ffw_norm.weight")
        used = {x for it in self.items for x in it[5]}
        left = [n for n in src.by if n not in used and OLD.hf_name(n) is not None]
        if left:
            raise S.ConvertError("GGUF tensors with no pack counterpart: " + ", ".join(left[:8]))


def check_shapes(src: Gguf, g: MG.Geometry) -> None:
    for key, want in (("block_count", g.n_layers), ("embedding_length", g.h), ("feed_forward_length", g.ff), ("attention.head_count", g.n_head),
                      ("attention.head_count_kv", g.n_kv), ("attention.key_length", g.hd)):
        if int(src.meta(key)) != want:
            raise S.ConvertError(f"the GGUF's {key} is {src.meta(key)}, Meta's config.json says {want}")
    qd, kd = g.n_head * g.hd, g.n_kv * g.hd
    for l in range(g.n_layers):
        for k, rows, K in (("attn_q", qd, g.h), ("attn_gate", qd, g.h), ("attn_k", kd, g.h), ("attn_v", kd, g.h), ("attn_output", g.h, qd),
                           ("ffn_gate", g.ff, g.h), ("ffn_up", g.ff, g.h), ("ffn_down", g.h, g.ff)):
            name = f"blk.{l}.{k}.weight"
            if name not in src.by:
                raise S.ConvertError(f"the GGUF has no {name}")
            if src.shape(src.by[name]) != (rows, K):
                raise S.ConvertError(f"{name} is {src.shape(src.by[name])}, expected {(rows, K)}")


def build(a, Job, fingerprint, die) -> None:
    import tokenizer
    out = pathlib.Path(a.out)
    if out.exists() and not a.force:
        die(f"{out} exists (use --force to overwrite)")
    requant = getattr(a, "requant", None)
    try:
        if requant not in (None, "mxfp8"):
            raise S.ConvertError(f"--requant {requant}: museglimmer rounds a GGUF to mxfp8 only")
        src = Gguf(a.gguf[0])
        ck = GgufCk(src, a.checkpoint)
        g = MG.Geometry(ck)
        check_shapes(src, g)
        if requant is None:
            refuse(src, engine_formats())
        dck = MG.Checkpoint(a.drafter, single=True) if D.present(a) else None
        vck = MG.Checkpoint(a.vision_from) if getattr(a, "vision_from", None) else None
        if requant:
            g.mx8 = True
            plan = MG.Plan(ck, g, dck, vck)
            name = a.name or "Muse Glimmer 1.5 30B MXFP8"
        else:
            plan = KqPlan(src, ck, g, dck, vck)
            name = a.name or src.g.metadata.get("general.name", "Muse Glimmer 1.5 30B")
        kv = MG.model_kv(ck, g, name, plan.dg, vck)
        kv["general.file_type"] = int(src.g.metadata.get("general.file_type", 0))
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
            t = time.time()
            offs = w.add_parts("gguf", [plan.tensor_bytes(it) for it in plan.items], TENSOR_ALIGN)
            job._report("gguf", w.entries[-1][2], time.time() - t)
            tens = {}
            for (name_, type_name, ne, _, how, _), off in zip(plan.items, offs):
                tens[name_] = {"type": type_name, "type_id": MG.TYPE_ID[type_name], "shape": [int(x) for x in ne],
                               "bytes": MG.Plan.type_bytes(type_name, ne), "offset": off, "how": how}
            meta = MG.meta_json(a, ck, kv, tens, name, fingerprint, dck, bool(requant), plan.vck)
            meta["sources"] = [{"path": src.path.name, "size": src.path.stat().st_size,
                                "fingerprint_sha256_first_last_64mib_and_size": fingerprint(src.path)}]
            if requant:
                meta["requant"] = {"from": "the GGUF's own types, dequantized", "to": "MXFP8"}
            else:
                meta["checkpoint"] = {
                    "dir": pathlib.Path(a.checkpoint).name,
                    "config_sha256": hashlib.sha256((ck.dir / "config.json").read_bytes()).hexdigest(),
                    "ggml": "every text matrix in the type the GGUF holds it in, its blocks as stored (ne [K, rows]), under the GGUF's names "
                            "and not stacked; the rows of q and k back in Meta's half-split order; the embedding and the head padded with "
                            "zero rows to a multiple of 128",
                    "norms": "BF16: the GGUF's F32 weight less 1 (llama.cpp adds it; the engine applies 1 + w)",
                    "types": sorted({t.type_name for t in src.g.tensors if t.name.startswith(("blk.", "token_embd", "output.")) and
                                     t.type_name != "F32"}),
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


def verify(pack: str, gguf: str, checkpoint: str, workers: int = 0) -> bool:
    """Read a pack from `build` back against its GGUF: every section's checksum, the source record, and every text tensor
    against the GGUF's blocks (rows moved back to the GGUF's order, padding rows checked zero) and the norms' values."""
    from model_file import ModelFile
    problems: list[str] = []

    def bad(msg):
        problems.append(msg)
        print("  FAIL", msg, flush=True)

    m = ModelFile(pack)
    meta = json.loads(m.read("meta"))
    if meta.get("arch") != MG.ARCH:
        raise S.ConvertError(f"{pack}: arch {meta.get('arch')!r}, not {MG.ARCH}")
    if "requant" in meta:
        raise S.ConvertError(f"{pack}: rounded to {meta['requant']['to']} (--requant); it keeps no GGUF blocks to read back")
    src = Gguf(gguf)
    print(f"{pack}: {len(m.names())} sections, {m.total_bytes} bytes; GGUF {len(src.g.tensors)} tensors")
    for n in m.names():
        if not m.verify(n):
            bad(f"section {n}: checksum differs")
    from convert_job import fingerprint
    rec = {s["path"]: s for s in meta.get("sources", [])}.get(src.path.name)
    if rec is None or rec["size"] != src.path.stat().st_size or rec["fingerprint_sha256_first_last_64mib_and_size"] != fingerprint(src.path):
        bad(f"{src.path.name}: differs from the source the pack records")
    off0, _ = m.section("gguf")
    done = 0
    for name, ent in meta["tensors"].items():
        if name.startswith(("v.", "dflash.")):
            continue
        gname = name
        if gname not in src.by:
            bad(f"{name}: no such tensor in the GGUF")
            continue
        t = src.by[gname]
        data = m.read_range("gguf", ent["offset"], ent["bytes"]) if hasattr(m, "read_range") else None
        if data is None:
            with open(pack, "rb") as f:
                f.seek(off0 + ent["offset"])
                data = f.read(ent["bytes"])
        if name.endswith("_norm.weight") or name in ("output_norm.weight",) or name.split(".")[-2] in NORMS:
            want = OLD.bf16_bytes(np.frombuffer(src.mm[src.g.data_start + t.offset:src.g.data_start + t.offset + 4 * src.shape(t)[1]].tobytes(), dtype="<f4") - np.float32(1))
            if data != want:
                bad(f"{name}: not the GGUF's weight less 1")
            done += 1
            continue
        if ent["type"] != t.type_name:
            bad(f"{name}: {ent['type']} in the pack, {t.type_name} in the GGUF")
            continue
        R, K = src.shape(t)
        rb = src.row_bytes(t)
        rows = ent["shape"][1]
        got = np.frombuffer(data, dtype=np.uint8).reshape(rows, rb)
        perm = src.permutation(gname, R)
        blocks = src.blocks(t)
        main = got[:R]
        if perm is None:
            ok = np.array_equal(main, blocks)
        else:
            ok = np.array_equal(main[np.argsort(perm)], blocks)
        if not ok:
            bad(f"{name}: the blocks differ from the GGUF's")
        if rows > R and got[R:].any():
            bad(f"{name}: padding rows are not zero")
        done += 1
    missing = [n for n in src.by if OLD.hf_name(n) is not None and n not in meta["tensors"]]
    if missing:
        bad("GGUF tensors the pack lacks: " + ", ".join(missing[:6]))
    print(f"{done} tensors compared; " + ("all agree" if not problems else f"{len(problems)} problems"))
    return not problems
