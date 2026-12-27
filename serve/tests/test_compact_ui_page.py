"""The dense desktop (serve/web/compact.css, compactui.js): the sheet is on a mouse and a wide window only, the message box and its controls are one block with one row, and the
hint and the voice line are tooltips of an icon, not lines."""
import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
CSS = (WEB / "compact.css").read_text(encoding="utf-8")
JS = (WEB / "compactui.js").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")


class CompactUiTest(unittest.TestCase):
    def test_it_is_a_desktop_sheet_loaded_after_the_others(self):
        self.assertTrue(CSS.lstrip().startswith("/*") and "@media (hover: hover) and (pointer: fine) and (min-width: 901px)" in CSS)
        self.assertEqual(CSS.count("@media"), 1, "everything is inside the one desktop query: a phone keeps its large targets")
        links = re.findall(r'href="web/([a-z\-]+\.css)"', HTML)
        self.assertEqual(links[-2:], ["compact.css", "custom.css"], "only the styles saved with the GUI editor come after it")
        self.assertIn("web/compactui.js", HTML)

    def test_the_composer_is_one_block_and_the_help_and_messages_are_icons_with_tooltips(self):
        for rule in (".composer .vcbar, .composer .crow { display: contents; }", ".hint { display: none; }", '.vcstate[data-bad="1"]::before { content: "⚠"'):
            self.assertIn(rule, CSS)
        for call in ('mirror("chat-hint", "prompt", "title")', 'mirror("vc-state", "vc-state", "title")'):
            self.assertIn(call, JS)


if __name__ == "__main__":
    unittest.main()
