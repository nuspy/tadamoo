"""Required actions show a question whole: its first line as the title, every other line as the text, nothing cut."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from serve import actions  # noqa: E402

LISTING = "\n".join(f"{i}. candidate-{i} (mcp, registry, 1.0.{i}) score 7{i}/100: " + "facts " * 60 + f"| runs: npx -y candidate-{i}"
                    for i in range(1, 6))


class Whole(unittest.TestCase):
    def test_the_first_line_is_the_title_and_the_rest_the_text(self):
        self.assertEqual(actions._split_question("Install which one?\n1. a\n2. b"), ("Install which one?", "1. a\n2. b"))
        self.assertEqual(actions._split_question("  One line  "), ("One line", ""))

    def test_a_long_question_from_a_conversation_is_not_cut(self):
        q = "To do 'connect to Gmail' I found 5 option(s) online. Install which one? " + "x" * 600 + "\n" + LISTING
        row = actions.Actions._from_ask("session:s:1", "conv", {"id": "1", "question": q, "explain": "**why** it asks",
                                                                 "options": [{"label": "Install 1", "value": "install:1"},
                                                                             {"label": "Do not install", "value": "cancel"}]}, 0)
        self.assertEqual(row["title"], q.split("\n")[0])
        self.assertTrue(row["text"].startswith(LISTING))
        self.assertTrue(row["text"].endswith("**why** it asks"))
        self.assertIn("| runs: npx -y candidate-5", row["text"])

    def test_a_long_card_question_is_not_cut(self):
        q = "Which one? " + "y" * 900 + "\nsecond line"
        row = actions.Actions._from_card("session:s:2", "s", "conv", {"id": "2", "questions": [{"id": "q", "kind": "free", "question": q}]}, 0)
        self.assertEqual(row["title"], q.split("\n")[0])
        self.assertEqual(row["text"], "second line")


    def test_a_card_question_from_the_agent_is_titled_by_its_text(self):
        row = actions.Actions._from_card("session:s:3", "s", "conv", {"id": "3", "questions": [{"id": "q1", "kind": "secret", "text": "Your client secret?",
                                                                                                 "vault_entry": "g", "field": "client_secret", "options": []}]}, 0)
        self.assertEqual((row["title"], row["kind"], row["free_hint"]), ("Your client secret?", "text", "secret"))
        self.assertEqual(row["details"], {"vault_entry": "g", "field": "client_secret"})


if __name__ == "__main__":
    unittest.main()
