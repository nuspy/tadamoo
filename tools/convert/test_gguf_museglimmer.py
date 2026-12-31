"""Tests for gguf_museglimmer.py (the Muse Glimmer converter that keeps a GGUF's types) on small synthetic data.

    python3 -m unittest discover -s tools/convert -p 'test_gguf_museglimmer.py'"""
import sys
import types
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gguf_museglimmer as G  # noqa: E402
import model_sections as S  # noqa: E402


def fake_gguf(heads: int, kv: int, tensors=()) -> G.Gguf:
    """A Gguf with no file: the metadata and tensor list the tests read."""
    src = object.__new__(G.Gguf)
    src.g = types.SimpleNamespace(metadata={"muse-glimmer.attention.head_count": heads, "muse-glimmer.attention.head_count_kv": kv},
                                  tensors=list(tensors))
    src.by = {t.name: t for t in src.g.tensors}
    return src


class Formats(unittest.TestCase):
    def test_table_is_read_from_the_engine_file(self):
        f = G.engine_formats()
        self.assertTrue({"IQ2_XXS", "IQ3_S", "IQ4_XS", "Q4_K", "Q5_K", "Q6_K"} <= f)
        self.assertNotIn("Q4_0", f)


class Permutation(unittest.TestCase):
    def test_q_and_k_rows_back_in_half_split_order(self):
        for name, heads, kv, which in (("blk.0.attn_q.weight", 4, 2, "n_head"), ("blk.3.attn_k.weight", 4, 2, "n_head_kv")):
            n = heads if which == "n_head" else kv
            rows = n * 8
            src = fake_gguf(4, 2)
            m = np.arange(rows * 3, dtype=np.int64).reshape(rows, 3)
            want = m.reshape(n, rows // n // 2, 2, 3).swapaxes(1, 2).reshape(rows, 3)   # gguf_to_checkpoint_museglimmer's rule
            perm = src.permutation(name, rows)
            self.assertTrue(np.array_equal(m[perm], want), name)
            self.assertEqual(sorted(perm.tolist()), list(range(rows)))

    def test_other_matrices_keep_their_rows(self):
        src = fake_gguf(4, 2)
        for name in ("blk.0.attn_v.weight", "blk.0.attn_gate.weight", "blk.0.ffn_down.weight", "token_embd.weight"):
            self.assertIsNone(src.permutation(name, 16))


class Refusal(unittest.TestCase):
    def test_a_type_the_engine_does_not_read_names_the_tensor(self):
        ts = [types.SimpleNamespace(name="blk.4.ffn_up.weight", type_name="Q4_0"), types.SimpleNamespace(name="blk.4.attn_norm.weight", type_name="F32")]
        src = fake_gguf(4, 2, ts)
        with self.assertRaises(S.ConvertError) as e:
            G.refuse(src, G.engine_formats())
        self.assertIn("blk.4.ffn_up.weight", str(e.exception))
        self.assertIn("Q4_0", str(e.exception))

    def test_types_in_the_table_pass_and_norms_are_not_matrices(self):
        ts = [types.SimpleNamespace(name="blk.0.ffn_up.weight", type_name="IQ3_S"), types.SimpleNamespace(name="blk.0.attn_norm.weight", type_name="F32"),
              types.SimpleNamespace(name="token_embd.weight", type_name="IQ3_XXS")]
        G.refuse(fake_gguf(4, 2, ts), G.engine_formats())


if __name__ == "__main__":
    unittest.main()
