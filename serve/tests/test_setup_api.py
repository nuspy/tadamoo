"""The setup wizard's server side (serve/setup_api.py, serve/hf_models.py): the draft without keys, the ready .basalt list from Hugging Face,
the downloads queue and the settings written at the end. No test reaches the network: Hugging Face's answers are stood in for."""
from __future__ import annotations

import io
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from serve import downloads, hf_models, models, setup_api, voice_settings  # noqa: E402
from tadamoo.llm import functions  # noqa: E402

REV = "b" * 40


class FakeLlm:
    """The parts of serve/llm_api.LlmApi the wizard calls, recorded."""

    def __init__(self, providers=None):
        self.providers = list(providers or [])
        self.calls: list = []
        self._primary = ""
        reg = self

        class Reg:
            def load(self):
                return {"providers": [dict(p) for p in reg.providers]}

            def primary(self):
                return reg._primary
        self.registry = Reg()

    def add_provider(self, body):
        self.calls.append(("add", body))
        pid = body["type"] + "-1"
        self.providers.append({"id": pid, "type": body["type"], "model": body.get("model"), "api_key": body.get("api_key")})
        return {"id": pid}

    def update_provider(self, pid, body):
        self.calls.append(("update", pid, body))
        return {"id": pid}

    def set_primary(self, body):
        self.calls.append(("primary", body))
        self._primary = body["primary"]


    def order_providers(self, body):
        self.calls.append(("order", body["ids"]))


class FakeLevels:
    def __init__(self):
        self.set_to = {}

    def get(self, channel):
        return self.set_to.get(channel, "default")

    def set(self, channel, level):
        self.set_to[channel] = level


class DataDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        p = mock.patch.dict(os.environ, {"TADAMOO_DATA": str(self.root / "data"), "TADAMOO_CACHE": str(self.root / "cache")})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)


class DraftTest(DataDir):
    def test_the_draft_is_kept_without_any_api_key(self):
        setup_api.save_draft({"draft": {"step": 4, "answers": {"cloud": "orcarouter", "api_key": "sk-secret", "nested": [{"api_key": "x", "k": 1}]}}})
        text = (self.root / "data" / "setup.json").read_text(encoding="utf-8")
        self.assertNotIn("sk-secret", text)
        self.assertNotIn("api_key", text)
        self.assertEqual(json.loads(text)["draft"]["answers"]["nested"], [{"k": 1}])

    def test_a_draft_that_is_not_an_object_or_too_large_is_refused(self):
        with self.assertRaises(setup_api.SetupError):
            setup_api.save_draft({"draft": "no"})
        with self.assertRaises(setup_api.SetupError):
            setup_api.save_draft({"draft": {"answers": {"x": "y" * (setup_api.DRAFT_MAX + 10)}}})

    def test_forgetting_removes_the_draft(self):
        setup_api.save_draft({"draft": {"step": 1, "answers": {}}})
        setup_api.forget_draft()
        self.assertNotIn("draft", json.loads((self.root / "data" / "setup.json").read_text(encoding="utf-8")))


