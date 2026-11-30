"""The rows after a task: next steps built by code from the facts of the work (what is left, what failed, what may be doubtful, the project's own checks named
once), shown as plain rows under the answer and never as a question. Scripted model, no engine."""
import json
import threading
import time
from types import SimpleNamespace

import pytest

from tadamoo import agent_loop as al
from tadamoo import nextsteps as ns
from tadamoo.project_profile import Check
from tadamoo.session import Session, SessionStore, Task
from tadamoo.stack import AgentConfig, build_agent


@pytest.fixture(autouse=True)
def _switch(tmp_path):
    ns.configure(lambda: True)
    yield
    ns.configure(None)


# -- the switch ---------------------------------------------------------------------------------------------------

def test_the_switch_is_off_where_nothing_configures_it_and_on_by_default_in_a_file(tmp_path):
    ns.configure(None)
    assert ns.enabled() is False
    ns.configure(tmp_path / "next-steps.json")
    assert ns.enabled() is True
    ns.prefs(tmp_path / "next-steps.json").write(False)
    assert ns.enabled() is False


# -- the facts and the card -----------------------------------------------------------------------------------------

def call(name, path, error=False):
    return al.ToolExecutionResult(name, {"path": path}, "ok", error)


def fake_agent(steps=0, todo=(), gate=None, stop=al.FINAL, written=(), text="Add the report page", broken=False):
    turns = [al.AgentTurn(i + 1, "", "", "") for i in range(steps)]
    if turns:
        turns[0].tool_calls = [call("write_file", p) for p in written] + [call("read_file", "x")] + ([call("edit_file", "broken", True)] if broken else [])
    items = [{"content": c, "status": s} for c, s in todo]
    tools = SimpleNamespace(todo=SimpleNamespace(open_items=lambda: [i for i in items if i["status"] != "completed"]))
    return SimpleNamespace(turns=turns, tools=tools, gate=gate, stop_reason=stop, last_user_text=text)


def prompts(facts, lang="en"):
    return [o["prompt"] for o in ns.offers(facts, lang)]


def test_open_items_make_a_row_even_after_a_short_task():
    facts = ns.facts_from(fake_agent(steps=2, todo=[("write the docs", "pending"), ("tag the release", "in_progress"), ("done one", "completed")]))
    assert ns.wanted(facts) and facts.open_items == ["write the docs", "tag the release"]
    assert prompts(facts) == ["Finish the items still open on the checklist: write the docs; tag the release."]


def test_a_small_task_with_nothing_to_follow_up_has_no_rows():
    assert not ns.wanted(ns.facts_from(fake_agent(steps=ns.MIN_STEPS - 1, written=["a.py"], gate=None)))      # too small
    clean = ns.facts_from(fake_agent(steps=ns.MIN_STEPS + 3, gate=object()))
    assert not ns.wanted(clean) and ns.offers(clean) == []                                                    # large, but nothing points anywhere


def test_files_changed_and_no_check_set_up_offers_to_check_and_to_go_over_the_changes():
    facts = ns.facts_from(fake_agent(steps=ns.MIN_STEPS, written=["a.py", "a.py", "b.py"], gate=None, broken=True))
    assert facts.check == "missing" and facts.changed == ["a.py", "b.py"] and facts.errors == ["edit_file"]
    assert prompts(facts) == ["Go back over what failed along the way (edit_file) and tell me whether anything is still wrong.",
                              "Run the project's tests or its build and tell me what they show.",
                              "Go over the changes you made (a.py, b.py) and point out anything doubtful."]
    assert ns.facts_from(fake_agent(steps=ns.MIN_STEPS, written=["a.py"], gate=object())).check == ""


def test_the_rows_come_in_order_and_there_are_at_most_four():
    facts = ns.facts_from(fake_agent(steps=8, todo=[("tidy up", "pending")], gate=object(), stop=al.VERIFY_FAILED, written=["a.py"], broken=True),
                          checks=detected(("test", "a b")))
    rows = prompts(facts)
    assert len(rows) == ns.MAX_ROWS == 4 and rows[0].startswith("Fix the failing") and rows[1].startswith("Finish the items") and rows[2].startswith("Go back over what failed")
    assert rows[3] == "Run the checks this folder seems to have (a b) and tell me what they show."


