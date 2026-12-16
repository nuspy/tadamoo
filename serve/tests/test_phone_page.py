"""The Phone tab (web/phone.js, web/phone.css): the log of calls from the voice service, with the subject, the summary and the whole transcript on a button. The script runs on a
stand-in for the DOM (phone_dom_check.js); the rest is the page's wiring and its texts."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEB = HERE.parent / "web"
JS = (WEB / "phone.js").read_text(encoding="utf-8")
CSS = (WEB / "phone.css").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")
APP = (WEB / "app.js").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")
NODE = shutil.which("node")


class PhoneTabTest(unittest.TestCase):
    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_script_does_what_the_tab_promises(self):
        out = subprocess.run([NODE, str(HERE / "phone_dom_check.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        results = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertGreaterEqual(len(results), 9)
        self.assertEqual([r for r in results if not r["ok"]], [])

    def test_the_tab_is_wired_into_the_page(self):
        for needle in ('id="tab-phone"', 'data-view="phone"', 'id="view-phone"', 'id="ph-root"', 'href="web/phone.css"', 'src="web/phone.js"'):
            self.assertIn(needle, HTML)
        self.assertRegex(APP, r'const VIEWS = \[[^\]]*"phone"')
        self.assertLess(HTML.index('id="tab-contacts"'), HTML.index('id="tab-phone"'))

    def test_it_asks_the_server_only_through_the_voice_services_route_and_only_for_the_log(self):
        self.assertEqual(set(re.findall(r'"api/voice/service/call"', JS)), {'"api/voice/service/call"'})
        self.assertEqual(set(re.findall(r'service\("(?:GET|POST)", "([^"]+)"', JS)), {"/call/log", "/call/log/open", "/call/log/search", "/call/log/delete"})
        self.assertNotRegex(JS, r'fetch\(\s*["`]/')

    def test_what_the_service_says_enters_the_page_as_text(self):
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            self.assertNotIn(banned, JS)

    def test_the_text_exists_in_english_and_in_italian_and_the_tab_is_called_phone_and_telefono(self):
        keys = sorted(set(re.findall(r'T\("([a-z_.]+)"', JS)) | {"tab.phone", "ph.summary.pending", "ph.summary.failed"})
        for key in keys:
            found = re.findall(r'"' + re.escape(key) + r'": "((?:[^"\\]|\\.)*)"', I18N)
            self.assertGreaterEqual(len(found), 2, key)
            self.assertEqual(sorted(re.findall(r"\{\d+\}", found[0])), sorted(re.findall(r"\{\d+\}", found[1])), key)
        self.assertEqual(re.findall(r'"tab\.phone": "([^"]+)"', I18N), ["Phone", "Telefono"])

    def test_the_layout_is_mobile_first_with_touch_sized_buttons(self):
        self.assertIn("min-height: 48px", CSS)
        self.assertIn("overflow-wrap: anywhere", CSS)
        self.assertNotRegex(CSS, r"(?m)^\.ph-list \{[^}]*grid-template-columns")                 # one column first; two only on a wide screen


if __name__ == "__main__":
    unittest.main()
