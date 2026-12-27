"""The Target Loop's guards: a Stop wherever it is pressed, the stall rule on facts, a long target read whole, achieved items confirmed before closing, and turns that ended badly."""
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tadamoo import target as tg
from tadamoo.taskboard import TaskBoard
from serve.target_api import SessionConversation
from test_target_loop import FakeConversation, FakeLLM, Register, fix, plan, run_loop, task, verdict, verdicts


@pytest.fixture
def journal(tmp_path):
    return Register(TaskBoard(tmp_path / "project"))


# -- a Stop pressed in the conversation ------------------------------------------------------------------------------

def stopped_in_the_chat(limit=5):
    """Every turn comes back cancelled. A loop that goes on sending fails here instead of running for ever."""
    seen = []

    def answer(prompt):
        seen.append(prompt)
        assert len(seen) <= limit, "the loop goes on after the Stop"
        return tg.TurnResult(stop_reason="cancelled")
    return answer


def test_a_turn_that_comes_back_cancelled_stops_the_loop_although_its_own_stop_was_not_pressed(journal):
    llm = FakeLLM(target_plan=[plan([("c1", "A"), ("c2", "B")], [task("a", "A", ["c1"]), task("b", "B", ["c2"])])])
    conv = FakeConversation(answer=stopped_in_the_chat())
    target, loop, _ = run_loop(llm, conv, journal)
    assert len(conv.prompts) == 1 and loop.cancel.is_set()
    assert target["state"] == "stopped" and target["stop_reason"] == "person"
    assert [t["status"] for t in target["tasks"]] == ["pending", "pending"] and target["tasks"][0]["attempts"] == 1      # Resume picks the interrupted task up
    assert not llm.of("target_verdict") and not target["iterations"]


def test_a_check_turn_that_comes_back_cancelled_stops_the_loop(journal):
    stopped = stopped_in_the_chat()

    def answer(prompt):
        return stopped(prompt) if prompt.startswith("Target Loop · check") else tg.TurnResult(final="worked")
    llm = FakeLLM(target_plan=[plan([("c1", "A")], [task("a", "A", ["c1"])])], target_verdict=[verdicts(verdict("c1", "achieved"))])
    conv = FakeConversation(answer=answer)
    target, _, _ = run_loop(llm, conv, journal, options={"verify": ["pytest -q", "ruff check"]})
    assert [p.startswith("Target Loop · check") for p in conv.prompts] == [False, True]                       # the second check is never sent
    assert target["state"] == "stopped" and target["stop_reason"] == "person" and target["tasks"][0]["status"] == "done"
    assert not llm.of("target_verdict")


def test_the_text_sent_alone_that_comes_back_cancelled_stops_the_loop_and_stays_unposted(journal):
    llm = FakeLLM(target_plan=[plan([("c1", "A")], [task("a", "A", ["c1"])])])
    conv = FakeConversation(answer=stopped_in_the_chat())
    target, _, _ = run_loop(llm, conv, journal, text="Make A.", options={"first_message": "separate"})
    assert conv.prompts == ["Make A."] and target["posted"] is False
    assert target["state"] == "stopped" and target["stop_reason"] == "person" and target["tasks"][0]["attempts"] == 0


class QueueSessions:
    """A conversation's event stream as the server gives it; `after_send` writes what follows the loop's message."""

    def __init__(self, after_send, state="idle"):
        self.after_send, self.state, self.log, self.sent, self.cancelled = after_send, state, [], [], 0

    def events(self, sid, after=0):
        return {"events": [e for e in self.log if e["seq"] > after], "next": len(self.log), "state": self.state}

    def emit(self, **event):
        self.log.append({**event, "seq": len(self.log) + 1})

    def send(self, sid, text):
        self.sent.append(text)
        self.after_send(self, f"T{len(self.sent)}")
        return {"turn": f"T{len(self.sent)}"}

    def cancel(self, sid):
        self.cancelled += 1

    def get(self, sid):
        return {"id": sid, "pending": []}

    def note(self, sid, event):
        pass


def test_a_stop_in_the_conversation_that_empties_its_queue_ends_the_waiting_prompt_as_cancelled():
    def stop_pressed(s, turn):                              # the loop's message waited behind the person's own request; Stop ends that one and empties the queue
        s.emit(event="queued", turn=turn)
        s.emit(event="cleared", count=1)
        s.emit(event="done", turn="T0", stop_reason="cancelled", final="", more=False)
    sessions = QueueSessions(stop_pressed)
    result = SessionConversation(sessions, "s1", poll_s=0.01, lost_s=30).run("do it", threading.Event())
    assert result.stop_reason == "cancelled" and sessions.cancelled == 0