def test_every_row_is_marked_as_a_next_step_and_speaks_the_language_of_the_request():
    rows = ns.offers(ns.facts_from(fake_agent(steps=8, todo=[("scrivere i test", "pending")])), "it")
    assert rows == [{"prompt": "Finisci le voci ancora aperte nella lista: scrivere i test.", "kind": "next"}]
    assert prompts(ns.facts_from(fake_agent(steps=8, todo=[("x y", "pending")])), "fr") == ["Finish the items still open on the checklist: x y."]


def detected(*pairs):
    return [Check(kind, command, "pyproject.toml") for kind, command in pairs]


def test_the_projects_checks_are_named_with_the_useful_kinds_first_and_the_ones_without_a_command_left_out():
    checks = detected(("build", "make build"), ("lint", "python -m ruff check ."), ("test", "python -m pytest -x -q"), ("build", ""))
    facts = ns.facts_from(fake_agent(steps=ns.MIN_STEPS, written=["a.py"], gate=None), checks=checks)
    assert [c["command"] for c in facts.checks] == ["python -m pytest -x -q", "python -m ruff check .", "make build"]
    rows = ns.offers(facts)
    assert any("(python -m pytest -x -q; python -m ruff check .; make build)" in r["prompt"] for r in rows) and ns.offers_checks(facts, rows)
    assert not ns.offers_checks(ns.facts_from(fake_agent(steps=1, written=["a.py"])), rows)


# -- the conversation ------------------------------------------------------------------------------------------------

