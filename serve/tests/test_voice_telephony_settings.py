"""Settings > Voice > Phone calls: the telephony rules in voice.json (validated, atomic, careful defaults), the routes that carry them, the
voice tab's calls to the service for approvals and the log, and the page. No server is started."""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import voice  # noqa: F401  (puts voice/ on sys.path so that `callbridge` imports by that name)
from serve import voice_api, voice_proxy, voice_settings as vs

WEB = Path(__file__).resolve().parent.parent / "web"
ROOT = Path(__file__).resolve().parents[2]
JS = (WEB / "telephony.js").read_text(encoding="utf-8")
CSS = (WEB / "voice.css").read_text(encoding="utf-8")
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

    def stored(self):
        return json.loads((self.root / "data" / "voice.json").read_text(encoding="utf-8"))


CAREFUL = {"transport": "off", "outgoing_approval": "manual", "ai_disclosure_on_start": True, "call_intro": "ai_behalf", "ai_name": "", "incoming_auto_answer": False, "on_behalf_of": "",
           "premium_prefixes": list(vs.DEFAULT_PREMIUM_PREFIXES), "auto_contacts_only": False, "phone_calls": False, "archives": [],
           "android_control": "auto", "adb_address": "", "bluetooth_radio": "auto", "bluetooth_phone": "", "answer_after_rings": 4}


