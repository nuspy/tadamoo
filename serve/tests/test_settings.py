"""The settings page's endpoint (/api/settings) and the web UI's static files, against the mock engine."""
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
from serve import config, settings  # noqa: E402
from serve.engine.mock import MockEngine  # noqa: E402
from serve.frontend import ChatTemplate  # noqa: E402
from serve.handler import serve  # noqa: E402
from serve.service import Service  # noqa: E402
from serve.util.text import ByteTokenizer  # noqa: E402
from serve.tests import cfgv2  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CONFIG = {
    "server": {"model": "model.basalt", "alias": "Qwen 3.8 FN", "gpu": "0,1", "host": "127.0.0.1", "port": 7232},
    "engine": {"expert-cache": "auto", "prefill": "auto", "spec": 7, "max-context": 262144,
               "kv": "int8", "resident-experts": True, "vram-reserve-mib": 700},
}


class Rules(unittest.TestCase):
    """Each field takes what the server and the engine take, and nothing else."""

    def test_accepted(self):
        ok = [("server", "port", 1, 1), ("server", "port", 65535, 65535), ("server", "max-running", 8, 8),
              ("server", "vision", "Dynamic", "dynamic"), ("engine", "max-context", 4096, 4096),
              ("engine", "kv", "q4", "nvfp4"), ("engine", "kv", "q4_0", "nvfp4"), ("engine", "kv", "k8v4", "k8v4"), ("engine", "spec", 0, 0),
              ("engine", "spec", 8, 8), ("engine", "spec", 16, 16),
              ("engine", "expert-cache", "auto", "auto"), ("engine", "expert-cache", 700, 700),
              ("engine", "expert-cache", "700", 700), ("engine", "prefill", "auto:16384", "auto:16384"),
              ("engine", "prefill", 4096, 4096), ("engine", "max-context", 7.0, 7)]
        for section, key, value, want in ok:
            self.assertEqual(settings.check_value(section, key, value), want, (key, value))

    def test_refused(self):
        bad = [("server", "port", 0), ("server", "port", 70000), ("server", "port", "80a"), ("server", "port", True),
               ("server", "max-running", 0), ("server", "max-running", 65), ("server", "vision", True),
               ("server", "vision", "maybe"), ("engine", "max-context", 0), ("engine", "max-context", 2**31),
               ("engine", "max-context", 1.5), ("engine", "kv", "fp4"), ("engine", "kv", 8), ("engine", "spec", -1),
               ("engine", "spec", 17), ("engine", "spec-min-p", 0.5),
               ("engine", "expert-cache", -1), ("engine", "expert-cache", "lots"), ("engine", "prefill", "auto:999"),
               ("engine", "prefill", -5), ("engine", "prefill", None), ("server", "alias", "x")]
        for section, key, value in bad:
            with self.assertRaises(ValueError, msg=(key, value)):
                settings.check_value(section, key, value)

    def test_the_script_filter_and_the_image_reuse(self):
        for value, want in (("off", "off"), ("Auto", "auto"), ("ban-cjk", "ban-cjk")):
            self.assertEqual(settings.check_value("engine", "script-filter", value), want)
        for value in ("on", True, "cjk"):
            with self.assertRaises(ValueError, msg=value):
                settings.check_value("engine", "script-filter", value)
        self.assertIs(settings.check_value("server", "media-cache", True), True)
        with self.assertRaises(ValueError):
            settings.check_value("server", "media-cache", "on")

    def test_loopback(self):
        for a in ("127.0.0.1", "127.8.9.10", "::1", "::ffff:127.0.0.1"):
            self.assertTrue(settings.is_loopback(a), a)
        for a in ("192.168.1.20", "10.0.0.1", "::ffff:192.168.1.2", "fe80::1", "", "localhost"):
            self.assertFalse(settings.is_loopback(a), a)