def test_a_stop_in_the_conversation_stops_the_loop_through_the_servers_conversation(journal):
    def stop_pressed(s, turn):
        assert len(s.sent) <= 5, "the loop goes on after the Stop"
        s.emit(event="done", turn=turn, stop_reason="cancelled", final="", more=False)
    sessions = QueueSessions(stop_pressed)
    llm = FakeLLM(target_plan=[plan([("c1", "A"), ("c2", "B")], [task("a", "A", ["c1"]), task("b", "B", ["c2"])])])
    target, _, _ = run_loop(llm, SessionConversation(sessions, "s1", poll_s=0.01, lost_s=30), journal)
    assert len(sessions.sent) == 1 and sessions.cancelled == 0
    assert target["state"] == "stopped" and target["stop_reason"] == "person"


# -- the stall rule ------------------------------------------------------------------------------------------------------

def rewording_judge(statuses=("not_met",)):
    """A judge that never says the same words twice; the statuses go round."""
    seen = []

    def judge(user):
        seen.append(user)
        return verdicts(verdict("c1", statuses[(len(seen) - 1) % len(statuses)], missing=f"said another way, variant {'abcdefghijklmnopqrstuvwxyz'[len(seen) % 26] * len(seen)}"))
    return judge


CAPPED = {"max_iterations": 30}                 # a stall that is not seen ends on this cap, with another reason, instead of running for ever


def stall_llm(judge):
    return FakeLLM(target_plan=[plan([("c1", "builds")], [task("a", "Build", ["c1"])])], target_verdict=[judge],
                   target_fix=[fix(task("n", "Try again", ["c1"]), analysis=[("c1", "w", "try again")])])


def test_the_fingerprint_is_made_of_facts_and_not_of_the_judges_words():
    target = tg.new_target("t")
    target["criteria"] = [tg.criterion("c1", "A"), tg.criterion("c2", "B")]
    target["criteria"][0].update(status="not_met", missing="the build fails")
    check = [{"kind": "command", "value": "make", "ok": False, "output": "exit code 2"}]
    base = tg.fingerprint(target, check, ["+a line"])
    target["criteria"][0]["missing"] = "it still does not compile"
    assert tg.fingerprint(target, check, ["+a line"]) == base
    target["criteria"][0]["status"] = "partial"
    assert tg.fingerprint(target, check, ["+a line"]) != base
    target["criteria"][0]["status"] = "not_met"
    assert tg.fingerprint(target, check, ["+another line"]) != base
    assert tg.fingerprint(target, [dict(check[0], ok=True)], ["+a line"]) != base


def test_a_judge_that_rewords_what_is_missing_still_stalls(journal):
    llm = stall_llm(rewording_judge())
    conv = FakeConversation()
    target, _, _ = run_loop(llm, conv, journal, options=CAPPED)
    assert target["state"] == "stopped" and target["stop_reason"] == "stalled"
    assert len(target["iterations"]) == 6 and len(target["iterations"]) < 10                   # 3 passes, one other approach, 3 more
    assert [e["what"] for e in conv.events].count("approach") == 1
    assert len({c for c in llm.of("target_fix")}) > 1                                         # the reworded findings did reach the planner


def test_a_pass_that_changes_files_starts_the_count_again(journal):
    conv = FakeConversation()

    def answer(prompt):                                     # a new edit in each of the first four passes, then the same one again and again
        conv.edits = [{"file": "book.md", "diff": f"+ chapter {min(len(conv.prompts), 4)}"}]
        return tg.TurnResult(final="wrote some")
    conv.answer = answer
    target, _, _ = run_loop(stall_llm(rewording_judge()), conv, journal, options=CAPPED)
    assert target["state"] == "stopped" and target["stop_reason"] == "stalled" and len(target["iterations"]) == 9
    modes = [it["next"]["mode"] for it in target["iterations"][:-1]]
    assert modes == ["fix"] * 5 + ["approach"] + ["fix"] * 2                                 # passes 4, 5 and 6 are the first three alike


