"""Pages of Settings in a real browser, on a phone and on a desktop, in both languages: shown with their content, no scroll sideways, controls a finger can hit, no raw text."""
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
BROWSERS = (os.environ.get("TADAMOO_TEST_BROWSER", ""), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            shutil.which("google-chrome") or "", shutil.which("chromium") or "")
BROWSER, NODE = next((p for p in BROWSERS if p and os.path.exists(p)), None), shutil.which("node")


@unittest.skipUnless(BROWSER and NODE, "no headless browser or no node")
class PagesLook(unittest.TestCase):
    def test_the_pages_of_memories_and_network(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        tmp = Path(tempfile.mkdtemp(prefix="look-data-"))
        (tmp / "config.json").write_text('{"version": 2, "models": [], "server": {}}', encoding="utf-8")
        env = {**os.environ, "TADAMOO_DATA": str(tmp / "data"), "TADAMOO_CACHE": str(tmp / "cache"), "PYTHONUTF8": "1", "TADAMOO_NO_DIALOG": "1"}
        server = subprocess.Popen([sys.executable, "-m", "serve.server", "--mock-engine", "--config", str(tmp / "config.json"), "--port", str(port)], cwd=ROOT, env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            base = f"http://127.0.0.1:{port}/"
            for _ in range(120):
                try:
                    urllib.request.urlopen(base + "health", timeout=2).read()
                    break
                except OSError:
                    time.sleep(0.25)
            for text in ("A short one.", "A long one, to see how it wraps. " * 20 + "https://example.org/" + "a" * 90):
                urllib.request.urlopen(urllib.request.Request(base + "api/outbox/box", json.dumps({"action": "leave", "text": text}).encode(), {"Content-Type": "application/json"}), timeout=10).read()
            out = subprocess.run([NODE, str(ROOT / "serve/tests/pages_look.js"), base, BROWSER, str(tmp), "network:outbox-section", "network:a2a-section", "memories:di-section", "memories:ls-section"],
                                 capture_output=True, text=True, encoding="utf-8", timeout=240)
            rows = json.loads(out.stdout)
            self.assertEqual(len(rows), 24)
            self.assertEqual([r for r in rows if not r["ok"]], [])
        finally:
            subprocess.run(["taskkill", "/PID", str(server.pid), "/T", "/F"], capture_output=True) if os.name == "nt" else server.kill()
            server.wait(timeout=20)
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
