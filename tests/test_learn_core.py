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

import wave

import numpy as np

from tadamoo.learn import events, keys, manager, narration, web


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


class NarrationTest(unittest.TestCase):
    @staticmethod
    def stream(parts):
        """parts: (seconds, loudness) one after the other; speech is a tone, quiet is a little noise."""
        rate, rng, out = narration.RATE, np.random.default_rng(1), []
        for seconds, loud in parts:
            n = int(seconds * rate)
            tone = np.sin(2 * np.pi * 220 * np.arange(n) / rate) * loud if loud else 0
            out.append((tone + rng.normal(0, 0.001, n)).astype(np.float32))
        return np.concatenate(out)

    def sentences(self, audio):
        seg, found, size = narration.Segmenter(), [], 480
        for i in range(0, len(audio), size):
            found += seg.push(audio[i:i + size], i / narration.RATE)
        last = seg.flush()
        return found + ([last] if last else [])

    def test_sentences_are_cut_at_the_pauses_with_their_times(self):
        got = self.sentences(self.stream([(1.0, 0), (1.5, 0.2), (1.5, 0), (1.0, 0.2), (1.2, 0)]))
        self.assertEqual(len(got), 2)
        (s1, e1, a1), (s2, e2, a2) = got
        self.assertAlmostEqual(s1, 0.8, delta=0.15)                      # a little before the tone begins
        self.assertAlmostEqual(e1, 2.7, delta=0.3)
        self.assertAlmostEqual(s2, 3.8, delta=0.2)
        self.assertGreater(len(a1), int(1.4 * narration.RATE))
        self.assertGreater(len(a2), int(0.9 * narration.RATE))

    def test_a_click_of_noise_is_not_a_sentence_and_the_last_sentence_is_kept(self):
        self.assertEqual(self.sentences(self.stream([(1.0, 0), (0.1, 0.3), (2.0, 0)])), [])
        got = self.sentences(self.stream([(0.5, 0), (1.0, 0.2)]))        # the stream ends in the middle of a sentence
        self.assertEqual(len(got), 1)

    def test_a_sentence_is_written_as_a_wav_file(self):
        with tempfile.TemporaryDirectory() as d:
            narration.write_wav(Path(d) / "v" / "0001.wav", self.stream([(0.5, 0.2)]))
            with wave.open(str(Path(d) / "v" / "0001.wav")) as f:
                self.assertEqual((f.getframerate(), f.getnchannels(), f.getnframes()), (16000, 1, 8000))

    def test_the_phrases_that_say_how_the_work_is_built(self):
        k = narration.keywords
        self.assertEqual(k("Questo cambia ogni volta, comincia un ciclo."), ["variable", "loop_start"])
        self.assertEqual(k("Ok, fine del ciclo!"), ["loop_end"])
        self.assertEqual(k("Aspetta che compaia la finestra"), ["wait"])
        self.assertEqual(k("se è vuoto salta"), ["if_empty"])
        self.assertEqual(k("This changes every time. For each row, wait until it loads."), ["variable", "loop_start", "wait"])
        self.assertEqual(k("If it's empty, skip."), ["if_empty"])
        self.assertEqual(k("questa è la password"), ["secret"])
        self.assertEqual(k("prendilo dalla foto del foglio"), ["photo"])
        self.assertEqual(k("clicco sul pulsante Aggiungi"), [])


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


class FakeSpeech:
    def __init__(self, words=None, down=None):
        self.words, self.down, self.asked = words or {}, down, []

    def check(self):
        if self.down:
            raise RuntimeError(self.down)

    def transcribe(self, path, lang=""):
        self.asked.append((Path(path).name, lang))
        return self.words.get(Path(path).name, "")


class NarrateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.rec = self.base / events.new_id("voce")
        (self.rec / "voice").mkdir(parents=True)
        events.write_json(self.rec / "meta.json", {"name": "voce", "lang": "it"})
        log = events.EventLog(self.rec / "events.jsonl")
        log.add("window", t=0.1, app="a.exe")
        log.add("click", t=5.0)
        log.close()
        rows = [{"n": 1, "t": 1.0, "end": 3.0, "file": "voice/0001.wav"}, {"n": 2, "t": 4.0, "end": 6.0, "file": "voice/0002.wav"}, {"n": 3, "t": 8.0, "end": 8.6, "file": "voice/0003.wav"}]
        (self.rec / "voice" / "utterances.jsonl").write_text(chr(10).join(json.dumps(r) for r in rows) + chr(10), encoding="utf-8")

    def test_the_words_become_events_at_the_time_of_each_sentence(self):
        speech = FakeSpeech({"0001.wav": "Questo cambia ogni volta.", "0002.wav": "Comincia un ciclo", "0003.wav": ""})
        m = manager.LearnManager(self.base, speech=speech)
        self.assertEqual(m.narrate(self.rec.name)["state"], "done")
        got = [(e["kind"], e["t"], e.get("text"), e.get("keywords")) for e in events.read(self.rec / "events.jsonl")]
        self.assertEqual(got, [("window", 0.1, None, None), ("narration", 1.0, "Questo cambia ogni volta.", ["variable"]), ("narration", 4.0, "Comincia un ciclo", ["loop_start"]), ("click", 5.0, None, None)])
        self.assertEqual(speech.asked[0], ("0001.wav", "it"))
        self.assertEqual(events.read_json(self.rec / "narration.json")["total"], 3)
        speech.asked.clear()
        m.narrate(self.rec.name)                                           # a second time writes nothing again: the empty sentence is asked again, the others are not
        self.assertEqual([a[0] for a in speech.asked], ["0003.wav"])
        self.assertEqual(len([e for e in events.read(self.rec / "events.jsonl") if e["kind"] == "narration"]), 2)

    def test_a_recognizer_that_is_not_there_is_said_with_its_reason_and_nothing_is_lost(self):
        m = manager.LearnManager(self.base, speech=FakeSpeech(down="the speech to text model is not loaded"))
        status = m.narrate(self.rec.name)
        self.assertEqual((status["state"], status["reason"]), ("unavailable", "the speech to text model is not loaded"))
        self.assertEqual([e["kind"] for e in events.read(self.rec / "events.jsonl")], ["window", "click"])
        self.assertTrue((self.rec / "voice" / "utterances.jsonl").is_file())          # the sentences stay: it can be tried again
        self.assertEqual(m.info()["recordings"][0]["narration"]["state"], "unavailable")

    def test_a_recording_without_a_voice_has_nothing_to_write(self):
        (self.rec / "voice" / "utterances.jsonl").unlink()
        self.assertFalse(manager.LearnManager(self.base, speech=FakeSpeech()).narrate_later(self.rec.name))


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
