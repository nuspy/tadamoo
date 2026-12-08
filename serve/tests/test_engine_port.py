"""The engine port: the loaded model alone on its own port, beside TaDaMoo's (mock engine, no GPU)."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from serve.engine.mock import MockEngine  # noqa: E402
from serve.frontend import ChatTemplate  # noqa: E402
from serve.handler import serve  # noqa: E402
from serve.service import Service  # noqa: E402
from serve.util.text import ByteTokenizer  # noqa: E402
from tadamoo.client import TadamooClient  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class EnginePort(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tok = ByteTokenizer()
        cls.svc = Service(MockEngine(tok, "</think>\n\nhello", max_context=4096), tok,
                          ChatTemplate.from_file(ROOT / "serve/chat_template.jinja"))
        cls.svc.engine_port = free_port()
        cls.httpd = serve(cls.svc, port=0)
        cls.main = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.engine = f"http://127.0.0.1:{cls.svc.engine_port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def ask(self, url, body=None):
        req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_health_names_the_engine_port(self):
        status, body = self.ask(self.main + "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["engine_port"], self.svc.engine_port)

    def test_the_model_answers_on_the_engine_port(self):
        msgs = [{"role": "user", "content": "hi"}]
        status, body = self.ask(self.engine + "/v1/chat/completions", {"messages": msgs, "max_tokens": 20})
        self.assertEqual(status, 200)
        self.assertIn("hello", body["choices"][0]["message"]["content"])
        status, body = self.ask(self.engine + "/v1/completions", {"prompt": "a", "max_tokens": 5})
        self.assertEqual(status, 200)
        self.assertEqual(body["object"], "text_completion")
        status, body = self.ask(self.engine + "/v1/models")
        self.assertEqual(status, 200)

    def test_the_harness_routes_are_not_on_the_engine_port(self):
        for path, body in (("/api/settings", None), ("/", None), ("/api/agent/sessions", {}), ("/api/control/load", {})):
            status, out = self.ask(self.engine + path, body)
            self.assertEqual(status, 404, path)
            self.assertIn("loaded model alone", out["error"]["message"])

    def test_the_harness_client_calls_the_model_on_the_engine_port(self):
        with mock.patch.dict(os.environ, {"TADAMOO_URL": self.main, "TADAMOO_ENGINE_URL": self.engine}):
            client = TadamooClient(self.main)
            self.assertEqual(client.model_url, self.engine)
            out = client.chat_completion([{"role": "user", "content": "hi"}], max_tokens=20)
            self.assertIn("hello", out["choices"][0]["message"]["content"])

    def test_a_client_of_another_server_keeps_its_address(self):
        with mock.patch.dict(os.environ, {"TADAMOO_URL": self.main, "TADAMOO_ENGINE_URL": self.engine}):
            self.assertEqual(TadamooClient("http://127.0.0.1:9").model_url, "http://127.0.0.1:9")
        with mock.patch.dict(os.environ, {"TADAMOO_ENGINE_URL": ""}):
            self.assertEqual(TadamooClient(self.main).model_url, self.main)


if __name__ == "__main__":
    unittest.main()


class MockServerPort(unittest.TestCase):
    """A server with the mock engine opens no engine port unless one is given: tests never take the real one."""

    def test_a_mock_server_has_no_engine_port_by_default(self):
        port = free_port()
        env = {**os.environ, "TADAMOO_DATA": str(Path(os.environ.get("TEMP", ".")) / f"engine-port-{port}"), "PYTHONUTF8": "1"}
        p = subprocess.Popen([sys.executable, "-m", "serve.server", "--mock-engine", "--port", str(port)], cwd=ROOT, env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            health, end = None, time.time() + 60
            while health is None and time.time() < end:
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:
                        health = json.loads(r.read())
                except (urllib.error.URLError, OSError):
                    time.sleep(0.3)
            self.assertIsNotNone(health, "the mock server did not answer")
            self.assertIsNone(health["engine_port"])
        finally:
            p.kill()
            p.wait(10)