class FileWrites(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "tadamoo_config.json")
        Path(self.path).write_text(cfgv2.dumps(CONFIG, indent=2), encoding="utf-8")

    def tearDown(self):
        self.dir.cleanup()

    def test_unknown_keys_and_order_are_kept(self):
        r = settings.save(self.path, {"engine.spec": 5, "server.port": 9000, "engine.kv": "k8v4"})
        self.assertEqual(sorted(r["changed"]), ["engine.kv", "engine.spec", "server.port"])
        new = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertEqual(list(new["engine"]), list(cfgv2.v2(CONFIG)["engine"]))   # same keys, same order
        self.assertEqual(new["engine"]["spec"], 5)
        self.assertEqual(new["engine"]["kv"], "k8v4")
        self.assertIs(new["engine"]["resident-experts"], True)
        self.assertEqual(new["engine"]["vram-reserve-mib"], 700)
        self.assertEqual(new["models"][0]["alias"], "Qwen 3.8 FN")
        self.assertEqual(new["server"]["port"], 9000)
        self.assertEqual(json.loads(Path(self.path + ".bak").read_text(encoding="utf-8")), cfgv2.v2(CONFIG))

    def test_a_file_saved_with_the_removed_drafting_floor_still_loads_and_loses_it(self):
        old = {**CONFIG, "engine": {**CONFIG["engine"], "spec-min-p": 0.5}}
        Path(self.path).write_text(cfgv2.dumps(old), encoding="utf-8")
        self.assertNotIn("engine.spec-min-p", settings.values_of(settings.read_file(self.path), settings.LOADER_FIELDS))
        settings.check_whole(cfgv2.v2(old), self.path)                          # the server starts with it
        engine = config.load_config_file(self.path, config.build_parser()).models[0].shared_words
        self.assertNotIn("--spec-min-p", engine)
        self.assertIn("--spec", engine)
        r = settings.save(self.path, {"engine.spec": 5, "engine.spec-min-p": 0.7})   # an old form may still send it
        self.assertEqual(r["changed"], ["engine.spec"])
        new = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertNotIn("spec-min-p", new["engine"])
        self.assertEqual(new["engine"]["spec"], 5)
        with self.assertRaises(ValueError):
            settings.check_value("engine", "spec-min-p", 0.5)

    def test_null_removes_and_new_keys_are_added(self):
        settings.save(self.path, {"engine.prefill": None, "server.max-running": 2, "server.vision": "off"})
        new = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertNotIn("prefill", new["engine"])
        self.assertEqual(new["models"][0]["max-running"], 2)
        self.assertEqual(new["models"][0]["vision"], "off")

    def test_the_file_s_own_spelling_is_kept(self):
        own = {"version": 2, "models": [{"model": "m.basalt"}], "engine": {"max_context": 8192}}
        Path(self.path).write_text(json.dumps(own), encoding="utf-8")
        settings.save(self.path, {"engine.max-context": 16384})
        self.assertEqual(json.loads(Path(self.path).read_text(encoding="utf-8")), {**own, "engine": {"max_context": 16384}})

    def test_a_bad_value_leaves_the_file_alone(self):
        before = Path(self.path).read_bytes()
        for changes in ({"engine.spec": 99}, {"server.model": "other.basalt"}, {"engine.resident-experts": False},
                        {}, None, {"server.api-key": "x"}):
            with self.assertRaises(ValueError, msg=changes):
                settings.save(self.path, changes)
        self.assertEqual(Path(self.path).read_bytes(), before)
        self.assertEqual([p for p in os.listdir(self.dir.name) if p.startswith(".tadamoo-settings-")], [])

    def test_the_whole_file_is_checked_as_the_server_would(self):
        Path(self.path).write_text(cfgv2.dumps({"engine": {"kv-resident": 32768}}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "kv-resident"):
            settings.save(self.path, {"engine.kv": "k8v4"})

    def test_no_change_writes_nothing(self):
        r = settings.save(self.path, {"engine.spec": 7})
        self.assertEqual(r["changed"], [])
        self.assertFalse(os.path.exists(self.path + ".bak"))


class OverHttp(unittest.TestCase):
    def setUp(self):
        tok = ByteTokenizer()
        self.svc = Service(MockEngine(tok, "</think>\n\nok", max_context=4096), tok,
                           ChatTemplate.from_file(ROOT / "serve/chat_template.jinja"))
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "tadamoo_config.json")
        Path(self.path).write_text(cfgv2.dumps(CONFIG, indent=2), encoding="utf-8")
        self.svc.settings_info = {"config": self.path, "model": "/models/m.basalt", "cli": ["engine.spec"],
                                  "running": {"server.port": 7232, "engine.spec": 3}}
        self.httpd = serve(self.svc, port=0)
        self.port = self.httpd.server_address[1]

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.dir.cleanup()

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                c.request(method, path, body=data, headers=dict(headers or {}))
                r = c.getresponse()
                raw = r.read()
            return r.status, json.loads(raw) if raw[:1] in (b"{", b"[") else raw, r.getheader("Content-Type")
        finally:
            c.close()

    def post(self, changes, **headers):
        return self.req("POST", "/api/settings", {"changes": changes}, {"Content-Type": "application/json", **headers})

    def test_read(self):
        code, body, _ = self.req("GET", "/api/settings")
        self.assertEqual(code, 200)
        self.assertTrue(body["editable"], body["reason"])
        self.assertEqual(body["values"]["engine.spec"], 7)
        self.assertEqual(body["values"]["server.model"], "model.basalt")
        self.assertEqual(body["running"]["engine.spec"], 3)
        self.assertEqual(body["from_command_line"], ["engine.spec"])
        self.assertIn("engine.kv", body["fields"])
        self.assertEqual(body["limits"]["kv"], ["fp16", "fp8", "int8", "nvfp4", "k8v5", "k8v4", "f32"])
        self.assertIn("started again", body["note"])

    def test_save(self):
        code, body, _ = self.post({"engine.spec": 6, "server.port": 7300}, Origin=f"http://127.0.0.1:{self.port}")
        self.assertEqual(code, 200, body)
        self.assertEqual(sorted(body["changed"]), ["engine.spec", "server.port"])
        new = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertEqual((new["engine"]["spec"], new["server"]["port"]), (6, 7300))
        self.assertEqual(new["engine"]["resident-experts"], True)

    def test_bad_values_are_400_and_change_nothing(self):
        before = Path(self.path).read_bytes()
        for changes in ({"engine.kv": "fp4"}, {"server.max-running": 65}, {"server.model": "x"}, {}):
            code, body, _ = self.post(changes)
            self.assertEqual(code, 400, changes)
            self.assertTrue(body["error"]["message"])
        self.assertEqual(self.req("POST", "/api/settings", b"{nope", {"Content-Type": "application/json"})[0], 400)
        self.assertEqual(Path(self.path).read_bytes(), before)

    def test_only_from_this_pc(self):
        with mock.patch("serve.settings.is_loopback", return_value=False):
            code, body, _ = self.req("GET", "/api/settings")
            self.assertEqual(code, 200)
            self.assertFalse(body["editable"])
            self.assertIn("only from the PC", body["reason"])
            code, body, _ = self.post({"engine.spec": 2})
            self.assertEqual(code, 403)
        self.assertEqual(json.loads(Path(self.path).read_text(encoding="utf-8"))["engine"]["spec"], 7)

    def test_the_api_key_guards_it(self):
        self.svc.api_key = "s3cret"
        self.assertEqual(self.req("GET", "/api/settings")[0], 401)
        self.assertEqual(self.post({"engine.spec": 2})[0], 401)
        self.assertEqual(self.req("GET", "/api/settings", headers={"Authorization": "Bearer s3cret"})[0], 200)
        self.assertEqual(self.post({"engine.spec": 2}, Authorization="Bearer s3cret")[0], 200)

    def test_without_a_config_file(self):
        self.svc.settings_info = {"config": None, "running": {}}
        code, body, _ = self.req("GET", "/api/settings")
        self.assertEqual(code, 200)
        self.assertFalse(body["editable"])
        self.assertIn("--config", body["reason"])
        self.assertEqual(self.post({"engine.spec": 2})[0], 409)
        self.svc.settings_info = None
        self.assertEqual(self.req("GET", "/api/settings")[0], 200)

    def test_oversized_body(self):
        # the size is refused from the header, before the body is read
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            c.putrequest("POST", "/api/settings")
            c.putheader("Content-Type", "application/json")
            c.putheader("Content-Length", str(settings.BODY_MAX + 10))
            c.endheaders()
            self.assertEqual(c.getresponse().status, 413)
        finally:
            c.close()

    def test_static_files(self):
        code, body, ctype = self.req("GET", "/")
        self.assertEqual(code, 200)
        self.assertTrue(ctype.startswith("text/html"))
        for marker in (b'id="view-chat"', b'id="view-stats"', b'id="view-settings"', b'role="tablist"'):
            self.assertIn(marker, body)
        for name, kind in (("app.js", "text/javascript"), ("app.css", "text/css"), ("chat.js", "text/javascript"),
                           ("settings.js", "text/javascript"), ("mark.svg", "image/svg+xml")):
            code, body, ctype = self.req("GET", f"/web/{name}")
            self.assertEqual(code, 200, name)
            self.assertTrue(ctype.startswith(kind), (name, ctype))
            self.assertGreater(len(body), 100, name)
        self.assertEqual(self.req("GET", "/web/../server.py")[0], 404)
        self.assertEqual(self.req("GET", "/fonts/geist-latin-wght.woff2")[0], 200)


