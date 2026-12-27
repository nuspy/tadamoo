"""The Target Loop's guards: a Stop wherever it is pressed, the stall rule on facts, a long target read whole, achieved items confirmed before closing, and turns that ended badly."""
import json
import sys
import threading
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


def shell_call(command, code, out=""):
    output = json.dumps({"exit_code": code, "stdout": out, "stderr": "", "success": code == 0, "timed_out": False})
    return {"name": "shell_command", "arguments": {"command": command}, "status": "completed", "output": output}


# -- a Stop pressed in the conversation ------------------------------------------------------------------------------

def test_a_turn_that_comes_back_cancelled_stops_the_loop_although_its_own_stop_was_not_pressed(journal):
    llm = FakeLLM(target_plan=[plan([("c1", "A"), ("c2", "B")], [task("a", "A", ["c1"]), task("b", "B", ["c2"])])])
    conv = FakeConversation(answer=lambda prompt: tg.TurnResult(stop_reason="cancelled"))
    target, loop, _ = run_loop(llm, conv, journal)
    assert len(conv.prompts) == 1 and loop.cancel.is_set()
    assert target["state"] == "stopped" and target["stop_reason"] == "person"
    assert [t["status"] for t in target["tasks"]] == ["pending", "pending"] and target["tasks"][0]["attempts"] == 1      # Resume picks the interrupted task up
    assert not llm.of("target_verdict") and not target["iterations"]


def test_a_check_turn_that_comes_back_cancelled_stops_the_loop(journal):
    def answer(prompt):
        return tg.TurnResult(stop_reason="cancelled") if prompt.startswith("Target Loop · check") else tg.TurnResult(final="worked")
    llm = FakeLLM(target_plan=[plan([("c1", "A")], [task("a", "A", ["c1"])])], target_verdict=[verdicts(verdict("c1", "achieved"))])
    conv = FakeConversation(answer=answer)
    target, _, _ = run_loop(llm, conv, journal, options={"verify": ["pytest -q", "ruff check"]})
    assert [p.startswith("Target Loop · check") for p in conv.prompts] == [False, True]                       # the second check is never sent
    assert target["state"] == "stopped" and target["stop_reason"] == "person" and target["tasks"][0]["status"] == "done"
    assert not llm.of("target_verdict")


def test_the_text_sent_alone_that_comes_back_cancelled_stops_the_loop_and_stays_unposted(journal):
    llm = FakeLLM(target_plan=[plan([("c1", "A")], [task("a", "A", ["c1"])])])
    conv = FakeConversation(answer=lambda prompt: tg.TurnResult(stop_reason="cancelled"))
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
    target, _, _ = run_loop(llm, conv, journal)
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
    target, _, _ = run_loop(stall_llm(rewording_judge()), conv, journal)
    assert target["state"] == "stopped" and target["stop_reason"] == "stalled" and len(target["iterations"]) == 9
    modes = [it["next"]["mode"] for it in target["iterations"][:-1]]
    assert modes == ["fix"] * 5 + ["approach"] + ["fix"] * 2                                 # passes 4, 5 and 6 are the first three alike


def test_a_state_that_comes_back_is_no_progress(journal):
    assert tg.passes_without_news([]) == 0 and tg.passes_without_news(["A"]) == 1
    assert tg.passes_without_news(["A", "A", "A"]) == 3 and tg.passes_without_news(["A", "A", "B"]) == 1
    assert tg.passes_without_news(["A", "B", "A"]) == 2 and tg.passes_without_news(["A", "B", "A", "B"]) == 3
    assert tg.passes_without_news(["A", "B", "C", "A"]) == 2 and tg.passes_without_news(["A", "B", "A", "C"]) == 1
    # not_met, partial, not_met: with two passes allowed the third is a stall, and the same again after the other approach ends the loop
    target, _, _ = run_loop(stall_llm(rewording_judge(("not_met", "partial"))), FakeConversation(), journal, options={"stall_passes": 2})
    assert target["stop_reason"] == "stalled" and len(target["iterations"]) == 6
    assert [it["next"]["mode"] for it in target["iterations"][:-1]] == ["fix", "fix", "approach", "fix", "fix"]
    # with the default of three it takes one pass more each time
    target, _, _ = run_loop(stall_llm(rewording_judge(("not_met", "partial"))), FakeConversation(), journal)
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