def test_a_state_that_comes_back_is_no_progress(journal):
    assert tg.passes_without_news([]) == 0 and tg.passes_without_news(["A"]) == 1
    assert tg.passes_without_news(["A", "A", "A"]) == 3 and tg.passes_without_news(["A", "A", "B"]) == 1
    assert tg.passes_without_news(["A", "B", "A"]) == 2 and tg.passes_without_news(["A", "B", "A", "B"]) == 3
    assert tg.passes_without_news(["A", "B", "C", "A"]) == 2 and tg.passes_without_news(["A", "B", "A", "C"]) == 1
    # not_met, partial, not_met: with two passes allowed the third is a stall, and the same again after the other approach ends the loop
    target, _, _ = run_loop(stall_llm(rewording_judge(("not_met", "partial"))), FakeConversation(), journal, options={"stall_passes": 2, **CAPPED})
    assert target["stop_reason"] == "stalled" and len(target["iterations"]) == 6
    assert [it["next"]["mode"] for it in target["iterations"][:-1]] == ["fix", "fix", "approach", "fix", "fix"]
    # with the default of three it takes one pass more each time
    target, _, _ = run_loop(stall_llm(rewording_judge(("not_met", "partial"))), FakeConversation(), journal, options=CAPPED)
    assert target["stop_reason"] == "stalled" and len(target["iterations"]) == 8


# -- a long target is read whole -----------------------------------------------------------------------------------------

NEEDLE = "The appendix lists exactly seven suppliers."


def long_text():
    """About 12,000 characters in short paragraphs, with one requirement in the middle and nowhere else."""
    filler = [f"Paragraph {i} describes the background of the report at some length, so that the text grows. " * 2 for i in range(60)]
    text = "\n\n".join(filler[:30] + [NEEDLE] + filler[30:])
    assert 11_000 < len(text) < 14_000 and NEEDLE not in tg._clip(text, tg.TARGET_BLOCK_CHARS)
    return text


def part_planner(user):
    """The decomposer of one part: the same ids in every part, as a model would give them."""
    if NEEDLE in user.split("TARGET, part")[-1]:
        return {"criteria": [{"id": "c1", "text": "The appendix has seven suppliers", "source": NEEDLE}, {"id": "c2", "text": "The background is written", "source": ""}],
                "tasks": [task("a", "Write the appendix", ["c1"], depends=["b"]), task("b", "Write this background", ["c2"])]}
    return {"criteria": [{"id": "c1", "text": "The background is written", "source": ""}], "tasks": [task("a", "Write the background", ["c1"])]}


def test_the_blocks_of_a_text_are_all_of_it_and_end_at_paragraphs():
    text = long_text()
    blocks = tg.text_blocks(text)
    assert "".join(blocks) == text and len(blocks) == 2 and all(len(b) <= tg.TARGET_BLOCK_CHARS for b in blocks)
    assert blocks[0].endswith("\n\n") and not blocks[1].startswith("\n")
    assert tg.text_blocks("short") == ["short"]
    assert tg.text_blocks("a\nb c " + "x" * 30, 10) == ["a\nb c ", "x" * 10, "x" * 10, "x" * 10]            # a line, a word, then nothing to cut at
    assert "".join(tg.text_blocks("word " * 5000)) == "word " * 5000


def test_a_long_target_is_split_block_by_block_and_a_requirement_in_its_middle_becomes_a_criterion(journal):
    text = long_text()
    llm = FakeLLM(target_plan=[part_planner], target_verdict=[lambda user: verdicts(*[verdict(f"c{i}", "achieved") for i in (1, 2, 3)])])
    conv = FakeConversation()
    target, _, _ = run_loop(llm, conv, journal, text=text)
    calls = llm.of("target_plan")
    assert len(calls) == 2 and "part 1 of 2" in calls[0] and "part 2 of 2" in calls[1] and "of this part only" in calls[1]
    assert sum(NEEDLE in user.split("TARGET, part")[-1] for user in calls) == 1                     # one part holds it
    for i, block in enumerate(tg.text_blocks(target["text"])):
        assert block.strip() in calls[i]                                                             # every character of the text was read
    by_text = {c["text"]: c for c in target["criteria"]}
    assert by_text["The appendix has seven suppliers"]["source"] == NEEDLE
    assert [c["id"] for c in target["criteria"]] == ["c1", "c2", "c3"]
    # each part's tasks still serve and wait for that part's own items
    tasks = {t["title"]: t for t in target["tasks"]}
    needle_id = by_text["The appendix has seven suppliers"]["id"]
    assert tasks["Write the appendix"]["serves"] == [needle_id] and tasks["Write the appendix"]["depends_on"] == [tasks["Write this background"]["id"]]
    assert tasks["Write the background"]["serves"] != tasks["Write this background"]["serves"]
    assert target["state"] == "achieved" and conv.prompts[0].startswith(text.strip() + "\n\n---\nTarget Loop")
    # the judge reads the shortened text with the whole list of criteria and the words they come from
    judge = llm.of("target_verdict")[0]
    assert "TARGET (shortened" in judge and "this list is complete" in judge and f'(from: "{NEEDLE}")' in judge.split("CRITERIA TO JUDGE:")[0]


