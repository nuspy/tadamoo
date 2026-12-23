"""The first-run wizard speaks Italian when the page does: its sentences are in an English-keyed dictionary in setup.js (tr, tx), and a sentence with values keeps the same
{0}, {1} in both languages."""
import json
import re
import subprocess
import shutil
import unittest
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "web" / "setup.js").read_text(encoding="utf-8")


def dictionary() -> dict:
    start = JS.index("const IT = {") + len("const IT = ")
    end = JS.index("\n  };", start) + 4
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("no node")
    out = subprocess.run([node, "-e", "console.log(JSON.stringify(" + JS[start:end] + "))"], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return json.loads(out)


class WizardItalianTest(unittest.TestCase):
    def test_every_sentence_has_an_italian_one_with_the_same_values(self):
        it = dictionary()
        self.assertGreater(len(it), 150)
        for en, it_text in it.items():
            self.assertTrue(it_text.strip(), en)
            self.assertEqual(sorted(re.findall(r"\{\d+\}", en)), sorted(re.findall(r"\{\d+\}", it_text)), en)
            self.assertNotEqual(en, it_text) if len(en) > 12 else None

    def test_the_helpers_translate_what_a_person_reads(self):
        for text in ('e.textContent = tr(v)', 'tr(String(c))', 'm.textContent = tr(text || "")', 'tx("Step {0} of {1}", pos, vis.length)', "tx(\"{0} free\", GB(d.free))"):
            self.assertIn(text, JS)


if __name__ == "__main__":
    unittest.main()
