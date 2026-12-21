"""The settings of each speech engine (Settings > Voice/Avatar > Reading voices): the list of what can be set, the values kept in voice.json (only what
differs from the defaults, validated with the same list the voice service reads), and the routes that carry them. No server is started."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from serve import voice_settings as vs

ROOT = Path(__file__).resolve().parents[2]
HANDLER = (ROOT / "serve" / "handler.py").read_text(encoding="utf-8")


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patch = mock.patch.dict(os.environ, {"TADAMOO_DATA": self.tmp.name + "/data", "TADAMOO_CACHE": self.tmp.name + "/cache"})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def entry(self, engine):
        return next(e for e in vs.speech_params()["engines"] if e["id"] == engine)

    def test_every_engine_comes_with_its_settings_defaults_and_the_values_in_use(self):
        ids = [e["id"] for e in vs.speech_params()["engines"]]
        self.assertEqual(ids, ["kokoro", "piper", "xtts", "qwen3tts", "orpheus", "dia", "zonos3", "zonos3full"])
        x = self.entry("xtts")
        self.assertEqual(x["values"], x["defaults"])
        self.assertEqual({s["id"] for s in x["specs"]} & {"split", "split_chars", "temperature", "gpt_cond_len"}, {"split", "split_chars", "temperature", "gpt_cond_len"})

    def test_a_saved_value_is_kept_and_only_what_differs_from_the_default(self):
        out = vs.set_speech_params({"engine": "xtts", "values": {**self.entry("xtts")["defaults"], "temperature": 0.9, "top_k": 50}})
        self.assertEqual(out["values"]["temperature"], 0.9)
        self.assertEqual(vs._read()["speech"], {"xtts": {"temperature": 0.9}})
        self.assertEqual(self.entry("xtts")["values"]["temperature"], 0.9)
        self.assertEqual(self.entry("dia")["values"], self.entry("dia")["defaults"])               # another engine is not touched

    def test_the_defaults_again_remove_the_engine_from_the_file(self):
        vs.set_speech_params({"engine": "dia", "values": {"temperature": 1.2}})
        self.assertIn("dia", vs._read()["speech"])
        vs.set_speech_params({"engine": "dia", "values": self.entry("dia")["defaults"]})
        self.assertNotIn("dia", vs._read()["speech"])

    def test_a_bad_request_is_refused_and_nothing_is_written(self):
        for bad in ({}, {"engine": "xtts"}, {"engine": "nope", "values": {}}, {"engine": "xtts", "values": {"temperature": 9}},
                    {"engine": "xtts", "values": {"nope": 1}}, {"engine": "xtts", "values": {"split": "yes"}}, {"engine": "xtts", "values": [], "x": 1}, "xtts"):
            with self.assertRaises(vs.VoiceSettingsError, msg=str(bad)):
                vs.set_speech_params(bad)
        self.assertNotIn("speech", vs._read())

    def test_what_the_server_keeps_is_what_the_voice_service_reads(self):
        import sys
        sys.path.insert(0, str(ROOT / "voice"))
        try:
            from voice import settings_bridge as sb
        finally:
            sys.path.pop(0)
        vs.set_speech_params({"engine": "orpheus", "values": {"temperature": 0.8, "max_new_tokens": 2000}})
        self.assertEqual(sb.speech_params.clean_all(vs._read()["speech"]), {"orpheus": {"temperature": 0.8, "max_new_tokens": 2000}})


class RoutesTest(unittest.TestCase):
    def test_the_routes_are_in_the_handler_for_reading_and_for_writing(self):
        self.assertEqual(HANDLER.count('"/api/voice/speech-params"'), 3)
        self.assertIn("voice_settings.speech_params()", HANDLER)
        self.assertIn("voice_settings.set_speech_params", HANDLER)


if __name__ == "__main__":
    unittest.main()
