"""The mods routes on a real server (mock engine): install from a folder, list, turn off, read how much runs here, remove; a conversation turns one on or off."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class ModsRoutesTest(unittest.TestCase):
    def setUp(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        self.tmp = tempfile.mkdtemp(prefix="mods-routes-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = {**os.environ, "TADAMOO_DATA": self.tmp + "/data", "TADAMOO_CACHE": self.tmp + "/cache"}
        proc = subprocess.Popen([sys.executable, "-m", "serve.server", "--mock-engine", "--port", str(port)], cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (proc.terminate(), proc.wait(timeout=20)))
        self.url = f"http://127.0.0.1:{port}/"
        for _ in range(80):
            try:
                urllib.request.urlopen(self.url, timeout=1).read(1)
                break
            except OSError:
                time.sleep(0.25)
        else:
            self.skipTest("the mock server did not start")
        src = Path(self.tmp) / "src" / "guard"
        (src / ".claude-plugin").mkdir(parents=True)
        (src / "hooks").mkdir()
        (src / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "guard", "version": "1.0.0", "description": "guards"}), encoding="utf-8")
        (src / "hooks" / "hooks.json").write_text(json.dumps({"modules": ["./register.ts"]}), encoding="utf-8")
        (src / "hooks" / "register.ts").write_text("export const register = on => on('tool.call', ($, e, next) => next(e))\n", encoding="utf-8")
        self.src = str(src)

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode() or "{}")

    def test_install_list_turn_off_report_and_remove(self):
        self.assertEqual(self.call("GET", "api/mods")[1], {"mods": []})
        code, out = self.call("POST", "api/mods/install", {"source": self.src})
        self.assertEqual(code, 200)
        self.assertEqual(out["mod"]["id"], "guard")
        self.assertEqual(out["compat"]["level"], "full")
        self.assertEqual([m["id"] for m in self.call("GET", "api/mods")[1]["mods"]], ["guard"])
        self.assertEqual(self.call("POST", "api/mods/guard", {"enabled": False})[1]["mod"]["enabled"], False)
        self.assertEqual(self.call("GET", "api/mods")[1]["mods"][0]["enabled"], False)
        self.assertEqual(self.call("GET", "api/mods/guard/report")[1]["compat"]["events"], ["tool.call"])
        self.assertEqual(self.call("GET", "api/mods/search?source=" + urllib.request.quote(self.src))[1]["found"][0]["name"], "guard")
        self.assertEqual(self.call("POST", "api/mods/install", {"source": self.tmp + "/nothing"})[0], 400)
        self.assertEqual(self.call("POST", "api/mods/guard/remove", {})[1], {"removed": "guard"})
        self.assertEqual(self.call("GET", "api/mods")[1], {"mods": []})

    def test_a_conversation_turns_a_mod_on_or_off(self):
        self.call("POST", "api/mods/install", {"source": self.src})
        made = self.call("POST", "api/agent/sessions", {"workspace": self.tmp})[1]["session"]
        out = self.call("POST", f"api/mods/for/session/{made['id']}", {"set": {"guard": False}})[1]
        self.assertEqual(out["mine"], {"guard": False})
        self.assertEqual(out["on"], [])
        self.assertEqual(self.call("GET", f"api/mods/for/session/{made['id']}")[1]["on"], [])
        self.assertEqual(self.call("POST", f"api/mods/for/session/{made['id']}", {"set": {"guard": None}})[1]["on"], ["guard"])
        self.assertEqual(self.call("POST", f"api/mods/for/session/{made['id']}", {"set": {"ghost": True}})[0], 400)


if __name__ == "__main__":
    unittest.main()
