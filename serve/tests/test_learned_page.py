"""Settings > Memories > Learned capabilities: the switch, the options, the kinds of request seen with their verdict, forgetting and clearing."""
import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
HTML = (WEB / "index.html").read_text(encoding="utf-8")
JS = (WEB / "learned.js").read_text(encoding="utf-8")
CSS = (WEB / "learned.css").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")
ENGLISH, ITALIAN = I18N[I18N.index("\n  en: {"):I18N.index("\n  it: {")], I18N[I18N.index("\n  it: {"):]


class LearnedPageTest(unittest.TestCase):
    def test_the_section_sits_in_the_memories_tab_under_the_lessons_with_its_script_and_style(self):
        self.assertRegex(HTML, r'<section class="sec stlearned" data-sub="memories" id="lrn-section" aria-labelledby="lrn-h">')
        self.assertLess(HTML.index('id="ls-section"'), HTML.index('id="lrn-section"'))
        self.assertIn('id="lrn-root"', HTML)
        self.assertIn("web/learned.js", HTML)
        self.assertIn("web/learned.css", HTML)
        self.assertIn('e.detail === "memories"', JS)

    def test_it_uses_its_own_routes_only(self):
        self.assertIn('"api/learned"', JS)
        self.assertIn('"api/learned/" + action', JS)
        for action in ("settings", "verdict", "forget", "clear"):
            self.assertIn(f'act("{action}"', JS)
        self.assertNotIn("api/lessons", JS)

    def test_the_switch_sends_what_was_set_and_shows_what_the_server_answered(self):
        self.assertIn('act("settings", { enabled: cb.checked })', JS)
        self.assertIn("cb.checked = !!S.settings.enabled", JS)
        self.assertIn("if (r.ok) S = r.data", JS)                                    # the page shows the server's state, never its own guess

    def test_forgetting_and_clearing_ask_twice_and_clearing_sends_the_confirmation(self):
        self.assertIn('armed === "f" + k.signature', JS)
        self.assertIn('armed === "clear"', JS)
        self.assertIn('act("clear", { confirm: true })', JS)
        self.assertEqual(JS.count('act("clear"'), 1)

    def test_the_verdict_is_said_in_words_and_can_be_chosen_without_a_pointer(self):
        self.assertIn('T("lrn.verdict." + (v || "none"))', JS)
        self.assertIn('el("select")', JS)
        self.assertIn("lab.htmlFor = sel.id", JS)
        self.assertIn('act("verdict", { signature: k.signature, verdict: sel.value })', JS)

    def test_the_script_writes_no_markup(self):
        for banned in ("innerHTML", "insertAdjacentHTML", "document.write", "eval(", "outerHTML"):
            self.assertNotIn(banned, JS)
        self.assertIn("authHeaders()", JS)

    def test_it_is_usable_on_a_phone_and_without_hover(self):
        self.assertNotIn(":hover", CSS)
        self.assertIn("min-height: 48px", CSS)
        self.assertIn("@media (max-width: 520px)", CSS)
        self.assertIn("overflow-wrap: anywhere", CSS)
        self.assertIn(":focus-visible", CSS)
        self.assertNotRegex(CSS, r"(?<![-\w])width:\s*\d{3,}px")                      # no fixed width that could scroll sideways

    def test_every_string_the_page_uses_is_there_in_both_languages(self):
        used = set(re.findall(r'T\("(lrn\.[a-z_.]+)"', JS)) | {"lrn.title", "pal.set.learned"}
        whole = {k for k in used if not k.endswith(".")}
        built = {k for k in used if k.endswith(".")}
        self.assertTrue(whole and built)
        for language in (ENGLISH, ITALIAN):
            have = set(re.findall(r'"((?:lrn|pal\.set)\.[a-z_.]+)":', language))
            self.assertEqual(whole - have, set())
            for prefix in built:
                self.assertTrue(any(k.startswith(prefix) for k in have), prefix)
        self.assertEqual(set(re.findall(r'"(lrn\.[a-z_.]+)":', ENGLISH)), set(re.findall(r'"(lrn\.[a-z_.]+)":', ITALIAN)))

    def test_every_reason_the_harness_can_give_has_its_sentence(self):
        from tadamoo.learned.trace import NOT_TAUGHT
        from tadamoo.learned.worth import REASONS, VERDICTS
        for language in (ENGLISH, ITALIAN):
            for key in [f"lrn.reason.{r}" for r in REASONS] + [f"lrn.missed.{r}" for r in NOT_TAUGHT] + [f"lrn.verdict.{v}" for v in (*VERDICTS, "wait", "none")]:
                self.assertIn(f'"{key}":', language)

    def test_its_strings_do_not_take_the_names_of_another_page(self):
        for key in set(re.findall(r'"(lrn\.[a-z_.]+)":', I18N)):
            self.assertEqual(I18N.count(f'"{key}":'), 2, key)                          # once in each language


if __name__ == "__main__":
    unittest.main()
