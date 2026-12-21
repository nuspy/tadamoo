"""Learn a Skill, the parts that do not need the desktop: how keys become text and keys, the log of a recording, and the manager that starts, commands and stops a recorder (a stand-in
that writes the status file as the real one does)."""
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tadamoo.learn import events, keys, manager, web


class KeysTest(unittest.TestCase):
    def test_letters_are_chars_special_keys_and_shortcuts_are_keys(self):
        self.assertEqual(keys.classify(0x41, False, False, False, False, "a"), ("char", "a"))
        self.assertEqual(keys.classify(0x41, False, False, True, False, "A"), ("char", "A"))
        self.assertEqual(keys.classify(0x0D, False, False, False, False, "\r"), ("key", "enter"))
        self.assertEqual(keys.classify(0x09, False, False, True, False, "\t"), ("key", "shift+tab"))
        self.assertEqual(keys.classify(0x43, True, False, False, False, "\x03"), ("key", "ctrl+c"))
        self.assertEqual(keys.classify(0x73, False, True, False, False, ""), ("key", "alt+f4"))
        self.assertEqual(keys.classify(0x70, False, False, False, False, ""), ("key", "f1"))
        self.assertEqual(keys.classify(0x08, False, False, False, False, "\b"), ("backspace", ""))
        self.assertEqual(keys.classify(0x10, False, False, True, False, ""), ("ignore", ""))            # a modifier on its own
        self.assertEqual(keys.classify(0x20, False, False, False, False, " "), ("char", " "))

    def test_the_text_buffer_collects_edits_and_gives_back_what_it_holds(self):
        b = keys.TextBuffer()
        self.assertFalse(b)
        for i, c in enumerate("abcd"):
            b.feed(c, 1.0 + i)
        self.assertTrue(b.backspace())
        self.assertEqual(b.take(), ("abc", 1.0))
        self.assertFalse(b.backspace())                                    # nothing to take back: the key then stands as an event of its own
        self.assertFalse(b)


class LogTest(unittest.TestCase):
    def test_events_are_read_in_time_order_and_a_cut_line_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            log = events.EventLog(Path(d) / "events.jsonl")
            log.add("click", t=2.0, x=1)
            log.add("window", t=1.0, app="a.exe")
            log.add("text", t=1.5, value="x")
            log.close()
            with open(Path(d) / "events.jsonl", "a", encoding="utf-8") as f:
                f.write('{"kind": "key", "t"')                              # a run that was cut short
            got = events.read(Path(d) / "events.jsonl")
            self.assertEqual([e["kind"] for e in got], ["window", "text", "click"])
            log2 = events.EventLog(Path(d) / "x.jsonl")
            with self.assertRaises(ValueError):
                log2.add("nonsense")
            log2.close()

    def test_the_id_of_a_recording_is_checked_and_commands_are_read_once(self):
        rec_id = events.new_id("Carica il foglio")
        self.assertRegex(rec_id, r"^\d{8}-\d{6}-carica-il-foglio-[0-9a-f]{4}$")
        self.assertEqual(events.folder(rec_id, Path("X")), Path("X") / rec_id)
        for bad in ("..", "../x", "20260101-000000-../a-abcd", "x"):
            with self.assertRaises(ValueError):
                events.folder(bad)
        with tempfile.TemporaryDirectory() as d:
            events.send(Path(d), cmd="pause")
            events.send(Path(d), cmd="stop")
            first, n = events.commands(Path(d) / "control.jsonl", 0)
            self.assertEqual([c["cmd"] for c in first], ["pause", "stop"])
            self.assertEqual(events.commands(Path(d) / "control.jsonl", n), ([], 2))


class WebTest(unittest.TestCase):
    def test_the_address_gets_its_scheme_back(self):
        self.assertEqual(web.normalize_url("127.0.0.1:7266/learn_page.html"), "http://127.0.0.1:7266/learn_page.html")
        self.assertEqual(web.normalize_url("localhost/x"), "http://localhost/x")
        self.assertEqual(web.normalize_url("192.168.1.5/panel"), "http://192.168.1.5/panel")
        self.assertEqual(web.normalize_url("example.com/a?b=1"), "https://example.com/a?b=1")
        self.assertEqual(web.normalize_url("https://example.com"), "https://example.com")
        self.assertEqual(web.normalize_url("chrome://settings"), "chrome://settings")
        self.assertEqual(web.normalize_url("some words typed to search"), "")
        self.assertEqual(web.normalize_url(""), "")

    def test_page_and_element_as_a_replay_looks_for_them(self):
        self.assertEqual(web.page({"url": "example.com/a", "title": "Orders - Google Chrome"}), {"url": "https://example.com/a", "title": "Orders"})
        self.assertEqual(web.page({"url": "", "title": "x"}), {})
        self.assertEqual(web.page(None), {})
        self.assertEqual(web.element({"r": "Edit", "n": "Codice articolo", "id": "codice", "label": "Codice articolo"}), {"role": "textbox", "name": "Codice articolo", "dom_id": "codice"})
        self.assertEqual(web.element({"r": "Button", "n": "Aggiungi", "id": ""}), {"role": "button", "name": "Aggiungi"})
        self.assertEqual(web.element({"r": "Thumb", "n": "", "label": "Volume"}), {"role": "thumb", "name": "Volume"})


