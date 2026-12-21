"""The engine a voice is cloned with (Settings > Voice/Avatar > Voice): the choice in voice.json (XTTS v2, Qwen3-TTS or ZONOS3-Mini, validated, the same list
as the voice service), the routes that carry it, how the voice service reads it, and the card (every string in both languages, nothing the server says goes
into HTML). No server is started."""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from serve import voice_settings as vs

WEB = Path(__file__).resolve().parent.parent / "web"
ROOT = Path(__file__).resolve().parents[2]
HTML = (WEB / "index.html").read_text(encoding="utf-8")
JS = (WEB / "voiceclone.js").read_text(encoding="utf-8")
CSS = (WEB / "voiceclone.css").read_text(encoding="utf-8")
TAB = (WEB / "voicetab.js").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")
HANDLER = (WEB.parent / "handler.py").read_text(encoding="utf-8")


def _voice_modules():
    sys.path.insert(0, str(ROOT / "voice"))
    try:
        from voice import settings_bridge as sb
        from callbridge.config import Config
        from callbridge.engines import catalog
    finally:
        sys.path.pop(0)
    return sb, Config, catalog


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patch = mock.patch.dict(os.environ, {"TADAMOO_DATA": self.tmp.name + "/data", "TADAMOO_CACHE": self.tmp.name + "/cache"})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_xtts_until_one_is_chosen_then_the_choice_is_kept_and_a_bad_one_is_refused_without_writing(self):
        self.assertEqual(vs.clone_engine(), {"engine": "xtts", "engines": ["xtts", "qwen3tts", "zonos3", "zonos3full"]})
        self.assertEqual(vs.set_clone_engine({"engine": "zonos3"})["engine"], "zonos3")
        for bad in ({"engine": "chatterbox"}, {"engine": "cosyvoice"}, {"engine": "dia"}, {"engine": ""}, {"engine": 1}, {}, {"engine": "xtts", "x": 1}, [], "xtts"):
            with self.assertRaises(vs.VoiceSettingsError, msg=str(bad)):
                vs.set_clone_engine(bad)
        self.assertEqual(vs.clone_engine()["engine"], "zonos3")
        stored = json.loads((Path(self.tmp.name) / "data" / "voice.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["clone_engine"], "zonos3")

    def test_a_stored_value_that_is_not_one_of_the_three_reads_as_xtts(self):
        (Path(self.tmp.name) / "data").mkdir(parents=True)
        (Path(self.tmp.name) / "data" / "voice.json").write_text(json.dumps({"clone_engine": "chatterbox"}), encoding="utf-8")
        self.assertEqual(vs.clone_engine()["engine"], "xtts")

    def test_the_voice_service_reads_the_same_list_and_puts_the_choice_on_its_config(self):
        sb, Config, catalog = _voice_modules()
        self.assertEqual(vs.CLONE_ENGINES, sb.CLONE_ENGINES)
        self.assertEqual(vs.CLONE_ENGINES, catalog.CLONE_ENGINES)
        data = Path(self.tmp.name) / "voice.json"
        self.assertEqual(sb.load(data).clone_engine, "xtts")
        for chosen, want in (("qwen3tts", "qwen3tts"), ("zonos3", "zonos3"), ("chatterbox", "xtts"), (7, "xtts")):
            data.write_text(json.dumps({"clone_engine": chosen}), encoding="utf-8")
            settings = sb.load(data)
            self.assertEqual(settings.clone_engine, want)
            self.assertEqual(sb.overrides(settings)["clone_engine"], want)
        cfg = Config()
        self.assertEqual(cfg.clone_engine, "xtts")
        self.assertEqual(catalog.clone_engine(cfg), "xtts")

    def test_a_voice_kept_as_a_sample_goes_to_the_chosen_engine_only_when_that_engine_reads_the_samples_folder(self):
        _sb, Config, catalog = _voice_modules()
        cfg = Config()
        for chosen, clone, sample in (("xtts", "xtts", "xtts"), ("qwen3tts", "qwen3tts", "qwen3tts"), ("zonos3", "zonos3", "xtts"),
                                      ("chatterbox", "xtts", "xtts"), ("", "xtts", "xtts")):
            cfg.clone_engine = chosen
            self.assertEqual((catalog.clone_engine(cfg), catalog.sample_engine(cfg)), (clone, sample), chosen)

    def test_the_two_engines_that_were_dropped_are_gone_from_the_catalog(self):
        _sb, _Config, catalog = _voice_modules()
        self.assertIsNone(catalog.spec("chatterbox"))
        self.assertIsNone(catalog.spec("cosyvoice"))
        self.assertEqual([s.id for s in catalog.SPECS if s.voices_from == "cloned"], ["xtts", "qwen3tts", "dia"])
        for gone in ("chatterbox_tts.py", "chatterbox_tts_helper.py", "cosyvoice_tts_helper.py"):
            self.assertFalse((ROOT / "voice" / "callbridge" / "engines" / gone).exists(), gone)

    def test_the_routes_are_served_from_this_pc(self):
        self.assertEqual(HANDLER.count('"/api/voice/clone-engine"'), 3)
        self.assertIn('"/api/voice/clone-engine": voice_settings.set_clone_engine', HANDLER)
        self.assertIn("voice_settings.clone_engine()", HANDLER)


class CardTest(unittest.TestCase):
    def test_the_page_loads_the_card_and_the_voice_tab_places_it(self):
        self.assertIn('src="web/voiceclone.js"', HTML)
        self.assertIn('href="web/voiceclone.css"', HTML)
        self.assertIn("window.VoiceClone.settingsCard(api)", TAB)

    def test_every_string_exists_in_both_languages(self):
        used = {k for k in re.findall(r'"(cl\.[a-z.0-9]+)"', JS) if not k.endswith(".")} | {f"cl.name.{e}" for e in vs.CLONE_ENGINES} | {f"cl.about.{e}" for e in vs.CLONE_ENGINES}
        self.assertIn("cl.title", used)
        for key in used:
            self.assertEqual(I18N.count(f'"{key}":'), 2, key)

    def test_nothing_the_server_says_goes_into_html_and_targets_are_44px(self):
        self.assertNotIn("innerHTML", JS)
        self.assertNotIn("insertAdjacentHTML", JS)
        self.assertIn("min-height: 44px", CSS)


if __name__ == "__main__":
    unittest.main()