class Tabs(unittest.TestCase):
    """Every value decided when the model loads is in the Loader only; Settings holds the app's preferences (no second form, no second VRAM slider,
    no second Reload, no copy of the loading parameters)."""
    WEB = ROOT / "serve" / "web"

    def text(self, name):
        return (self.WEB / name).read_text(encoding="utf-8")

    def settings_view(self):
        html = self.text("index.html")
        start = html.index('id="view-settings"')
        return html[start:html.index("</main>", start)]

    def test_settings_has_no_loading_parameter(self):
        view = self.settings_view()
        for gone in ('id="set-form"', 'id="st-reload"', 'id="st-rsv"', 'id="st-prof"', 'id="st-side"',
                     'id="f-max-context"', 'id="f-kv"', 'id="f-spec"', 'id="f-port"', 'type="range"'):
            self.assertNotIn(gone, view)
        for gone in ('id="st-load"', 'id="st-run"', 'id="st-open-loader"', 'id="st-models"'):
            self.assertNotIn(gone, view)
        for kept in ('id="st-lang"', 'id="st-share"', 'id="st-wizard"'):
            self.assertIn(kept, view)
        models = self.text("index.html")
        models = models[models.index('id="ld-qwen"'):models.index('id="view-wallet"')]
        self.assertIn('id="st-models"', models)                  # the folders and the default model: Models > Qwen Loader
        js = self.text("settings.js")
        self.assertNotIn("api/settings", js)                     # the old "Settings file" form wrote it
        self.assertIn('fetch("api/prefs", { method: "POST"', js)

    def test_the_loader_has_every_loading_field(self):
        loader_js = self.text("loader.js")
        for _section, key in settings.LOADER_FIELDS:
            self.assertIn(f'name: "{_section}.{key}"', loader_js, key)
        self.assertNotIn("#st-", loader_js)
        models_js = self.text("models.js")
        self.assertNotIn('data-m="default"', models_js)
        self.assertNotIn('st-defmodel', models_js)                # no default server model: a start takes the default profile's
        self.assertNotIn('dirsEditor("ldx"', models_js)          # the folders are edited in that one box

    def test_every_loader_field_and_choice_is_explained_in_english_and_italian(self):
        import re
        loader_js, i18n = self.text("loader.js"), self.text("i18n.js")
        en, it = i18n.index("  en: {"), i18n.index("  it: {")
        names = re.findall(r'name: "([a-z.-]+)", kind: "(\w+)"(?:, options: \[([^\]]*)\])?', loader_js)
        self.assertGreaterEqual(len(names), 15)
        for name, kind, options in names:
            if name == "mtp":
                name = "mtp"
            for block in (i18n[en:it], i18n[it:]):
                if kind != "reserve":
                    self.assertIn(f'"f.{name}":', block, name)
                    self.assertIn(f'"h.{name}":', block, name)
                if kind == "choice" and name != "server.vision-projector":      # the projector's options come with each plan
                    for value in re.findall(r'"([^"]+)"', options):
                        if name == "server.vision" and value.isdigit():       # one option per GPU found, from one key
                            self.assertIn('"o.server.vision.gpu":', block)
                            self.assertNotIn(f'"o.{name}.{value}":', block)
                            continue
                        self.assertIn(f'"o.{name}.{value}":', block, f"{name} {value}")

    def test_the_controls_that_had_no_explanation_now_have_one_in_both_languages(self):
        i18n = self.text("i18n.js")
        en, it = i18n.index("  en: {"), i18n.index("  it: {")
        keys = ("st.lang.help", "cp.rescan.tip", "cp.actions.help", "cp.turnoff.tip", "cp.turnon.tip", "cp.signin.tip",
                "cp.signout.tip", "cp.move.tip", "cp.on.min.tip", "cp.w.tip", "pl.set.cloud.help", "pl.set.pseudo.help",
                "pl.set.fields.help", "mb.allow.needts", "mb.fresh.copy.tip", "me.sec.field", "me.sec.tip", "me.kind.field", "me.kind.tip")
        for key in keys:
            self.assertIn(f'"{key}":', i18n[en:it], key)
            self.assertIn(f'"{key}":', i18n[it:], key)
            self.assertTrue(any(key in self.text(f) for f in ("index.html", "capabilities.js", "plans.js", "mobile.js", "memories.js")), key)
        self.assertIn('aria-describedby="st-lang-h"', self.text("index.html"))

    def test_every_new_string_in_english_and_italian(self):
        i18n = self.text("i18n.js")
        en, it = i18n.index("  en: {"), i18n.index("  it: {")
        for key in ("st.prefs.title", "st.start.title", "st.share", "st.share.help", "st.share.save", "st.share.saved", "st.share.bad",
                    "st.share.fail", "st.pfmax", "st.pfmax.help", "st.pfmax.on", "st.pfmax.off", "st.wizard", "st.wizard.help"):
            self.assertIn(f'"{key}":', i18n[en:it], key)
            self.assertIn(f'"{key}":', i18n[it:], key)
        self.assertNotIn("st.reload", i18n)
        self.assertNotIn("st.load.", i18n)


if __name__ == "__main__":
    unittest.main()
