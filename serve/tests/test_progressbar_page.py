"""The progress bar that every download and install shows (serve/web/progressbar.js): one component, used by the model downloads and by the environment installs,
with the server's parts and byte counts behind it."""
import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
PB = (WEB / "progressbar.js").read_text(encoding="utf-8")
CSS = (WEB / "progressbar.css").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")


class ProgressBarPageTest(unittest.TestCase):
    def test_the_bar_fills_says_bytes_and_parts_and_offers_stop_and_retry(self):
        for text in ('role", "progressbar"', "aria-valuenow", "pb-fill", "T(\"pb.of\"", "T(\"pb.parts\"", "pb-part", "T(\"pb.stop\")", "T(\"pb.retry\")", "role\", \"alert\""):
            self.assertIn(text, PB)
        self.assertIn(".pb-fill", CSS)
        self.assertIn("prefers-reduced-motion", CSS)

    def test_every_phrase_it_uses_exists_in_both_languages(self):
        keys = set(re.findall(r'T\("(pb\.[a-z.]+?)(?:"|\.\" \+)', PB)) | {f"pb.phase.{p}" for p in ("waiting", "download", "install", "verify", "start", "done", "failed", "cancelled")} \
            | {f"pb.part.{p}" for p in ("done", "running", "pending", "failed")}
        for key in keys - {"pb.part", "pb.phase"}:                                      # the two prefixes of the keys built from a state
            self.assertEqual(I18N.count(f'"{key}":'), 2, key)

    def test_the_pages_that_download_use_it_and_load_it_first(self):
        self.assertLess(HTML.index("web/progressbar.js"), HTML.index("web/voicedl.js"))
        self.assertIn("progressbar.css", HTML)
        for page in ("voicedl.js", "voiceenv.js", "download.js", "models.js", "decision.js", "llamacpp.js", "skills.js", "engines.js", "rea.js", "ragdb.js"):
            self.assertIn("window.ProgressBar.render(", (WEB / page).read_text(encoding="utf-8"), page)


if __name__ == "__main__":
    unittest.main()
