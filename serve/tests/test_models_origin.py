"""The models list: a pack's experts' real format, its drafters, and its origin (read from the pack or written by hand)."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from serve import models  # noqa: E402

NVFP4 = next(k for k in range(64) if models.type_name(k) == "NVFP4") if any(models.type_name(k) == "NVFP4" for k in range(64)) else None


class Origin(unittest.TestCase):
    def test_the_repository_or_quantizer_the_pack_names(self):
        o = models._pack_origin({}, {"general.repo_url": "https://huggingface.co/ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-GGUF",
                                     "general.quantized_by": "ISTA DASLab"})
        self.assertEqual(o, {"from": "ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-GGUF", "base": None, "modified": False})
        self.assertEqual(models._pack_origin({}, {"general.quantized_by": "ISTA DASLab"})["from"], "ISTA DASLab")
        self.assertEqual(models._pack_origin({"origin": "jesdga/Qwen4-35B-A3B-Basalt"}, {})["from"], "jesdga/Qwen4-35B-A3B-Basalt")

    def test_the_base_model_and_removed_refusals(self):
        o = models._pack_origin({"name": "Qwen4-35B-A3B-heretic22"},
                                {"general.base_model.0.repo_url": "https://huggingface.co/Qwen/Qwen4-35B-A3B"})
        self.assertEqual(o, {"from": None, "base": "Qwen/Qwen4-35B-A3B", "modified": True})
        self.assertTrue(models._pack_origin({}, {"general.tags": ["abliterated", "qwen"]})["modified"])
        self.assertFalse(models._pack_origin({"name": "Qwen4-35B-A3B"}, {})["modified"])

    def test_written_by_hand_saved_and_cleared(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"TADAMOO_DATA": tmp}):
            self.assertEqual(models.set_origin("E:/m/a.basalt", " jesdga/Qwen4-35B-A3B-Basalt "), "jesdga/Qwen4-35B-A3B-Basalt")
            self.assertEqual(list(models.origins().values()), ["jesdga/Qwen4-35B-A3B-Basalt"])
            item = models._basalt_item("E:/m/a.basalt", 1, {"name": "a", "origin": {"from": None, "base": None, "modified": False}})
            self.assertEqual(item["origin"]["written"], "jesdga/Qwen4-35B-A3B-Basalt")
            self.assertIsNone(models.set_origin("E:/m/a.basalt", ""))
            self.assertEqual(models.origins(), {})
            for bad in ("x" * 121, "two\nlines"):
                with self.assertRaises(ValueError):
                    models.set_origin("E:/m/a.basalt", bad)


class Chips(unittest.TestCase):
    def item(self, info):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"TADAMOO_DATA": tmp}):
            return models._basalt_item("E:/m/Qwen4-darrellbest.basalt", 1, info)

    @unittest.skipIf(NVFP4 is None, "no NVFP4 type id")
    def test_the_experts_format_wins_over_a_source_files_name(self):
        item = self.item({"name": "Qwen4-35B-A3B-darrellbest", "sources": ["drafter-Q6_K.gguf"], "gu_types": [NVFP4], "d_types": [NVFP4]})
        self.assertEqual(item["quant"], "NVFP4")

    def test_a_named_mix_stays_when_its_types_are_held(self):
        iq3s = next(k for k in range(64) if models.type_name(k) == "IQ3_S")
        iq3xxs = next(k for k in range(64) if models.type_name(k) == "IQ3_XXS")
        item = self.item({"name": "Flash IQ3_S", "gu_types": [iq3xxs, iq3s], "d_types": [iq3s]})
        self.assertEqual(item["quant"], "IQ3_S")

    def test_every_drafter(self):
        self.assertEqual(self.item({"name": "x", "drafters": ["MTP", "DFlash 2"]})["drafters"], ["MTP", "DFlash 2"])
        self.assertEqual(self.item({"name": "x", "has_mtp": True})["drafters"], ["MTP"])
        self.assertEqual(self.item({"name": "x"})["drafters"], [])


if __name__ == "__main__":
    unittest.main()
