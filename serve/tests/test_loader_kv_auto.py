"""The Loader's KV cache in RAM: the formats nvfp4 and k8v5, and the automatic switch that decides the split."""
import unittest

from serve import loader, loader_api, settings


def facts():
    return {"dense_bytes": 8 << 30, "head_bytes": 1 << 30, "max_blob": 2 << 20, "profile_slots": 30000, "n_layers": 40, "n_expert": 256,
            "experts_bytes": 60 << 30, "token_embd_bytes": 1 << 30, "ple_bytes": 4 << 30, "has_mtp": False, "has_profile": True,
            "mtp_bytes": 0, "n_vocab": 250000, "arch": "qwen4exp", "projectors": []}


def system(vram_free):
    return {"vram_free": vram_free, "vram_total": 32 << 30, "ram_total": 96 << 30, "ram_available": 80 << 30, "commit_used": 20 << 30,
            "commit_limit": 200 << 30}


class Formats(unittest.TestCase):
    def test_every_format_has_its_sizes(self):
        for kv in settings.KV_MODES:
            self.assertIn(kv, loader.KV_TOKEN_BYTES, kv)
            self.assertIn(kv, loader.KV_CELL_BYTES, kv)
        # per token: the twelve layers' cells and the state every format carries (indexer keys, page table, RoPE and scores)
        for kv, cell in loader.KV_CELL_BYTES.items():
            self.assertEqual(loader.KV_TOKEN_BYTES[kv] - loader.ATTENTION_LAYERS * cell, 1808, kv)

    def test_the_two_new_formats_are_the_engines_sizes(self):
        self.assertEqual(loader.KV_CELL_BYTES["nvfp4"], 576)     # codes and a scale per 16, K and V, 4 heads of 128
        self.assertEqual(loader.KV_CELL_BYTES["k8v5"], 928)      # Q8_0 keys and Q5_1 values: 45.3% of fp16

    def test_the_settings_accept_them(self):
        for kv in ("nvfp4", "k8v5"):
            self.assertEqual(settings.check_value("engine", "kv", kv), kv)


class Auto(unittest.TestCase):
    def values(self, **kw):
        return {"engine.max-context": 262144, "engine.kv": "int8", "engine.kv-resident": "auto", "engine.vram-reserve-mib": 700, **kw}

    def test_a_plan_that_fits_keeps_all_the_kv_in_vram(self):
        p = loader.plan(self.values(), facts(), system(30 << 30))
        self.assertEqual(p["kv_auto"], {"cells": 0})
        self.assertEqual(p["values"]["engine.kv-resident"], 0)
        self.assertIn("kv_auto_fits", [n["code"] for n in p["notes"]])
        self.assertFalse([x for x in p["problems"] if x["code"] == "vram"])

    def test_a_short_card_streams_only_what_does_not_fit(self):
        full = loader.plan({**self.values(), "engine.kv-resident": 0}, facts(), system(13 << 30))
        self.assertTrue([x for x in full["problems"] if x["code"] == "vram"])     # the whole KV does not fit
        p = loader.plan(self.values(), facts(), system(13 << 30))
        cells = p["kv_auto"]["cells"]
        self.assertGreaterEqual(cells, loader.KV_RESIDENT_MIN)
        self.assertLess(cells, 262144)
        self.assertEqual(p["values"]["engine.kv-resident"], cells)
        self.assertIn("kv_auto", [n["code"] for n in p["notes"]])
        self.assertTrue([i for i in p["ram"]["items"] if i["key"] == "kv_host"])  # the KV is pinned in RAM
        self.assertFalse([x for x in p["problems"] if x["code"] == "vram"])      # and the plan fits now

    def test_it_never_goes_below_the_least_a_streamed_layer_keeps(self):
        p = loader.plan(self.values(), facts(), system(9 << 30))
        self.assertGreaterEqual(p["kv_auto"]["cells"], loader.KV_RESIDENT_MIN)

    def test_k8v4_is_never_streamed(self):
        p = loader.plan(self.values(**{"engine.kv": "k8v4"}), facts(), system(13 << 30))
        self.assertEqual(p["kv_auto"], {"cells": 0})

    def test_a_number_still_means_that_number(self):
        p = loader.plan(self.values(**{"engine.kv-resident": 40960}), facts(), system(30 << 30))
        self.assertIsNone(p["kv_auto"])
        self.assertEqual(p["values"]["engine.kv-resident"], 40960)

    def test_the_word_is_the_loaders_alone(self):
        self.assertEqual(loader_api.clean({"engine.kv-resident": "Auto"}), {"engine.kv-resident": "auto"})
        with self.assertRaises(ValueError):
            settings.check_value("engine", "kv-resident", "auto")      # the settings file never holds it


if __name__ == "__main__":
    unittest.main()


import json
import shutil
import subprocess
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node is needed to run the page's rule")
class PageRule(unittest.TestCase):
    def run_js(self, body):
        script = f"require({json.dumps(str(WEB / 'kvram.js'))});const K=globalThis.TadamooKvRam;" + body
        out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_the_switch_locks_and_empties_the_number(self):
        s = self.run_js('console.log(JSON.stringify([K.state("int8", true), K.state("int8", false)]))')
        self.assertEqual(s[0], {"auto": True, "autoLocked": False, "numberLocked": True, "clearNumber": True, "note": "auto"})
        self.assertEqual(s[1], {"auto": False, "autoLocked": False, "numberLocked": False, "clearNumber": False, "note": "manual"})

    def test_k8v4_locks_both_and_switches_the_automatic_one_off(self):
        s = self.run_js('console.log(JSON.stringify(K.state("k8v4", true)))')
        self.assertEqual(s, {"auto": False, "autoLocked": True, "numberLocked": True, "clearNumber": True, "note": "k8v4"})

    def test_the_new_formats_can_be_streamed_and_automatic(self):
        for kv in ("nvfp4", "k8v5", "int8", "q4_0", "fp16"):
            s = self.run_js(f'console.log(JSON.stringify(K.state("{kv}", true)))')
            self.assertTrue(s["auto"] and not s["autoLocked"], kv)

    def test_the_value_the_server_reads(self):
        self.assertEqual(self.run_js('console.log(JSON.stringify([K.toValue(true, 40960), K.toValue(false, 40960), K.isAuto("Auto"), K.isAuto(40960), K.isAuto(null)]))'),
                         ["auto", 40960, True, False, False])


class PageWiring(unittest.TestCase):
    def test_the_page_has_the_switch_the_formats_and_loads_the_rule_first(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index("web/kvram.js"), html.index("web/loader.js"))
        js = (WEB / "loader.js").read_text(encoding="utf-8")
        self.assertIn('options: ["fp16", "int8", "nvfp4", "k8v5", "k8v4", "q4_0"]', js)
        self.assertIn('name: "kv-ram-auto", kind: "bool", virtual: true', js)
        self.assertLess(js.index('name: "kv-ram-auto"'), js.index('name: "engine.kv-resident"'))

    def test_every_text_is_in_english_and_italian(self):
        i18n = (WEB / "i18n.js").read_text(encoding="utf-8")
        for key in ("f.kv-ram-auto", "h.kv-ram-auto", "kvram.auto.wait", "kvram.auto.some", "kvram.auto.none", "kvram.manual.some",
                    "kvram.manual.none", "kvram.k8v4", "o.engine.kv.nvfp4", "o.engine.kv.k8v5", "pn.kv_auto", "pn.kv_auto_fits"):
            self.assertEqual(i18n.count(f'"{key}":'), 2, key)