class ApplyTest(DataDir):
    def answers(self, **kw):
        a = {"path": "cloud", "primary": "cloud", "cloud": "orcarouter", "cloud_model": "orcarouter/free", "backup_on": False,
             "voice": True, "language": "hu", "stt": "whisper-small", "tts": "kokoro", "voice_dir": str(self.root / "voice"),
             "avatar_download": False, "persona": "", "level": "default", "connectors": ["google", "office"]}
        a.update(kw)
        return a

    def test_the_cloud_path_writes_the_provider_the_primary_voice_and_levels(self):
        llm, levels = FakeLlm(), FakeLevels()
        out = setup_api.apply({"answers": self.answers(level="read_only"), "keys": {"cloud": "sk-1"}}, llm, levels)
        self.assertTrue(all(r["ok"] for r in out["results"]), out["results"])
        self.assertIn(("add", {"type": "orcarouter", "name": "OrcaRouter", "model": "orcarouter/free", "api_key": "sk-1"}), llm.calls)
        self.assertIn(("primary", {"primary": "orcarouter-1"}), llm.calls)
        self.assertEqual(voice_settings.selected("tts"), "kokoro")
        self.assertEqual(voice_settings.models_dir(), str(self.root / "voice"))
        self.assertEqual(voice_settings.language()["enabled"], ["hu", "en"])
        self.assertTrue(voice_settings.enabled("stt"))
        self.assertEqual(levels.set_to, {"chat": "read_only", "voice": "read_only"})
        self.assertEqual([c["id"] for c in out["connectors"]], ["google", "office"])
        saved = json.loads((self.root / "data" / "setup.json").read_text(encoding="utf-8"))
        self.assertTrue(saved["applied"])
        self.assertNotIn("sk-1", json.dumps(saved))

    def test_leaving_the_main_model_as_it_is_changes_nothing_and_is_the_default_when_a_provider_is_there(self):
        llm = FakeLlm([{"id": "orca", "type": "orcarouter", "api_key": "old"}])
        out = setup_api.apply({"answers": self.answers(primary="keep"), "keys": {}}, llm, FakeLevels())
        self.assertTrue(all(r["ok"] for r in out["results"]), out["results"])
        self.assertFalse([c for c in llm.calls if c[0] in ("add", "update", "primary")])
        self.assertIn("left as it is", json.dumps(out))

    def test_a_saved_provider_of_the_same_kind_is_updated_and_an_empty_key_keeps_its_key(self):
        llm = FakeLlm([{"id": "orca", "type": "orcarouter", "api_key": "old"}])
        setup_api.apply({"answers": self.answers(), "keys": {}}, llm, FakeLevels())
        self.assertIn(("update", "orca", {"model": "orcarouter/free"}), llm.calls)
        self.assertFalse([c for c in llm.calls if c[0] == "add"])

    def test_a_new_cloud_provider_without_a_key_is_reported_and_the_rest_is_still_written(self):
        out = setup_api.apply({"answers": self.answers(), "keys": {}}, FakeLlm(), FakeLevels())
        by = {r["part"]: r for r in out["results"]}
        self.assertFalse(by["primary"]["ok"])
        self.assertIn("API key", by["primary"]["text"])
        self.assertTrue(by["voice"]["ok"])

    def test_the_engine_path_adds_the_models_folder_and_the_local_primary(self):
        mdir = self.root / "models"
        llm = FakeLlm()
        out = setup_api.apply({"answers": self.answers(path="engine", primary="local", models_dir=str(mdir), voice=False)}, llm, FakeLevels())
        self.assertTrue(all(r["ok"] for r in out["results"]), out["results"])
        self.assertTrue(mdir.is_dir())
        self.assertEqual(models.read_store()["output_dir"], str(mdir))
        self.assertIn(str(mdir), models.dirs())
        self.assertIn(("primary", {"primary": ""}), llm.calls)
        self.assertFalse(voice_settings.enabled("tts"))

    def test_the_backup_comes_right_after_the_primary_in_the_order(self):
        llm = FakeLlm([{"id": "zai", "type": "zai"}])
        setup_api.apply({"answers": self.answers(backup_on=True, backup="openrouter", backup_model="openrouter/free"),
                         "keys": {"cloud": "a", "backup": "b"}}, llm, FakeLevels())
        self.assertEqual([c for c in llm.calls if c[0] == "order"][-1], ("order", ["orcarouter-1", "openrouter-1", "zai"]))

    def test_a_kind_the_wizard_does_not_offer_is_refused(self):
        out = setup_api.apply({"answers": self.answers(cloud="basalt"), "keys": {"cloud": "k"}}, FakeLlm(), FakeLevels())
        self.assertFalse(next(r for r in out["results"] if r["part"] == "primary")["ok"])


