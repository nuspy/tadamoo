"""The reply length of a model: the number written by hand is the only limit; what an old method measured is stored but nothing may read it."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from serve import ROOT, lengthprobe, userdata
from serve.engine.mock import MockEngine
from serve.frontend import ChatTemplate
from serve.service import Service
from serve.util.text import ByteTokenizer

JS = (ROOT / "serve" / "web" / "loader.js").read_text(encoding="utf-8")
I18N = (ROOT / "serve" / "web" / "i18n.js").read_text(encoding="utf-8")

OLD_MEASURE = {"reliable_tokens": 30_000, "reliable_words": 23_431, "first_stop_tokens": 1_560, "natural_tokens": 17_599, "natural_words": 13_772,
               "observed_max_tokens": 37_092, "bounded": True, "reached_cap": True, "stopped_by": "cap", "complete": True}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(userdata, "path", lambda name: Path(self.tmp.name) / name)
        p.start()
        self.addCleanup(p.stop)
        self.facts = {"name": "Qwen3.8-Flash-Next", "path": str(Path(self.tmp.name) / "m.basalt"), "meta_hash": "abc123"}
        Path(self.facts["path"]).write_bytes(b"x" * 10)

    def old_record(self, **extra):
        rung = {"prompt": "entries", "cap": 30_000, "tokens": 17_599, "clean_tokens": 17_599, "first_stop_tokens": 1_560, "pieces": 34}
        return {"version": lengthprobe.VERSION, "model": lengthprobe.identity(self.facts, quant="IQ4_XS"), "rungs": [rung], **OLD_MEASURE, **extra}


class Record(Base):
    def test_the_record_names_the_model_in_full_and_survives_a_read(self):
        model = lengthprobe.identity(self.facts, quant="IQ3_XXS")
        self.assertEqual((model["name"], model["quant"], model["size_bytes"], model["meta_hash"]), ("Qwen3.8-Flash-Next", "IQ3_XXS", 10, "abc123"))
        self.assertTrue(Path(model["path"]).is_absolute() and model["path"].endswith("m.basalt") and model["modified"])
        lengthprobe.write("abc123", self.old_record())
        self.assertEqual(lengthprobe.read("abc123")["model"]["path"], model["path"])
        self.assertIsNone(lengthprobe.read("nothing"))

    def test_a_record_of_an_older_version_is_not_used(self):
        for old in (1, 2):
            lengthprobe.write("abc123", {**self.old_record(), "version": old})
            self.assertIsNone(lengthprobe.read("abc123"))

    def test_only_the_number_written_by_hand_is_the_limit_whatever_was_measured(self):
        lengths = lengthprobe.Lengths(lambda: self.facts)
        self.assertEqual(lengths.limit_tokens(), 0)
        lengths.set(self.old_record())
        self.assertEqual(lengths.limit_tokens(), 0)                                  # 30,000 and 37,092 were measured: they are not a limit
        lengths.set(self.old_record(manual_limit_tokens=15_000))
        self.assertEqual(lengths.limit_tokens(), 15_000)
        self.assertFalse(hasattr(lengths, "note"))                                  # no reply raises it by use

    def test_writing_the_number_by_hand_makes_the_record_and_clears_it(self):
        lengths = lengthprobe.Lengths(lambda: self.facts)
        summary = lengths.set_manual(15_000)
        self.assertEqual((summary["known"], summary["limit_tokens"], summary["manual_limit_tokens"]), (True, 15_000, 15_000))
        saved = lengthprobe.read("abc123")
        self.assertEqual((saved["manual_limit_tokens"], saved["model"]["name"]), (15_000, "Qwen3.8-Flash-Next"))
        fresh = lengthprobe.Lengths(lambda: self.facts)
        fresh.attach()
        self.assertEqual(fresh.limit_tokens(), 15_000)
        self.assertEqual(lengths.set_manual(0)["limit_tokens"], 0)
        with self.assertRaises(ValueError):
            lengths.set_manual(-1)
        with self.assertRaises(ValueError):
            lengthprobe.Lengths(lambda: {}).set_manual(100)                         # no model is loaded


class TripwireTests(Base):
    """What an old method measured is stored, but nothing may read it: a read raises and says who asked."""

    def test_a_loaded_record_raises_and_logs_who_read_a_measured_number(self):
        lengthprobe.write("abc123", self.old_record())
        loaded = lengthprobe.Lengths(lambda: self.facts).attach()
        for key in ("first_stop_tokens", "natural_tokens", "natural_words", "reliable_tokens", "reliable_words", "observed_max_tokens"):
            with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(lengthprobe.TripwireError):
                loaded[key] > 0
            self.assertIn(f"{key} was read by", err.getvalue())
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(lengthprobe.TripwireError):
            int(loaded["rungs"][0]["first_stop_tokens"])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(lengthprobe.TripwireError):
            f"{loaded['first_stop_tokens']}"
        self.assertIn("was read by", (Path(self.tmp.name) / "lengths" / "tripwire.log").read_text(encoding="utf-8"))

    def test_the_summary_that_the_status_and_the_loader_use_carries_no_measure_and_the_file_keeps_it(self):
        lengthprobe.write("abc123", self.old_record())
        lengths = lengthprobe.Lengths(lambda: self.facts)
        lengths.attach()
        summary = lengths.summary()
        json.dumps(summary)
        self.assertEqual(sorted(summary), ["known", "limit_tokens", "manual_limit_tokens", "model"])
        lengths.set_manual(15_000)                                                  # a rewrite of the record keeps the stored numbers
        saved = json.loads((Path(self.tmp.name) / "lengths" / "abc123.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["first_stop_tokens"], saved["reliable_tokens"], saved["observed_max_tokens"], saved["rungs"][0]["first_stop_tokens"]),
                         (1_560, 30_000, 37_092, 1_560))
        self.assertEqual(lengths.limit_tokens(), 15_000)


class Status(Base):
    def test_the_status_and_the_page_carry_only_the_limit_and_where_it_comes_from(self):
        tok = ByteTokenizer()
        svc = Service(MockEngine(tok, "ok", max_context=32768), tok, ChatTemplate.from_file(ROOT / "serve" / "chat_template.jinja"))
        self.assertEqual(svc.v1_status()["length"], {"known": False})
        svc.lengths = lengthprobe.Lengths(lambda: self.facts)
        svc.lengths.set_manual(15_000)
        self.assertEqual(svc.v1_status()["length"]["limit_tokens"], 15_000)
        for key in ("ln.title", "ln.limit", "ln.general", "ln.help", "ln.set.limit", "ln.set.save", "ln.set.saved", "ld.step.length"):
            self.assertEqual(I18N.count(f'"{key}":'), 2, key)
        for gone in ("ln.words", "ln.natural", "ln.tries", "ln.first", "ln.measure", "ln.stop", "f.server.measure-length"):
            self.assertEqual(I18N.count(f'"{gone}":'), 0, gone)
        for gone in ("first_stop", "natural_tokens", "reliable_words", "measureLength", 'data-act="length"'):
            self.assertNotIn(gone, JS)
        self.assertIn("api/loader/length", JS)


if __name__ == "__main__":
    unittest.main()