class TelephonySettingsTest(Base):
    def test_the_defaults_are_the_careful_ones(self):
        self.assertEqual(vs.telephony(), CAREFUL)
        self.assertEqual(voice_api.telephony_view(), CAREFUL)

    def test_a_change_is_stored_and_the_others_stay(self):
        vs.set_brain({"mode": "harness"})
        out = vs.set_telephony({"transport": "gsm", "on_behalf_of": "  Mario Rossi "})
        self.assertEqual(out, {**CAREFUL, "transport": "gsm", "on_behalf_of": "Mario Rossi"})
        out = vs.set_telephony({"outgoing_approval": "auto"})
        self.assertEqual((out["transport"], out["outgoing_approval"]), ("gsm", "auto"))
        self.assertEqual(self.stored()["brain"]["mode"], "harness")
        self.assertEqual(self.stored()["telephony"], {"transport": "gsm", "on_behalf_of": "Mario Rossi", "outgoing_approval": "auto"})
        self.assertFalse(list((self.root / "data").glob("*.tmp")))                     # replaced whole, nothing left behind

    def test_the_two_safety_switches_are_real_booleans_and_say_so_when_they_are_turned(self):
        with self.assertLogs("serve.voice_settings", "INFO") as logged:
            out = vs.set_telephony({"call_intro": "none", "incoming_auto_answer": True})
        self.assertFalse(out["ai_disclosure_on_start"])
        self.assertTrue(out["incoming_auto_answer"])
        self.assertTrue(any("disclosure" in line for line in logged.output))
        for bad in ("false", 0, None, "no"):
            with self.assertRaises(vs.VoiceSettingsError) as ctx:
                vs.set_telephony({"incoming_auto_answer": bad})
            self.assertEqual(ctx.exception.code, "incoming_auto_answer")
        for bad in ("yes", 0, None, "AI", ""):
            with self.assertRaises(vs.VoiceSettingsError) as ctx:
                vs.set_telephony({"call_intro": bad})
            self.assertEqual(ctx.exception.code, "call_intro")
        with self.assertRaises(vs.VoiceSettingsError):
            vs.set_telephony({"ai_disclosure_on_start": False})                       # the old switch is gone: the choice of the opening replaces it

    def test_the_opening_is_one_of_four_choices_and_only_the_first_two_say_it_is_an_ai(self):
        for intro, says_ai in (("ai", True), ("ai_behalf", True), ("name", False), ("none", False)):
            out = vs.set_telephony({"call_intro": intro, "ai_name": "  Luna "})
            self.assertEqual((out["call_intro"], out["ai_name"], out["ai_disclosure_on_start"]), (intro, "Luna", says_ai))
        for bad in ("x" * 81, "a\nb", 5, None):
            with self.assertRaises(vs.VoiceSettingsError):
                vs.set_telephony({"ai_name": bad})
        self.assertEqual(vs.set_telephony({"ai_name": ""})["ai_name"], "")

    def test_a_file_from_before_the_choice_reads_the_old_switch(self):
        (self.root / "data").mkdir(parents=True)
        path = self.root / "data" / "voice.json"
        path.write_text(json.dumps({"telephony": {"ai_disclosure_on_start": False}}), encoding="utf-8")
        self.assertEqual((vs.telephony()["call_intro"], vs.telephony()["ai_disclosure_on_start"]), ("none", False))
        path.write_text(json.dumps({"telephony": {"ai_disclosure_on_start": False, "call_intro": "name"}}), encoding="utf-8")
        self.assertEqual(vs.telephony()["call_intro"], "name")                       # the choice wins over the old switch

    def test_a_bad_request_changes_nothing(self):
        vs.set_telephony({"transport": "auto"})
        for bad in ({"transport": "bluetooth"}, {"outgoing_approval": "yes"}, {"on_behalf_of": "x" * 81}, {"on_behalf_of": "a\nb"}, {"on_behalf_of": 5},
                    {"mode": "x"}, {"transport": "gsm", "nothing": 1}, [], "x", None):
            with self.assertRaises(vs.VoiceSettingsError):
                vs.set_telephony(bad)
        self.assertEqual(self.stored()["telephony"], {"transport": "auto"})
        self.assertEqual(vs.set_telephony({"on_behalf_of": ""})["on_behalf_of"], "")

    def test_a_damaged_value_in_the_file_reads_as_the_default(self):
        (self.root / "data").mkdir(parents=True)
        (self.root / "data" / "voice.json").write_text(json.dumps({"telephony": {
            "transport": "x", "outgoing_approval": 1, "ai_disclosure_on_start": "no", "incoming_auto_answer": "true", "on_behalf_of": "a\nb"}}), encoding="utf-8")
        self.assertEqual(vs.telephony(), CAREFUL)
        (self.root / "data" / "voice.json").write_text(json.dumps({"telephony": 5}), encoding="utf-8")
        self.assertEqual(vs.telephony(), CAREFUL)

    def test_what_the_server_writes_is_what_the_service_reads(self):
        from voice import settings_bridge
        vs.set_telephony({"transport": "android", "outgoing_approval": "auto", "call_intro": "name", "ai_name": "Luna", "incoming_auto_answer": True,
                          "on_behalf_of": "Mario"})
        got = settings_bridge.load(self.root / "data" / "voice.json").telephony
        self.assertEqual((got.transport, got.outgoing_approval, got.ai_disclosure_on_start, got.incoming_auto_answer, got.on_behalf_of, got.call_intro, got.ai_name),
                         ("android", "auto", False, True, "Mario", "name", "Luna"))

    def test_the_android_control_and_the_adb_address_are_stored_checked_and_reach_the_service(self):
        from voice import settings_bridge
        from callbridge import adb_phone
        from callbridge.config import Config
        self.assertEqual(vs.ANDROID_CONTROLS, adb_phone.CONTROL_MODES)
        vs.set_telephony({"android_control": "adb", "adb_address": " 100.101.102.103:5555 "})
        cfg = Config()
        settings_bridge.apply(cfg, settings_bridge.load(self.root / "data" / "voice.json"))
        self.assertEqual((cfg.phone_control, cfg.phone_adb_address), ("adb", "100.101.102.103:5555"))
        for bad in ({"android_control": "usb"}, {"adb_address": "1.2.3.4; reboot"}, {"adb_address": 5}, {"adb_address": "x" * 81}):
            with self.assertRaises(vs.VoiceSettingsError):
                vs.set_telephony(bad)
        self.assertEqual(vs.telephony()["adb_address"], "100.101.102.103:5555")
        vs.set_telephony({"adb_address": ""})
        self.assertEqual(vs.telephony()["adb_address"], "")

    def test_the_bluetooth_radio_is_stored_checked_and_reaches_the_service(self):
        from voice import settings_bridge
        from callbridge.config import Config
        self.assertEqual(vs.telephony()["bluetooth_radio"], "auto")                  # the default: calls go through the Bluetooth radio, adb is the fallback
        vs.set_telephony({"bluetooth_radio": " auto ", "bluetooth_phone": "c4:77:64:98:a9:0c"})
        self.assertEqual((vs.telephony()["bluetooth_radio"], vs.telephony()["bluetooth_phone"]), ("auto", "C4:77:64:98:A9:0C"))
        cfg = Config()
        settings_bridge.apply(cfg, settings_bridge.load(self.root / "data" / "voice.json"))
        self.assertEqual((cfg.bt_radio, cfg.bt_phone_address), ("auto", "C4:77:64:98:A9:0C"))
        vs.set_telephony({"bluetooth_radio": "37AD:0600"})
        settings_bridge.apply(cfg, settings_bridge.load(self.root / "data" / "voice.json"))
        self.assertEqual(cfg.bt_radio, "37AD:0600")
        for bad in ({"bluetooth_radio": "usb"}, {"bluetooth_radio": "37ad:0600; rm"}, {"bluetooth_radio": 5}, {"bluetooth_phone": "C4:77:64"}, {"bluetooth_phone": "x" * 17}):
            with self.assertRaises(vs.VoiceSettingsError):
                vs.set_telephony(bad)
        self.assertEqual(vs.telephony()["bluetooth_radio"], "37AD:0600")
        vs.set_telephony({"bluetooth_radio": "", "bluetooth_phone": ""})
        self.assertEqual((vs.telephony()["bluetooth_radio"], vs.telephony()["bluetooth_phone"]), ("", ""))

    def test_the_ring_to_answer_at_is_stored_checked_and_reaches_the_service(self):
        from voice import settings_bridge
        from callbridge.config import Config
        self.assertEqual(vs.telephony()["answer_after_rings"], 4)
        vs.set_telephony({"answer_after_rings": 6})
        cfg = Config()
        settings_bridge.apply(cfg, settings_bridge.load(self.root / "data" / "voice.json"))
        self.assertEqual((vs.telephony()["answer_after_rings"], cfg.incoming_answer_after_rings), (6, 6))
        for bad in (0, 11, "4", 2.5, True, None):
            with self.assertRaises(vs.VoiceSettingsError):
                vs.set_telephony({"answer_after_rings": bad})
        self.assertEqual(vs.telephony()["answer_after_rings"], 6)

    def test_the_values_the_server_accepts_are_the_ones_the_service_accepts(self):
        from callbridge import call_policy
        self.assertEqual(vs.TRANSPORTS, call_policy.TRANSPORT_MODES)
        self.assertEqual(vs.APPROVALS, call_policy.APPROVAL_MODES)

    def test_the_premium_defaults_are_the_services_defaults(self):
        from callbridge import call_policy
        self.assertEqual(vs.DEFAULT_PREMIUM_PREFIXES, call_policy.DEFAULT_PREMIUM_PREFIXES)
        self.assertEqual(vs.MAX_PREMIUM_PREFIXES, call_policy.MAX_PREMIUM_PREFIXES)

    def test_the_premium_list_and_the_contacts_limit_are_stored_cleaned_and_reach_the_service(self):
        from voice import settings_bridge
        from callbridge.config import Config
        out = vs.set_telephony({"premium_prefixes": ["+39 89", "0900", "0900"], "auto_contacts_only": True})
        self.assertEqual((out["premium_prefixes"], out["auto_contacts_only"]), (["+3989", "0900"], True))
        self.assertNotIn("contacts", out)                                                         # the address book is the Contacts tab
        cfg = Config()
        settings_bridge.apply(cfg, settings_bridge.load(self.root / "data" / "voice.json"))
        self.assertEqual((cfg.call_premium_prefixes, cfg.call_auto_contacts_only), (["+3989", "0900"], True))
        self.assertEqual(vs.set_telephony({"premium_prefixes": []})["premium_prefixes"], [])         # an empty list is the person's choice
        cfg = Config()
        settings_bridge.apply(cfg, settings_bridge.load(self.root / "data" / "voice.json"))
        self.assertEqual(cfg.call_premium_prefixes, [])

    def test_a_bad_premium_list_or_contact_list_changes_nothing(self):
        vs.set_telephony({"transport": "auto"})
        for bad in ({"premium_prefixes": "0900"}, {"premium_prefixes": ["0900", "abc"]}, {"premium_prefixes": [5]}, {"premium_prefixes": ["1" * 16]},
                    {"premium_prefixes": ["1"] * 201}, {"auto_contacts_only": "yes"}):
            with self.assertRaises(vs.VoiceSettingsError):
                vs.set_telephony(bad)
        self.assertEqual(self.stored()["telephony"], {"transport": "auto"})

    def test_a_damaged_premium_list_in_the_file_reads_as_the_default_and_bad_entries_are_dropped(self):
        (self.root / "data").mkdir(parents=True)
        path = self.root / "data" / "voice.json"
        path.write_text(json.dumps({"telephony": {"premium_prefixes": "x", "auto_contacts_only": "true"}}), encoding="utf-8")
        self.assertEqual(vs.telephony(), CAREFUL)
        path.write_text(json.dumps({"telephony": {"premium_prefixes": ["0900", "zz", 3]}}), encoding="utf-8")
        self.assertEqual(vs.telephony()["premium_prefixes"], ["0900"])

    def test_the_clients_disclosure_markers_are_accepted_by_the_service(self):
        from callbridge.call_policy import has_disclosure
        from tadamoo.integrations import call_api_client as client
        for marker in client.AI_DISCLOSURE_MARKERS:
            self.assertTrue(has_disclosure(marker), marker)
        self.assertTrue(has_disclosure(client.build_greeting("Mario Rossi", "Chiamo per un appuntamento.")))


