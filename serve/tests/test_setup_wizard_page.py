"""The setup wizard in a real headless Chrome or Edge on a mock server, on a desktop and two phones: the Setup button, every step through its
own controls, Save, the request Save sent against what the page showed, and the files the server wrote. TADAMOO_REVIEW_DIR, when set, keeps a
screenshot of each step there."""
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
SCREENS = ("desktop 1280x800", "phone 360x640", "phone 390x844")
GPU = {"name": "NVIDIA GeForce RTX 5090", "cc": [12, 0], "vram_total": 34359738368, "vram_free": 32212254720, "processes": []}
SYSTEM = {"ram_total": 137438953472, "ram_available": 118111600640, "commit_limit": 154618822656, "commit_used": 21474836480,
          "vram_total": 34359738368, "vram_free": 32212254720}


class SetupWizardInARealBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        candidates = (os.environ.get("TADAMOO_TEST_BROWSER", ""), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                      shutil.which("google-chrome") or "", shutil.which("chromium") or "")
        cls.browser = next((p for p in candidates if p and os.path.exists(p)), None)
        cls.node = shutil.which("node")
        if not cls.browser or not cls.node:
            raise unittest.SkipTest("no headless browser or no node")

    def server(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        tmp = tempfile.mkdtemp(prefix="sud-data-")
        self.addCleanup(shutil.rmtree, tmp, True)
        env = {**os.environ, "TADAMOO_DATA": tmp + "/data", "TADAMOO_CACHE": tmp + "/cache", "TADAMOO_FAKE_GPU": json.dumps(GPU),
               "TADAMOO_FAKE_SYSTEM": json.dumps(SYSTEM), "TADAMOO_FAKE_SYSTEM_OK": "1"}
        proc = subprocess.Popen([sys.executable, "-m", "serve.server", "--mock-engine", "--port", str(port)], cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (proc.terminate(), proc.wait(timeout=20)))
        url = f"http://127.0.0.1:{port}/"
        for _ in range(80):
            try:
                urllib.request.urlopen(url, timeout=1).read(1)
                break
            except (OSError, http.client.HTTPException):
                time.sleep(0.25)
        else:
            self.skipTest("the mock server did not start")
        return url, Path(tmp)

    def test_the_wizard_on_a_desktop_and_on_phones(self):
        results, log = [], ""
        shots = os.environ.get("TADAMOO_REVIEW_DIR", "")
        for screen in SCREENS:
            url, tmp = self.server()
            models_dir = str(tmp / "models")
            out = subprocess.run([self.node, str(Path(__file__).resolve().parent / "setup_dom_check.js"), url, self.browser, screen, models_dir, shots],
                                 capture_output=True, text=True, timeout=600)
            results += json.loads(out.stdout.strip().splitlines()[-1])
            log += out.stderr[-1500:]
            if screen.startswith("desktop"):
                data = tmp / "data"
                voice = json.loads((data / "voice.json").read_text(encoding="utf-8"))
                self.assertEqual(voice["services"]["tts"]["selected"], "kokoro")
                self.assertEqual(voice["language"]["enabled"], ["hu", "en"])
                self.assertEqual(json.loads((data / "permission_levels.json").read_text(encoding="utf-8")), {"chat": "read_only", "voice": "read_only"})
                store = json.loads((data / "models.json").read_text(encoding="utf-8"))
                self.assertEqual(store["output_dir"], models_dir)
                self.assertTrue(Path(models_dir).is_dir())
                self.assertTrue(json.loads((data / "setup.json").read_text(encoding="utf-8"))["applied"])
        self.assertEqual([r["name"] + ": " + r["error"] for r in results if not r["ok"]], [], log)
        self.assertEqual(len(results), 8 + 2 + 2, results)


if __name__ == "__main__":
    unittest.main()
