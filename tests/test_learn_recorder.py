"""Learn a Skill, the recorder on the real desktop: a small Windows form, a recorder process, and the keyboard and the mouse driven by SendInput as a person would. It checks what the
log says: the window, the clicks with the elements under them, the text typed in each field, the keys, and that the password typed is nowhere in the log.

This takes the mouse and the keyboard of the machine for about twenty seconds, so it runs only when asked: TADAMOO_DESKTOP_TESTS=1."""
import ctypes
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from ctypes import wintypes as w
from pathlib import Path

from tadamoo.learn import events

ROOT = Path(__file__).resolve().parents[1]
ENABLED = os.name == "nt" and os.environ.get("TADAMOO_DESKTOP_TESTS") == "1"


def wait_for(check, seconds, what):
    end = time.time() + seconds
    while time.time() < end:
        got = check()
        if got:
            return got
        time.sleep(0.1)
    raise AssertionError("never: " + what)


if os.name == "nt":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SetProcessDPIAware()                                      # real pixels, as the recorder and the form see the screen
    MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x2, 0x4

    def click(x, y):
        user32.SetCursorPos(x, y)
        time.sleep(0.15)
        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(0.05)
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(0.3)

    def key(vk, up=False):
        user32.keybd_event(vk, 0, 0x2 if up else 0, 0)

    def type_text(text):
        for ch in text:
            code = user32.VkKeyScanW(ord(ch))
            vk, shift = code & 0xFF, bool(code & 0x100)
            if shift:
                key(0x10)
            key(vk)
            key(vk, True)
            if shift:
                key(0x10, True)
            time.sleep(0.04)

    def press(vk):
        key(vk)
        key(vk, True)
        time.sleep(0.2)


