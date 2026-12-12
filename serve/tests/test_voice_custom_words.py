"""The person's own words for the speech recognition (Settings > Voice/Avatar > Voice): the list in voice.json (validated, the same rule as the voice
service), the routes that carry it, what the service makes of it (whisper's initial prompt on every transcription, as Handy does), and the card
(every string in both languages, nothing the server says goes into HTML, targets are 44px). No server is started."""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from serve import voice_settings as vs

WEB = Path(__file__).resolve().parent.parent / "web"
ROOT = Path(__file__).resolve().parents[2]
HTML = (WEB / "index.html").read_text(encoding="utf-8")
JS = (WEB / "voicewords.js").read_text(encoding="utf-8")
CSS = (WEB / "voicewords.css").read_text(encoding="utf-8")
TAB = (WEB / "voicetab.js").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")
HANDLER = (WEB.parent / "handler.py").read_text(encoding="utf-8")


def _voice_modules():
    sys.path.insert(0, str(ROOT / "voice"))
    try:
        from voice import settings_bridge as sb
        from callbridge.config import Config
        from callbridge.engines import stt_shared, whisper_stt
    finally:
        sys.path.pop(0)
    return sb, Config, stt_shared, whisper_stt


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        patch = mock.patch.dict(os.environ, {"TADAMOO_DATA": str(self.root / "data"), "TADAMOO_CACHE": str(self.root / "cache")})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def stored(self):
        return json.loads((self.root / "data" / "voice.json").read_text(encoding="utf-8"))


class SettingsTest(Base):
    def test_no_words_at_first_and_the_list_replaces_the_stored_one(self):
        self.assertEqual(vs.custom_words(), {"words": []})
        self.assertEqual(vs.set_custom_words({"words": ["Shan", " TaDaMoo ", "Shan", "Nemo<tron>"]}), {"words": ["Shan", "TaDaMoo", "Nemotron"]})
        self.assertEqual(self.stored()["custom_words"], ["Shan", "TaDaMoo", "Nemotron"])
        self.assertEqual(vs.set_custom_words({"words": ["Andrea"]}), {"words": ["Andrea"]})
        self.assertEqual(vs.set_custom_words({"words": []}), {"words": []})

    def test_every_bad_value_is_refused_and_nothing_is_written(self):
        bad = [{"words": ["two words"]}, {"words": [""]}, {"words": ["  "]}, {"words": ["x" * 51]}, {"words": [5]}, {"words": [None]},
               {"words": ["a\tb"]}, {"words": ["&&"]}, {"words": "Shan"}, {"words": None}, {}, {"words": [], "other": 1}, [], "x", None]
        for req in bad:
            with self.assertRaises(vs.VoiceSettingsError, msg=str(req)):
                vs.set_custom_words(req)
        self.assertFalse((self.root / "data" / "voice.json").exists())

    def test_a_bad_value_in_the_file_is_left_out(self):
        (self.root / "data").mkdir(parents=True, exist_ok=True)
        (self.root / "data" / "voice.json").write_text(json.dumps({"custom_words": ["Shan", "two words", 3, "Shan", "x" * 60]}), encoding="utf-8")
        self.assertEqual(vs.custom_words(), {"words": ["Shan"]})
        (self.root / "data" / "voice.json").write_text(json.dumps({"custom_words": "Shan"}), encoding="utf-8")
        self.assertEqual(vs.custom_words(), {"words": []})

    def test_the_service_reads_what_is_written_with_the_same_rule(self):
        sb, Config, _stt, _w = _voice_modules()
        self.assertEqual(vs.CUSTOM_WORD_MAX, sb.CUSTOM_WORD_MAX)
        for sample in (["Shan"], ["two words"], ["x" * 50], ["x" * 51], ["Nemo&tron"], ["", "a"], ["a\nb"], "Shan", None, [3, "b"], ["dup", "dup"]):
            server = [w for w in (vs.clean_custom_word(v) for v in (sample if isinstance(sample, list) else [])) if w]
            self.assertEqual(list(sb.custom_words(sample)), list(dict.fromkeys(server)), sample)        # one rule on both sides
        vs.set_custom_words({"words": ["Shan", "TaDaMoo"]})
        s = sb.load(self.root / "data" / "voice.json")
        self.assertEqual(s.custom_words, ("Shan", "TaDaMoo"))
        c = Config()
        self.assertEqual(c.stt_custom_words, ())
        sb.apply(c, s)
        self.assertEqual(c.stt_custom_words, ("Shan", "TaDaMoo"))

    def test_the_routes_are_behind_the_loopback_check_like_the_others(self):
        self.assertEqual(HANDLER.count('"/api/voice/custom-words"'), 3)
        self.assertIn('"/api/voice/custom-words": voice_settings.set_custom_words', HANDLER)


class TranscriptionTest(unittest.TestCase):
    def test_every_request_to_the_stt_process_carries_the_words_read_at_that_moment(self):
        _sb, Config, stt_shared, _w = _voice_modules()
        cfg = Config()
        engine = stt_shared.SharedSttEngine(cfg)
        sent = []
        engine._allinea_locked = lambda: None
        engine._request_locked = lambda header, data: sent.append(header) or {"ok": True, "text": "ciao", "ms": 1}
        engine.transcribe(np.zeros(160, dtype=np.float32), "it")
        cfg.stt_custom_words = ("Shan", "TaDaMoo")
        engine.transcribe_detailed(np.zeros(160, dtype=np.float32), "it")
        self.assertEqual([h["prompt"] for h in sent], ["", "Shan, TaDaMoo"])

    def test_whisper_gets_the_words_as_its_initial_prompt(self):
        _sb, _c, _s, whisper_stt = _voice_modules()
        engine = whisper_stt.WhisperSttEngine("small", "cpu", "shared", single_thread=False)
        seen = []

        class Model:
            is_multilingual = True

            def transcribe(self, pcm, **kw):
                seen.append(kw.get("initial_prompt", "absent"))
                return {"text": " ciao Shan", "segments": []}

        engine._model, engine._loaded_on, engine._loaded_half = Model(), "cpu", False
        engine.transcribe(np.zeros(160, dtype=np.float32), "it", prompt="Shan, TaDaMoo")
        engine.transcribe(np.zeros(160, dtype=np.float32), "it")
        self.assertEqual(seen, ["Shan, TaDaMoo", "absent"])        # no words: the call is the one it was before

    def test_the_helper_passes_the_prompt_on(self):
        helper = (ROOT / "voice" / "callbridge" / "engines" / "dictation_stt_helper.py").read_text(encoding="utf-8")
        self.assertEqual(helper.count('prompt=req.get("prompt") or ""'), 2)


class PageTest(unittest.TestCase):
    def test_the_card_is_mounted_loaded_and_its_strings_are_in_both_languages(self):
        self.assertIn("window.VoiceWords.settingsCard(api)", TAB)
        self.assertIn('src="web/voicewords.js"', HTML)
        self.assertIn('href="web/voicewords.css"', HTML)
        keys = set(re.findall(r'T\("(cw\.[\w.]+)"', JS))
        self.assertGreater(len(keys), 10)
        for key in sorted(keys):
            self.assertEqual(I18N.count(f'"{key}":'), 2, key)

    def test_nothing_the_server_says_goes_into_html_and_targets_are_44px(self):
        self.assertNotIn("innerHTML", JS)
        self.assertNotIn("insertAdjacentHTML", JS)
        self.assertGreaterEqual(CSS.count("min-height: 44px"), 3)