def test_a_target_that_fits_one_block_is_split_in_one_call_with_the_whole_text(journal):
    text = "Make A.\n\n" + "B is described here. " * 300
    assert len(text) < tg.TARGET_BLOCK_CHARS
    llm = FakeLLM(target_plan=[plan([("c1", "A")], [task("a", "A", ["c1"])])], target_verdict=[verdicts(verdict("c1", "achieved"))])
    target, _, _ = run_loop(llm, FakeConversation(), journal, text=text)
    assert llm.of("target_plan") == ["TARGET:\n" + text.strip() + "\n\n" + tg.LIST_RULE]
    assert llm.of("target_verdict")[0].startswith("TARGET:\n" + text.strip() + "\n\nCRITERIA TO JUDGE:")


def test_parts_are_merged_with_their_references_kept_and_a_part_without_a_plan_still_gives_work():
    one = {"criteria": [{"id": "x", "text": "First", "source": "s"}], "tasks": [task("a", "One", ["x"], subtasks=[task("a1", "Sub", [], depends=["a2"]), task("a2", "Sub two", [])])]}
    two = {"criteria": [{"id": "x", "text": "Second", "source": ""}, {"id": "y", "text": "Third", "source": ""}], "tasks": [task("a", "Two", ["y"]), task("b", "Loose", ["nope"], depends=["a"])]}
    merged = tg.merge_plans([("block one", one), ("block two", two), ("block three has no plan", None)])
    assert [(c["id"], c["text"]) for c in merged["criteria"]] == [("c1", "First"), ("c2", "Second"), ("c3", "Third"), ("c4", "block three has no plan")]
    target = tg.new_target("block one block two block three has no plan")
    tg.apply_plan(target, merged)
    by = {t["title"]: t for t in target["tasks"]}
    assert by["One"]["serves"] == ["c1"] and by["Two"]["serves"] == ["c3"] and by["Loose"]["serves"] == ["c2"]        # what serves nothing known serves its own part
    assert by["Loose"]["depends_on"] == [by["Two"]["id"]] and by["Sub"]["depends_on"] == [by["Sub two"]["id"]]
    assert by["Do part 3 of the target"]["serves"] == ["c4"] and "block three has no plan" in by["Do part 3 of the target"]["prompt"]
    assert len({t["id"] for t in target["tasks"]}) == len(target["tasks"]) == 6


# -- what was achieved earlier is confirmed before the loop closes ---------------------------------------------------------

CONFIRMING = "EVIDENCE of the last pass and the file changes since the target started"


def two_pass_llm(*verdict_answers, criteria=(("c1", "A exists"), ("c2", "B exists"))):
    """c1 is achieved in the first pass and c2 in the second; `verdict_answers` are the judge's answers that follow, in order."""
    first = verdicts(verdict("c1", "achieved"), verdict("c2", "partial", missing="B is half written"), *[verdict(c, "achieved") for c, _ in criteria[2:]])
    return FakeLLM(target_plan=[plan(list(criteria), [task("a", "Write A", ["c1"]), task("b", "Write B", ["c2"])])],
                   target_verdict=[first, verdicts(verdict("c2", "achieved")), *verdict_answers],
                   target_fix=[fix(task("n", "Finish it", ["c1", "c2"]))])


def asked_about(user):
    return [line.split(":")[0][2:] for line in user.split("CRITERIA TO JUDGE:\n")[1].split("\n\nEVIDENCE")[0].splitlines()]


