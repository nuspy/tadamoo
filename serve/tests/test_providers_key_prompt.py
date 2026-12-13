"""Models > Providers on a server that wants a key: with the page's key missing or wrong the panel is not a dead end. It says so, takes the key in a box of its own
and loads the providers when the right one arrives, with no reload. Static checks of the page's files, then the real page in a headless Chrome or Edge against a
mock server started with a key. Skipped where there is no browser or no node."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
KEYS = ("pv.key.label", "pv.key.go", "pv.key.help")
KEY = "page-test-key-7261"                      # the key of the mock server this test starts on a local port


class KeyPromptFilesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = (WEB / "providers.js").read_text(encoding="utf-8")
        cls.i18n = (WEB / "i18n.js").read_text(encoding="utf-8")

    def test_a_401_draws_the_key_form_not_only_a_line(self):
        refresh = re.search(r"async function refresh\(\) \{(.*?)\n  \}", self.js, re.S).group(1)
        self.assertIn("r.status === 401 ? keyForm(", refresh)

    def test_the_form_sends_the_key_the_way_the_pages_own_box_does_and_the_panel_loads_again(self):
        form = re.search(r"function keyForm\(message\) \{(.*?)\n  \}", self.js, re.S).group(1)
        self.assertIn("window.setServerKey(key)", form)
        self.assertIn('new CustomEvent("tadamoo:key")', form)
        self.assertRegex(self.js, r'addEventListener\("tadamoo:key", \(\) => \{ if \(!state\) refresh\(\); \}\)')

    def test_every_text_exists_in_english_and_in_italian(self):
        for key in KEYS:
            hits = re.findall(rf'"{re.escape(key)}":\s*"((?:[^"\\]|\\.)*)"', self.i18n)
            self.assertEqual(len(hits), 2, f"{key} must be in both languages")
            self.assertNotEqual(hits[0], hits[1], f"{key}: the two languages are the same text")


class KeyPromptInARealBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = None
        cls.tmp = ""
        candidates = (os.environ.get("TADAMOO_TEST_BROWSER", ""), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                      shutil.which("google-chrome") or "", shutil.which("chromium") or "")
        cls.browser = next((p for p in candidates if p and os.path.exists(p)), None)
        cls.node = shutil.which("node")
        if not cls.browser or not cls.node:
            raise unittest.SkipTest("no headless browser or no node")
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        cls.tmp = tempfile.mkdtemp(prefix="pkd-data-")
        env = {**os.environ, "TADAMOO_DATA": cls.tmp + "/data", "TADAMOO_CACHE": cls.tmp + "/cache"}
        cls.server = subprocess.Popen([sys.executable, "-m", "serve.server", "--mock-engine", "--port", str(port), "--api-key", KEY], cwd=str(WEB.parents[1]), env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.url = f"http://127.0.0.1:{port}/"
        for _ in range(80):
            try:
                urllib.request.urlopen(cls.url, timeout=1).read(1)
                break
            except OSError:
                time.sleep(0.25)
        else:
            raise unittest.SkipTest("the mock server did not start")

    @classmethod
    def tearDownClass(cls):
        if cls.server:
            cls.server.terminate()
            cls.server.wait(timeout=20)
        if cls.tmp:
            shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_no_key_then_a_wrong_key_then_the_right_one(self):
        out = subprocess.run([self.node, str(Path(__file__).resolve().parent / "providers_key_dom_check.js"), self.url, KEY, self.browser], capture_output=True, text=True, timeout=300)
        results = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertEqual([r["name"] + ": " + r["error"] for r in results if not r["ok"]], [])
        self.assertEqual(len(results), 6, results)


if __name__ == "__main__":
    unittest.main()