class RoutesTest(unittest.TestCase):
    def test_the_settings_routes_are_in_the_handler_and_loopback_only(self):
        self.assertEqual(HANDLER.count('"/api/voice/telephony"'), 3)                       # the GET list, the GET answer and the POST table, behind the loopback check
        self.assertIn('"/api/voice/telephony": voice_api.set_telephony', HANDLER)
        self.assertIn("voice_api.telephony_view()", HANDLER)

    def test_the_voice_tab_may_list_and_answer_the_calls_a_program_asked_for_and_read_the_log(self):
        self.assertIn(("GET", "/call/approvals"), voice_proxy.ROUTES)
        self.assertIn(("GET", "/call/audit"), voice_proxy.ROUTES)
        self.assertIn(("GET", "/call/log"), voice_proxy.ROUTES)
        self.assertEqual(voice_proxy.ROUTES[("POST", "/call/log/open")]({"id": "abc123"}), {"id": "abc123"})
        for bad in ({}, {"id": ""}, {"id": 5}, {"id": "x" * 65}, {"id": "a", "more": 1}):
            with self.assertRaises(voice_proxy.Refused):
                voice_proxy.ROUTES[("POST", "/call/log/open")](bad)
        for verdict in ("approve", "deny"):
            self.assertTrue(any(m == "POST" and p.fullmatch(f"/call/approvals/0123456789abcdef/{verdict}") for m, p, _ in voice_proxy.PATTERNS))

    def test_nothing_else_of_the_call_routes_is_reachable_from_the_page(self):
        for path in ("/call", "/hangup", "/external/call", "/call/approvals/x/approve", "/call/approvals/0123456789abcdef/maybe",
                     "/call/approvals/0123456789abcdef/approve/extra", "/call/approvals/../approve"):
            for method in ("GET", "POST"):
                if (method, path) in voice_proxy.ROUTES:
                    continue
                with self.assertRaises(voice_proxy.Refused) as ctx:
                    voice_proxy.call({"method": method, "path": path, "body": {}})
                self.assertEqual(ctx.exception.status, 403)

    def test_an_approval_answer_goes_to_the_service_without_a_body(self):
        seen = []
        with mock.patch.object(voice_proxy.voice_service, "call", side_effect=lambda m, p, b, timeout: seen.append((m, p, b)) or (200, {"status": "approved"})):
            status, data = voice_proxy.call({"method": "POST", "path": "/call/approvals/0123456789abcdef/approve"})
        self.assertEqual((status, data, seen), (200, {"status": "approved"}, [("POST", "/call/approvals/0123456789abcdef/approve", None)]))
        with self.assertRaises(voice_proxy.Refused):
            voice_proxy.call({"method": "POST", "path": "/call/approvals/0123456789abcdef/approve", "body": {"x": 1}})