class QueueTest(DataDir):
    def test_an_unknown_entry_or_a_relative_folder_is_refused(self):
        q = setup_api.Queue()
        with self.assertRaises(setup_api.SetupError):
            q.add([{"id": "no-such-model", "dest": str(self.root)}])
        with self.assertRaises(setup_api.SetupError):
            q.add([{"id": "kokoro", "dest": "relative/folder"}])

    def test_items_run_one_after_the_other_from_their_plan(self):
        q = setup_api.Queue()
        plans = []

        def plan(eid, dest, folders=None):
            plans.append(eid)
            return {"ok": True, "problems": [], "token": "t-" + eid, "total_bytes": 10}

        started = []
        with mock.patch.object(downloads, "plan", plan), \
                mock.patch.object(downloads.DOWNLOADS, "start", lambda eid, dest, token, c, a, folders=None, noncommercial=None: started.append((eid, token, noncommercial))), \
                mock.patch.object(downloads.DOWNLOADS, "running", lambda: False), \
                mock.patch.object(downloads.DOWNLOADS, "status", lambda: {"phase": "done"}):
            q.add([{"id": "kokoro", "dest": str(self.root / "v")}, {"id": "xtts-v2", "dest": str(self.root / "v"), "noncommercial": True}])
            q.thread.join(10)
        self.assertEqual(started, [("kokoro", "t-kokoro", False), ("xtts-v2", "t-xtts-v2", True)])
        self.assertEqual([i["state"] for i in q.status()["items"]], ["done", "done"])

    def test_a_plan_with_problems_fails_that_item_only(self):
        q = setup_api.Queue()
        bad = {"ok": False, "problems": [{"text": "disk full"}], "token": "x", "total_bytes": 1}
        good = {"ok": True, "problems": [], "token": "y", "total_bytes": 1}
        with mock.patch.object(downloads, "plan", lambda eid, dest, folders=None: bad if eid == "kokoro" else good), \
                mock.patch.object(downloads.DOWNLOADS, "start", lambda *a, **k: None), \
                mock.patch.object(downloads.DOWNLOADS, "running", lambda: False), \
                mock.patch.object(downloads.DOWNLOADS, "status", lambda: {"phase": "done"}):
            q.add([{"id": "kokoro", "dest": str(self.root)}, {"id": "whisper-small", "dest": str(self.root)}])
            q.thread.join(10)
        items = q.status()["items"]
        self.assertEqual((items[0]["state"], items[0]["error"]), ("failed", "disk full"))
        self.assertEqual(items[1]["state"], "done")


class HfModelsTest(unittest.TestCase):
    def setUp(self):
        hf_models._cache.update(at=0.0, models=[], error=None)
        self.addCleanup(hf_models._cache.update, at=0.0, models=[], error=None)

    def test_only_the_families_with_basalt_files_are_kept_most_downloaded_first(self):
        search = [
            {"id": "a/Gemma-4-Basalt", "sha": REV, "downloads": 9, "siblings": [{"rfilename": "g.basalt"}]},
            {"id": "b/Qwen4-35B-A3B-Basalt", "sha": REV, "downloads": 5, "siblings": [{"rfilename": "q4.basalt"}, {"rfilename": "README.md"}]},
            {"id": "c/Qwen3.8-Flash-Next-Basalt", "sha": REV, "downloads": 7, "siblings": [{"rfilename": "fn.basalt"}]},
            {"id": "d/DeepSeek-V4.1-GGUF", "sha": REV, "downloads": 8, "siblings": [{"rfilename": "x.gguf"}]},
            {"id": "e/Qwen4-35B-A3B-Uncensored-Basalt", "sha": REV, "downloads": 1, "siblings": [{"rfilename": "u.basalt"}]},
        ]
        tree = {"q4.basalt": {"size": 32, "sha256": "1" * 64}, "fn.basalt": {"size": 70, "sha256": "2" * 64}, "u.basalt": {"size": 33, "sha256": "3" * 64}}
        with mock.patch.object(hf_models, "_get_json", lambda url: search), mock.patch.object(hf_models, "_ready", lambda r, s, p: True), \
                mock.patch.object(downloads, "repo_tree", lambda repo, rev: tree):
            out = hf_models.listing(refresh=True)
        self.assertIsNone(out["error"])
        self.assertEqual([m["repo"] for m in out["models"]], ["c/Qwen3.8-Flash-Next-Basalt", "b/Qwen4-35B-A3B-Basalt", "e/Qwen4-35B-A3B-Uncensored-Basalt"])
        self.assertEqual([m["family"] for m in out["models"]], ["qwen3.8", "qwen4", "qwen4"])
        self.assertEqual([m["uncensored"] for m in out["models"]], [False, False, True])

    def test_a_file_whose_header_is_not_a_current_basalt_is_left_out(self):
        from model_file import HEADER, LEGACY_VERSION, MAGIC, VERSION
        good = HEADER.pack(MAGIC, VERSION, 0, 1 << 20, 0, 0, b"", b"")
        legacy = HEADER.pack(MAGIC, LEGACY_VERSION, 0, 1 << 20, 0, 0, b"", b"")
        old = HEADER.pack(MAGIC, LEGACY_VERSION - 1, 0, 1 << 20, 0, 0, b"", b"")

        def opener(body):
            class R(io.BytesIO):
                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False
            return lambda req, follow=True: R(body)
        for body, want in ((good, True), (legacy, True), (old, False), (b"GGUF" + bytes(60), False)):
            with mock.patch.object(downloads, "_api_open", opener(body)):
                self.assertEqual(hf_models._ready("o/r", REV, "m.basalt"), want)

    def test_a_listed_file_is_a_download_entry_and_an_unlisted_one_is_not(self):
        row = {"id": "hf:o/Qwen4-Basalt:m.basalt", "repo": "o/Qwen4-Basalt", "path": "m.basalt", "name": "m", "size": 9, "revision": REV, "gated": False,
               "uncensored": False, "license": "apache-2.0", "url": "https://huggingface.co/o/Qwen4-Basalt"}
        hf_models._cache["models"] = [row]
        entry = downloads.find_entry(row["id"])
        self.assertEqual((entry["repo"], entry["revision"], entry["files"], entry["convert"], entry["folder"]), ("o/Qwen4-Basalt", REV, ["m.basalt"], "ready", "o--Qwen4-Basalt"))
        self.assertEqual(entry["license_info"]["name"], "apache-2.0")
        self.assertIsNone(downloads.find_entry("hf:o/Other:x.basalt"))
        self.assertIsNone(hf_models.find("kokoro"))


