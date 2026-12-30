"""The KV formats and sizes of an architecture the Loader's tables do not size: the engine's own report (`--gpu-plan`) is what the plan uses."""
import unittest
from unittest import mock

from serve import loader, settings

GiB = 1 << 30
SYSTEM = {"ram_total": 128 * GiB, "ram_available": 120 * GiB, "commit_limit": 144 * GiB, "commit_used": 10 * GiB,
          "vram_total": 32 * GiB, "vram_free": 31 * GiB}
# what the engine reports for a dense pack with a window ring: bytes of a token and the fixed bytes of a conversation, per format
REPORT = {"supported": ["fp16", "fp8", "int8", "nvfp4"], "default": "fp16", "experimental": [],
          "cost": {"fp16": {"per_token": 13312, "fixed": 357123072}, "fp8": {"per_token": 6656, "fixed": 357123072},
                   "int8": {"per_token": 7072, "fixed": 357123072}, "nvfp4": {"per_token": 3744, "fixed": 357123072}}}


def dense(**kw):
    return {"name": "dense", "path": "dense.basalt", "arch": "museglimmer", "dense_bytes": 16 * GiB, "head_bytes": 0, "experts_bytes": 0,
            "n_layers": 0, "n_expert": 0, "max_blob": 0, "profile_slots": 0, "has_profile": False, "has_mtp": False, "mtp_bytes": 0,
            "token_embd_bytes": 0, "ple_bytes": 0, "mmproj_bytes": 0, "n_vocab": 1000, "kv_engine": REPORT, **kw}


def kv_item(p):
    return next(i["bytes"] for i in p["vram"]["items"] if i["key"] == "kv")


class Settings(unittest.TestCase):
    def test_the_engine_only_formats_are_accepted(self):
        for kv in settings.KV_ENGINE_ONLY:
            self.assertEqual(settings.check_value("engine", "kv", kv), kv)
        self.assertIn("fp8", settings.KV_MODES)


class Plan(unittest.TestCase):
    def plan(self, kv, **kw):
        return loader.plan({"engine.kv": kv, "engine.max-context": 262144, "server.side-slot": 0, **kw}, dense(), SYSTEM)

    def test_the_cache_is_the_engines_bytes_of_a_token_and_the_fixed_bytes_of_a_conversation(self):
        for kv, cost in REPORT["cost"].items():
            p = self.plan(kv)
            self.assertEqual(kv_item(p), cost["per_token"] * 262144 + cost["fixed"], kv)
            self.assertEqual(p["kv_bytes_per_token"], cost["per_token"], kv)
            self.assertFalse([x for x in p["problems"] if x["code"] == "kv_format"], kv)

    def test_fp8_takes_half_of_fp16_for_a_model_that_lists_it(self):
        full, half = kv_item(self.plan("fp16")), kv_item(self.plan("fp8"))
        self.assertLess(half, full)
        self.assertEqual(full - half, (13312 - 6656) * 262144)

    def test_the_side_session_takes_its_own_cells_and_fixed_bytes(self):
        one, two = self.plan("fp8"), self.plan("fp8", **{"server.side-slot": 8192})
        self.assertEqual(kv_item(two) - kv_item(one), 6656 * 8192 + 357123072)

    def test_a_format_the_model_does_not_take_is_a_problem_that_names_the_ones_it_does(self):
        p = self.plan("k8v4")
        bad = [x for x in p["problems"] if x["code"] == "kv_format"]
        self.assertEqual(bad, [{"code": "kv_format", "kv": "k8v4", "supported": REPORT["supported"]}])
        self.assertFalse(p["fits"])
        self.assertIn("fp16, fp8, int8, nvfp4", loader.problem_text(bad[0], "en"))
        self.assertIn("fp16, fp8, int8, nvfp4", loader.problem_text(bad[0], "it"))

    def test_a_qwen_model_refuses_fp8_and_takes_its_own_formats(self):
        qwen = {**dense(arch="qwen4exp"), "experts_bytes": 40 * GiB, "n_layers": 40, "n_expert": 256, "max_blob": 2 << 20, "profile_slots": 20000}
        qwen.pop("kv_engine")
        for kv in ("fp16", "int8", "nvfp4", "k8v4", "k8v5"):
            self.assertFalse([x for x in loader.plan({"engine.kv": kv}, qwen, SYSTEM)["problems"] if x["code"] == "kv_format"], kv)
        p = loader.plan({"engine.kv": "fp8"}, qwen, SYSTEM)
        self.assertEqual([x["supported"] for x in p["problems"] if x["code"] == "kv_format"], [["fp16", "int8", "nvfp4", "k8v4", "k8v5"]])

    def test_an_empty_field_is_the_format_the_models_engine_starts_with(self):
        report = {**REPORT, "default": "fp8"}
        p = loader.plan({"engine.max-context": 4096, "server.side-slot": 0}, dense(kv_engine=report), SYSTEM)
        self.assertEqual(p["values"]["engine.kv"], "fp8")
        self.assertEqual(p["kv_bytes_per_token"], 6656)

    def test_the_formats_reach_the_page(self):
        self.assertEqual(self.plan("fp16")["kv_formats"], REPORT)

    def test_an_unknown_architecture_has_no_list_to_refuse_by(self):
        p = loader.plan({"engine.kv": "fp16"}, {k: v for k, v in dense().items() if k not in ("arch", "kv_engine")}, SYSTEM)
        self.assertIsNone(p["kv_formats"])


