"""The wake phrase in Settings > Voice/Avatar > Common: the rules in voice.json (validated, the same defaults as the voice service), the routes that
carry them, the voice service routes the page may call through the proxy, and the card (every string in both languages, nothing the server says
goes into HTML, targets are 44px). No server is started."""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from serve import voice_catalog
from serve import voice_proxy
from serve import voice_settings as vs

WEB = Path(__file__).resolve().parent.parent / "web"
ROOT = Path(__file__).resolve().parents[2]
HTML = (WEB / "index.html").read_text(encoding="utf-8")
JS = (WEB / "voicewake.js").read_text(encoding="utf-8")
CSS = (WEB / "voicewake.css").read_text(encoding="utf-8")
TAB = (WEB / "voicetab.js").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")
HANDLER = (WEB.parent / "handler.py").read_text(encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        patch = mock.patch.dict(os.environ, {"TADAMOO_DATA": str(self.root / "data"), "TADAMOO_CACHE": str(self.root / "cache")})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)


def _bridge():
    sys.path.insert(0, str(ROOT / "voice"))
    try:
        from callbridge.config import Config
        from callbridge import models_store
        from voice import settings_bridge as sb
    finally:
        sys.path.pop(0)
    return Config, models_store, sb


class SettingsTest(Base):
    def test_the_defaults_are_the_services(self):
        Config, models_store, sb = _bridge()
        self.assertEqual(vs.wake(), vs.WAKE_DEFAULT)
        c = Config()
        self.assertEqual({"action": c.wake_action, "phrase": c.wake_phrase, "owner_only": c.wake_owner_only, "generic": c.wake_generic,
                          "sensitivity": c.wake_sensitivity, "idle_s": c.wake_idle_s, "duplex": c.wake_duplex}, vs.WAKE_DEFAULT)
        self.assertEqual(sb.WAKE_DUPLEX, vs.WAKE_DUPLEX)
        self.assertEqual(sb.WAKE_ACTIONS, vs.WAKE_ACTIONS)
        w = sb.Wake()
        self.assertEqual({"action": w.action, "phrase": w.phrase, "owner_only": w.owner_only, "generic": w.generic, "sensitivity": w.sensitivity,
                          "idle_s": w.idle_s, "duplex": w.duplex}, vs.WAKE_DEFAULT)

    def test_what_is_written_is_what_the_service_reads(self):
        _, _, sb = _bridge()
        written = vs.set_wake({"action": "avatar", "phrase": "  Ciao   Shan ", "owner_only": True, "generic": False, "sensitivity": 0.7})
        self.assertEqual(written, {"action": "avatar", "phrase": "Ciao Shan", "owner_only": True, "generic": False, "sensitivity": 0.7, "idle_s": 30,
                                   "duplex": "full"})
        w = sb.load(self.root / "data" / "voice.json").wake
        self.assertEqual((w.action, w.phrase, w.owner_only, w.generic, w.sensitivity), ("avatar", "Ciao Shan", True, False, 0.7))
        self.assertEqual(vs.set_wake({"generic": True})["action"], "avatar")          # only the fields named change

    def test_bad_values_are_refused_and_a_bad_file_gives_the_defaults(self):
        for bad in ({"action": "on"}, {"phrase": ""}, {"phrase": "x" * 41}, {"phrase": 5}, {"owner_only": "yes"}, {"sensitivity": 1.0},
                    {"sensitivity": 0.0}, {"sensitivity": True}, {"idle_s": 4}, {"idle_s": 601}, {"idle_s": 30.5}, {"duplex": "auto"}, {"duplex": True}, {"other": 1}, []):
            with self.assertRaises(vs.VoiceSettingsError, msg=bad):
                vs.check_wake(bad)
        (self.root / "data").mkdir(parents=True, exist_ok=True)
        (self.root / "data" / "voice.json").write_text(json.dumps({"wake": {"action": "nonsense", "sensitivity": 9}}), encoding="utf-8")
        self.assertEqual(vs.wake(), vs.WAKE_DEFAULT)
        _, _, sb = _bridge()
        w = sb.load(self.root / "data" / "voice.json").wake
        self.assertEqual((w.action, w.sensitivity), ("off", 0.5))

    def test_the_features_model_is_in_both_catalogs_and_runs_on_the_cpu(self):
        _, models_store, _ = _bridge()
        entry = voice_catalog.find("openwakeword-features")
        self.assertEqual((entry["service"], entry["license"]), ("wake", "apache-2.0"))
        self.assertTrue(all(s["sha256"] and s["size"] for s in entry["sources"]))
        self.assertEqual(voice_catalog.SERVICES, models_store.SERVICES)
        self.assertEqual(voice_catalog.DEFAULTS, models_store.DEFAULTS)
        self.assertEqual(tuple(entry["probe"]), models_store.MODELS["openwakeword-features"][3])
        self.assertIn("wake", vs.CPU_SERVICES)
        self.assertIn("wake", models_store.CPU_SERVICES)


