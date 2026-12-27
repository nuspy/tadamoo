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
