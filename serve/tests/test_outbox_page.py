"""Settings > Network > Outbox: every string in both languages, the files loaded, nothing a message says goes into HTML."""
import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
HTML = (WEB / "index.html").read_text(encoding="utf-8")
JS = (WEB / "outbox.js").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")


class PageTest(unittest.TestCase):
    def test_the_section_and_its_files_are_in_the_page(self):
        for piece in ('id="ob-root"', 'href="web/outbox.css"', 'src="web/outbox.js"'):
            self.assertIn(piece, HTML)
        self.assertIn('data-sub="network" id="outbox-section"', HTML)

    def test_every_string_is_in_both_languages(self):
        used = set(re.findall(r'"(ob\.[a-z.]+)"', JS)) | set(re.findall(r'data-t="(ob\.[a-z.]+)"', HTML))
        self.assertGreater(len(used), 25)
        for key in used:
            self.assertEqual(I18N.count(f'"{key}":'), 2, key)

    def test_what_a_message_says_is_text(self):
        self.assertNotRegex(JS, r"innerHTML|insertAdjacentHTML|outerHTML")
