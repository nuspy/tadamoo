"""A Muse Glimmer GGUF read back as Meta's BF16 checkpoint: the names, the +1 of the norms, the order of the rows of q and k, and a quantized matrix
read back to the values it stands for. A small GGUF made here stands in for the model (its matrices are F16: the
dequantizers of the K and IQ types are the reference ones of ggufq, and the real file is read with them)."""
import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "convert"))

import gguf_to_checkpoint_museglimmer as G  # noqa: E402
from gguf_writer import GGUFWriter  # noqa: E402

H, HEADS, KV, HD, FF = 64, 4, 2, 16, 64


def meta_index(layers: int) -> dict:
    names = ["lm_head.weight", G.TEXT + "embed_tokens.weight", G.TEXT + "norm.weight"]
    for l in range(layers):
        L = f"{G.TEXT}layers.{l}."
        names += [L + n + ".weight" for n in ("input_layernorm", "post_attention_layernorm", "pre_feedforward_layernorm", "post_feedforward_layernorm", "self_attn.q_proj",
                                              "self_attn.gate_proj", "self_attn.k_proj", "self_attn.v_proj", "self_attn.o_proj", "mlp.gate_proj", "mlp.up_proj", "mlp.down_proj")]
    return {"weight_map": {n: "x.safetensors" for n in names}}


def f16(x: np.ndarray) -> np.ndarray:
    return x.astype(np.float16).astype(np.float32)


def half_split_to_interleaved(w: np.ndarray, heads: int) -> np.ndarray:
    """What llama.cpp's converter does to q and k."""
    R, K = w.shape
    return w.reshape(heads, 2, R // heads // 2, K).swapaxes(1, 2).reshape(R, K)


@pytest.fixture
def small(tmp_path):
    rng = np.random.default_rng(3)
    truth = {}
    w = GGUFWriter()
    w.add("general.architecture", "muse-glimmer")
    w.add("muse-glimmer.attention.head_count", HEADS, "u32")
    w.add("muse-glimmer.attention.head_count_kv", KV, "u32")

    def matrix(gname, hf, rows, perm=0):
        m = rng.normal(0, 1, (rows, H)).astype(np.float32)
        back = f16(m)
        truth[hf] = back
        stored = half_split_to_interleaved(back, perm) if perm else back
        w.add_raw(gname, [H, rows], "F16", np.ascontiguousarray(stored).astype(np.float16).tobytes())

    def vector(gname, hf, plus_one):
        v = rng.normal(0, 1, H).astype(np.float32)
        truth[hf] = v
        w.add_f32(gname, v + 1 if plus_one else v)

    L = G.TEXT + "layers.0."
    matrix("token_embd.weight", G.TEXT + "embed_tokens.weight", 8)
    matrix("output.weight", "lm_head.weight", 8)
    vector("output_norm.weight", G.TEXT + "norm.weight", False)
    for kind, hf in G.NORM_KINDS.items():
        vector(f"blk.0.{kind}.weight", L + hf + ".weight", True)
    matrix("blk.0.attn_q.weight", L + "self_attn.q_proj.weight", HEADS * HD, HEADS)
    matrix("blk.0.attn_gate.weight", L + "self_attn.gate_proj.weight", HEADS * HD)
    matrix("blk.0.attn_k.weight", L + "self_attn.k_proj.weight", KV * HD, KV)
    matrix("blk.0.attn_v.weight", L + "self_attn.v_proj.weight", KV * HD)
    w.add_f32("blk.0.attn_q_norm.weight", np.ones(HD, np.float32))
    w.add_f32("blk.0.attn_k_norm.weight", np.ones(HD, np.float32))
    matrix("blk.0.attn_output.weight", L + "self_attn.o_proj.weight", H)
    for kind, hf, rows, cols in (("ffn_gate", "mlp.gate_proj", FF, H), ("ffn_up", "mlp.up_proj", FF, H)):
        matrix(f"blk.0.{kind}.weight", L + hf + ".weight", rows)
    matrix("blk.0.ffn_down.weight", L + "mlp.down_proj.weight", H)
    path = w.write(tmp_path / "m.gguf")
    like = tmp_path / "like"
    like.mkdir()
    (like / "model.safetensors.index.json").write_text(json.dumps(meta_index(1)), encoding="utf-8")
    (like / "config.json").write_text("{}", encoding="utf-8")
    return path, like, truth, tmp_path


def read_back(out: Path) -> dict:
    got = {}
    index = json.loads((out / "model.safetensors.index.json").read_text(encoding="utf-8"))["weight_map"]
    for shard in sorted(set(index.values())):
        raw = (out / shard).read_bytes()
        n = struct.unpack("<Q", raw[:8])[0]
        head = json.loads(raw[8:8 + n])
        for name, t in head.items():
            a, b = t["data_offsets"]
            u = np.frombuffer(raw[8 + n + a:8 + n + b], "<u2").astype(np.uint32) << 16
            got[name] = u.view(np.float32).reshape(t["shape"])
    return got


def test_the_checkpoint_holds_what_meta_stores(small):
    path, like, truth, tmp = small
    G.convert(path, like, tmp / "out", workers=1)
    got = read_back(tmp / "out")
    assert set(got) == set(truth)
    for name, want in truth.items():
        assert got[name].shape == want.shape, name
        np.testing.assert_allclose(got[name], want, rtol=2 ** -7, atol=1e-6, err_msg=name)      # BF16 keeps eight bits
    assert (tmp / "out" / "config.json").is_file()


def test_q_and_k_are_put_back_in_meta_order_and_the_norms_lose_their_one(small):
    path, like, truth, tmp = small
    src = G.Source(path)
    q = src.matrix("blk.0.attn_q.weight")
    np.testing.assert_allclose(q, truth[G.TEXT + "layers.0.self_attn.q_proj.weight"], atol=1e-6)
    assert not np.allclose(q, half_split_to_interleaved(q, HEADS))                  # it is the other order that was stored
    np.testing.assert_allclose(src.matrix("blk.0.attn_norm.weight").reshape(-1), truth[G.TEXT + "layers.0.input_layernorm.weight"], atol=1e-6)
    np.testing.assert_allclose(src.matrix("output_norm.weight").reshape(-1), truth[G.TEXT + "norm.weight"], atol=1e-6)      # the final norm has no +1


def test_a_gguf_that_is_not_muse_glimmer_or_misses_a_tensor_is_refused(small, tmp_path):
    path, like, truth, tmp = small
    other = GGUFWriter()
    other.add("general.architecture", "llama")
    other.add_f32("x", np.zeros(4, np.float32))
    with pytest.raises(G.GgufError, match="architecture"):
        G.Source(other.write(tmp_path / "o.gguf"))
    (like / "model.safetensors.index.json").write_text(json.dumps(meta_index(2)), encoding="utf-8")        # a second layer the GGUF does not have
    with pytest.raises(G.GgufError, match="missing"):
        G.convert(path, like, tmp / "out2", workers=1)
    with pytest.raises(G.GgufError, match="does not know"):
        G.hf_name("blk.0.something.weight")
