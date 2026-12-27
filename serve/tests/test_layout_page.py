"""The saved arrangement of the interface (serve/web/layout.js) in a real browser, and the owner's editor: what it may save, and that nothing of it answers where its folder is not."""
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
from unittest import mock

from serve import gui_editor

ROOT = Path(__file__).resolve().parents[2]


def start(data):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "TADAMOO_DATA": data + "/data", "TADAMOO_CACHE": data + "/cache"}
    server = subprocess.Popen([sys.executable, "-m", "serve.server", "--mock-engine", "--port", str(port)], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}/"
    for _ in range(120):
        try:
            urllib.request.urlopen(url, timeout=1).read(1)
            return server, url
        except OSError:
            time.sleep(0.25)
    server.kill()
    raise AssertionError("the mock server did not start")


class LayoutPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="layout-data-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.server, cls.url = start(cls.tmp)
        cls.addClassCleanup(lambda: (cls.server.kill(), cls.server.wait(10)))

    def test_the_arrangement_on_the_pages(self):
        found = (os.environ.get("TADAMOO_TEST_BROWSER", ""), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                 shutil.which("google-chrome") or "", shutil.which("chromium") or "")
        browser, node = next((p for p in found if p and os.path.exists(p)), None), shutil.which("node")
        if not browser or not node:
            self.skipTest("no headless browser or no node")
        run = subprocess.run([node, str(Path(__file__).with_name("layout_dom_check.js")), browser, self.url], capture_output=True, text=True, encoding="utf-8", timeout=90)
        got = json.loads(run.stdout)
        self.assertNotIn("failed", got)
        if (ROOT / "serve/web/layoutdata.js").read_text(encoding="utf-8").rstrip().endswith("window.LAYOUT = {};"):
            self.assertEqual(got["empty"], [False, 0, False])
        top, second, third = got["moved"][:3]
        self.assertNotIn("v:settings", top)
        self.assertNotIn("v:phone", top)
        self.assertEqual(second[-1], "v:settings")
        self.assertEqual(third.index("v:phone") + 1, third.index("s:settings/voice"))
        self.assertEqual(got["itself"], [False, True])
        self.assertTrue(got["link"][0].startswith(("s:settings/system", "e:s:settings/system")), got["link"])
        self.assertFalse(got["link"][1])
        self.assertEqual(got["steps"], [3, 2, 1])
        self.assertEqual(got["overlaps"], [True, 0])
        self.assertEqual(got["other"], ["view-hardware"])
        self.assertEqual(got["back"][:2], [False, 0])
        self.assertEqual((got["back"][2][0], got["back"][2][-1]), ("chat", "settings"))
        self.assertEqual(got["errors"], [])

    @unittest.skipUnless(gui_editor.here(), "the editor is not in this tree")
    def test_a_bad_save_is_refused_and_writes_nothing(self):
        files = [ROOT / "serve/web" / n for n in ("layoutdata.js", "custom.css")]
        before = [f.read_bytes() for f in files]
        for body in (b"{}", b"[]", b"nonsense", b'{"layout": {"tabs": [{"id": "<b>"}]}, "css": ""}', b'{"layout": {}, "css": 3}'):
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(urllib.request.Request(self.url + "api/gui-editor/save", body, {"Content-Type": "application/json"}))
            self.assertIn(e.exception.code, (400, 401, 403))
            e.exception.close()
        self.assertEqual([f.read_bytes() for f in files], before)


@unittest.skipUnless(gui_editor.here(), "the editor is not in this tree")
class EditorSaveTest(unittest.TestCase):
    def test_a_save_keeps_the_one_before_and_cannot_break_the_script(self):
        ed = gui_editor._editor()
        with tempfile.TemporaryDirectory() as d:
            web, history = Path(d, "web"), Path(d, "history")
            web.mkdir()
            (web / "layoutdata.js").write_text("old", encoding="utf-8")
            layout, css = ed.checked({"layout": {"tabs": [{"id": "v:chat", "bad": 1, "kids": [{"id": "e:v:chat#x", "text": "</script>\u2028"}]}], "x": 1}, "css": "a { color: red }"})
            self.assertEqual(layout, {"tabs": [{"id": "v:chat", "kids": [{"id": "e:v:chat#x", "text": "</script>\u2028"}]}]})
            first, second = ed.store(layout, css, web, history), ed.store({}, "", web, history)
            self.assertEqual(Path(first, "layoutdata.js").read_text(encoding="utf-8"), "old")
            kept = Path(second, "layoutdata.js").read_text(encoding="utf-8")
            self.assertNotIn("</", kept)
            self.assertNotIn("\u2028", kept)
            self.assertTrue((web / "layoutdata.js").read_text(encoding="utf-8").endswith("window.LAYOUT = {};\n"))

    def test_without_its_folder_there_is_no_editor(self):
        page = b"<head></head>"
        self.assertIn(b"gui-editor/editor.js", gui_editor.add_to(page))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(gui_editor, "FOLDER", Path(d)):
            self.assertFalse(gui_editor.here())
            self.assertEqual(gui_editor.add_to(page), page)


if __name__ == "__main__":
    unittest.main()
