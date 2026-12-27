"""A failure that comes back gets one explicit look from outside the conversation (tadamoo/job/unblock.py), between the note to the agent
and the card to the person: what the look reads, what plain code refuses of its answer, and where the watch on the course puts it.
Scripted models, no engine."""
import json

import pytest

from test_agent_loop import ScriptedClient, call, make, say
from test_course import Fake, failed

from tadamoo import course, side_uses
from tadamoo.agent_loop import AgentTurn, ToolExecutionResult
from tadamoo.job import unblock
from tadamoo.permissions import PermissionLevel, PermissionManager

GOOD = {"cause": "the file is in data/, not in the working folder", "why_the_same_way_fails": "the path is wrong whatever the options",
        "another_way": "find the file first, then read it where it is", "first_step": "list the folder data and look for report.csv",
        "how_to_tell": "the read returns rows"}


class Looker:
    """The model the look is asked of: answers with `said` (a dict becomes JSON) and records what it read."""

    def __init__(self, said=GOOD, fail=None):
        self.said, self.fail, self.calls = said, fail, []

    def chat_completion(self, messages, **kw):
        self.calls.append((messages, kw))
        if self.fail:
            raise self.fail
        return {"choices": [{"message": {"content": json.dumps(self.said) if isinstance(self.said, dict) else self.said}}]}


class Working:
    """An agent with the calls of the request in hand."""
    _request_first_turn = 0

    def __init__(self, *results):
        turn = AgentTurn(1, "", "", "")
        turn.tool_calls = list(results)
        self.turns = [turn]

    def _request_words(self):
        return "Read report.csv and give me the totals"


def ran(name, args, output, error=True, decision="executed"):
    return ToolExecutionResult(name, args, output, error, "c1", decision, "")


CAT = ran("shell_command", {"command": "cat report.csv --number --show-all"}, {"exit_code": 1, "stderr": "cat: report.csv: No such file or directory"}, error=False)
READ = ran("read_file", {"path": "report.csv"}, "Error: no such file report.csv")


def test_the_look_reads_the_request_the_problem_and_the_calls_that_failed_and_nothing_of_the_conversation():
    looker = Looker()
    note = unblock.make_diagnosis(looker)(Working(ran("read_file", {"path": "a.txt"}, "ok", error=False), CAT, READ), "read_file failed 4 times the same way")
    messages, kw = looker.calls[0]
    assert len(messages) == 2 and messages[0]["content"] == unblock.SYSTEM and "tools" not in kw
    body = messages[1]["content"]
    assert "Read report.csv and give me the totals" in body and "Problem: read_file failed 4 times the same way" in body
    assert "cat report.csv --number --show-all" in body and "No such file or directory" in body and "read_file: report.csv" in body
    assert "a.txt" not in body                                          # a call that worked is not a failure
    assert kw["response_format"]["json_schema"]["name"] == "failure_diagnosis" and kw["temperature"] == 0.0
    assert note.startswith("[harness] Course check: read_file failed 4 times the same way.") and "made outside this conversation" in note
    for value in GOOD.values():
        assert value in note
    assert "advice, not an order of the person's" in note and "do not make again the calls that failed" in note


@pytest.mark.parametrize("said,why", [
    ({**GOOD, "another_way": "", "first_step": ""}, "only the person can unblock it: no other way is named"),
    ({**GOOD, "first_step": "cat report.csv --show-all --number again"}, "the first step is a failed call with its words moved"),
    ("I think you should try again.", "no form in the reply"),
    ({"cause": "x"}, "a form without another way")])
def test_an_answer_that_names_no_way_that_is_really_another_is_not_used(said, why):
    assert unblock.make_diagnosis(Looker(said))(Working(CAT, READ), "it keeps failing") == "", why


def test_no_model_a_failed_call_the_use_switched_off_or_nothing_that_failed_give_no_look():
    agent = Working(CAT)
    assert unblock.make_diagnosis(None)(agent, "p") == ""
    assert unblock.make_diagnosis(Looker(fail=TimeoutError("slow")))(agent, "p") == ""
    looker = Looker()
    assert unblock.make_diagnosis(looker)(Working(ran("read_file", {"path": "a"}, "ok", error=False)), "p") == "" and looker.calls == []
    side_uses.save(unblock.USE, on=False)
    try:
        assert unblock.make_diagnosis(looker)(agent, "p") == "" and looker.calls == []
    finally:
        side_uses.save(unblock.USE, on=True)


