"""Load profiles keep the Loader's "KV cache in RAM: automatic" switch, and the formats nvfp4 and k8v5."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from serve import loader, profiles, settings  # noqa: E402
from serve.tests import cfgv2  # noqa: E402

GiB = 1 << 30
ROOMY = {"ram_total": 128 * GiB, "ram_available": 120 * GiB, "commit_limit": 144 * GiB, "commit_used": 10 * GiB,
         "vram_total": 32 * GiB, "vram_free": 31 * GiB}
SMALL = {**ROOMY, "vram_total": 14 * GiB, "vram_free": 13 * GiB}
AUTO = {"engine.max-context": 262144, "engine.kv": "int8", "engine.kv-resident": "auto", "server.port": 7300}
FACTS = {"dense_bytes": 8 * GiB, "head_bytes": GiB, "max_blob": 2 << 20, "profile_slots": 30000, "n_layers": 40, "n_expert": 256,
         "experts_bytes": 60 * GiB, "token_embd_bytes": GiB, "ple_bytes": 4 * GiB, "has_mtp": False, "has_profile": True,
         "mtp_bytes": 0, "n_vocab": 250000, "arch": "qwen4exp", "projectors": []}


class Keeps(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"TADAMOO_CACHE": self.dir.name, "TADAMOO_DATA": self.dir.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.dir.cleanup()

    def test_a_profile_saves_and_gives_back_the_automatic_word_and_the_new_formats(self):
        profiles.change({"action": "save", "name": "Lungo", "values": {**AUTO, "engine.kv": "nvfp4"}})
        got = profiles.get_load("Lungo")
        self.assertEqual((got["engine.kv-resident"], got["engine.kv"]), ("auto", "nvfp4"))
        profiles.change({"action": "save", "name": "Sperim", "values": {"engine.kv": "k8v5", "engine.kv-resident": 40960}})
        self.assertEqual(profiles.get_load("Sperim")["engine.kv"], "k8v5")

    def test_the_word_is_written_in_any_case_and_a_wrong_one_is_refused(self):
        self.assertEqual(profiles.check_load({"engine.kv-resident": " Auto "}), {"engine.kv-resident": "auto"})
        with self.assertRaises(ValueError):
            profiles.check_load({"engine.kv-resident": "maybe"})

    def test_k8v4_with_automatic_is_allowed_and_a_number_with_k8v4_is_not(self):
        profiles.check_load({"engine.kv": "k8v4", "engine.kv-resident": "auto"})     # resolves to all in VRAM
        with self.assertRaises(ValueError):
            profiles.check_load({"engine.kv": "k8v4", "engine.kv-resident": 40960})

    def test_the_summary_says_it(self):
        s = profiles.summary(AUTO, FACTS, dict(ROOMY))
        self.assertIn("KV in RAM auto", s["text"])

    def test_apply_writes_a_number_to_the_config_never_the_word(self):
        cfg = os.path.join(self.dir.name, "tadamoo_config.json")
        Path(cfg).write_text(json.dumps(cfgv2.v2({"server": {"model": "m.basalt", "port": 7232}, "engine": {}})), encoding="utf-8")
        profiles.change({"action": "save", "name": "Lungo", "values": AUTO})
        with mock.patch.object(profiles, "_model_facts", return_value=FACTS), mock.patch.object(loader, "system_now", return_value=dict(SMALL)):
            values = profiles.apply("Lungo", cfg)
        written = json.loads(Path(cfg).read_text(encoding="utf-8"))["engine"]["kv-resident"]
        self.assertIsInstance(written, int)
        self.assertGreaterEqual(written, loader.KV_RESIDENT_MIN)
        self.assertEqual(values["engine.kv-resident"], written)
        # a roomy card: nothing to move, so no key is written (all in VRAM is the default)
        Path(cfg).write_text(json.dumps(cfgv2.v2({"server": {"model": "m.basalt", "port": 7232}, "engine": {}})), encoding="utf-8")
        with mock.patch.object(profiles, "_model_facts", return_value=FACTS), mock.patch.object(loader, "system_now", return_value=dict(ROOMY)):
            self.assertEqual(profiles.apply("Lungo", cfg)["engine.kv-resident"], 0)
        self.assertNotEqual(json.loads(Path(cfg).read_text(encoding="utf-8"))["engine"].get("kv-resident"), "auto")

    def test_without_a_readable_model_it_keeps_all_the_kv_in_vram(self):
        self.assertEqual(profiles._kv_auto_now(AUTO, None, None), 0)

    def test_a_running_server_is_not_called_different_for_the_word(self):
        out = profiles.compare({"engine.kv-resident": 81920, "engine.kv": "int8"}, None, {"engine.kv-resident": "auto", "engine.kv": "int8"}, None)
        self.assertNotIn("engine.kv-resident", [d["field"] for d in out["differences"]])
        out = profiles.compare({"engine.kv-resident": 81920}, None, {"engine.kv-resident": 40960}, None)
        self.assertIn("engine.kv-resident", [d["field"] for d in out["differences"]])

    def test_the_settings_page_still_refuses_the_word(self):
        with self.assertRaises(ValueError):
            settings.check_value("engine", "kv-resident", "auto")


if __name__ == "__main__":
    unittest.main()


class RemovedFormat(unittest.TestCase):
    """q4_0 left the engine (upstream removed it); what was stored with it reads as nvfp4, which takes the same bytes."""

    def test_stored_values_are_given_their_successor(self):
        self.assertEqual(settings.migrate_values({"engine.kv": "q4_0", "engine.max-context": 4096}), {"engine.kv": "nvfp4", "engine.max-context": 4096})
        self.assertEqual(settings.migrate_values({"engine.kv": " Q4 "})["engine.kv"], "nvfp4")
        self.assertEqual(settings.migrate_values({"engine.kv": "int8"})["engine.kv"], "int8")
        self.assertEqual(settings.migrate_values({})   , {})

    def test_a_profile_saved_with_it_is_read_with_the_successor(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"TADAMOO_CACHE": d, "TADAMOO_DATA": d}):
            Path(profiles.path()).write_text(json.dumps({"load": {"Vecchio": {"values": {"engine.kv": "q4_0", "server.port": 7300}}}}), encoding="utf-8")
            self.assertEqual(profiles.get_load("Vecchio")["engine.kv"], "nvfp4")

    def test_the_server_start_gives_the_engine_the_successor(self):
        from serve import config
        self.assertEqual(config.engine_words("kv", "q4_0"), ["--kv", "nvfp4"])
        self.assertEqual(config.engine_words("kv", "int8"), ["--kv", "int8"])

    def test_the_loader_no_longer_sizes_it(self):
        self.assertNotIn("q4_0", loader.KV_TOKEN_BYTES)
        self.assertEqual(loader.SAFE["engine.kv"], "nvfp4")


class Calibration(unittest.TestCase):
    def test_a_measure_made_with_the_number_is_found_for_the_word_that_comes_to_it(self):
        p = loader.plan(AUTO, FACTS, dict(SMALL))
        n = p["values"]["engine.kv-resident"]
        self.assertGreaterEqual(n, loader.KV_RESIDENT_MIN)
        self.assertEqual(loader.fingerprint({**AUTO, "engine.kv-resident": n}),
                         loader.fingerprint({**AUTO, "engine.kv-resident": p["values"]["engine.kv-resident"]}))
        self.assertNotEqual(loader.fingerprint(AUTO), loader.fingerprint({**AUTO, "engine.kv-resident": n}))
