"""ZONOS3-Mini on TaDaMoo's side: its settings in voice.json (the same bounds the voice service applies), the studio's requests the Voice tab
may pass to the service, and the clip upload that is relayed unread. No server or voice service is started."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from serve import voice_proxy, voice_settings as vs, voice_zonos3

ROOT = Path(__file__).resolve().parents[2]
HANDLER = (ROOT / "serve" / "handler.py").read_text(encoding="utf-8")


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patch = mock.patch.dict(os.environ, {"TADAMOO_DATA": self.tmp.name + "/data", "TADAMOO_CACHE": self.tmp.name + "/cache"})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_defaults_then_a_change_is_kept_and_a_bad_value_is_refused_without_writing(self):
        self.assertEqual(vs.zonos3(), {"decoder": "light", "rate": 1.0, "speed": 1.15, "clone": "embedding"})
        self.assertEqual(vs.set_zonos3({"rate": 1.3, "decoder": "full"}), {"decoder": "full", "rate": 1.3, "speed": 1.15, "clone": "embedding"})
        self.assertEqual(vs.set_zonos3({"speed": 1.1, "clone": "reference"})["speed"], 1.1)
        for bad in ({"rate": 3}, {"speed": True}, {"decoder": "huge"}, {"clone": "x"}, {"other": 1}, [], "x"):
            with self.assertRaises(vs.VoiceSettingsError, msg=str(bad)):
                vs.set_zonos3(bad)
        self.assertEqual(vs.zonos3(), {"decoder": "full", "rate": 1.3, "speed": 1.1, "clone": "reference"})
        stored = json.loads((Path(self.tmp.name) / "data" / "voice.json").read_text(encoding="utf-8"))["zonos3"]
        self.assertEqual(stored, {"rate": 1.3, "decoder": "full", "speed": 1.1, "clone": "reference"})

    def test_the_voice_service_reads_them_with_the_same_bounds(self):
        sys.path.insert(0, str(ROOT / "voice"))
        try:
            from voice import settings_bridge as sb
        finally:
            sys.path.pop(0)
        self.assertEqual((vs.ZONOS3_DECODERS, vs.ZONOS3_CLONE, vs.ZONOS3_RATE, vs.ZONOS3_SPEED),
                         (sb.ZONOS3_DECODERS, sb.ZONOS3_CLONE, sb.ZONOS3_RATE, sb.ZONOS3_SPEED))
        d = sb.Zonos3()
        self.assertEqual(vs.ZONOS3_DEFAULT, {"decoder": d.decoder, "rate": d.rate, "speed": d.speed, "clone": d.clone})

    def test_the_routes_are_served_from_this_pc(self):
        self.assertEqual(HANDLER.count('"/api/voice/zonos3"'), 3)
        self.assertIn('"/api/voice/zonos3": voice_settings.set_zonos3', HANDLER)
        self.assertIn("voice_zonos3.post(self)", HANDLER)


class ProxyTest(unittest.TestCase):
    def check(self, method, path, body):
        return voice_proxy.ROUTES[(method, path)](body)

    def test_the_studio_requests_pass_with_their_bodies_checked(self):
        self.assertIsNone(self.check("GET", "/zonos3/studio", None))
        self.assertEqual(self.check("POST", "/zonos3/design", {"base": "Ginevra", "controls": {"deep": 2}, "lang": "it"})["controls"], {"deep": 2})
        self.assertEqual(self.check("POST", "/zonos3/preview", {"voice": "draft:" + "a" * 32, "text": "Ciao."})["style"], {})
        self.assertEqual(self.check("POST", "/zonos3/voices", {"draft": "draft:" + "a" * 32, "name": "Shan profonda"})["name"], "Shan profonda")
        self.assertEqual(self.check("POST", "/zonos3/voices/delete", {"name": "Shan profonda"}), {"name": "Shan profonda"})

    def test_bad_bodies_are_refused_before_anything_is_sent(self):
        bad = [("POST", "/zonos3/design", {"base": "../x"}), ("POST", "/zonos3/design", {"base": "A", "controls": {"x": True}}),
               ("POST", "/zonos3/design", {"base": "A", "extra": 1}), ("POST", "/zonos3/preview", {"voice": "A", "text": ""}),
               ("POST", "/zonos3/preview", {"voice": "A", "text": "x" * 401}), ("POST", "/zonos3/preview", {"voice": "draft:x", "text": "a"}),
               ("POST", "/zonos3/preview", {"voice": "A", "text": "a", "lang": "it it"}), ("POST", "/zonos3/voices", {"draft": "A", "name": "B"}),
               ("POST", "/zonos3/voices", {"draft": "draft:" + "a" * 32, "name": "_x"}), ("POST", "/zonos3/voices/delete", {"name": "a/b"}),
               ("GET", "/zonos3/studio", {"x": 1})]
        for method, path, body in bad:
            with self.assertRaises(voice_proxy.Refused, msg=str(body)):
                self.check(method, path, body)


class Handler:
    remote_listener = False

    def __init__(self, path, ip="127.0.0.1"):
        self.path, self.client_address, self.sent, self.discarded, self.relayed = path, (ip, 0), None, False, None

    def _discard_body(self):
        self.discarded = True

    def _json(self, status, body):
        self.sent = (status, body)


class UploadTest(unittest.TestCase):
    def test_the_clip_is_relayed_with_its_mode_and_language_and_nothing_else(self):
        seen = []
        with mock.patch.object(voice_zonos3.voice_avatar, "relay_upload", lambda h, cap, up: seen.append((cap, up))):
            voice_zonos3.post(Handler("/api/voice/zonos3/clone?mode=reference&lang=hu"))
            voice_zonos3.post(Handler("/api/voice/zonos3/clone"))
            for bad in ("?mode=x", "?lang=it%20x", "?other=1"):
                h = Handler("/api/voice/zonos3/clone" + bad)
                voice_zonos3.post(h)
                self.assertTrue(h.discarded and h.sent[0] == 400, bad)
            h = Handler("/api/voice/zonos3/clone", ip="192.168.1.5")
            voice_zonos3.post(h)
            self.assertEqual(h.sent[0], 403)
        self.assertEqual(seen, [(voice_zonos3.CLIP_MAX, "/zonos3/clone?mode=reference&lang=hu"), (voice_zonos3.CLIP_MAX, "/zonos3/clone")])


class PageTest(unittest.TestCase):
    WEB = ROOT / "serve" / "web"

    def test_the_card_is_mounted_loaded_and_every_string_is_in_both_languages(self):
        js = (self.WEB / "voicezonos.js").read_text(encoding="utf-8")
        html = (self.WEB / "index.html").read_text(encoding="utf-8")
        i18n = (self.WEB / "i18n.js").read_text(encoding="utf-8")
        self.assertIn("window.VoiceZonos.settingsCard(ui.api)", (self.WEB / "voiceclone.js").read_text(encoding="utf-8"))         # shown in the cloning card when ZONOS3-Mini is the engine
        self.assertNotIn("VoiceZonos", (self.WEB / "voicetab.js").read_text(encoding="utf-8"))
        self.assertIn('src="web/voicerec.js"', html)
        self.assertIn('src="web/voicezonos.js"', html)
        self.assertIn('href="web/voicezonos.css"', html)
        keys = set(__import__("re").findall(r'T\("(zs\.[\w.]+)"', js))
        prefixed = {"zs.g.", "zs.c.", "zs.p.", "zs.lang."}                                     # built from the bundle's ids
        self.assertGreater(len(keys), 40)
        for key in sorted(keys):
            if key not in prefixed:
                self.assertEqual(i18n.count(f'"{key}":'), 2, key)
        sys.path.insert(0, str(ROOT / "voice"))
        try:
            from callbridge.engines import zonos3_voices as zv
        finally:
            sys.path.pop(0)
        for c in zv.BUNDLE["controls"]:
            self.assertEqual(i18n.count(f'"zs.c.{c["id"]}":'), 2, c["id"])
            for pole in c.get("poles") or ():
                self.assertEqual(i18n.count(f'"zs.p.{pole}":'), 2, pole)
        for g in zv.BUNDLE["groups"]:
            self.assertEqual(i18n.count(f'"zs.g.{g}":'), 2, g)
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("insertAdjacentHTML", js)
        self.assertGreaterEqual((self.WEB / "voicezonos.css").read_text(encoding="utf-8").count("min-height: 44px"), 4)

    def test_the_readers_voice_keeps_its_engine_and_another_engine_is_never_loaded_for_it(self):
        tab = (self.WEB / "voicetab.js").read_text(encoding="utf-8")
        chat = (self.WEB / "chatvoice.js").read_text(encoding="utf-8")
        self.assertIn('READER_ENGINE_KEY = "tadamoo.chat.voice.engine"', tab)
        self.assertIn("localStorage.setItem(READER_ENGINE_KEY, readerEngine)", tab)
        self.assertIn('stored("tadamoo.chat.voice.engine")', chat)
        self.assertIn("if (engine && activeEngine.id && engine !== activeEngine.id) return {};", chat)