def test_a_criterion_achieved_earlier_that_no_longer_holds_keeps_the_loop_going(journal):
    llm = two_pass_llm(verdicts(verdict("c1", "not_met", evidence="The last task deleted A.", missing="A was deleted")),
                       verdicts(verdict("c1", "achieved")), verdicts(verdict("c2", "achieved")))
    conv = FakeConversation()
    target, _, _ = run_loop(llm, conv, journal, options=CAPPED)
    judge = llm.of("target_verdict")
    assert [CONFIRMING in user for user in judge] == [False, False, True, False, True]
    assert asked_about(judge[2]) == ["c1"] and "last verdict: achieved" in judge[2]                # only what was achieved before the last pass
    second = target["iterations"][1]
    assert second["verdict"]["achieved"] == 1 and second["verdict"]["not_met"] == 1                 # not closed after the second pass
    assert second["next"]["mode"] == "fix" and "A was deleted" in llm.of("target_fix")[1]           # a new round for what was undone
    assert [t["serves"] for t in target["tasks"] if t["round"] == 3] == [["c1"]]
    assert asked_about(judge[3]) == ["c1"] and asked_about(judge[4]) == ["c2"]                     # then c2 is the earlier one
    assert target["state"] == "achieved" and len(target["iterations"]) == 3
    assert {c["id"]: c["achieved_pass"] for c in target["criteria"]} == {"c1": 3, "c2": 2}


def test_a_confirmed_target_closes_with_exactly_one_more_verdict_call(journal):
    llm = two_pass_llm(verdicts(verdict("c1", "achieved")))
    target, _, _ = run_loop(llm, FakeConversation(), journal)
    assert target["state"] == "achieved" and len(target["iterations"]) == 2
    assert len(llm.of("target_verdict")) == 3 and CONFIRMING in llm.of("target_verdict")[2] and len(llm.of("target_fix")) == 1
    assert {c["id"]: c["achieved_pass"] for c in target["criteria"]} == {"c1": 1, "c2": 2}


def test_a_target_achieved_in_one_pass_is_not_judged_twice(journal):
    llm = FakeLLM(target_plan=[plan([("c1", "A"), ("c2", "B")], [task("a", "A", ["c1", "c2"])])], target_verdict=[verdicts(verdict("c1", "achieved"), verdict("c2", "achieved"))])
    target, _, _ = run_loop(llm, FakeConversation(), journal)
    assert target["state"] == "achieved" and len(llm.of("target_verdict")) == 1
    assert [c["achieved_pass"] for c in target["criteria"]] == [1, 1]


def test_a_withdrawal_that_cites_no_evidence_or_no_verdict_at_all_leaves_the_criterion_achieved(journal):
    for answer in (verdicts(verdict("c1", "not_met", refs=(), missing="nothing shows A")), verdicts(verdict("c1", "not_met", refs=("E99",))), verdicts(), {}):
        target, _, _ = run_loop(two_pass_llm(answer), FakeConversation(), journal)
        assert target["state"] == "achieved" and len(target["iterations"]) == 2 and target["criteria"][0]["status"] == "achieved"


def test_what_the_person_marked_achieved_and_what_is_parked_are_not_put_to_the_confirming_judge(journal):
    criteria = (("c1", "A exists"), ("c2", "B exists"), ("c3", "C exists"), ("c4", "D is booked"))
    llm = two_pass_llm(verdicts(verdict("c1", "achieved"), verdict("c3", "not_met"), verdict("c4", "not_met")), criteria=criteria)
    llm.queues["target_verdict"][0] = verdicts(verdict("c1", "achieved"), verdict("c2", "partial", missing="half"), verdict("c4", "blocked", missing="phone them"))
    target = tg.new_target("Make A, B, C and book D.", session="s1")
    tg.apply_plan(target, llm.queues["target_plan"][0])
    target["criteria"][2].update(status="achieved", by="person")
    tg.TargetLoop(target, FakeConversation(), llm, journal, lambda t: None).run()
    assert asked_about(llm.of("target_verdict")[2]) == ["c1"]
    assert target["state"] == "blocked" and [c["status"] for c in target["criteria"]] == ["achieved", "achieved", "achieved", "blocked"]
    assert "achieved_pass" not in target["criteria"][2] and target["criteria"][2]["by"] == "person"


