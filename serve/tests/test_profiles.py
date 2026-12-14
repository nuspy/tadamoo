"""Saved load profiles and inference presets (serve/profiles.py, /api/profiles)."""
from __future__ import annotations

import contextlib
import http.client
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from serve import loader, profiles  # noqa: E402
from serve.engine.mock import MockEngine  # noqa: E402
from serve.frontend import ChatTemplate  # noqa: E402
from serve.handler import serve  # noqa: E402
from serve.service import Service  # noqa: E402
from serve.util.text import ByteTokenizer  # noqa: E402
from serve.tests import cfgv2  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
GiB = 1 << 30
ROOMY = {"ram_total": 128 * GiB, "ram_available": 120 * GiB, "commit_limit": 144 * GiB, "commit_used": 10 * GiB,
         "vram_total": 32 * GiB, "vram_free": 31 * GiB}
FAST = {"engine.max-context": 65536, "engine.kv": "int8", "engine.spec": 7, "server.port": 7300}


class Store(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"TADAMOO_CACHE": self.dir.name, "TADAMOO_DATA": self.dir.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.dir.cleanup()

    def test_builtin_safe_profile_is_the_first_default_and_protected(self):
        lst = profiles.listing(ROOMY)
        self.assertEqual(lst["load"][0]["name"], profiles.SAFE_NAME)
        self.assertTrue(lst["load"][0]["builtin"] and lst["load"][0]["default"])
        self.assertEqual(lst["load"][0]["summary"]["text"], "256K · nvfp4 · spec 7")
        self.assertIn("vram_gb", lst["load"][0]["summary"])
        for req in ({"action": "delete", "name": profiles.SAFE_NAME},
                    {"action": "rename", "name": profiles.SAFE_NAME, "new_name": "x"},
                    {"action": "save", "name": profiles.SAFE_NAME, "values": {}}):
            with self.assertRaises(ValueError):
                profiles.change(req)

    def test_a_profile_saved_with_the_removed_drafting_floor_is_read_without_it(self):
        old = {**FAST, "engine.spec-min-p": 0.5}
        path = profiles.path()
        path.write_text(json.dumps({"load": {"Vecchio": {"values": old, "saved": "2026-01-01T00:00:00+00:00"}}}), encoding="utf-8")
        self.assertEqual(profiles.get_load("Vecchio"), FAST)
        listed = next(p for p in profiles.listing(ROOMY)["load"] if p["name"] == "Vecchio")
        self.assertEqual(listed["values"], FAST)
        self.assertEqual(profiles.export()["load"]["Vecchio"]["values"], FAST)
        profiles.change({"action": "import", "data": {"load": {"Importato": {"values": old}}}})   # an older export
        self.assertEqual(profiles.get_load("Importato"), FAST)
        self.assertEqual(profiles.check_load(old), FAST)

    def test_a_profile_saved_with_answer_room_as_a_switch_is_read_with_the_number_it_means(self):
        path = profiles.path()
        path.write_text(json.dumps({"load": {"Spento": {"values": {**FAST, "server.answer-room": False}}, "Acceso": {"values": {**FAST, "server.answer-room": True}},
                                              "Numero": {"values": {**FAST, "server.answer-room": 512}}}}), encoding="utf-8")
        self.assertEqual(profiles.get_load("Spento")["server.answer-room"], 0)
        self.assertEqual(profiles.get_load("Acceso")["server.answer-room"], "auto")
        self.assertEqual(profiles.get_load("Numero")["server.answer-room"], 512)

    def test_a_profile_keeps_the_voice_functions_and_using_it_writes_them_back(self):
        from serve import voice_settings
        voice_settings.select("tts", "kokoro")
        voice_settings.set_placement("tts", "cuda:1", "vram")
        voice_settings.set_enabled("tts", True)
        voice_settings.set_enabled("stt", False)
        profiles.change({"action": "save", "kind": "load", "name": "Con voce", "values": FAST})
        saved = profiles._read()["load"]["Con voce"]["voice"]
        self.assertEqual(saved["tts"], {"on": True, "model": "kokoro", "device": "cuda:1", "memory": "vram"})
        self.assertIs(saved["stt"]["on"], False)
        listed = next(p for p in profiles.listing(ROOMY)["load"] if p["name"] == "Con voce")
        self.assertEqual((listed["voice"]["tts"]["device"], listed["summary"]["voice"]), ("cuda:1", ["tts"]))
        profiles.change({"action": "save", "kind": "load", "name": "Senza voce", "values": FAST, "voice": None})
        self.assertNotIn("voice", profiles._read()["load"]["Senza voce"])
        voice_settings.set_enabled("tts", False)
        voice_settings.set_enabled("stt", True)
        voice_settings.set_placement("tts", "auto", "vram")
        self.assertEqual(profiles.change({"action": "use", "name": "Senza voce"}), {"ok": True, "voice": False})
        self.assertIs(voice_settings.enabled("tts"), False)                      # a profile without voice leaves the settings alone
        self.assertEqual(profiles.change({"action": "use", "name": "Con voce"}), {"ok": True, "voice": True})
        self.assertEqual((voice_settings.enabled("tts"), voice_settings.enabled("stt"), voice_settings.placement("tts")),
                         (True, False, {"device": "cuda:1", "memory": "vram"}))

    def test_a_profile_keeps_when_the_avatar_loads_and_using_it_restores_that(self):
        from serve import voice_settings
        voice_settings.set_load_mode("avatar", "at_load")
        profiles.change({"action": "save", "kind": "load", "name": "Subito", "values": FAST})
        self.assertEqual(profiles._read()["load"]["Subito"]["voice"]["avatar"]["load"], "at_load")
        voice_settings.set_load_mode("avatar", "on_request")
        profiles.change({"action": "use", "name": "Subito"})
        self.assertEqual(voice_settings.load_mode("avatar"), "at_load")
        profiles.change({"action": "save", "kind": "load", "name": "Cat", "values": FAST, "voice": {"avatar": {"load": "on_request"}}})
        profiles.change({"action": "use", "name": "Cat"})
        self.assertEqual(voice_settings.load_mode("avatar"), "on_request")
        for bad in ({"avatar": {"load": "later"}}, {"stt": {"load": "on_request"}}):
            with self.assertRaises(ValueError):
                profiles.change({"action": "save", "kind": "load", "name": "X", "values": FAST, "voice": bad})
        old = {"load": {"Vecchio": {"values": FAST, "voice": {"avatar": {"on": True, "model": "musetalk-v15", "device": "auto", "memory": "vram"}}}}}
        profiles._write(old, "load")
        voice_settings.set_load_mode("avatar", "at_load")
        profiles.change({"action": "use", "name": "Vecchio"})
        self.assertEqual(voice_settings.load_mode("avatar"), "at_load")                  # a profile saved before the choice existed leaves it

    def test_a_voice_function_of_a_profile_is_checked_when_saved_and_dropped_when_imported(self):
        for bad in ({"tts": {"model": "whisper-small"}}, {"nope": {"on": True}}, {"tts": {"on": "yes"}}, {"tts": {"device": "cpu", "memory": "vram"}}):
            with self.assertRaises(ValueError):
                profiles.change({"action": "save", "kind": "load", "name": "X", "values": FAST, "voice": bad})
        profiles.change({"action": "import", "data": {"load": {"Importato": {"values": FAST, "voice": {"tts": {"model": "whisper-small"}}}}}})
        self.assertNotIn("voice", profiles._read()["load"]["Importato"])

    def test_save_rename_default_delete(self):
        profiles.change({"action": "save", "kind": "load", "name": "Veloce", "values": FAST})
        self.assertEqual(profiles.get_load("Veloce"), FAST)
        profiles.change({"action": "default", "name": "Veloce"})
        self.assertEqual(profiles.default_name(), "Veloce")
        profiles.change({"action": "rename", "name": "Veloce", "new_name": "Rapido"})
        self.assertEqual(profiles.default_name(), "Rapido")               # the default follows the rename
        self.assertIsNone(profiles.get_load("Veloce"))
        profiles.change({"action": "delete", "name": "Rapido"})
        self.assertEqual(profiles.default_name(), profiles.SAFE_NAME)     # back to the built-in
        self.assertTrue(profiles.path().is_file())

    def test_bad_values_are_refused(self):
        for values in ({"engine.kv": "fp8"}, {"server.model": "x"}, {"server.port": 0}, "nope"):
            with self.assertRaises(ValueError, msg=values):
                profiles.change({"action": "save", "name": "x", "values": values})
        with self.assertRaises(ValueError):
            profiles.change({"action": "save", "name": " ", "values": {}})
        with self.assertRaises(ValueError):
            profiles.change({"action": "explode"})

    def test_inference_presets_and_summary(self):
        s = {"temperature": "0.7", "effort": "medium", "max_tokens": "4096", "policy": "compact", "format": "json_schema",
             "schema": '{"type":"object"}', "unknown": 1}
        profiles.change({"action": "save", "kind": "inference", "name": "Preciso", "settings": s})
        p = profiles.listing()["inference"][0]
        self.assertNotIn("unknown", p["settings"])
        self.assertEqual(p["summary"], "temp 0.7 · reasoning medium · max 4K · compact · JSON schema")

    def test_the_end_of_turn_bias_is_kept_when_it_is_valid(self):
        profiles.change({"action": "save", "kind": "inference", "name": "Insiste", "settings": {"end_turn_bias": -1.5}})
        self.assertEqual(profiles.listing()["inference"][0]["settings"]["end_turn_bias"], -1.5)
        profiles.change({"action": "save", "kind": "inference", "name": "Vuoto", "settings": {"end_turn_bias": ""}})
        for bad in (3, -50, True, "low"):
            with self.assertRaises(ValueError, msg=bad):
                profiles.change({"action": "save", "kind": "inference", "name": "x", "settings": {"end_turn_bias": bad}})

    def test_the_steps_of_an_answer_are_kept_in_a_preset_when_they_are_valid(self):
        for good in (-1, 25, "-1", "40", ""):
            profiles.change({"action": "save", "kind": "inference", "name": "Passi", "settings": {"max_turns": good, "end_turn_bias": "-2.5"}})
            kept = profiles.listing()["inference"][0]["settings"]
            self.assertEqual(kept["max_turns"], good)
            self.assertEqual(kept["end_turn_bias"], -2.5)                      # as typed in the page, kept as a number
        for bad in (0, -2, 1.5, True, "0", "x", "1.5"):
            with self.assertRaises(ValueError, msg=bad):
                profiles.change({"action": "save", "kind": "inference", "name": "x", "settings": {"max_turns": bad}})

    def test_export_import(self):
        profiles.change({"action": "save", "name": "Veloce", "values": FAST})
        data = profiles.export()
        self.assertNotIn("inference", data)
        profiles.change({"action": "delete", "name": "Veloce"})
        profiles.change({"action": "import", "data": json.loads(json.dumps(data))})
        self.assertEqual(profiles.get_load("Veloce"), FAST)

    def test_the_inference_presets_are_their_own_file_and_copying_it_moves_them(self):
        profiles.change({"action": "save", "kind": "inference", "name": "P", "settings": {"temperature": "1"}})
        profiles.change({"action": "save", "name": "Veloce", "values": FAST})
        self.assertEqual(json.loads(profiles.presets_path().read_text(encoding="utf-8"))["presets"]["P"]["settings"], {"temperature": "1"})
        self.assertNotIn("inference", json.loads(profiles.path().read_text(encoding="utf-8")))
        copy = profiles.presets_path().read_text(encoding="utf-8")
        profiles.change({"action": "delete", "kind": "inference", "name": "P"})
        self.assertEqual(profiles.listing()["inference"], [])
        profiles.presets_path().write_text(copy, encoding="utf-8")           # a file copied in by hand
        self.assertEqual([p["name"] for p in profiles.listing()["inference"]], ["P"])

    def test_apply_writes_the_config_and_keeps_a_backup(self):
        cfg = os.path.join(self.dir.name, "tadamoo_config.json")
        original = cfgv2.v2({"server": {"model": "m.basalt", "port": 7232}, "engine": {"kv": "fp16", "resident-experts": True}})
        Path(cfg).write_text(json.dumps(original), encoding="utf-8")
        profiles.change({"action": "save", "name": "Veloce", "values": FAST})
        profiles.apply("Veloce", cfg)
        new = json.loads(Path(cfg).read_text(encoding="utf-8"))
        self.assertEqual(new["server"]["port"], 7300)
        self.assertEqual(new["models"][0]["model"], "m.basalt")
        self.assertEqual((new["engine"]["kv"], new["engine"]["max-context"]), ("int8", 65536))
        self.assertNotIn("resident-experts", new["engine"])              # the profile's own value: the default
        self.assertEqual(json.loads(Path(cfg + ".bak").read_text(encoding="utf-8")), original)
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err, \
                mock.patch.object(loader, "system_now", return_value=dict(ROOMY)):   # Valori sicuri follow the PC
            self.assertEqual(profiles.main(["apply", "Nessuno", "--config", cfg]), 1)
            self.assertIn("Valori sicuri", err.getvalue())
            self.assertEqual(profiles.main(["apply", profiles.SAFE_NAME, "--config", cfg]), 0)
        self.assertEqual(json.loads(out.getvalue())["values"]["engine.kv"], "nvfp4")
        self.assertEqual(json.loads(Path(cfg).read_text(encoding="utf-8"))["engine"]["max-context"], 262144)


class OverHttp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"TADAMOO_CACHE": self.dir.name, "TADAMOO_DATA": self.dir.name})
        self.env.start()
        tok = ByteTokenizer()
        self.svc = Service(MockEngine(tok, "ok"), tok, ChatTemplate.from_file(ROOT / "serve/chat_template.jinja"))
        self.system = mock.patch.object(loader, "system_now", return_value=dict(ROOMY))
        self.system.start()
        self.httpd = serve(self.svc, port=0)
        self.port = self.httpd.server_address[1]

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.system.stop()
        self.env.stop()
        self.dir.cleanup()

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            c.request(method, path, body=None if body is None else json.dumps(body).encode(), headers=headers or {})
            r = c.getresponse()
            return r.status, json.loads(r.read() or b"null")
        finally:
            c.close()

    def test_list_change_export(self):
        code, body = self.req("GET", "/api/profiles")
        self.assertEqual((code, body["default"]), (200, profiles.SAFE_NAME))
        json_ = {"Content-Type": "application/json"}
        self.assertEqual(self.req("POST", "/api/profiles", {"action": "save", "name": "A", "values": FAST}, json_)[0], 200)
        self.assertEqual(self.req("POST", "/api/profiles", {"action": "delete", "name": profiles.SAFE_NAME}, json_)[0], 400)
        with mock.patch("serve.settings.is_loopback", return_value=False):
            self.assertEqual(self.req("POST", "/api/profiles", {"action": "save", "name": "B", "values": {}}, json_)[0], 200)
        code, data = self.req("GET", "/api/profiles/export")
        self.assertEqual(code, 200)
        self.assertIn("A", data["load"])
        self.assertNotIn("inference", data)


if __name__ == "__main__":
    unittest.main()
