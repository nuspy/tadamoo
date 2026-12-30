"""Log lines in the console: the levels the server writes are the ones the page styles, counts and shows."""
import json
import subprocess
import unittest

from serve.tests.console_harness import APP_CSS, NODE, ROOT
from serve.util.loglevel import ERR, INFO, WARN


class LogLevelsAndPolling(unittest.TestCase):
    def test_css_matches_server_log_levels(self):
        self.assertIn(f".ln.{WARN} .lv", APP_CSS)
        self.assertIn(f".ln.{ERR} .lv", APP_CSS)
        self.assertNotIn(".ln.error", APP_CSS)
        self.assertNotIn(".ln.warning", APP_CSS)

    @unittest.skipUnless(NODE, "needs node")
    def test_the_log_pane_follows_what_the_server_sends(self):
        r = subprocess.run([NODE, str(ROOT / "serve" / "tests" / "console_logs_check.js"),
                            str(ROOT / "serve" / "web" / "app.js"), str(ROOT / "serve" / "web" / "i18n.js")],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout)
        placeholder = {"classes": ["empty"], "text": ["No log lines yet."], "levels": [""], "count": "0 lines"}
        self.assertEqual(o["firstPath"], "api/logs?after=0")
        self.assertEqual(o["empty"], placeholder)
        self.assertEqual(o["lines"], {"classes": [f"ln {INFO}", f"ln {WARN}", f"ln {ERR}"], "text": ["", "", ""],
                                      "levels": ["INF", "WRN", "ERR"], "count": "3 lines"})
        # an answer with no new lines changes nothing, and the next request goes on from the last id
        self.assertEqual({k: v for k, v in o["sameAgain"].items() if k != "path"}, o["lines"])
        self.assertEqual(o["sameAgain"]["path"], "api/logs?after=3")
        # a server that restarted counts from 0 again: the pane starts over
        self.assertEqual({k: v for k, v in o["restarted"].items() if k != "path"}, placeholder)


if __name__ == "__main__":
    unittest.main()