class InfoTest(DataDir):
    def test_the_defaults_follow_the_pc(self):
        llm, levels = FakeLlm(), FakeLevels()
        svc = mock.Mock(gpu_index=0, engine_installed=True)
        for gpu, path, tts in (({"name": "NVIDIA GeForce RTX 5090", "cc": [12, 0], "vram_total": 32 << 30, "vram_free": 30 << 30}, "engine", "xtts-v2"),
                               ({"name": "NVIDIA GeForce RTX 4090", "cc": [8, 9], "vram_total": 24 << 30, "vram_free": 20 << 30}, "cloud", "xtts-v2"),
                               ("null", "cloud", "kokoro")):
            env = {"TADAMOO_FAKE_GPU": json.dumps(gpu) if gpu != "null" else "null", "TADAMOO_FAKE_SYSTEM_OK": "1",
                   "TADAMOO_FAKE_SYSTEM": json.dumps({"ram_total": 64 << 30})}
            with mock.patch.dict(os.environ, env):
                out = setup_api.info(svc, llm, levels)
            self.assertEqual((out["defaults"]["path"], out["defaults"]["tts"]), (path, tts), gpu)
            self.assertEqual(out["defaults"]["primary"], "local" if path == "engine" else "cloud")
            self.assertEqual(out["defaults"]["cloud"], "orcarouter")
            self.assertEqual(len(out["connectors"]), 20)
            self.assertTrue(out["defaults"]["models_dir"].endswith(os.path.join("TaDaMoo", "models")))

    def test_a_provider_that_is_already_there_is_left_as_the_default_answer_for_the_main_model(self):
        svc = mock.Mock(gpu_index=0, engine_installed=True)
        env = {"TADAMOO_FAKE_GPU": "null", "TADAMOO_FAKE_SYSTEM_OK": "1", "TADAMOO_FAKE_SYSTEM": json.dumps({"ram_total": 64 << 30})}
        with mock.patch.dict(os.environ, env):
            out = setup_api.info(svc, FakeLlm([{"id": "orca", "type": "orcarouter", "api_key": "old"}]), FakeLevels())
            empty = setup_api.info(svc, FakeLlm(), FakeLevels())
        self.assertEqual((out["defaults"]["primary"], empty["defaults"]["primary"]), ("keep", "cloud"))


if __name__ == "__main__":
    unittest.main()


def test_the_wizard_offers_the_qwen_subscription_beside_the_pay_as_you_go_service():
    from serve import setup_api
    from tadamoo.llmswitch.providers import TYPES
    assert {"qwen", "qwen_plan"} <= set(setup_api.CLOUD_KINDS) and set(setup_api.CLOUD_KINDS) <= set(TYPES)


def test_the_address_typed_in_the_wizard_is_saved_and_one_is_needed_when_the_service_has_none():
    import pytest
    llm = FakeLlm()
    setup_api._cloud_provider(llm, "qwen_plan", "m", "k", "https://mine.example/v1")
    assert llm.calls[-1][1]["base_url"] == "https://mine.example/v1"
    setup_api._cloud_provider(llm, "qwen_plan", "m2", "", "")
    assert llm.calls[-1] == ("update", "qwen_plan-1", {"model": "m2"})             # an address left alone stays as it was saved
    with pytest.raises(setup_api.SetupError):
        setup_api._cloud_provider(llm, "openai_compat", "m", "k")
