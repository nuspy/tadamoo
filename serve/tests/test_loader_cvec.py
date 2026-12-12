"""The Loader's control vector: the scan knows the files, the plan offers the ones made for the model, the settings take the value."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from serve import loader, models, settings  # noqa: E402

FACTS = {"arch": "qwen4exp", "n_embd": 2048, "n_block": 40}


def cvec(name, hint="qwen4exp", layers=39, width=2048):
    return {"path": f"E:/m/{name}", "name": name, "hint": hint, "layers": layers, "width": width, "bytes": 321376}


class Options(unittest.TestCase):
    def test_only_the_vectors_made_for_the_model(self):
        found = [cvec("a.gguf"), cvec("other-arch.gguf", hint="llama"), cvec("wide.gguf", width=4096),
                 cvec("deep.gguf", layers=60), cvec("b.gguf", layers=None)]
        got = loader.cvec_options({**FACTS, "cvecs": found})
        self.assertEqual([o["name"] for o in got], ["a.gguf", "b.gguf"])
        self.assertEqual(got[0], {"value": "E:/m/a.gguf", "name": "a.gguf", "layers": 39, "bytes": 321376})

    def test_none_for_an_engine_without_control_vectors(self):
        self.assertEqual(loader.cvec_options({"arch": "deepseek41", "n_embd": 2048, "cvecs": [cvec("a.gguf", hint="deepseek41")]}), [])

    def test_the_plan_carries_them(self):
        p = loader.plan({}, {**loader.DEMO_FACTS, **FACTS, "cvecs": [cvec("a.gguf")]},
                        {"ram_total": 128 << 30, "ram_available": 120 << 30, "commit_limit": 144 << 30, "commit_used": 10 << 30,
                         "vram_total": 32 << 30, "vram_free": 31 << 30})
        self.assertEqual([o["name"] for o in p["control_vectors"]], ["a.gguf"])


class Scan(unittest.TestCase):
    def test_a_control_vector_gguf_is_a_cvec_with_its_model_and_width(self):
        import numpy as np
        from gguf_writer import GGUFWriter
        with tempfile.TemporaryDirectory() as tmp:
            w = GGUFWriter()
            w.add("general.architecture", "controlvector")
            w.add("controlvector.model_hint", "qwen4exp")
            w.add("controlvector.layers", 3, "i32")
            for i in range(1, 4):
                w.add_f32(f"direction.{i}", np.zeros(64, dtype=np.float32))
            p = Path(tmp) / "steer.gguf"
            w.write(p)
            info = models.gguf_info(str(p), p.stat().st_size)
            self.assertEqual((info["arch"], info["hint"], info["n_layer"], info["n_embd"]), ("controlvector", "qwen4exp", 3, 64))
            self.assertEqual(models._gguf_role(info, p.name), "cvec")


    def test_the_scan_says_a_control_vector_is_not_a_model(self):
        import numpy as np
        from gguf_writer import GGUFWriter
        with tempfile.TemporaryDirectory() as tmp:
            w = GGUFWriter()
            w.add("general.architecture", "controlvector")
            w.add("controlvector.model_hint", "qwen4exp")
            w.add("controlvector.layers", 3, "i32")
            for i in range(1, 4):
                w.add_f32(f"direction.{i}", np.zeros(64, dtype=np.float32))
            w.write(Path(tmp) / "steer.gguf")
            (x,) = models.scan([tmp])["models"]
            self.assertEqual((x["role"], x["status"]), ("cvec", "incompatible"))
            self.assertIn("Vettore di controllo", x["reason"]["it"])
            self.assertNotIn("drafter", x["reason"]["it"])


class Values(unittest.TestCase):
    def test_file_and_scale_and_mode(self):
        self.assertEqual(settings.check_value("engine", "control-vector-scaled", " E:/m/a.gguf:1.0 "), "E:/m/a.gguf:1.0")
        self.assertEqual(settings.check_value("engine", "cvec-mode", "Project"), "project")
        for bad in ("E:/m/a.gguf", "E:/m/a.gguf:x", ""):
            with self.assertRaises(ValueError):
                settings.check_value("engine", "control-vector-scaled", bad)
        with self.assertRaises(ValueError):
            settings.check_value("engine", "cvec-mode", "mix")

    def test_the_loader_saves_them(self):
        self.assertIn(("engine", "control-vector-scaled"), settings.LOADER_FIELDS)
        self.assertIn(("engine", "cvec-mode"), settings.LOADER_FIELDS)


if __name__ == "__main__":
    unittest.main()
