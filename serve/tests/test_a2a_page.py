"""Settings > Network > Agents (A2A): the routes that read and keep the networks, the sets and the keys, and the page (every string in both languages, the files loaded,
nothing the server says goes into HTML). No server is started."""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from serve import a2a_api as api, a2a_server as srv

WEB = Path(__file__).resolve().parent.parent / "web"
HTML = (WEB / "index.html").read_text(encoding="utf-8")
JS = (WEB / "a2a.js").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")
HANDLER = (WEB.parent / "handler.py").read_text(encoding="utf-8")


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patch = mock.patch.dict(os.environ, {"TADAMOO_DATA": self.tmp.name + "/data", "TADAMOO_CACHE": self.tmp.name + "/cache"})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def view(self, address="127.0.0.1"):
        return api.view("127.0.0.1:7232", address)

    def test_the_view_has_the_defaults_a_server_for_this_pc_only_and_a_client_for_every_private_network(self):
        v = self.view()
        self.assertEqual(v["server"], {"enabled": True, "same_machine": True, "internal": False, "tailscale": False, "everyone": False, "allowed": [],
                                       "require_key": False, "anonymous": {"set": "Full"}})
        self.assertEqual((v["client"]["same_machine"], v["client"]["internal"], v["client"]["tailscale"], v["client"]["everyone"]), (True, True, True, False))
        self.assertEqual(set(v["sets"]), {"Full", "Autonomous", "Read only"})
        self.assertEqual(v["interface"], "http://127.0.0.1:7232/a2a")
        self.assertEqual(v["card"], "http://127.0.0.1:7232/.well-known/agent-card.json")
        self.assertEqual(v["you"], {"address": "127.0.0.1", "scopes": ["same_machine"]})

    def test_a_side_keeps_what_is_changed_and_nothing_else_and_a_bad_request_writes_nothing(self):
        api.save({"side": "server", "internal": True, "allowed": ["10.8.0.0/24", "203.0.113.20", "10.8.0.0/24"]})
        s = self.view()["server"]
        self.assertEqual((s["internal"], s["same_machine"], s["allowed"]), (True, True, ["10.8.0.0/24", "203.0.113.20"]))
        api.save({"side": "server", "everyone": True})
        self.assertTrue(self.view()["server"]["everyone"] and self.view()["server"]["internal"])
        before = (Path(os.environ["TADAMOO_DATA"]) / "a2a.json").read_text(encoding="utf-8")
        for bad in ({}, {"side": "x"}, {"side": "server", "internal": "yes"}, {"side": "server", "allowed": "10.0.0.1"}, {"side": "server", "allowed": ["not an address"]},
                    {"side": "server", "other": 1}, {"side": "client", "allowed": [str(i) for i in range(100)]}):
            with self.assertRaises(api.A2ASettingsError, msg=str(bad)):
                api.save(bad)
        self.assertEqual((Path(os.environ["TADAMOO_DATA"]) / "a2a.json").read_text(encoding="utf-8"), before)

    def test_a_key_is_optional_and_a_caller_without_one_gets_the_set_chosen_for_it(self):
        api.save({"side": "server", "require_key": True, "anonymous": {"set": "Read only"}})
        s = self.view()["server"]
        self.assertEqual((s["require_key"], s["anonymous"]), (True, {"set": "Read only"}))
        for bad in ({"side": "server", "require_key": "no"}, {"side": "server", "anonymous": {"set": "Nope"}}, {"side": "client", "require_key": True}):
            with self.assertRaises(api.A2ASettingsError, msg=str(bad)):
                api.save(bad)
        api.save({"side": "server", "everyone": True})                                                  # the other choices keep what was chosen
        self.assertTrue(self.view()["server"]["require_key"])

    def test_a_key_is_made_with_a_set_of_the_list_or_its_own_and_its_authorization_can_change(self):
        made = api.create_key({"name": "TaDaJuu", "set": "Autonomous"})
        self.assertTrue(made["key"].startswith("a2a_") and srv.KEYS.verify(made["key"]) == "TaDaJuu")
        row = next(c for c in self.view()["clients"] if c["name"] == "TaDaJuu")
        self.assertEqual((row["set"], row["auth"]["level"], row["auth"]["questions"]), ("Autonomous", "auto", "decide"))
        api.key_auth({"name": "TaDaJuu", "inline": {"skills": ["ricerca"], "level": "read_only"}})
        row = next(c for c in self.view()["clients"] if c["name"] == "TaDaJuu")
        self.assertEqual((row["auth"]["name"], row["auth"]["skills"], row["auth"]["level"]), ("", ["ricerca"], "read_only"))
        self.assertEqual(srv.KEYS.verify(made["key"]), "TaDaJuu")                                      # the same key
        for bad in ({"name": "x", "set": "Nope"}, {"name": "x", "set": "Full", "inline": {}}, {"name": "../x"}, {"set": "Full"}, {"name": "x", "other": 1}):
            with self.assertRaises(api.A2ASettingsError, msg=str(bad)):
                api.create_key(bad)
        with self.assertRaises(api.A2ASettingsError):
            api.key_auth({"name": "TaDaJuu"})
        with self.assertRaises(api.A2ASettingsError):
            api.key_auth({"name": "Nobody", "set": "Full"})

    def test_a_set_is_made_changed_and_removed_only_when_no_key_uses_it(self):
        api.save_set({"name": "Research only", "skills": ["ricerca"], "level": "read_only", "questions": "decide"})
        self.assertEqual(self.view()["sets"]["Research only"], {"skills": ["ricerca"], "level": "read_only", "questions": "decide"})
        api.create_key({"name": "Reader", "set": "Research only"})
        with self.assertRaises(api.A2ASettingsError):
            api.delete_set({"name": "Research only"})
        api.key_auth({"name": "Reader", "set": "Full"})
        api.delete_set({"name": "Research only"})
        self.assertNotIn("Research only", self.view()["sets"])
        for bad in ({"name": "x", "skills": []}, {"name": "x", "skills": ["nope"]}, {"name": "x", "level": "root"}, {"name": "x", "other": 1}, {"skills": ["api"]}):
            with self.assertRaises(api.A2ASettingsError, msg=str(bad)):
                api.save_set(bad)

    def test_the_routes_are_in_the_handler_and_the_writes_are_only_from_this_pc(self):
        for path in ("/api/a2a", "/api/a2a/keys", "/api/a2a/keys/auth", "/api/a2a/keys/delete", "/api/a2a/sets", "/api/a2a/sets/delete"):
            self.assertIn(f'"{path}"', HANDLER, path)
        body = HANDLER[HANDLER.index("def _a2a_post"):HANDLER.index("def _network_post")]
        self.assertIn("is_loopback", body)
        self.assertIn("a2a_server.owns(request_path(self.path))", HANDLER)