@unittest.skipUnless(ENABLED, "needs the desktop: set TADAMOO_DESKTOP_TESTS=1")
class RecorderOnTheDesktopTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(os.environ.get("LEARN_TEST_KEEP") or self.tmp.name) / "rec"
        self.dir.mkdir()
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)

    def start(self, cmd, **kw):
        p = subprocess.Popen(cmd, **kw)
        self.procs.append(p)
        return p

    def test_what_is_done_in_a_form_is_in_the_log(self):
        recorder = self.start([sys.executable, "-m", "tadamoo.learn.recorder", "--dir", str(self.dir), "--lang", "en"], cwd=str(ROOT))
        wait_for(lambda: events.read_json(self.dir / "status.json").get("state") == "recording", 40, "the recorder starts")
        bounds = Path(self.tmp.name) / "form.json"
        self.start(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tests" / "learn_form.ps1"), "-Out", str(bounds)])
        form = wait_for(lambda: json.loads(bounds.read_text(encoding="utf-8")) if bounds.exists() and bounds.stat().st_size else None, 60, "the form shows")
        time.sleep(1.5)                                       # the probe is up and the window is in front
        click(*form["codice"])
        type_text("ABC123")
        press(0x09)                                           # Tab, to the password field
        type_text("S3cret!x")
        click(*form["aggiungi"])
        click(*form["codice"])
        type_text("X9")
        press(0x0D)                                           # Enter
        time.sleep(1.0)
        events.send(self.dir, cmd="stop")
        wait_for(lambda: events.read_json(self.dir / "status.json").get("state") == "stopped", 30, "the recorder stops")
        recorder.wait(timeout=20)

        raw = (self.dir / "events.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("S3cret", raw)                       # the password is nowhere in the log
        log = events.read(self.dir / "events.jsonl")
        windows = [e for e in log if e["kind"] == "window" and e.get("title") == "Prova Learn"]
        self.assertTrue(windows, [e for e in log if e["kind"] == "window"])
        self.assertEqual(windows[0]["app"], "powershell.exe")
        clicks = [e for e in log if e["kind"] == "click"]
        who = [((c["element"] or {}).get("label") or (c["element"] or {}).get("n"), "EDIT" in ((c["element"] or {}).get("cls") or ""), "BUTTON" in ((c["element"] or {}).get("cls") or "")) for c in clicks]
        self.assertEqual(who, [("Codice", True, False), ("Aggiungi", False, True), ("Codice", True, False)], who)
        self.assertEqual((clicks[0]["element"] or {}).get("win"), "Prova Learn")
        self.assertTrue(all(c.get("frame") and (self.dir / c["frame"]).stat().st_size > 100 for c in clicks), [c.get("frame") for c in clicks])         # a small picture of each element clicked
        texts = [e for e in log if e["kind"] == "text"]
        seen = [((e.get("field") or {}).get("label"), e.get("value"), e.get("secret")) for e in texts]
        self.assertEqual(seen, [("Codice", "ABC123", None), ("Password", None, True), ("Codice", "X9", None)], seen)
        self.assertTrue((texts[1].get("field") or {}).get("pw"))
        self.assertEqual((texts[1].get("field") or {}).get("n"), "")                     # a field that hides its text does not give its name away either
        self.assertEqual([e["key"] for e in log if e["kind"] == "key"], ["tab", "enter"])
        self.assertEqual(log[-1]["kind"], "end")


    def test_the_hot_keys_mark_pause_and_stop(self):
        recorder = self.start([sys.executable, "-m", "tadamoo.learn.recorder", "--dir", str(self.dir), "--lang", "en"], cwd=str(ROOT))
        status = lambda: events.read_json(self.dir / "status.json")
        wait_for(lambda: status().get("state") == "recording", 40, "the recorder starts")

        def chord(letter):
            for vk in (0x11, 0x12, ord(letter)):
                key(vk)
            for vk in (ord(letter), 0x12, 0x11):
                key(vk, True)
            time.sleep(1.2)
        chord("V")                                            # Ctrl+Alt+V: the value just typed changes
        chord("P")
        self.assertEqual(status().get("state"), "paused")
        chord("P")
        self.assertEqual(status().get("state"), "recording")
        chord("L")                                            # Ctrl+Alt+L: stop
        wait_for(lambda: status().get("state") == "stopped", 20, "the hot key stops it")
        recorder.wait(timeout=20)
        marks = [(e.get("name"), e.get("note")) for e in events.read(self.dir / "events.jsonl") if e["kind"] == "mark"]
        self.assertEqual(marks, [("variable", None), ("gap", "resume")])


@unittest.skipUnless(os.name == "nt", "the recorder is for Windows")
class MicWorkerTest(unittest.TestCase):
    """The voice path of the recorder without a microphone: chunks handed over as the callback of the stream does, a pause in the middle, the sentences that come out."""

    def test_sentences_become_files_with_their_times_and_a_pause_drops_what_is_heard(self):
        import numpy as np
        from tadamoo.learn import narration
        from tadamoo.learn.recorder import Recorder
        with tempfile.TemporaryDirectory() as d:
            rec = Recorder(Path(d), "en", mic=False)
            try:
                rec.start_mic_worker()
                rate = narration.RATE
                rng = np.random.default_rng(3)

                def feed(seconds, loud):
                    n = int(seconds * rate)
                    tone = np.sin(2 * np.pi * 200 * np.arange(n) / rate) * loud if loud else 0
                    audio = (tone + rng.normal(0, 0.001, n)).astype(np.float32).reshape(-1, 1)
                    for i in range(0, n, 480):
                        rec._mic_chunk(audio[i:i + 480], len(audio[i:i + 480]), None, None)
                        time.sleep(0.003)
                feed(0.5, 0)
                feed(1.2, 0.2)
                feed(1.0, 0)
                rec.paused = True
                feed(1.5, 0.2)                                         # said while paused: not kept
                rec.paused = False
                feed(1.0, 0)
                feed(1.0, 0.2)
                rec.stop_mic()
                rows = [json.loads(l) for l in (Path(d) / "voice" / "utterances.jsonl").read_text(encoding="utf-8").splitlines()]
                self.assertEqual([r["file"] for r in rows], ["voice/0001.wav", "voice/0002.wav"], rows)
                self.assertTrue(all((Path(d) / r["file"]).stat().st_size > 10000 for r in rows))
                self.assertLess(rows[0]["t"], rows[1]["t"])
                self.assertEqual(rec.sentences, 2)
            finally:
                rec.probe.close()
                rec.log.close()


def chrome_path():
    for base in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", ""), os.environ.get("LOCALAPPDATA", "")):
        p = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
        if base and p.exists():
            return str(p)
    return shutil.which("chrome") or ""


@unittest.skipUnless(ENABLED and chrome_path(), "needs the desktop and Chrome: set TADAMOO_DESKTOP_TESTS=1")
class RecorderInABrowserTest(RecorderOnTheDesktopTest):
    """The same things on a web page: the log carries the address of the page and, for every click and every text, the role and name of the element as the page exposes them."""

    def test_what_is_done_in_a_form_is_in_the_log(self):
        raise unittest.SkipTest("this is the form test of the desktop class")

    def test_the_hot_keys_mark_pause_and_stop(self):
        raise unittest.SkipTest("this is the hot key test of the desktop class")

    def test_what_is_done_on_a_page_is_in_the_log(self):
        rects = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = (ROOT / "tests" / "learn_page.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                rects.update(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0))))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        port = server.server_address[1]

        recorder = self.start([sys.executable, "-m", "tadamoo.learn.recorder", "--dir", str(self.dir), "--lang", "en"], cwd=str(ROOT))
        wait_for(lambda: events.read_json(self.dir / "status.json").get("state") == "recording", 40, "the recorder starts")
        self.start([chrome_path(), f"--user-data-dir={Path(self.tmp.name) / 'chrome'}", "--no-first-run", "--no-default-browser-check", "--disable-features=Translate,TranslateUI",
                    "--new-window", "--window-position=100,100", "--window-size=1000,700", f"http://127.0.0.1:{port}/learn_page.html"])
        wait_for(lambda: rects.get("codice"), 60, "the page shows")
        time.sleep(1.5)
        click(*rects["codice"])
        type_text("ABC123")
        press(0x09)
        type_text("S3cret!x")
        click(*rects["aggiungi"])
        time.sleep(1.5)
        events.send(self.dir, cmd="stop")
        wait_for(lambda: events.read_json(self.dir / "status.json").get("state") == "stopped", 30, "the recorder stops")
        recorder.wait(timeout=20)

        raw = (self.dir / "events.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("S3cret", raw)
        log = events.read(self.dir / "events.jsonl")
        pages = [e for e in log if e["kind"] == "page"]
        self.assertTrue(pages, [e["kind"] for e in log])
        self.assertEqual((pages[0]["url"], pages[0]["title"]), (f"http://127.0.0.1:{port}/learn_page.html", "Prova Learn pagina"))
        self.assertTrue(any(e["kind"] == "window" and e["app"] == "chrome.exe" and e["browser"] for e in log))
        clicks = [e["element"]["web"] for e in log if e["kind"] == "click" and (e["element"] or {}).get("web")]
        self.assertEqual(clicks, [{"role": "textbox", "name": "Codice articolo", "dom_id": "codice"}, {"role": "button", "name": "Aggiungi", "dom_id": "add"}], clicks)
        texts = [(e["field"]["web"]["name"] if e.get("value") else None, e.get("value"), e.get("secret")) for e in log if e["kind"] == "text"]
        self.assertEqual(texts, [("Codice articolo", "ABC123", None), (None, None, True)], texts)
        self.assertEqual([e["key"] for e in log if e["kind"] == "key"], ["tab"])


if __name__ == "__main__":
    unittest.main()
