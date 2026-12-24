"""The Loader's fields for the options of the upstream merge: disk KV, the socket and the log colours, the diagnostics, and the cache and image options."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from serve import settings  # noqa: E402

WEB = Path(__file__).resolve().parents[1] / "web"


class Values(unittest.TestCase):
    def test_what_each_field_takes(self):
        ok = (("engine", "kv-disk", " D:/kv ", "D:/kv"), ("server", "listen-fd", 3, 3), ("server", "log-colors", "Off", "off"),
              ("engine", "diag-gpu-check", True, True), ("engine", "diag-tier-ram", -1, -1), ("engine", "diag-rows", "8", 8),
              ("engine", "diag-dump", "d.bin", "d.bin"), ("engine", "diag-tensor-link", "P2P", "p2p"),
              ("engine", "conversation-cache-page-lock", "off", "off"), ("engine", "late-edit-checkpoint", True, True),
              ("server", "vision-cache-mib", 0, 0), ("server", "terse", True, True))
        for section, key, given, want in ok:
            with self.subTest(key=key):
                self.assertEqual(settings.check_value(section, key, given), want)
        bad = (("engine", "kv-disk", ""), ("server", "listen-fd", -1), ("server", "log-colors", "blue"),
               ("engine", "diag-gpu-check", 1), ("engine", "diag-gpu-cut", -1), ("engine", "diag-tensor-link", "nvlink"),
               ("engine", "conversation-cache-page-lock", True), ("server", "terse", "yes"))
        for section, key, given in bad:
            with self.subTest(key=key, value=given), self.assertRaises(ValueError):
                settings.check_value(section, key, given)

    def test_the_loader_saves_them(self):
        for key in ("kv-disk", "diag-batch-check", "diag-tensor-link", "conversation-cache-page-lock", "late-edit-checkpoint"):
            self.assertIn(("engine", key), settings.LOADER_FIELDS)
        for key in ("listen-fd", "log-colors", "vision-cache-mib", "terse"):
            self.assertIn(("server", key), settings.LOADER_FIELDS)


class Page(unittest.TestCase):
    def test_every_field_of_the_loader_has_its_text_in_both_languages(self):
        import re
        js = (WEB / "loader.js").read_text(encoding="utf-8")
        i18n = (WEB / "i18n.js").read_text(encoding="utf-8")
        names = re.findall(r'\{ group: "(?:diag|server|cache)", name: "((?:engine|server)\.[a-z0-9-]+)"', js)
        self.assertTrue(names)
        for name in names:
            self.assertEqual(i18n.count(f'"f.{name}"'), 2, name)
            self.assertEqual(i18n.count(f'"h.{name}"'), 2, name)


if __name__ == "__main__":
    unittest.main()
