"""The final check of "work until done" across more than one answer: it sends the agent back again only while facts show new work.
Scripted models, no engine."""
import pytest

from test_agent_loop import ScriptedClient, call, make, say
from test_completion import Judge

from tadamoo import completion, side_uses
from tadamoo.agent_loop import MAX_SAME_FINDING
from tadamoo.permissions import PermissionLevel, PermissionManager


class Says(Judge):
    """A final check that answers from a list, one answer for each time it is asked (the last one repeats)."""

    def __init__(self, *answers):
        super().__init__("")
        self.answers = list(answers)

    def chat_completion(self, messages, **kw):
        self.calls += 1
        self.read.append(messages[-1]["content"])
        return {"choices": [{"message": {"content": self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]}}]}


@pytest.fixture
def agent_with(tmp_path, monkeypatch):
    monkeypatch.setattr(completion, "side_extra_for", lambda *a, **k: {"cache_slot": 1})
    side_uses.save("completion_check", on=True)
    ws = tmp_path / "ws"
    ws.mkdir()

    def build(client, judge):
        agent, _ = make(ws, client, permissions=PermissionManager(level=PermissionLevel.AUTO))
        agent.completion = completion.make_completion(lambda: True, judge)
        seen = []
        agent.on_event = seen.append
        return agent, seen
    return build


def write(n):
    return call("write_file", {"path": f"part{n}.txt", "content": f"part {n}"}, f"w{n}")


def rounds(seen):
    return [(e["round"], e["of"]) for e in seen if e.get("type") == "completion_check"]


def test_the_agent_is_sent_back_again_while_each_answer_follows_new_work(agent_with):
    client = ScriptedClient(write(1), say("Part one is written."), write(2), say("Part two too."), write(3), say("And part three."), say("unused"))
    judge = Says("no: part two was not written", "no: part three was not written", "yes")
    agent, seen = agent_with(client, judge)
    agent.run("write the three parts")
    assert rounds(seen) == [(1, 1), (2, 2)] and judge.calls == 3
    assert not [e for e in seen if e.get("type") == "completion_open"] and agent.stop_reason == "final"
    assert len(client.steps) == 1 and agent.mission["completion_rounds"] == 2


def test_an_answer_to_the_note_without_new_work_is_not_sent_back_again(agent_with):
    client = ScriptedClient(write(1), say("Part one is written."), say("It is all there, as I said."), say("unused"))
    agent, seen = agent_with(client, Says("no: part two was not written"))
    agent.run("write the two parts")
    assert rounds(seen) == [(1, 1)] and [e["found"] for e in seen if e.get("type") == "completion_open"] == ["part two was not written"]


def test_the_same_call_made_again_is_not_new_work(agent_with):
    client = ScriptedClient(write(1), say("Part one is written."), write(1), say("Written again."), say("unused"))
    agent, seen = agent_with(client, Says("no: part two was not written"))
    agent.run("write the two parts")
    assert rounds(seen) == [(1, 1)] and len([e for e in seen if e.get("type") == "completion_open"]) == 1


def test_the_same_finding_after_new_work_is_told_to_the_person_and_does_not_go_on_for_ever(agent_with):
    steps = []
    for n in range(1, 9):
        steps += [write(n), say(f"Wrote part {n}.")]
    client = ScriptedClient(*steps, say("unused"))
    judge = Says("no: the summary of 3 pages is missing", "no: the summary of 4 pages is missing")      # the same finding, with another number
    agent, seen = agent_with(client, judge)
    agent.run("write the parts and the summary")
    assert rounds(seen) == [(n, n) for n in range(1, MAX_SAME_FINDING + 1)]
    assert len([e for e in seen if e.get("type") == "completion_open"]) == 1 and judge.calls == MAX_SAME_FINDING + 1
    assert agent.stop_reason == "final"


def test_a_file_changed_by_a_command_counts_as_new_work(agent_with):
    client = ScriptedClient(say("Done."), say("Done now."), say("And now."), say("unused"))
    agent, seen = agent_with(client, Says("no: a.txt is missing", "no: b.txt is missing", "yes"))
    changes = [0]
    agent.changes = lambda: changes[0]
    answers = iter(range(10))
    original = agent.completion

    def check(*a, **k):                                                # a file changes between the second answer and its check
        if next(answers) == 1:
            changes[0] += 1
        return original(*a, **k)
    agent.completion = check
    agent.run("make the two files")
    assert rounds(seen) == [(1, 1), (2, 2)] and not [e for e in seen if e.get("type") == "completion_open"]
