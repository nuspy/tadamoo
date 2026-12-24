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

    def test_none_for_an_engine_without_adapters(self):
        self.assertEqual(loader.cvec_options({"arch": "gemma4", "n_embd": 2048, "cvecs": [cvec("a.gguf", hint="gemma4")]}), [])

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
        self.assertEqual(settings.check_value("engine", "adapter", {"file": " E:/m/a.gguf ", "scale": 1.0, "mode": "Project"}),
                         {"file": "E:/m/a.gguf", "scale": 1.0, "mode": "project"})
        self.assertEqual(settings.check_value("engine", "adapter", {"file": "a.gguf"}), {"file": "a.gguf"})
        for bad in ("E:/m/a.gguf", {"file": ""}, {"scale": 1}, {"file": "a.gguf", "scale": "x"},
                    {"file": "a.gguf", "mode": "mix"}, {"file": "a.gguf", "layers": [1, 2]}):
            with self.assertRaises(ValueError):
                settings.check_value("engine", "adapter", bad)

    def test_the_loader_saves_it_in_the_entry(self):
        self.assertIn(("engine", "adapter"), settings.LOADER_FIELDS)
        raw = {"version": 2, "models": [{"model": "m.basalt"}]}
        out, changed = settings.merge(raw, {"engine.adapter": {"file": "a.gguf", "scale": 2}}, settings.LOADER_FIELDS)
        self.assertEqual(out["models"][0]["adapter"], {"file": "a.gguf", "scale": 2})
        self.assertEqual(changed, ["engine.adapter"])
        self.assertEqual(settings.values_of(out, settings.LOADER_FIELDS)["engine.adapter"], {"file": "a.gguf", "scale": 2})


if __name__ == "__main__":
    unittest.main()