def test_the_confirming_judge_also_reads_the_file_changes_of_the_earlier_passes(journal):
    class Journalled(FakeConversation):
        def changes_since(self, since):
            return [e for e in self.edits if e["time"] >= since]
    conv = Journalled()

    def answer(prompt):
        conv.edits.append({"file": f"{'ab'[len(conv.prompts) - 1]}.txt", "kind": "added", "added": 1, "removed": 0, "diff": f"+text of {'AB'[len(conv.prompts) - 1]}", "time": time.time()})
        return tg.TurnResult(final="wrote it")
    conv.answer = answer
    llm = FakeLLM(target_plan=[plan([("c1", "A exists"), ("c2", "B exists")], [task("a", "Write A", ["c1"])])],
                  target_verdict=[verdicts(verdict("c1", "achieved"), verdict("c2", "not_met", missing="no B")), verdicts(verdict("c2", "achieved")), verdicts(verdict("c1", "achieved"))],
                  target_fix=[fix(task("n", "Write B", ["c2"]))])
    target, _, _ = run_loop(llm, conv, journal)
    second, confirm = llm.of("target_verdict")[1:]
    assert "+text of B" in second and "+text of A" not in second                            # a pass is judged on its own changes
    assert "diff: earlier pass: added a.txt (+1 -0)\n<untrusted>\n+text of A" in confirm and confirm.count("+text of B") == 1
    assert target["state"] == "achieved"


# -- turns that ended badly ------------------------------------------------------------------------------------------------

BAD_ENDINGS = ("length", "empty", "loop", "verify_failed", "budget", "degenerate", "gave_up", "max_turns", "incomplete")


def one_task_llm(*verdict_answers):
    return FakeLLM(target_plan=[plan([("c1", "A exists")], [task("a", "Write A", ["c1"])])], target_verdict=list(verdict_answers), target_fix=[fix(task("n", "Write A again", ["c1"]))])


@pytest.mark.parametrize("ending", BAD_ENDINGS)
def test_a_turn_that_did_not_end_with_a_finished_answer_fails_its_task_and_the_judge_is_told(journal, ending):
    tools = [{"name": "write_file", "arguments": {"path": "a.txt"}, "status": "completed", "output": "written"}]
    answers = [tg.TurnResult(final="I wrote half of A and", stop_reason=ending, tools=tools), tg.TurnResult(final="A is written")]
    llm = one_task_llm(verdicts(verdict("c1", "not_met", missing="A is cut off")), verdicts(verdict("c1", "achieved")))
    target, _, _ = run_loop(llm, FakeConversation(answer=lambda prompt: answers.pop(0)), journal)
    first = target["tasks"][0]
    assert first["status"] == "failed" and first["result"] == f"[ended: {ending}] I wrote half of A and"
    assert journal.last(target, "t1") == "failed" and journal.present(target, "t1")["missing"] == first["result"]        # it stays in the register, with how it ended
    judge = llm.of("target_verdict")[0]
    assert f"E1 answer: task Write A (the turn ended without finishing: {ending}) [failed]\n<untrusted>\n[ended: {ending}] I wrote half of A and" in judge
    assert "E2 tool: write_file path=a.txt [ok]" in judge                                    # what its tools did is still shown
    assert f"[ended: {ending}]" in llm.of("target_fix")[0]                                    # and the planner sees how the task ended
    assert target["tasks"][1]["status"] == "done" and target["state"] == "achieved"


@pytest.mark.parametrize("ending", ("final", "asked"))
def test_a_turn_that_ended_with_its_answer_is_done(journal, ending):
    llm = one_task_llm(verdicts(verdict("c1", "achieved")))
    target, _, _ = run_loop(llm, FakeConversation(answer=lambda prompt: tg.TurnResult(final="A is written", stop_reason=ending)), journal)
    assert target["tasks"][0]["status"] == "done" and target["tasks"][0]["result"] == "A is written" and target["state"] == "achieved"
    assert "E1 answer: task Write A [ok]\n<untrusted>\nA is written" in llm.of("target_verdict")[0]


def test_a_failed_turn_is_shown_to_the_judge_before_the_ordinary_evidence_when_room_is_short():
    evidence = tg.Evidence()
    for i in range(30):
        evidence.add_turn(f"task {i}", tg.TurnResult(final="x" * 1400))
    evidence.add_turn("task cut", tg.TurnResult(final="half", stop_reason="length"))
    for i in range(30, 40):
        evidence.add_turn(f"task {i}", tg.TurnResult(final="x" * 1400))
    shown = evidence.shown()
    assert len(shown) < 41 and any(it["label"].startswith("task cut") and it["ok"] is False and it["weight"] == 3 for it in shown)
    assert tg.turn_summary(tg.TurnResult(stop_reason="error", error="model failed")) == "model failed"
    assert tg.turn_summary(tg.TurnResult(stop_reason="error")) == "[ended: error]" and tg.turn_summary(tg.TurnResult(stop_reason="empty")) == "[ended: empty]"
