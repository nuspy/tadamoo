"""The Agent and Chat page says how a request's job ended (tadamoo/job/record.py): the wiring and the strings are read from the files."""
import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
CHAT = (WEB / "agentchat.js").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")
KEYS = ("ch.job.verified", "ch.job.unverified", "ch.job.incomplete", "ch.job.interrupted")


class JobLineTest(unittest.TestCase):
    def test_the_result_of_a_job_is_a_line_under_the_answer(self):
        done = CHAT[CHAT.index('case "done": {'):CHAT.index('case "job_record":')]
        self.assertIn("const job = e.job || {}", done)
        self.assertIn('T("ch.job." + job.result, job.reason)', done)
        for result in ("verified", "unverified", "incomplete"):
            self.assertIn(f'job.result === "{result}"', done)
        self.assertIn('job.result === "incomplete" && !e.error', done)            # an error shown under the answer already says why
        self.assertRegex(CHAT, r'case "job_record": if \(e\.result === "interrupted"\) addBlock\(\{ t: "note", s: T\("ch\.job\.interrupted"\) \}')

    def test_the_lines_are_worded_in_both_languages(self):
        start = re.search(r"^\s*it: *\{", I18N[len(I18N) // 3:], re.M).start() + len(I18N) // 3
        for lang, text in (("en", I18N[:start]), ("it", I18N[start:])):
            for key in KEYS:
                self.assertEqual(len(re.findall(rf'"{re.escape(key)}":', text)), 1, f"{lang} {key}")
        self.assertIn('"ch.job.unverified": "Fatto, non verificato: {0}."', I18N)

    def test_the_look_at_a_failure_has_its_own_line(self):
        self.assertIn('d.kind === "diagnosis" ? "diagnosis"', CHAT)
        self.assertEqual(len(re.findall(r'"ch\.course\.diagnosis":', I18N)), 2)

    def test_a_question_settled_without_the_person_is_said_with_its_source(self):
        self.assertIn('d.type === "question_settled"', CHAT)
        self.assertIn('T("ch.settled." + (d.source === "person_words" ? "person_words" : "own_work"), String(d.question || ""), String(d.answer || ""), String(d.quote || ""))', CHAT)
        for key in ("ch.settled.person_words", "ch.settled.own_work"):
            self.assertEqual(len(re.findall(rf'"{re.escape(key)}":', I18N)), 2, key)


if __name__ == "__main__":
    unittest.main()