class Safe(unittest.TestCase):
    def test_the_smallest_format_the_model_takes(self):
        self.assertEqual(loader.safe_kv(dense()), "nvfp4")
        self.assertEqual(loader.safe_kv(dense(kv_engine={**REPORT, "cost": {"fp16": REPORT["cost"]["fp16"], "fp8": REPORT["cost"]["fp8"]}})), "fp8")
        self.assertEqual(loader.safe_kv({"arch": "qwen4exp"}), "nvfp4")

    def test_the_safe_values_carry_that_format(self):
        report = {**REPORT, "cost": {"fp16": REPORT["cost"]["fp16"], "fp8": REPORT["cost"]["fp8"]}, "supported": ["fp16", "fp8"]}
        why = {}
        out = loader.safe(dense(kv_engine=report), SYSTEM, why=why)
        self.assertEqual(out["engine.kv"], "fp8")
        self.assertTrue(why["engine.kv"][0].startswith("fp8:"))


class Report(unittest.TestCase):
    GPU_PLAN = {"kv": {"supported": ["fp16", "fp8"], "default": "fp16", "experimental": []}}

    def plan_of(self, per_token, fixed):
        def run(engine_bin, path, value, words, mode=None, share=None):
            if "--kv" not in words:
                return dict(self.GPU_PLAN)
            fmt = words[words.index("--kv") + 1]
            ctx = int(words[words.index("--max-context") + 1])
            return {**self.GPU_PLAN, "memory": {"cards": [{"kv": {"per_token": per_token[fmt], "full": per_token[fmt] * ctx + fixed}}]}}
        return run

    def setUp(self):
        loader._engine_kv.clear()

    def test_the_report_is_what_the_engine_says_per_format(self):
        with mock.patch("serve.engine.vision.model_plan", self.plan_of({"fp16": 2000, "fp8": 1000}, 5000)):
            got = loader._ask_engine_kv("basalt", "m.basalt")
        self.assertEqual(got, {"supported": ["fp16", "fp8"], "default": "fp16", "experimental": [],
                               "cost": {"fp16": {"per_token": 2000, "fixed": 5000}, "fp8": {"per_token": 1000, "fixed": 5000}}})

    def test_no_report_without_kv_formats_or_without_a_memory_plan(self):
        with mock.patch("serve.engine.vision.model_plan", return_value={}):
            self.assertIsNone(loader._ask_engine_kv("basalt", "m.basalt"))
        with mock.patch("serve.engine.vision.model_plan", side_effect=ValueError("no")):
            self.assertIsNone(loader._ask_engine_kv("basalt", "m.basalt"))
        with mock.patch("serve.engine.vision.model_plan", side_effect=[dict(self.GPU_PLAN), {}, {}]):
            self.assertEqual(loader._ask_engine_kv("basalt", "m.basalt")["cost"], {})

    def test_the_engine_is_asked_once_for_a_model_and_a_binary(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            engine, model = os.path.join(d, "basalt.exe"), os.path.join(d, "m.basalt")
            for p in (engine, model):
                open(p, "wb").close()
            facts = {"path": model, "arch": "museglimmer"}
            with mock.patch.object(loader, "_ask_engine_kv", return_value=REPORT) as ask:
                a = loader.with_engine_kv(facts, engine)
                b = loader.with_engine_kv(facts, engine)
            self.assertEqual((a["kv_engine"], b["kv_engine"], ask.call_count), (REPORT, REPORT, 1))
            self.assertNotIn("kv_engine", loader.with_engine_kv({**facts, "arch": "qwen4exp"}, engine))
            self.assertNotIn("kv_engine", loader.with_engine_kv(facts, None))


if __name__ == "__main__":
    unittest.main()
