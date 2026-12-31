"""Settings > Memories > Lessons: the lessons of the project and the global ones, to read, correct, pin, delete and promote into AGENTS.md."""
import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
HTML = (WEB / "index.html").read_text(encoding="utf-8")
JS = (WEB / "lessons.js").read_text(encoding="utf-8")
CSS = (WEB / "lessons.css").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")


class LessonsPageTest(unittest.TestCase):
    def test_the_section_sits_in_the_memories_tab_with_its_script_style_and_palette_entry(self):
        self.assertRegex(HTML, r'<section class="sec stlessons" data-sub="memories" id="ls-section"')
        self.assertIn('id="ls-root"', HTML)
        self.assertIn("web/lessons.js", HTML)
        self.assertIn("web/lessons.css", HTML)
        self.assertIn('settingsAt("ls-h", "memories")', (WEB / "shell.js").read_text(encoding="utf-8"))
        self.assertIn('e.detail === "memories"', JS)

    def test_it_uses_the_lessons_routes_only(self):
        for route in ("api/lessons?", "api/lessons/", "api/lessons/promote", "api/lessons/append_agents"):
            self.assertIn(route, JS)
        for action in ("edit", "pin", "delete", "add"):
            self.assertIn(f'act("{action}"', JS)
        self.assertNotIn("api/memories", JS)

    def test_promoting_previews_first_and_writes_only_after_a_second_press_with_the_confirmation(self):
        self.assertLess(JS.index('T("ls.promote.go")'), JS.index('"api/lessons/append_agents"'))          # the write is the handler of the preview's own button
        self.assertIn("if (promo && promo.id === l.id) li.append(promotion(l))", JS)
        self.assertEqual(JS.count("api/lessons/append_agents"), 1)
        self.assertIn("confirm: true", JS)
        self.assertIn("ls.promote.help", JS)
        self.assertIn('armed === "d" + l.id', JS)                                       # deleting asks twice too

    def test_each_lesson_can_be_corrected_in_place_in_its_three_fields(self):
        for field in ("situation", "went_wrong", "fix"):
            self.assertIn(f"{field}: a", JS)
        self.assertIn('"ls.empty"', JS)
        self.assertIn('"ls.out.none"', JS)

    def test_the_script_writes_no_markup(self):
        for banned in ("innerHTML", "insertAdjacentHTML", "document.write", "eval(", "outerHTML"):
            self.assertNotIn(banned, JS)
        self.assertIn("authHeaders()", JS)

    def test_it_is_usable_on_a_phone_and_without_hover(self):
        self.assertNotIn(":hover", CSS)
        self.assertIn("min-height: 44px", CSS)
        self.assertIn("@media (max-width: 520px)", CSS)
        self.assertIn("overflow-wrap: anywhere", CSS)
        self.assertNotRegex(CSS, r"(?<![-\w])width:\s*\d{3,}px")                                 # no fixed width that could scroll sideways

    def test_the_view_holds_the_switch_of_the_next_steps_card_and_the_repeated_work(self):
        self.assertIn('"api/next-steps"', JS)
        self.assertIn("{ on }", JS)
        self.assertIn("S.repeats", JS)
        self.assertIn("ls-check", CSS)

    def test_the_view_holds_the_switch_and_the_list_of_the_limits_the_model_reports(self):
        self.assertIn('"api/self-limits"', JS)
        self.assertIn('api("POST", "api/self-limits/decide", { key, state })', JS)
        self.assertIn('decideLimit(l.key, "dismissed")', JS)
        self.assertIn('limits.filter(l => l.state !== "dismissed")', JS)              # a limit taken off the list is not shown again
        self.assertIn('"ls.limits.state." + l.state', JS)                             # what the person chose in the Chat
        self.assertIn('if (l.why) li.append(labelled(T("ls.limits.why"), l.why))', JS)                # a capability the model proposed by itself: why
        self.assertIn('l.state === "open" || (l.kind === "idea" && l.state === "other")', JS)         # its study can be started from the list

    def test_a_limit_shows_its_study_and_its_proposal_is_read_in_the_page_with_accept_and_refuse(self):
        self.assertIn('api("POST", "api/self-limits/study", stop ? { key, stop: true } : notes ? { key, notes } : { key })', JS)      # start, stop, and rework with the person's words
        self.assertIn('api("POST", "api/self-limits/proposal", { key, decision })', JS)
        self.assertIn('"api/self-limits/proposal?" + new URLSearchParams({ key })', JS)
        for needle in ('answerProposal(l.key, "accept")', 'answerProposal(l.key, "refuse")', "diffView(ch.diff)", "pr.analysis", "j.problems", "t.passed",
                       'if (l.state === "proposed") bar.append('):                    # accept and refuse only while the proposal waits for the person
            self.assertIn(needle, JS, needle)
        self.assertNotIn("showModal", JS)                                             # read in the page: no window opens
        self.assertNotIn("innerHTML", JS)                                             # the proposal and its diff enter the page as text
        self.assertIn('T("ls.prop.capability.text", cap.id, cap.what, cap.when', JS)        # what the harness will know it can do, read with the proposal
        self.assertIn('studyLimit(l.key, false, how.value.trim())', JS)               # the third answer: rework it, with the person's words
        self.assertIn('answerProposal(l.key, "revert")', JS)                          # an installed change can be taken back from the same place
        self.assertIn(".ls-diff", CSS)

    def test_the_copy_is_brought_up_to_master_from_the_page_and_the_unsure_places_are_chosen_with_small_buttons(self):
        self.assertIn('api("POST", "api/self-limits/copy", body)', JS)
        self.assertIn('syncCopy({ action: "sync", language: LANG })', JS)
        self.assertIn('syncCopy({ action: "answer", choices: picks })', JS)
        self.assertIn("go.disabled = answered < open", JS)
        self.assertIn("if ((s.at || 0) !== (sync.at || 0)) picks = {}", JS)            # choices never pass from one reading of the places to the next                            # nothing is finished while a place has no choice
        for needle in ('codeBox(T("ls.sync.chain"), p.chain)', 'codeBox(T("ls.sync.master"), p.master)', 'codeBox(T("ls.sync.joined"), p.text)', 'b.setAttribute("aria-pressed"',
                       "if (copyReady) box.append(copyBlock())", "SYNC_BUSY.includes(sync.state)"):
            self.assertIn(needle, JS, needle)
        self.assertIn("@media (pointer: coarse), (max-width: 800px) { .ls-copy .ls-bar2 .btn { min-height: 44px;", CSS)      # small with a mouse, full height under a finger
        self.assertIn(".ls-block.ls-wide { column-span: all;", CSS)                    # an open proposal is read across the page, not in one column
        self.assertNotIn('"ls-add" :', JS)                                            # the diff's lines do not borrow the class of the form that adds a lesson
        self.assertIn('"ls.prop.nothing": "Niente di TaDaMoo è stato cambiato.', I18N)

    def test_the_chat_offers_to_make_a_skill_when_the_same_work_comes_back(self):
        chat = (WEB / "agentchat.js").read_text(encoding="utf-8")
        self.assertIn('d.type === "script_hint"', chat)
        self.assertIn("startPick(requestsOf().length)", chat)                          # the button opens the existing "Make a skill" box on the request just done
        self.assertEqual(I18N.count('"ch.hint.script":'), 2)

    def test_the_texts_exist_in_both_languages(self):
        keys = {k for k in re.findall(r'T\(\s*"(ls\.[a-z.0-9_]+)"', JS) if not k.endswith(".")} | set(re.findall(r'data-t="(ls\.[a-z.]+)"', HTML)) | {"pal.set.lessons"}
        keys |= {f"ls.result.{r}" for r in ("done", "stalled", "abandoned", "stopped", "failed")}
        keys |= {f"ls.limits.kind.{k}" for k in ("missing", "unfit", "better", "idea")} | {f"ls.limits.state.{k}" for k in ("open", "other", "study", "proposed", "accepted", "idea.no")}
        keys |= {f"ls.study.tool.{k}" for k in ("list_dir", "read_file", "search", "propose", "tests", "judge", "other")} | {"ls.study.stopped", "ls.study.failed"}
        keys |= {f"ls.prop.verdict.{k}" for k in ("approve", "revise", "reject", "unread")} | {"ls.prop.class.1", "ls.prop.class.2", "ls.prop.compiles", "ls.prop.compiles.no"}
        keys |= {f"ls.rel.{k}" for k in ("waiting", "started", "done", "failed")}
        keys |= {"ls.inst.where", "ls.inst.installed", "ls.inst.reverted"}
        keys |= {f"ls.sync.{k}" for k in ("start", "again", "syncing", "joining", "finishing", "current", "merged", "whole", "noquestion", "gone.chain", "gone.master",
                                          "keep.joined", "keep.chain", "keep.master")}
        keys |= {"ls.prop.tests.ok", "ls.prop.tests.bad", "ls.prop.tests.none", "ls.prop.file.new", "ls.prop.file.edit", "ls.prop.accepted", "ls.prop.nothing", "ls.prop.show", "ls.prop.hide"}
        keys |= {"ls.promote.done", "ls.promote.created", "ls.promote.already", "ls.empty", "ls.empty.global"}      # picked by a condition or passed as a name
        self.assertGreater(len(keys), 40)
        for key in keys:
            self.assertEqual(I18N.count(f'"{key}":'), 2, key)
        for tag in re.findall(r'"(ls\.[a-z.0-9_]+)":', I18N):
            self.assertIn(tag, keys)


if __name__ == "__main__":
    unittest.main()