def reply(text="", calls=()):
    message = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = [{"id": f"t{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(calls)]
    return {"choices": [{"message": message, "finish_reason": "tool_calls" if calls else "stop"}]}


class Model:
    def __init__(self, *steps):
        self.steps, self.calls = list(steps), 0

    def chat_completion(self, messages, tools=None, on_delta=None, **kwargs):
        self.calls += 1
        return self.steps.pop(0) if self.steps else reply("ok")

    def context_window(self):
        return None


class Events:
    def __init__(self):
        self.items, self.cond = [], threading.Condition()

    def __call__(self, event):
        with self.cond:
            self.items.append(event)
            self.cond.notify_all()

    def wait(self, kind, timeout=20.0, after=0):
        end = time.monotonic() + timeout
        with self.cond:
            while True:
                for e in self.items[after:]:
                    if e["event"] == kind:
                        return e
                if end - time.monotonic() <= 0:
                    raise AssertionError(f"no {kind} event; got {[e['event'] for e in self.items]}")
                self.cond.wait(0.1)

    def count(self, kind):
        return sum(1 for e in self.items if e["event"] == kind)


def session_with(tmp_path, model, unattended=False, switch=True):
    ws = tmp_path / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    built = build_agent(AgentConfig(workspace=str(ws), data_dir=str(tmp_path / "data"), use_memory=False, use_checkpoints=False, permission_mode="default", max_turns=8),
                        client=model)
    events = Events()
    session = Session(built, SessionStore(tmp_path / "hist", redact=built.agent.secrets.mask_secrets), events, session_id="s1", sleep=lambda s: None, unattended=unattended)
    session.workspace = str(ws)
    ns.configure(lambda: switch)                      # building an agent sets the switch from its own settings
    return session, events, built


TODO = ("todo_write", {"todos": [{"content": "write the docs", "status": "pending"}]})


def open_item_run():
    # the checklist is still open at the answer, the harness sends the agent back once, and the second answer stands
    return [reply(calls=[TODO]), reply("All done."), reply("All done, really.")]


def test_after_a_final_answer_with_open_items_the_next_steps_are_offered_as_prompts_and_nothing_waits_for_a_reply(tmp_path):
    model = Model(*open_item_run())
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", "Prepare the release")
    done = ev.wait("done")
    chips = ev.wait("suggestions")
    assert done["stop_reason"] == al.FINAL and ev.count("ask") == 0                                  # no question: nothing in the list of what waits for the person
    assert [i["prompt"] for i in chips["items"]] == ["Finish the items still open on the checklist: write the docs."] and chips["ms"] == 0 and chips["tokens"] == 0


def test_nothing_is_offered_when_the_switch_is_off_or_nobody_watches_or_the_task_is_small(tmp_path):
    session, ev, _ = session_with(tmp_path / "a", Model(*open_item_run()), switch=False)
    session.send("m1", "Prepare the release")
    ev.wait("done")
    time.sleep(0.3)
    assert ev.count("ask") == 0 and ev.count("suggestions") == 0
    session, ev, _ = session_with(tmp_path / "b", Model(*open_item_run()), unattended=True)
    session.send("m1", "Prepare the release")
    ev.wait("done")
    time.sleep(0.3)
    assert ev.count("ask") == 0 and ev.count("suggestions") == 0
    session, ev, _ = session_with(tmp_path / "c", Model(reply("Hello!")))
    session.send("m1", "Say hello")
    ev.wait("done")
    time.sleep(0.3)
    assert ev.count("ask") == 0


def finished_task(session, written=("a.py",), steps=2):
    agent = session.agent
    agent.stop_reason, agent.last_user_text = al.FINAL, "Add the report page"
    turn = al.AgentTurn(1, "", "", "done", tool_calls=[call("write_file", p) for p in written])
    agent.turns.extend([turn] * steps)
    return Task("t1", "Add the report page", agent, since=0)


def test_the_projects_checks_are_named_once_after_the_first_work_on_files(tmp_path):
    session, ev, _ = session_with(tmp_path, Model())
    (tmp_path / "ws" / "pyproject.toml").write_text("[tool.pytest.ini_options]\ntestpaths = ['tests']\n", encoding="utf-8")
    session.checks_offer = True
    assert session._next_steps(finished_task(session, steps=ns.MIN_STEPS)) is True
    rows = ev.wait("suggestions")
    assert rows["kind"] == "next" and rows["checks_named"] is True and any("python -m pytest -x -q" in i["prompt"] for i in rows["items"])
    assert ev.count("ask") == 0 and session.checks_offer is False                     # a row, not a question: nothing waits for a reply
    again = session._next_steps(finished_task(session, steps=ns.MIN_STEPS))
    assert again is True and ev.items[-1]["checks_named"] is False                     # the rows about the work come again, the checks are not named again


def test_no_checks_row_when_no_file_was_written_or_the_server_has_not_asked_for_it(tmp_path):
    session, ev, _ = session_with(tmp_path, Model())
    (tmp_path / "ws" / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    session.checks_offer = True
    assert session._next_steps(finished_task(session, written=(), steps=ns.MIN_STEPS)) is False
    session.checks_offer = False
    session._next_steps(finished_task(session, steps=ns.MIN_STEPS))
    assert not any(i.get("checks_named") for i in ev.items if i["event"] == "suggestions") and ev.count("ask") == 0


# -- the next steps as ready prompts -----------------------------------------------------------------------------------

def test_the_next_steps_are_ready_prompts_and_nothing_when_nothing_real_is_left():
    facts = ns.Facts(steps=8, open_items=["write the docs", "tag the release"], check="failed")
    rows = prompts(facts, "it")
    assert len(rows) == 2 and rows[0].startswith("Correggi") and "write the docs; tag the release" in rows[1]
    assert prompts(ns.Facts(steps=9, check="missing"), "en") == ["Run the project's tests or its build and tell me what they show."]
    assert ns.offers(ns.Facts(steps=9), "en") == [] and ns.offers(ns.Facts(steps=2, check="missing"), "en") == []
    assert all(set(o) == {"prompt", "kind"} for o in ns.offers(facts, "en"))                  # no question, no options: rows that fill the box
