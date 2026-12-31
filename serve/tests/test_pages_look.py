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
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BROWSERS = (os.environ.get("TADAMOO_TEST_BROWSER", ""), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            shutil.which("google-chrome") or "", shutil.which("chromium") or "")
BROWSER, NODE = next((p for p in BROWSERS if p and os.path.exists(p)), None), shutil.which("node")


@unittest.skipUnless(BROWSER and NODE, "no headless browser or no node")
class PagesLook(unittest.TestCase):
    @contextmanager
    def server(self):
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
            yield base, tmp
        finally:
            subprocess.run(["taskkill", "/PID", str(server.pid), "/T", "/F"], capture_output=True) if os.name == "nt" else server.kill()
            server.wait(timeout=20)
            shutil.rmtree(tmp, ignore_errors=True)

    @staticmethod
    def post(url, body):
        return json.loads(urllib.request.urlopen(urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=20).read())

    @staticmethod
    def look(script, *args):
        out = subprocess.run([NODE, str(ROOT / "serve/tests" / script), *map(str, args)], capture_output=True, text=True, encoding="utf-8", timeout=240)
        return json.loads(out.stdout)

    def test_the_pages_of_memories_and_network(self):
        with self.server() as (base, tmp):
            for text in ("A short one.", "A long one, to see how it wraps. " * 20 + "https://example.org/" + "a" * 90):
                self.post(base + "api/outbox/box", {"action": "leave", "text": text})
            rows = self.look("pages_look.js", base, BROWSER, tmp, "network:outbox-section", "network:a2a-section", "memories:me-ondel", "memories:di-section", "memories:ls-section")
            self.assertEqual(len(rows), 30)
            self.assertEqual([r for r in rows if not r["ok"]], [])

    def test_the_notes_of_a_deleted_conversation_are_asked_about_in_the_list(self):
        from tadamoo.personal_memory import PersonalMemory
        with self.server() as (base, tmp):
            self.assertEqual(self.post(base + "api/memories/settings", {"on_delete": "ask"})["settings"]["on_delete"], "ask")
            memory, titles = PersonalMemory(tmp / "data/personal-memory", key_dir=tmp / "data/vault"), ("alfa-uno", "beta-due", "gamma-tre")
            for title in titles:
                sid = self.post(base + "api/agent/sessions", {"title": title, "mode": "default"})["session"]["id"]
                memory.add("long", "interests", f"note of {title}", conversation=sid)
            nothing, keep, delete = self.look("notes_ask_look.js", base, BROWSER, os.environ.get("LOOK_SHOTS") or tmp, *titles)
            for row in (nothing, keep, delete):
                self.assertIn("Note imparate solo da qui: 1.", row["text"])
                self.assertFalse(row["side"])
            self.assertGreaterEqual(min(nothing["heights"]), 44)                     # a finger hits them on a phone
            self.assertEqual([r["gone"] for r in (nothing, keep, delete)], [False, True, True])
            left = {i["text"] for i in PersonalMemory(tmp / "data/personal-memory", key_dir=tmp / "data/vault").items()}
            self.assertEqual(left, {"note of alfa-uno", "note of beta-due"})


if __name__ == "__main__":
    unittest.main()
