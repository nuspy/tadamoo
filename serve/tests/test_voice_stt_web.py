"""The files of the speech recognition that runs in the browser (serve/voice_stt_web.py): what is served, what is refused, and the byte ranges the loader of the
browser asks for. A real server on a free port, with small stand-in files in a folder of its own."""
import json
import os
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from serve import handler, voice_stt_web as w
from serve.engine.mock import MockEngine
from serve.frontend import ChatTemplate
from serve.handler import serve
from serve.service import Service
from serve.tests.test_chatvoice_page import HERE, _NoTelemetry
from serve.util.text import ByteTokenizer


class WebFilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        patch = mock.patch.dict(os.environ, {"TADAMOO_DATA": str(root / "data"), "TADAMOO_CACHE": str(root / "cache")})
        patch.start()
        self.addCleanup(patch.stop)
        (root / "data").mkdir()
        (root / "data" / "voice.json").write_text(json.dumps({"models_dir": str(root / "models").replace("\\", "/")}), encoding="utf-8")
        self.base = root / "models" / "stt-web"

    def put(self, rel, data=b"0123456789"):
        p = self.base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def test_nothing_is_installed_until_every_file_is_there_at_its_size(self):
        self.assertFalse(w.installed())
        self.assertFalse(w.info()["installed"])
        self.put(f"{w.MODEL}/config.json")
        self.assertFalse(w.installed())

    def test_only_the_listed_files_are_served_and_with_their_type(self):
        self.put(f"{w.MODEL}/config.json")
        self.put(f"{w.RUNTIME}/ort-wasm-simd-threaded.asyncify.wasm")
        path, ctype = w.resolve(f"{w.MODEL}/config.json")
        self.assertEqual((path.name, ctype), ("config.json", "application/json"))
        self.assertEqual(w.resolve(f"{w.RUNTIME}/ort-wasm-simd-threaded.asyncify.wasm")[1], "application/wasm")
        for bad in ("", "config.json", f"{w.MODEL}/../../voice.json", f"{w.MODEL}/other.bin", f"{w.RUNTIME}/../voice.json", f"{w.MODEL}/tokenizer.json"):
            self.assertIsNone(w.resolve(bad), bad)

    def test_the_files_are_pinned(self):
        self.assertEqual(len(w.REVISION), 40)
        self.assertTrue(all(len(h) == 64 for h, _s in w.MODEL_FILES.values()))
        self.assertTrue(all(len(h) == 64 for h, _s in w.ORT_FILES.values()))

    def test_the_route_answers_whole_files_and_byte_ranges(self):
        self.put(f"{w.MODEL}/config.json", b"0123456789")
        tok = ByteTokenizer()
        svc = Service(MockEngine(tok, ["x"] * 4, max_context=100000), tok, ChatTemplate.from_file(HERE.parents[1] / "serve" / "chat_template.jinja"))
        svc.telemetry = _NoTelemetry()
        sessions = mock.patch.object(handler, "_SESSIONS", None)
        sessions.start()
        httpd = serve(svc, port=0)
        try:
            url = f"http://127.0.0.1:{httpd.server_address[1]}/api/voice/stt-web/{w.MODEL}/config.json"
            get = lambda rng=None: urllib.request.urlopen(urllib.request.Request(url, headers={"Range": rng} if rng else {}), timeout=10)
            with get() as r:
                self.assertEqual((r.status, r.read(), r.headers["Accept-Ranges"]), (200, b"0123456789", "bytes"))
            with get("bytes=0-0") as r:
                self.assertEqual((r.status, r.read(), r.headers["Content-Range"]), (206, b"0", "bytes 0-0/10"))
            with get("bytes=7-") as r:
                self.assertEqual((r.status, r.read(), r.headers["Content-Range"]), (206, b"789", "bytes 7-9/10"))
            with get("bytes=-3") as r:
                self.assertEqual((r.read(), r.headers["Content-Range"]), (b"789", "bytes 7-9/10"))
            with self.assertRaises(urllib.error.HTTPError) as e:
                get("bytes=50-")
            self.assertEqual(e.exception.code, 416)
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(url.replace("config.json", "../../voice.json"), timeout=10)
            self.assertEqual(e.exception.code, 404)
        finally:
            httpd.shutdown()
            httpd.server_close()
            if handler._SESSIONS is not None:
                handler._SESSIONS.shutdown()
            sessions.stop()


if __name__ == "__main__":
    unittest.main()
