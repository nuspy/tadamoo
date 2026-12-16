"""Settings > Voice > Phone calls: what a call changes of the Voice's settings (voice.json `calls`): each part starts as the Voice's own, is stored checked, and reaches
the voice service as the Config's own field names laid over the Voice's for the call. No server is started."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import voice  # noqa: F401  (puts voice/ on sys.path so that `callbridge` imports by that name)
from serve import voice_calls as vc, voice_settings as vs

HANDLER = (Path(__file__).resolve().parent.parent / "handler.py").read_text(encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        patch = mock.patch.dict(os.environ, {"TADAMOO_DATA": str(self.root / "data"), "TADAMOO_CACHE": str(self.root / "cache")})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def config(self):
        from voice import settings_bridge
        from callbridge.config import Config
        cfg = Config()
        settings_bridge.apply(cfg, settings_bridge.load(self.root / "data" / "voice.json"))
        return cfg


class CallsSettingsTest(Base):
    def test_a_call_starts_as_the_voice_with_nothing_chosen(self):
        out = vc.calls()
        self.assertEqual(out["brain"], {"mode": "", "effort": "", "tools": []})
        self.assertEqual(out["voice"], {"engine": "", "name": ""})
        self.assertEqual((out["duplex"], out["closing_seconds"]), ("", 10))
        self.assertTrue(out["interruptions"]["same"] and out["language"]["same"])
        self.assertEqual(out["interruptions"]["duck_level"], vs.interruptions()["duck_level"])
        self.assertEqual(vc.overrides(), {})
        cfg = self.config()
        self.assertEqual((cfg.call_overrides, cfg.call_voice, cfg.call_duplex, cfg.call_closing_s), ({}, "", "", 10))

    def test_the_brain_voice_duplex_and_closing_time_are_stored_and_reach_the_service(self):
        vc.set_calls({"brain": {"mode": "harness", "effort": "high"}, "voice": {"engine": "kokoro", "name": "if_sara"}, "duplex": "half", "closing_seconds": 15})
        out = vc.calls()
        self.assertEqual((out["brain"], out["voice"], out["duplex"], out["closing_seconds"]),
                         ({"mode": "harness", "effort": "high", "tools": []}, {"engine": "kokoro", "name": "if_sara"}, "half", 15))
        cfg = self.config()
        self.assertEqual(cfg.call_overrides, {"brain_mode": "harness", "brain_effort": "high"})
        self.assertEqual((cfg.call_voice, cfg.call_voice_engine, cfg.call_duplex, cfg.call_closing_s), ("if_sara", "kokoro", "half", 15))
        vc.set_calls({"brain": {"effort": ""}})                                    # back to the Voice's own effort, the mode stays
        self.assertEqual(vc.calls()["brain"], {"mode": "harness", "effort": "", "tools": []})
        vc.set_calls({"brain": None, "voice": None})
        self.assertEqual((vc.calls()["brain"], vc.calls()["voice"]), ({"mode": "", "effort": "", "tools": []}, {"engine": "", "name": ""}))

    def test_the_read_only_tools_of_the_calls_are_stored_checked_and_reach_the_service(self):
        vc.set_calls({"brain": {"tools": ["calendar", "calendar"]}})
        self.assertEqual(vc.calls()["brain"]["tools"], ["calendar"])
        self.assertEqual(vc.overrides(), {"brain_tools": ("calendar",)})
        self.assertEqual(self.config().call_overrides, {"brain_tools": ("calendar",)})
        for bad in ({"brain": {"tools": ["calendar", "shell"]}}, {"brain": {"tools": "calendar"}}):
            with self.assertRaises(vs.VoiceSettingsError):
                vc.set_calls(bad)
        vc.set_calls({"brain": {"tools": []}})                                       # none: back to talking only
        self.assertEqual((vc.calls()["brain"]["tools"], vc.overrides()), ([], {}))

    def test_speaking_over_the_call_starts_from_the_avatars_and_keeps_its_own_after_that(self):
        vs.set_interruptions({"duck_level": 0.5})
        vc.set_calls({"interruptions": {"enabled": False}})
        mine = vc.calls()["interruptions"]
        self.assertFalse(mine["same"])
        self.assertEqual((mine["enabled"], mine["duck_level"]), (False, 0.5))          # the rest begins as the avatar's was
        vs.set_interruptions({"duck_level": 0.2})                                      # the avatar changes later: the call keeps what it had
        self.assertEqual(vc.calls()["interruptions"]["duck_level"], 0.5)
        cfg = self.config()
        self.assertEqual((cfg.call_overrides["interruptions_enabled"], cfg.call_overrides["interruption_duck_level"]), (False, 0.5))
        vc.set_calls({"interruptions": None})
        self.assertTrue(vc.calls()["interruptions"]["same"] and vc.calls()["interruptions"]["duck_level"] == 0.2)
        self.assertNotIn("interruptions_enabled", self.config().call_overrides)

    def test_the_language_of_a_call_has_its_own_voices(self):
        vs.set_language({"follow": True, "enabled": ["it", "en", "hu"], "voices": {"it": "if_sara"}})
        vc.set_calls({"language": {"voices": {"hu": "hu_voice"}, "follow": False}})
        mine = vc.calls()["language"]
        self.assertFalse(mine["same"])
        self.assertEqual((mine["follow"], mine["voices"], mine["enabled"]), (False, {"hu": "hu_voice"}, ["it", "en", "hu"]))
        self.assertEqual(vs.language()["voices"], {"it": "if_sara"})                    # the avatar's own are untouched
        cfg = self.config()
        self.assertEqual((cfg.call_overrides["language_follow"], cfg.call_overrides["language_voices"]), (False, {"hu": "hu_voice"}))

    def test_a_call_is_laid_over_the_voice_without_touching_it(self):
        from callbridge.call_settings import call_config, call_voice
        vs.set_brain({"mode": "direct"})
        vc.set_calls({"brain": {"mode": "harness"}, "voice": {"name": "if_sara"}})
        cfg = self.config()
        call = call_config(cfg)
        self.assertEqual((cfg.brain_mode, call.brain_mode), ("direct", "harness"))
        self.assertEqual((call_voice(cfg, "persona_voice"), call_voice(self._no_voice(), "persona_voice")), ("if_sara", "persona_voice"))

    def _no_voice(self):
        from callbridge.config import Config
        return Config()

    def test_a_bad_request_changes_nothing(self):
        vc.set_calls({"duplex": "half"})
        for bad in ({"duplex": "both"}, {"brain": {"mode": "magic"}}, {"brain": {"effort": "extreme"}}, {"brain": {"other": 1}}, {"voice": {"engine": "Bad Engine"}},
                    {"voice": {"name": "x;y"}}, {"closing_seconds": 2}, {"closing_seconds": 61}, {"closing_seconds": "10"}, {"closing_seconds": True},
                    {"interruptions": {"duck_level": 5}}, {"interruptions": {"nope": 1}}, {"language": {"enabled": ["xx"]}}, {"unknown": 1}, "x", []):
            with self.assertRaises(vs.VoiceSettingsError, msg=str(bad)):
                vc.set_calls(bad)
        self.assertEqual((vc.calls()["duplex"], vc.calls()["closing_seconds"]), ("half", 10))

    def test_a_damaged_file_reads_as_the_voices_own(self):
        data = vs._read(strict=True)
        data["calls"] = {"brain": {"mode": "magic", "effort": 5}, "voice": {"engine": "Bad Engine", "name": "x;y"}, "duplex": "both", "closing_seconds": 500,
                         "interruptions": {"duck_level": 9, "enabled": False}, "language": "nope"}
        vs._write(data)
        out = vc.calls()
        self.assertEqual((out["brain"], out["voice"], out["duplex"], out["closing_seconds"]), ({"mode": "", "effort": "", "tools": []}, {"engine": "", "name": ""}, "", 10))
        self.assertFalse(out["interruptions"]["same"])
        self.assertEqual((out["interruptions"]["enabled"], out["interruptions"]["duck_level"]), (False, vs.INTERRUPTIONS_DEFAULT["duck_level"]))
        self.assertTrue(out["language"]["same"])

    def test_the_cloud_voice_and_listening_are_chosen_and_reach_the_service(self):
        out = vc.calls()
        self.assertEqual((out["cloud"], out["listen"]), ({"tts": "", "stt": ""}, ""))
        vc.set_calls({"cloud": {"tts": "qwen-tts-1"}, "listen": "cloud", "voice": {"engine": "cloud", "name": "longanlingxin"}})
        vc.set_calls({"cloud": {"stt": "qwen-stt-1"}})                                    # the other one stays
        self.assertEqual(vc.calls()["cloud"], {"tts": "qwen-tts-1", "stt": "qwen-stt-1"})
        cfg = self.config()
        self.assertEqual((cfg.cloud_tts_provider, cfg.cloud_stt_provider, cfg.call_voice_engine, cfg.call_voice), ("qwen-tts-1", "qwen-stt-1", "cloud", "longanlingxin"))
        self.assertIs(cfg.call_overrides.get("stt_cloud"), True)
        from callbridge.call_settings import call_config
        self.assertIs(call_config(cfg).stt_cloud, True)
        self.assertFalse(cfg.stt_cloud)                                                      # only the calls listen to the cloud
        vc.set_calls({"listen": "local"})
        self.assertNotIn("stt_cloud", self.config().call_overrides)

    def test_a_bad_cloud_choice_changes_nothing(self):
        vc.set_calls({"cloud": {"tts": "p1"}, "listen": "cloud"})
        for bad in ({"cloud": {"tts": "x y"}}, {"cloud": {"other": "a"}}, {"cloud": {"tts": 5}}, {"cloud": "p1"}, {"listen": "both"}, {"listen": True}):
            with self.assertRaises(vs.VoiceSettingsError, msg=str(bad)):
                vc.set_calls(bad)
        self.assertEqual((vc.calls()["cloud"]["tts"], vc.calls()["listen"]), ("p1", "cloud"))

    def test_the_providers_offered_are_the_speech_ones_and_never_show_a_key(self):
        class Registry:
            def load(self):
                return {"providers": [{"id": "c1", "type": "qwen", "name": "Chat", "api_key": "sk-1"},
                                      {"id": "t1", "type": "qwen_tts", "name": "Qwen voice", "api_key": "sk-secret"},
                                      {"id": "s1", "type": "openai_stt", "name": "Listener", "api_key": ""},
                                      {"id": "r1", "type": "qwen_realtime", "name": "Realtime", "api_key": "sk-3"}]}
        with mock.patch("tadamoo.llm.store.SecureRegistry", Registry):
            found = vc.speech_providers()
        self.assertEqual(found, [{"id": "t1", "name": "Qwen voice", "role": "tts", "ready": True}, {"id": "s1", "name": "Listener", "role": "stt", "ready": False}])
        self.assertNotIn("sk-secret", str(found))

    def test_the_routes_are_in_the_handler(self):
        for needle in ('"/api/voice/calls"', "voice_calls.calls()", "voice_calls.set_calls"):
            self.assertIn(needle, HANDLER)


if __name__ == "__main__":
    unittest.main()


class CallsPersonaAndFirstSpeakerTest(Base):
    def test_a_call_speaks_as_the_voice_chat_personality_and_the_assistant_greets_first_until_chosen_otherwise(self):
        out = vc.calls()
        self.assertEqual((out["persona"], out["speak_first"]), ("@chat", "agent"))
        self.assertEqual(out["default_persona"], {"name": "", "engine": "", "voice": ""})
        cfg = self.config()
        self.assertEqual((cfg.call_persona, cfg.call_speak_first, cfg.call_default_persona), ("@chat", "agent", {"name": "", "engine": "", "voice": ""}))

    def test_the_personality_and_who_speaks_first_are_stored_checked_and_reach_the_service(self):
        vc.set_calls({"persona": "shan", "speak_first": "callee"})
        out = vc.calls()
        self.assertEqual((out["persona"], out["speak_first"]), ("shan", "callee"))
        cfg = self.config()
        self.assertEqual((cfg.call_persona, cfg.call_speak_first), ("shan", "callee"))
        vc.set_calls({"persona": "@chat", "speak_first": "agent"})
        self.assertEqual((vc.calls()["persona"], vc.calls()["speak_first"]), ("@chat", "agent"))

    def test_the_default_personality_of_calls_has_a_name_an_engine_and_a_voice(self):
        vc.set_calls({"persona": "@default", "default_persona": {"name": "Shan", "engine": "xtts", "voice": "Shan clone"}})
        self.assertEqual((vc.calls()["persona"], vc.calls()["default_persona"]), ("@default", {"name": "Shan", "engine": "xtts", "voice": "Shan clone"}))
        cfg = self.config()
        self.assertEqual((cfg.call_persona, cfg.call_default_persona), ("@default", {"name": "Shan", "engine": "xtts", "voice": "Shan clone"}))
        vc.set_calls({"default_persona": {"voice": "Altra"}})                       # a part changes, the others stay
        self.assertEqual(vc.calls()["default_persona"], {"name": "Shan", "engine": "xtts", "voice": "Altra"})

    def test_a_bad_personality_or_first_speaker_is_refused(self):
        for bad in ({"persona": "Not A Slug"}, {"persona": 3}, {"persona": ""}, {"speak_first": "both"}, {"default_persona": {"name": "x" * 61}},
                    {"default_persona": {"engine": "Bad Engine"}}, {"default_persona": {"colour": "red"}}):
            with self.assertRaises(vs.VoiceSettingsError):
                vc.set_calls(bad)