class FakeRecorder:
    """Writes status.json the way the recorder does, and ends when a stop arrives in control.jsonl."""

    def __init__(self, fail=False):
        self.fail, self.runs = fail, []

    def __call__(self, argv, cwd):
        rec = Path(argv[argv.index("--dir") + 1])
        self.runs.append(argv)

        def run():
            if self.fail:
                events.write_json(rec / "status.json", {"state": "failed", "notes": ["hook_failed"]})
                return
            seen, t0 = 0, time.time()
            while True:
                commands, seen = events.commands(rec / "control.jsonl", seen)
                stopping = any(c.get("cmd") == "stop" for c in commands)
                events.write_json(rec / "status.json", {"state": "stopped" if stopping else "recording", "seconds": int(time.time() - t0), "events": 3, "paused": False, "notes": []})
                if stopping or time.time() - t0 > 30:
                    return
                time.sleep(0.1)
        threading.Thread(target=run, daemon=True).start()
        return 1234


@unittest.skipUnless(os.name == "nt", "records on Windows for now")
class ManagerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def make(self, **kw):
        return manager.LearnManager(Path(self.tmp.name), spawn=FakeRecorder(**kw), python="py")

    def test_start_command_and_stop(self):
        m = self.make()
        started = m.start("Fogli di consegna", "it")
        self.assertEqual(started["state"], "recording")
        self.assertEqual(m.active(), started["id"])
        self.assertEqual(m.info()["status"]["state"], "recording")
        with self.assertRaises(manager.LearnError) as e:
            m.start("altra", "it")
        self.assertEqual(e.exception.code, "busy")
        self.assertEqual(m.command("mark", name="variable")["sent"], "mark")
        stopped = m.stop()
        self.assertEqual(stopped["state"], "stopped")
        self.assertIsNone(m.active())
        listing = m.info()["recordings"]
        self.assertEqual((listing[0]["name"], listing[0]["state"]), ("Fogli di consegna", "stopped"))

    def test_a_recorder_that_cannot_hook_the_keyboard_is_told_with_the_antivirus_advice(self):
        with self.assertRaises(manager.LearnError) as e:
            self.make(fail=True).start("x", "it")
        self.assertEqual(e.exception.code, "hook_failed")
        self.assertIn("antivirus", str(e.exception))

    def test_nothing_runs_to_command_or_stop(self):
        m = self.make()
        for call in (lambda: m.command("pause"), m.stop):
            with self.assertRaises(manager.LearnError) as e:
                call()
            self.assertEqual(e.exception.code, "idle")

    def test_a_status_that_is_not_refreshed_is_a_recorder_that_is_gone(self):
        m = self.make()
        started = m.start("x", "it")
        events.send(m.base / started["id"], cmd="stop")                    # the stand-in ends...
        time.sleep(0.5)
        status = m.base / started["id"] / "status.json"
        events.write_json(status, {"state": "recording", "seconds": 5, "events": 2})
        old = time.time() - 60
        os.utime(status, (old, old))                                      # ...and the file is a minute old
        self.assertIsNone(m.active())
        self.assertEqual(m.info()["recordings"][0]["state"], "lost")


class HelperTest(unittest.TestCase):
    def test_the_helper_starts_only_the_recorder(self):
        from tadamoo.desktop import helper
        h = helper.Helper()
        for bad in (["cmd", "/c", "calc"], ["python", "-c", "print(1)"], ["python", "-m", "other"], "tadamoo.learn.recorder"):
            with self.assertRaises(ValueError):
                h.do("learn_start", {"command": bad})
        with mock.patch.object(helper.subprocess, "Popen") as popen:
            popen.return_value.pid = 77
            self.assertEqual(h.do("learn_start", {"command": ["python", "-m", "tadamoo.learn.recorder", "--dir", "X"], "cwd": ""}), {"pid": 77})
        self.assertIn("learn_start", h.do("ping", {})["ops"])


if __name__ == "__main__":
    unittest.main()