class RoutesTest(Base):
    def test_the_server_carries_the_settings(self):
        self.assertIn('return self._json(200, voice_settings.wake())', HANDLER)

    def test_the_page_may_call_only_the_wake_routes_it_needs_with_their_bodies(self):
        sent = []

        def fake(method, path, body, timeout=None):
            sent.append((method, path, body, timeout))
            return 200, {"ok": True}
        with mock.patch.object(voice_proxy.voice_service, "call", fake):
            for path in ("/wake/status",):
                self.assertEqual(voice_proxy.call({"method": "GET", "path": path})[0], 200)
            for path in ("/wake/train", "/wake/false-alarm"):
                self.assertEqual(voice_proxy.call({"method": "POST", "path": path})[0], 200)
            self.assertEqual(voice_proxy.call({"method": "POST", "path": "/wake/record/start", "body": {"kind": "pos"}})[0], 200)
            self.assertEqual(voice_proxy.call({"method": "POST", "path": "/wake/record/stop"})[0], 200)
            self.assertEqual(voice_proxy.call({"method": "POST", "path": "/wake/clear", "body": {"kind": "all"}})[0], 200)
            for path, body in (("/wake/record/start", {"kind": "all"}), ("/wake/record/start", {}), ("/wake/record/stop", {"kind": "pos"}),
                               ("/wake/clear", {"kind": "x"}), ("/wake/train", {"x": 1})):
                with self.assertRaises(voice_proxy.Refused, msg=(path, body)):
                    voice_proxy.call({"method": "POST", "path": path, "body": body})
        stop = [s for s in sent if s[1] == "/wake/record/stop"][0]
        self.assertGreaterEqual(stop[3], 60)                                       # cutting five minutes of phrases takes a while


class AutoDownloadTest(Base):
    def test_the_features_download_by_themselves_wait_for_a_busy_download_and_stop_when_installed(self):
        from serve import downloads, models, voice_api
        files = [{"have": False}, {"have": False}]
        plan = {"files": files, "token": "t", "remaining_bytes": 2414536}
        started, busy = [], [True]

        def start(entry_id, dest, token, confirm, ack, folders=None, noncommercial=None):
            if busy[0]:
                busy[0] = False
                raise models.Refused(409, {"error": {"code": "busy", "message": "a download is already running"}})
            started.append((entry_id, token, confirm, ack))
            return {}
        with mock.patch.object(downloads, "plan", lambda *a, **k: plan), mock.patch.object(downloads.DOWNLOADS, "start", start):
            self.assertEqual(voice_api.ensure_wake_features(tries=3, sleep=lambda s: None), "started")
            self.assertEqual(started, [("openwakeword-features", "t", True, True)])
            for f in files:
                f["have"] = True
            self.assertEqual(voice_api.ensure_wake_features(sleep=lambda s: None), "installed")

    def test_saving_the_settings_and_starting_the_server_ask_for_it(self):
        self.assertIn('"/api/voice/wake": voice_api.set_wake', HANDLER)
        self.assertIn("voice_api.ensure_wake_features_soon()", (WEB.parent / "server.py").read_text(encoding="utf-8"))


class PageTest(unittest.TestCase):
    def test_the_card_is_in_settings_voice_and_loaded(self):
        self.assertIn('<script defer src="web/voicewake.js"></script>', HTML)
        self.assertIn('<link rel="stylesheet" href="web/voicewake.css">', HTML)
        self.assertIn("window.VoiceWake.settingsCard(api)", TAB)
        page = TAB[TAB.index("    if (svRoot) {"):TAB.index("svRoot.replaceChildren(grid)")]          # Settings > Voice: configuration
        self.assertIn("VoiceWake", page)

    def test_every_string_is_in_both_languages(self):
        keys = {k for k in re.findall(r'T\("(vw\.[a-z0-9.]+)"', JS) if not k.endswith(".")} | {"vw.a." + a for a in vs.WAKE_ACTIONS}
        keys |= {"vw.why.off", "vw.why.features", "vw.why.train", "vw.why.start", "vw.hit.opened", "vw.hit.notowner", "vw.hit.noowner", "vw.hit.busy", "vw.hit.notconfirmed"}
        it_start = I18N.index('"vw.title": "Avvio automatico')
        en, it = I18N[:it_start], I18N[it_start - 200:]
        for k in sorted(keys):
            self.assertTrue(f'"{k}":' in en and f'"{k}":' in it, k)

    def test_nothing_the_server_says_goes_into_html_and_targets_are_44px(self):
        self.assertNotIn("innerHTML", JS)
        self.assertNotIn("insertAdjacentHTML", JS)
        self.assertIn("min-height: 44px", CSS)
        self.assertIn("@media (max-width: 520px)", CSS)

    def test_clearing_asks_again_in_the_page(self):
        self.assertIn("confirmClear", JS)
        self.assertNotIn("confirm(", JS.replace("confirmClear", ""))


if __name__ == "__main__":
    unittest.main()
