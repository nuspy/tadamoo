"""The columns of every page in a real headless Chrome or Edge: at several window widths and interface zooms, a choice made in a page (a drop-down, the
engine buttons) never changes the left edge or the width of any block of the page. Skipped where there is no browser or no node."""
import http.client
import json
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

ROOT = Path(__file__).resolve().parents[2]
WIDTHS = "800,1280,1920"                  # the script itself takes more (1024, 1536 and 2560 as well) when it is run by hand


class ColumnsInARealBrowserTest(unittest.TestCase):
    def test_a_choice_never_moves_the_columns_of_a_page(self):
        browser = next((p for p in (os.environ.get("TADAMOO_TEST_BROWSER", ""), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                                    r"C:\Program Files\Google\Chrome\Application\chrome.exe", shutil.which("google-chrome") or "", shutil.which("chromium") or "")
                        if p and os.path.exists(p)), None)
        node = shutil.which("node")
        if not browser or not node:
            self.skipTest("no headless browser or no node")
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        tmp = tempfile.mkdtemp(prefix="cols-data-")
        self.addCleanup(shutil.rmtree, tmp, True)
        env = {**os.environ, "TADAMOO_DATA": tmp + "/data", "TADAMOO_CACHE": tmp + "/cache"}
        server = subprocess.Popen([sys.executable, "-m", "serve.server", "--mock-engine", "--port", str(port)], cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (server.terminate(), server.wait(timeout=20)))
        url = f"http://127.0.0.1:{port}/"
        for _ in range(80):
            try:
                urllib.request.urlopen(url, timeout=1).read(1)
                break
            except (OSError, http.client.HTTPException):
                time.sleep(0.25)
        else:
            self.skipTest("the mock server did not start")
        done = subprocess.run([node, str(ROOT / "serve" / "tests" / "columns_dom_check.js"), url, browser, WIDTHS], capture_output=True, text=True, timeout=1500)
        results = json.loads(done.stdout.strip().splitlines()[-1])
        failed = [f"{r['name']}: {r['error']}" for r in results if not r["ok"]]
        self.assertEqual(failed, [])
        self.assertGreaterEqual(len(results), 20, "the check looked at pages")


if __name__ == "__main__":
    unittest.main()