def test_a_first_step_is_the_same_call_again_by_its_words_not_by_its_letters():
    assert unblock.same_again("cat report.csv --show-all --number", ["cat report.csv --number --show-all"])
    assert not unblock.same_again("list the folder data and look for report.csv", ["cat report.csv --number --show-all"])
    assert not unblock.same_again("ls", ["cat report.csv --number --show-all"])           # too short to compare


def test_the_look_is_asked_of_the_model_that_plans_not_of_the_quick_jobs(tmp_path):
    from tadamoo.stack import AgentConfig, build_agent
    ws = tmp_path / "ws"
    ws.mkdir()
    cfg = AgentConfig(workspace=str(ws), data_dir=str(tmp_path / "data"), use_memory=False, use_checkpoints=False, permission_mode="auto", max_turns=8)
    quick, plans = Looker(), Looker()
    built = build_agent(cfg, client=ScriptedClient(), technical=quick, planner=plans)
    assert built.agent.course.diagnose(Working(CAT, READ), "it keeps failing").startswith("[harness] Course check")
    assert len(plans.calls) == 1 and quick.calls == []
    own = Looker()
    assert build_agent(cfg, client=own, technical=quick).agent.course.diagnose(Working(CAT), "p") and len(own.calls) == 1 and quick.calls == []


def signal(watcher, steps):
    """The same failure seen twice more, then the watcher asked."""
    watcher.observe(failed("read_file"))
    watcher.observe(failed("read_file"))
    return watcher.check(Fake(), steps)


def test_between_the_note_and_the_card_the_failure_gets_its_look_once():
    watcher = course.Watcher()
    asked = []
    watcher.diagnose = lambda agent, problem: asked.append(problem) or "[harness] Course check: another way is X."
    first = signal(watcher, 2)
    assert first.stage == "note" and first.kind == "repeat_error" and asked == []       # the first time: the facts, as before
    second = signal(watcher, 5)
    assert (second.stage, second.kind, second.note) == ("note", "diagnosis", "[harness] Course check: another way is X.")
    assert len(asked) == 1 and "read_file failed 4 times the same way" in asked[0]
    third = signal(watcher, 8)
    assert third.stage == "card" and len(asked) == 1                                    # it came back after the other way too: the person decides
    assert signal(watcher, 11) is None


def test_a_look_that_gives_nothing_leaves_the_card_where_it_was():
    for give in (lambda agent, problem: "", lambda agent, problem: 1 / 0):
        watcher = course.Watcher()
        watcher.diagnose = give
        assert signal(watcher, 2).stage == "note"
        assert signal(watcher, 5).stage == "card"


def test_without_a_look_the_watch_goes_from_the_note_to_the_card_as_it_did():
    watcher = course.Watcher()
    assert watcher.diagnose is None and signal(watcher, 2).stage == "note" and signal(watcher, 5).stage == "card"


def test_in_a_run_the_agent_reads_the_other_way_before_any_card(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    miss = lambda n: call("read_file", {"path": f"missing{n}.txt"}, f"r{n}")            # noqa: E731
    client = ScriptedClient(miss(1), miss(2), miss(3), miss(4), miss(5), miss(6), say("I could not find it."))
    agent, _ = make(ws, client, permissions=PermissionManager(level=PermissionLevel.AUTO), max_turns=12)
    agent.course = course.Watcher()
    looker = Looker()
    agent.course.diagnose = unblock.make_diagnosis(looker)
    seen = []
    agent.on_event = lambda e: (seen.append(e), agent.course.observe(e))
    agent.run("Read the missing files")
    kinds = [(e["kind"], e["stage"]) for e in seen if e.get("type") == "course_check"]
    assert ("repeat_error", "note") in kinds and ("diagnosis", "note") in kinds and kinds.index(("repeat_error", "note")) < kinds.index(("diagnosis", "note"))
    assert len(looker.calls) == 1 and "missing" in looker.calls[0][0][1]["content"]
    assert any("made outside this conversation" in str(m.get("content")) for m in client.sent[-1] if m.get("role") == "user")
