"""The setup wizard's page (web/setup.js): the Setup button in the bar, the scripts and styles, the routes it calls, the steps that can be
skipped, the keys that stay in the page, and the installer and desktop app that open it. The page is static here."""
import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
ROOT = WEB.parent.parent
HTML = (WEB / "index.html").read_text(encoding="utf-8")
JS = (WEB / "setup.js").read_text(encoding="utf-8")
CSS = (WEB / "setup.css").read_text(encoding="utf-8")
CONN = (WEB / "connectors.js").read_text(encoding="utf-8")
HANDLER = (WEB.parent / "handler.py").read_text(encoding="utf-8")
DESKTOP = (ROOT / "tools/windows/desktop/MainForm.cs").read_text(encoding="utf-8")
DESKTOP_OPT = (ROOT / "tools/windows/desktop/Program.cs").read_text(encoding="utf-8")
INSTALLER = (ROOT / "tools/windows/setup/Program.cs").read_text(encoding="utf-8")


class SetupPageTest(unittest.TestCase):
    def test_the_setup_button_is_in_the_bar_next_to_help(self):
        bar = HTML.split('<header class="bar">')[1].split("</header>")[0]
        self.assertIn('id="setup-open" aria-haspopup="dialog"', bar)
        self.assertIn('aria-label="Setup wizard"', bar)
        self.assertLess(bar.index('id="setup-open"'), bar.index('id="help-open"'))
        self.assertIn('<script defer src="web/setup.js"></script>', HTML)
        self.assertIn('<link rel="stylesheet" href="web/setup.css">', HTML)
        self.assertIn('getElementById("setup-open")', JS)
        self.assertIn('get("setup") === "1"', JS)

    def test_every_route_the_page_calls_exists_in_the_server(self):
        for route in ("api/setup", "api/setup/models", "api/setup/queue", "api/setup/queue/cancel", "api/setup/draft", "api/setup/forget",
                      "api/setup/apply", "api/llm/try", "api/persona-names"):
            self.assertRegex(JS, r'api\("' + re.escape(route) + r'["?]', route)
        for route in ('"/api/setup", "/api/setup/models", "/api/setup/queue"', '"/api/setup/"', '"/api/llm/"', '"/api/persona-names"'):
            self.assertIn(route, HANDLER, route)
        for part in ('"draft"', '"forget"', '"queue"', '"queue/cancel"', '"apply"'):
            self.assertIn(f"part == {part}", HANDLER, part)
        self.assertIn("the setup wizard runs only on the PC the server runs on", HANDLER)
        self.assertNotRegex(JS, r'fetch\(\s*["`]/')

    def test_the_steps_and_the_engine_only_ones(self):
        self.assertIn('const STEPS = ["welcome", "path", "folders", "model", "primary", "voice", "avatar", "functions", "connectors", "assistant", "summary"];', JS)
        self.assertIn('const ENGINE_ONLY = new Set(["folders", "model"]);', JS)

    def test_the_model_voice_and_avatar_can_be_skipped(self):
        self.assertIn('"Do not download a model now"', JS)
        self.assertIn('check("voice", "Use the voice"', JS)
        self.assertIn('check("voice_dl", "Download the voice models now and accept their licences"', JS)
        self.assertIn('check("avatar_download"', JS)
        self.assertIn("avatar_download: def.avatar_download", JS)

    def test_the_keys_stay_in_the_page_and_go_only_to_apply_and_try(self):
        self.assertIn('api("api/setup/draft", { draft: { step: S.step, answers: S.a } })', JS)
        self.assertIn('api("api/setup/apply", { answers: S.a, keys: S.keys })', JS)
        self.assertIn("S.keys[el.dataset.key] = el.value.trim()", JS)
        self.assertIn('type: "password", autocomplete: "off", "data-key": which', JS)
        self.assertNotRegex(JS, r"(localStorage|sessionStorage)")

    def test_the_page_is_built_from_elements_and_server_text_enters_as_text(self):
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            self.assertNotIn(banned, JS, banned)
        self.assertIn('if (k === "text") e.textContent = tr(v);', JS)
        self.assertIn("e.append(c instanceof Node ? c : tr(String(c)))", JS)

    def test_touch_targets_and_narrow_screens(self):
        self.assertIn("min-height: 48px", CSS)
        self.assertIn("min-height: 44px", CSS)
        self.assertIn("@media (max-width: 720px)", CSS)
        self.assertIn("prefers-reduced-motion", CSS)

    def test_connectors_open_with_the_search_written(self):
        self.assertIn('connectorsUi.open("mcp_server", q)', JS)
        self.assertIn('if (typeof query === "string") { S.query = query; filter.value = query; }', CONN)

    def test_the_installer_and_the_desktop_app_open_the_wizard(self):
        self.assertIn('case "--setup-wizard": o.SetupWizard = true; break;', DESKTOP_OPT)
        self.assertIn('if (opt.SetupWizard) q.Add("setup=1");', DESKTOP)
        self.assertIn('"setup-wizard.flag"', DESKTOP)
        self.assertIn('"Open TaDaMoo and start the setup wizard"', INSTALLER)
        self.assertIn('ShellExecute(appExe, "--setup-wizard"', INSTALLER)
        self.assertIn('"setup-wizard.flag"', INSTALLER)
        self.assertIn("Checked = true", INSTALLER.split("readonly CheckBox wizard")[1].split(";")[0])


if __name__ == "__main__":
    unittest.main()