class PageTest(unittest.TestCase):
    def test_the_section_is_in_settings_network_and_the_files_are_loaded(self):
        self.assertIn('id="a2a-root"', HTML)
        self.assertIn('data-sub="network" id="a2a-section"', HTML)
        self.assertIn('src="web/a2a.js"', HTML)
        self.assertIn('href="web/a2a.css"', HTML)

    def test_every_string_is_in_both_languages_the_built_ones_too(self):
        keys = set(re.findall(r'T\("(a2a\.[\w.]+)"', JS)) | set(re.findall(r'T\(`a2a\.\$\{side\}\.([\w.]+)`', JS)) and set(re.findall(r'T\("(a2a\.[\w.]+)"', JS))
        for side in ("server", "client"):
            keys |= {f"a2a.{side}.{k}" for k in re.findall(r'T\(`a2a\.\$\{side\}\.([\w.]+)`', JS)}
        keys |= {f"a2a.skill.{s}" for s in srv.SKILL_IDS} | {f"a2a.level.{v}" for v in srv.LEVELS} | {f"a2a.q.{v}" for v in srv.QUESTIONS}
        built = {"a2a.skill.", "a2a.level.", "a2a.q.", "a2a."}
        for key in sorted(keys - built):
            self.assertEqual(len(re.findall(r'"' + re.escape(key) + r'":', I18N)), 2, key)

    def test_the_server_text_enters_the_page_as_text_only_and_the_key_is_kept_nowhere_in_the_browser(self):
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "localStorage", "sessionStorage"):
            self.assertNotIn(bad, JS)

    def test_the_card_has_labels_for_every_field_and_touch_sized_controls(self):
        self.assertIn("lab.htmlFor = id", JS)
        self.assertIn("aria-describedby", JS)
        css = (WEB / "a2a.css").read_text(encoding="utf-8")
        self.assertIn("min-height: 44px", css)
        self.assertNotRegex(css, r"overflow-x:\s*scroll")


if __name__ == "__main__":
    unittest.main()
