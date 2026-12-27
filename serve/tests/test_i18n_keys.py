"""No text of the page is written over by another one with the same key: in a JavaScript object the last one wins in silence."""
import re
import unittest
from collections import Counter
from pathlib import Path

I18N = (Path(__file__).resolve().parents[1] / "web" / "i18n.js").read_text(encoding="utf-8")


class KeysTest(unittest.TestCase):
    def test_no_key_is_there_twice_in_a_language(self):
        start = re.search(r"^\s*it: *\{", I18N[len(I18N) // 3:], re.M).start() + len(I18N) // 3
        for lang, text in (("en", I18N[:start]), ("it", I18N[start:])):
            keys = Counter(re.findall(r'(?:^|[,{])\s*"([A-Za-z0-9_.-]+)":\s*(?="|\(|`)', text, re.M))
            self.assertEqual(sorted(k for k, n in keys.items() if n > 1), [], lang)


if __name__ == "__main__":
    unittest.main()
