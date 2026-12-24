"""The Loader in a real headless browser on a mock server: a context over the one the model declares is in red, one within it is not, and the
number written is the one that is kept. Skipped where there is no browser."""
import http.client
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

from tadamoo.browser import Browser, find_browser

ROOT = Path(__file__).resolve().parents[2]
SET = """(() => { const i = document.querySelector('.field[data-name="engine.max-context"] input'); i.value = '%s';
i.dispatchEvent(new Event('input', {bubbles: true})); i.dispatchEvent(new Event('change', {bubbles: true})); return i.value; })()"""
READ = """(() => { const f = document.querySelector('.field[data-name="engine.max-context"]'), m = f.querySelector('.ctxover'), i = f.querySelector('input');
return JSON.stringify([f.classList.contains('over'), m ? m.textContent : '', i.value, getComputedStyle(i).color, document.documentElement.scrollWidth <= innerWidth]); })()"""


class ContextOverPage(unittest.TestCase):
    def test_a_context_over_the_models_is_red_and_kept(self):
        if find_browser() is None:
            self.skipTest("no headless browser")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        tmp = tempfile.mkdtemp(prefix="ctx-data-")
        self.addCleanup(shutil.rmtree, tmp, True)
        env = {**os.environ, "TADAMOO_DATA": tmp + "/data", "TADAMOO_CACHE": tmp + "/cache"}
        server = subprocess.Popen([sys.executable, "-m", "serve.server", "--mock-engine", "--port", str(port)], cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (server.terminate(), server.wait(timeout=20)))
        url = f"http://127.0.0.1:{port}/"
        for _ in range(120):
            try:
                urllib.request.urlopen(url, timeout=1).read(1)
                break
            except (OSError, http.client.HTTPException):
                time.sleep(0.25)
        else:
            self.skipTest("the mock server did not start")
        browser = Browser(tmp + "/profile", True, "", True)
        self.addCleanup(browser.close)
        browser.open(url + "#loader")

        def until(script, good):
            end = time.monotonic() + 20
            while time.monotonic() < end:
                try:
                    found = browser._js(script)
                    if found and good(found):
                        return found
                except Exception:
                    pass
                browser.cdp.pump(0.25)
            self.fail(f"not reached: {browser._js(script)}")
        import json
        until("document.querySelector('.field[data-name=\"engine.max-context\"] input') ? 'yes' : ''", lambda v: v == "yes")
        browser._js(SET % 300000)
        over, text, value, colour, fits = json.loads(until(READ, lambda v: json.loads(v)[0]))
        self.assertEqual(value, "300000")
        self.assertIn("262", text)
        self.assertEqual(colour, "rgb(255, 143, 163)")
        shot = os.environ.get("TADAMOO_TEST_SHOT")
        if shot:
            browser._js("document.querySelector('.ctxover').scrollIntoView({block: 'center'})")
            Path(shot).write_bytes(browser.screenshot())
        self.assertEqual(browser._js("document.querySelector('.field[data-name=\"engine.max-context\"] input').placeholder"), "262144")
        browser._js(SET % 232000)
        self.assertEqual(json.loads(until(READ, lambda v: not json.loads(v)[0]))[1:3], ["", "232000"])


if __name__ == "__main__":
    unittest.main()