class PageTest(unittest.TestCase):
    def test_the_card_asks_the_server_only_through_its_own_routes(self):
        for route in ('"api/voice/telephony"', '"api/voice/service/call"', '"/call/approvals"', '"/call/audit"', '"/call/approvals/" + id + "/" + verdict'):
            self.assertIn(route, JS)
        self.assertNotRegex(JS, r'fetch\(\s*["`]/')

    def test_what_the_server_says_enters_the_page_as_text(self):
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            self.assertNotIn(banned, JS)

    def test_the_card_has_every_control_and_a_warning_for_each_risky_choice(self):
        for control in ("vo-tel-transport", "vo-tel-approval", "vo-tel-intro", "vo-tel-answer", "vo-tel-ainame", "vo-tel-behalf", "vo-tel-save", "vo-tel-refresh", "vo-tel-contacts-only", "vo-tel-contacts-open",
                        "vo-tel-premium", "vo-tel-lists-save", "vo-tel-phone", "vo-tel-control", "vo-tel-adb", "vo-tel-adb-save", "vo-tel-bt", "vo-tel-btphone", "vo-tel-rings",
                        "vo-tel-btphone-save", "vo-tel-phones-refresh"):
            self.assertIn(control, JS)
        for key in ("vo.tel.approval.warn", "vo.tel.opening.warn", "vo.tel.answer.warn", "vo.tel.premium.warn", "vo.tel.phone.warn"):
            self.assertIn(f'T("{key}")', JS)
        self.assertIn('aria-labelledby', JS)

    def test_the_text_keys_exist_twice_in_the_translations_with_the_same_placeholders(self):
        keys = sorted({k for k in re.findall(r'T\("(vo\.tel\.[a-z.]+)"', JS) if not k.endswith(".")} | {"vo.tel.transport." + v for v in vs.TRANSPORTS} | {"vo.tel.approval." + v for v in vs.APPROVALS}
                      | {"vo.tel.ev.start", "vo.tel.ev.end", "vo.tel.ev.refused", "vo.tel.dir.outgoing", "vo.tel.dir.incoming"})
        self.assertGreater(len(keys), 25)
        for key in keys:
            found = re.findall(r'^\s*"' + re.escape(key) + r'": "((?:[^"\\]|\\.)*)"', I18N, re.M)
            self.assertEqual(len(found), 2, key)
            self.assertEqual(sorted(re.findall(r"\{\d+\}", found[0])), sorted(re.findall(r"\{\d+\}", found[1])), key)

    def test_the_controls_are_touch_sized_and_the_layout_is_mobile_first(self):
        self.assertIn(".vo-root .btn { min-height: 44px; min-width: 44px;", CSS)
        self.assertRegex(CSS, r"\.vo-check \{[^}]*min-height: 44px")
        self.assertRegex(CSS, r"\.vo-field input, \.vo-field select \{[^}]*min-height: 44px")
        self.assertIn(".vo-tel-rows li", CSS)
        self.assertIn("overflow-wrap: anywhere", CSS.split(".vo-tel-rows li")[1].split("}")[0])
        self.assertNotRegex(CSS.split(".vo-tel-live")[1], r"\n\.[a-z-]+ \{[^}]*\bwidth: \d{4,}px")

    def test_the_page_polls_for_waiting_calls_only_while_its_own_sub_tab_is_shown(self):
        self.assertIn("function poll()", JS)
        self.assertIn("clearTimeout(telTimer)", JS)
        self.assertIn('e.detail === "voice:calls"', JS)

    def test_no_emoji_in_the_new_texts(self):
        for text in re.findall(r'"vo\.tel\.[a-z.]+": "([^"]*)"', I18N):
            self.assertFalse(re.search(r"[\U0001F300-\U0001FAFF☀-➿]", text), text)


if __name__ == "__main__":
    unittest.main()
