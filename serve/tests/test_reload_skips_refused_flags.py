from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from serve import supervisor  # noqa: E402


class ReloadSkipsRefusedFlags(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        model = Path(self.dir.name) / "m.basalt"
        model.write_bytes(b"x")
        self.path = os.path.join(self.dir.name, "config.json")
        Path(self.path).write_text(json.dumps({"version": 2, "server": {}, "engine": {"kv": "int8", "prefill": "auto"},
                                               "models": [{"model": str(model)}]}), encoding="utf-8")
        self.argv = ["--engine-bin", "engine.exe", "--config", self.path]

    def words_of(self, refuses: set[str]):
        sup = supervisor.Supervisor(mock.Mock(), self.argv, mock=False)
        out = io.StringIO()
        with mock.patch.object(supervisor, "flag_refused", lambda binary, path, group: group[0] in refuses), contextlib.redirect_stdout(out):
            _, words = sup._parse()
        return words, out.getvalue()

    def test_a_flag_the_model_refuses_is_dropped_and_named_as_at_the_start(self):
        words, said = self.words_of({"--prefill"})
        self.assertNotIn("--prefill", words)
        self.assertIn("--kv", words)
        self.assertIn("prefill from the top level: this model has no such flag, skipped", said)

    def test_a_flag_the_model_takes_stays(self):
        words, said = self.words_of(set())
        self.assertIn("--prefill", words)
        self.assertEqual(said, "")


if __name__ == "__main__":
    unittest.main()
