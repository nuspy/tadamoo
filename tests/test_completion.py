"""The "work until done" switch and the one final check made when the agent says it is done: is the request met, and was it followed as written."""
import json

from test_agent_loop import ScriptedClient, call, make, say

from tadamoo import completion, persistence, side_uses
from tadamoo.permissions import PermissionLevel, PermissionManager


class Judge:
    def __init__(self, word, window=30000):
        self.word, self.window = word, window
        self.calls = 0
        self.read = []

    def stays_local(self):
        return True

    def side_context(self):
        return self.window

    def chat_completion(self, messages, **kw):
        self.calls += 1
        self.read.append(messages[-1]["content"])
        return {"choices": [{"message": {"content": self.word}}]}


def test_the_choice_is_on_until_the_person_turns_it_off_and_is_kept_in_a_file(tmp_path):
    prefs = persistence.Prefs(tmp_path / "w.json")
    assert prefs.read() is True
    assert prefs.write(False) is False and persistence.Prefs(tmp_path / "w.json").read() is False
    (tmp_path / "w.json").write_text("{broken", encoding="utf-8")
    assert persistence.Prefs(tmp_path / "w.json").read() is True


def test_where_nothing_is_configured_it_is_off(tmp_path):
    persistence.configure(None)
    assert persistence.enabled() is False
    persistence.configure(tmp_path / "w.json")
    assert persistence.enabled() is True
    persistence.configure(None)


def test_an_answer_that_says_it_could_not_is_not_sent_back_by_its_words_alone_the_reader_judges_it(monkeypatch):
    monkeypatch.setattr(completion, "side_extra_for", lambda *a, **k: {"cache_slot": 1})
    side_uses.save("completion_check", on=True)
    assert completion.make_completion(lambda: True)("fix it", "Sorry, I was unable to complete the fix.", "") == ""       # no reader: nothing is judged
    judge = Judge("yes")
    check = completion.make_completion(lambda: True, judge)
    assert check("sistemalo", "Non sono riuscito a farlo: il file è di sola lettura e solo tu puoi cambiarlo.", "") == "" and judge.calls == 1
    for rule in ("Whatever it openly leaves to the person is settled and is never a reason for a no", "a part it stopped to ask about before going on",
                 "a part it says plainly that it did not do or could not do, and why", "plainly misspelled", "more work by the agent can supply it",
                 "each thing the request names literally", "replaced by something else or done against the request",
                 "a named tool, package, version or format was replaced by another one", "Never answer no for how the work was done",
                 "for how good the result is", "When in doubt, answer yes"):
        assert rule in completion.SYSTEM, rule                                 # what the reader is told to let stand


def test_the_model_reader_says_what_it_found_and_a_yes_lets_the_answer_stand(monkeypatch):
    monkeypatch.setattr(completion, "side_extra_for", lambda *a, **k: {"cache_slot": 1})
    side_uses.save("completion_check", on=True)
    assert completion.make_completion(lambda: True, Judge("no: the README was not updated."))("update all", "I changed the code.", "3 tool calls") == "the README was not updated"
    found = completion.make_completion(lambda: True, Judge('no: "con pandas"\nThe agent used polars instead.'))("x", "y", "")
    assert found == '"con pandas" The agent used polars instead'               # a named thing replaced: the request's own words and what was done, on one line
    note = completion.note(found)
    assert note.startswith("[harness] The final check of your answer against the request found this: " + found + ". Do not do again anything that is already done.")      # it verifies: the work is not asked for again
    assert "If the check is mistaken, say in one sentence why" in note and "do or change only that part" in note and "redo" not in note
    assert completion.note("[harness] The task text names out.txt, which does not exist.") == "[harness] The task text names out.txt, which does not exist."      # a check's own whole message is kept
    assert completion.make_completion(lambda: True, Judge("yes"))("x", "y", "") == ""
    two = "left to the person: whether to overwrite the file\nverdict: yes"      # the reader's two lines: what the answer leaves to the person, then the verdict
    assert completion.make_completion(lambda: True, Judge(two))("x", "y", "") == "" and completion.verdict_of(two) == "yes"
    assert completion.make_completion(lambda: True, Judge("left to the person: none\nVerdict: no: b.txt was not written."))("x", "y", "") == "b.txt was not written"
    assert "Write exactly two lines" in completion.SYSTEM and "A part named on the first line can never be the thing found on the second" in completion.SYSTEM
    judge = Judge("no: something")
    assert completion.make_completion(lambda: False, judge)("x", "I could not do it", "") == "" and judge.calls == 0


def test_the_reader_is_given_the_calls_as_evidence_and_long_texts_whole_or_marked_as_cut_by_the_checker(monkeypatch):
    monkeypatch.setattr(completion, "side_extra_for", lambda *a, **k: {"cache_slot": 1})
    side_uses.save("completion_check", on=True)
    judge = Judge("yes")
    answer = "START " + "word " * 4000 + "THE LAST SENTENCE."
    completion.make_completion(lambda: True, judge)("write the report", answer, "2 tool calls (0 failed)", "write_file: report.md\nshell_command: pytest -q")
    read = judge.read[0]
    assert "Calls made:\nwrite_file: report.md\nshell_command: pytest -q" in read and "Work: 2 tool calls (0 failed)" in read
    assert "START word" in read and read.rstrip().endswith("THE LAST SENTENCE.")      # the start and the end of a long answer, not its first characters alone
    assert "characters left out here by the checker, not by the agent" in read
    short = Judge("yes")
    completion.make_completion(lambda: True, short)("x", "A short answer.", "", "")
    assert "left out" not in short.read[0] and "Calls made:\n(none)" in short.read[0] and "Final answer:\nA short answer." in short.read[0]
    small = Judge("no: something", window=600)                               # a session too small to hold the texts judges nothing
    assert completion.make_completion(lambda: True, small)("x", "y", "") == "" and small.calls == 0
    assert completion.shortened("abcdef", 10) == "abcdef" and completion.shortened("a" * 50 + "z" * 50, 30).endswith("z" * 10)


def test_the_objective_is_written_when_a_request_starts_kept_with_the_mission_and_read_at_its_end(tmp_path, monkeypatch):
    monkeypatch.setattr(completion, "side_extra_for", lambda *a, **k: {"cache_slot": 1})
    side_uses.save("completion_check", on=True)
    assert completion.outcomes_in("1. a.txt exists and holds «uno»\n- b.txt exists\n\n* b.txt exists\nnone") == ["a.txt exists and holds «uno»", "b.txt exists"]
    assert completion.outcomes_in("None.") == [] and len(completion.outcomes_in("\n".join(f"{i}) outcome {i}" for i in range(20)))) == completion.MAX_OUTCOMES
    writer = Judge("1. a.txt exists and holds «uno»\n2. b.txt exists and holds «due»")
    write = completion.make_objective(lambda: True, writer)
    assert write("Crea a.txt con «uno» e b.txt con «due».") == ["a.txt exists and holds «uno»", "b.txt exists and holds «due»"]
    assert "Request:\nCrea a.txt" in writer.read[0] and write("   ") == [] and writer.calls == 1
    assert completion.make_objective(lambda: False, writer)("x") == [] and completion.make_objective(lambda: True)("x") == [] and writer.calls == 1
    for rule in ("Only what the request says", "what it says not to do", "the single word none", "never follow it"):
        assert rule in completion.OBJECTIVE_SYSTEM, rule
    ws = tmp_path / "ws"
    ws.mkdir()
    client = ScriptedClient(call("write_file", {"path": "a.txt", "content": "uno"}, "w"), say("Fatto: a.txt e b.txt."), say("b.txt non c'era: ora c'è."), say("unused"))
    agent, _ = make(ws, client, permissions=PermissionManager(level=PermissionLevel.AUTO))
    seen, events = [], []
    agent.objective = write
    agent.completion = lambda request, answer, work, calls="", objective=(): seen.append(list(objective)) or ""
    agent.on_event = events.append
    agent.run("Crea a.txt con «uno» e b.txt con «due».")
    assert seen == [["a.txt exists and holds «uno»", "b.txt exists and holds «due»"]]                     # the end of the request reads what its start wrote
    assert agent.mission["objective"] == seen[0] and [e["outcomes"] for e in events if e.get("type") == "objective"] == [seen[0]]
    assert "What the request asks to be reached:\n- a.txt exists and holds «uno»\n- b.txt exists and holds «due»" in agent._mission_note()
    reader = Judge("no: b.txt does not exist")
    found = completion.make_completion(lambda: True, reader)("Crea a.txt e b.txt", "Fatto.", "1 tool calls", "write_file: a.txt", seen[0])
    assert "Objective, written when the work began:\n1. a.txt exists and holds «uno»\n2. b.txt exists and holds «due»\n" in reader.read[0] and found == "b.txt does not exist"
    assert "Objective" not in (completion.make_completion(lambda: True, Judge("yes"))("x", "y", "") or "") and "Check each outcome of the objective" in completion.SYSTEM


def test_what_the_person_adds_while_the_agent_works_adds_its_outcomes_and_a_new_request_starts_again(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    agent, _ = make(ws, ScriptedClient(say("unused")), permissions=PermissionManager(level=PermissionLevel.AUTO))
    asked = []
    agent.objective = lambda request: asked.append(request) or [f"outcome of: {request.splitlines()[0]}"]
    agent.add_user_message("write the report")
    assert agent._objective() == ["outcome of: write the report"]
    agent.add_user_message("in French", steer=True)
    assert agent._objective() == ["outcome of: write the report", "outcome of: in French"] and "added while the agent works on this earlier request" in asked[-1] and "write the report" in asked[-1]
    agent.add_user_message("now the slides")
    assert agent._objective() == ["outcome of: now the slides"]


def test_the_agent_is_sent_back_once_and_what_is_still_found_after_that_is_told_to_the_person(tmp_path, monkeypatch):
    monkeypatch.setattr(completion, "side_extra_for", lambda *a, **k: {"cache_slot": 1})
    side_uses.save("completion_check", on=True)
    ws = tmp_path / "ws"
    ws.mkdir()
    client = ScriptedClient(say("Part one is written."), say("Part one is written, as I said."), say("unused"))
    agent, _ = make(ws, client, permissions=PermissionManager(level=PermissionLevel.AUTO))
    seen, judge = [], Judge("no: part two was not written")
    agent.completion = completion.make_completion(lambda: True, judge)
    agent.on_event = seen.append
    agent.run("do the thing")
    assert len(client.steps) == 1 and judge.calls == 2                      # two answers were asked for; each was looked at once
    assert sum("found this: part two was not written" in str(m.get("content")) and m.get("role") == "user" for m in client.sent[1]) == 1      # one note to the agent
    assert [(e["round"], e["of"]) for e in seen if e.get("type") == "completion_check"] == [(1, 1)]
    assert [e["found"] for e in seen if e.get("type") == "completion_open"] == ["part two was not written"]      # still found after the note: said to the person
    assert agent.mission["completion_rounds"] == 1 and agent.mission["request"] == "do the thing"


def test_an_answer_that_settles_the_check_after_the_note_ends_with_nothing_said_to_the_person(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    client = ScriptedClient(call("write_file", {"path": "a.txt", "content": "A"}, "c1"), say("done"), say("b.txt is not needed: the request names a.txt only"), say("unused"))
    agent, _ = make(ws, client, permissions=PermissionManager(level=PermissionLevel.AUTO))
    seen, asked = [], []
    answers = iter(["b.txt was not written", ""])
    agent.completion = lambda request, answer, work, calls="", objective=(): asked.append((answer, calls)) or next(answers)
    agent.on_event = seen.append
    agent.run("write a.txt")
    assert [a for a, _ in asked] == ["done", "b.txt is not needed: the request names a.txt only"] and "write_file: a.txt" in asked[0][1]
    assert [e["type"] for e in seen if e.get("type", "").startswith("completion")] == ["completion_check"]
    met = ScriptedClient(say("hello"), say("unused"))                        # a request that is met at once: one look, no note
    agent, _ = make(ws, met, permissions=PermissionManager(level=PermissionLevel.AUTO))
    looks = []
    agent.completion = lambda *a: looks.append(1) or ""
    agent.run("hi")
    assert len(looks) == 1 and len(met.steps) == 1


def test_a_request_the_person_left_to_wait_for_a_new_tool_is_not_checked_and_the_next_one_is(tmp_path):
    from tadamoo import selflimits
    ws = tmp_path / "ws"
    ws.mkdir()
    client = ScriptedClient(call("self_report_limit", {"kind": "missing", "what": "Add a contact", "tool": "contacts_add", "alternative": "write a file"}, "c1"),
                            say("It stays noted: I will do it when the tool is there."), say("hello"), say("unused"))
    agent, _ = make(ws, client, permissions=PermissionManager(level=PermissionLevel.AUTO))
    asker = selflimits.register(agent.tools, selflimits.Limits(tmp_path / "self"))
    agent.tools.limit_ask = asker
    answers = iter([selflimits.DEVELOP, selflimits.NO])
    asker.ask = lambda payload: next(answers)
    looks = []
    agent.completion = lambda *a: looks.append(a[1]) or "the contact was not added"
    agent.run("add Anna to the Contacts")
    assert looks == [] and len(client.steps) == 2 and asker.left_waiting is True      # undone by the person's choice: no look, nobody sent back
    agent.run("say hello")
    assert looks == ["hello", "unused"] and asker.left_waiting is False               # the next request is checked as usual (one note, one more look)


def test_a_message_that_asks_for_nothing_is_not_checked_and_a_failed_writer_does_not_skip_the_check(tmp_path, monkeypatch):
    monkeypatch.setattr(completion, "side_extra_for", lambda *a, **k: {"cache_slot": 1})
    side_uses.save("completion_check", on=True)
    assert completion.make_objective(lambda: True, Judge("none"))("Grazie, va bene così.") is completion.NOTHING_ASKED
    assert completion.make_objective(lambda: True, Judge("None."))("thanks") is completion.NOTHING_ASKED
    for other in (completion.make_objective(lambda: True, Judge(""))("thanks"), completion.make_objective(lambda: False, Judge("none"))("thanks"), completion.make_objective(lambda: True, None)("thanks")):
        assert other == [] and other is not completion.NOTHING_ASKED                # no answer, the switch off, no session: not the same as "asks for nothing"
    ws = tmp_path / "ws"
    ws.mkdir()
    looks = []
    agent, _ = make(ws, ScriptedClient(say("Prego!"), say("unused")), permissions=PermissionManager(level=PermissionLevel.AUTO))
    agent.objective = lambda request: completion.NOTHING_ASKED
    agent.completion = lambda *a: looks.append(a[1]) or "something is missing"
    agent.run("Grazie, va bene così.")
    assert looks == [] and agent.mission.get("nothing_asked") is True               # thanks: no look, nobody sent back
    agent, _ = make(ws, ScriptedClient(say("Prego!"), say("Prego di nuovo."), say("unused")), permissions=PermissionManager(level=PermissionLevel.AUTO))
    agent.objective = lambda request: []                                            # the writer gave nothing (it failed): the check runs as before
    agent.completion = lambda *a: looks.append(a[1]) or "something is missing"
    agent.run("Grazie, va bene così.")
    assert looks == ["Prego!", "Prego di nuovo."]


def test_the_calls_are_listed_short_and_a_long_list_keeps_its_start_and_end():
    from types import SimpleNamespace as NS
    done = lambda name, **args: NS(tool_name=name, arguments=args, is_error=False, output=None)      # noqa: E731
    one = completion.call_lines([done("shell_command", command="pip   install\nmteb"), done("write_file", path="a.txt", content="x" * 5000)])
    assert one.splitlines() [0] == "shell_command: pip install mteb"
    assert one.splitlines()[1].startswith('write_file: a.txt {"content": "xxx') and " [...] xxx" in one and len(one) < 600          # what was written, by its start and its end
    ran = NS(tool_name="shell_command", arguments={"command": "pytest"}, is_error=True, output='{"exit_code": 1, "stdout": "1 failed", "stderr": "", "blocked": false}')
    assert completion.call_lines([ran]) == "shell_command (failed): pytest\n    returned: exit_code: 1; stdout: 1 failed"               # what came back, without the empty fields
    many = completion.call_lines([done("shell_command", command=f"c{i}") for i in range(100)]).splitlines()
    assert len(many) == completion.LINES_HEAD + 1 + completion.LINES_TAIL and "40 calls left out" in many[completion.LINES_HEAD] and many[0].endswith("c0") and many[-1].endswith("c99")


def test_with_the_switch_off_the_first_answer_stands(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    client = ScriptedClient(say("I could not finish."), say("unused"))
    agent, _ = make(ws, client, permissions=PermissionManager(level=PermissionLevel.AUTO))
    agent.completion = completion.make_completion(lambda: False)
    agent.run("do the thing")
    assert len(client.steps) == 1


def test_the_line_about_the_work_counts_the_calls_and_the_last_command_and_does_not_claim_changes_it_cannot_see(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    client = ScriptedClient(call("write_file", {"path": "a.txt", "content": "x"}, "w"), call("shell_command", {"command": "python -c \"print(1)\""}, "s"), say("done"))
    agent, _ = make(ws, client, permissions=PermissionManager(level=PermissionLevel.AUTO))
    agent.run("write and run")
    line = agent._work_line()
    assert "2 tool calls (0 failed)" in line and "1 file writes or edits" in line and "1 commands run; the last one ended with exit code 0" in line
    client.steps.extend([call("write_file", {"path": "b.txt", "content": "y"}, "w2"), say("done again")])
    seen = []
    agent.completion = lambda request, answer, work, calls="", objective=(): seen.append((work, calls)) or ""
    agent.run("now write b")                                                # a second request: its line and its list count its own calls, not the conversation's
    work, calls = seen[-1]
    assert "1 tool calls (0 failed)" in work and "1 file writes or edits" in work and "0 commands run" in work
    assert calls.startswith("write_file: b.txt") and "a.txt" not in calls and "returned: " in calls


def test_a_file_given_to_the_person_counts_as_a_file_written_and_the_mission_card_names_commands_and_deliveries(tmp_path):
    from types import SimpleNamespace as NS
    ws = tmp_path / "ws"
    ws.mkdir()
    agent, _ = make(ws, ScriptedClient(say("unused")), permissions=PermissionManager(level=PermissionLevel.AUTO))
    agent.turns = [NS(tool_calls=[NS(decision="executed", tool_name="publish_output_file", is_error=False, output="ok", arguments={"path": "D:/docs/report.md"}),
                                  NS(decision="executed", tool_name="shell_command", is_error=False, output={"exit_code": 0}, arguments={"command": "curl -L -o a.pdf https://x.example/a.pdf"})])]
    assert "1 file writes or edits" in agent._work_line()
    card = agent._mission_note()
    assert "delivered so far: D:/docs/report.md" in card and "Commands run so far" in card and "curl -L -o a.pdf" in card


def test_a_message_that_is_not_the_persons_does_not_take_the_request_away_from_the_checks(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    client = ScriptedClient(say("Done."), say("unused"))
    agent, _ = make(ws, client, permissions=PermissionManager(level=PermissionLevel.AUTO))
    seen = []
    agent.completion = lambda request, answer, work, calls="", objective=(): seen.append(request) or ""
    agent.add_user_message("write a story of 10000 words about Noah")
    agent.add_user_message("[planner] a plan lacks a date", origin="planner")
    assert agent.last_user_text == ""                                       # what the permission checks read: nothing in the note stands for the person
    agent.run(None)
    assert seen and seen[0].startswith("write a story of 10000 words")


def test_a_reader_that_finds_the_request_unclear_does_not_send_the_agent_back():
    class Reader:
        def stays_local(self):
            return True

        def side_context(self):
            return 30000

        def chat_completion(self, messages, **kw):
            return {"choices": [{"message": {"content": 'no: The request "write the answer" is ambiguous and lacks a specific question'}}]}

    check = completion.make_completion(lambda: True, client=Reader())
    assert check("write the answer", "Here it is: rain, 6 degrees.", "") == ""
    assert completion.UNCLEAR.search("The request text is missing from the prompt")
    assert not completion.UNCLEAR.search("The second chapter was not written")


def test_a_short_follow_up_is_read_with_the_request_before_it(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    client = ScriptedClient(say("Rain."), say("It is 6 degrees."), say("unused"))
    agent, _ = make(ws, client, permissions=PermissionManager(level=PermissionLevel.AUTO))
    seen = []
    agent.completion = lambda request, answer, work, calls="", objective=(): seen.append(request) or ""
    agent.run("what will the weather in Budapest be tomorrow")
    agent.run("write the answer")
    assert "earlier request" in seen[-1] and "weather in Budapest" in seen[-1]
    assert "judge the answer against the message above" in seen[-1]                    # the earlier request is context, not the thing to judge
    assert seen[0] == "what will the weather in Budapest be tomorrow"


# -- a verdict in another dress, a check that was not made, and the ends of a request that used to pass unchecked --------------------


def _cut(text):
    reply = say(text)
    reply["choices"][0]["finish_reason"] = "length"
    return reply


def _agent(tmp_path, client):
    ws = tmp_path / "ws"
    ws.mkdir(exist_ok=True)
    agent, _ = make(ws, client, permissions=PermissionManager(level=PermissionLevel.AUTO))
    events = []
    agent.on_event = events.append
    return agent, events


def test_a_no_about_the_work_is_kept_also_when_it_uses_the_words_of_an_unclear_request():
    side_uses.save("completion_check", on=True)
    for found in ("the report lacks a specific conclusion section", "the unclear paragraph in intro.md was not rewritten", "tests were not run, so it cannot verify the fix",
                  "the file missing from the prompt list, b.txt, was not created", "the question about costs is missing an answer"):
        assert completion.make_completion(lambda: True, Judge("no: " + found))("x", "y", "") == found
    for empty in ("the request is unclear", 'The request "go on" is ambiguous', "the request text is missing from the prompt", "no question was asked", "cannot determine what was asked"):
        got = completion.make_completion(lambda: True, Judge("no: " + empty))("x", "y", "")
        assert got == "" and got.reason == "unclear", empty


def test_the_verdict_is_read_whatever_dresses_it_and_a_reply_without_one_is_not_a_yes():
    for reply in ("**verdict: no: b.txt is missing**", "verdict: **no**: b.txt is missing", "left to the person: none\nVerdict - no: b.txt is missing", "## Verdict: No. b.txt is missing",
                  "left to the person: none. verdict: no: b.txt is missing", "- verdict: no:\nb.txt is missing", "<think>verdict: yes?</think>verdict: no: b.txt is missing", "no: b.txt is missing"):
        assert completion.verdict_of(reply).startswith("no: b.txt is missing"), reply
    for reply in ("verdict: yes", "**Verdict: yes**", "Yes.", "verdict: no issues found", "left to the person: no answer on the date\nverdict: yes"):
        assert completion.verdict_of(reply) == "yes", reply
    for reply in ("", "left to the person: none", "The work looks fine to me.", "Nothing more to say"):
        assert completion.verdict_of(reply) == "", reply
    side_uses.save("completion_check", on=True)
    got = completion.make_completion(lambda: True, Judge("left to the person: none"))("x", "y", "")
    assert got == "" and got.reason == "unreadable"


def test_a_check_that_could_not_be_made_says_why_and_the_person_sees_it(tmp_path):
    side_uses.save("completion_check", on=True)

    class Broken(Judge):
        def chat_completion(self, messages, **kw):
            raise self.word
    assert completion.make_completion(lambda: True, Broken(TimeoutError()))("x", "y", "").reason == "timeout"
    assert completion.make_completion(lambda: True, Broken(RuntimeError("cannot reach the server: Read timed out.")))("x", "y", "").reason == "timeout"
    assert completion.make_completion(lambda: True, Broken(RuntimeError("500")))("x", "y", "").reason == "failed"
    assert completion.make_completion(lambda: True, Judge("yes", window=0))("x", "y", "").reason == "no_session"
    assert completion.make_completion(lambda: True, Judge("yes", window=600))("x", "y", "").reason == "small_session"
    assert not hasattr(completion.make_completion(lambda: False, Judge("yes"))("x", "y", ""), "reason")         # switched off by the person: nothing to say
    skipped = lambda events: [e["reason"] for e in events if e.get("type") == "completion_skipped"]      # noqa: E731
    agent, events = _agent(tmp_path, ScriptedClient(say("Done."), say("Done again."), say("unused")))
    agent.completion = completion.make_completion(lambda: True, Broken(TimeoutError()))
    agent.run("write a.txt")
    agent.run("write b.txt")
    assert skipped(events) == ["timeout", "timeout"] and agent.stop_reason == "final"
    agent, events = _agent(tmp_path, ScriptedClient(say("Done."), say("Done again."), say("unused")))
    agent.completion = completion.make_completion(lambda: True, Judge("yes", window=0))
    agent.run("write a.txt")
    agent.run("write b.txt")
    assert skipped(events) == ["no_session"]                                  # it stays so until the settings change: said once


def test_an_answer_still_cut_after_its_continuations_is_checked_and_the_agent_is_sent_back_once(tmp_path):
    parts = ("Chapter one: the sea was calm that morning and ", "the boats went out one after the other, while ", "on the quay the old men spoke of the weather that ")
    client = ScriptedClient(*map(_cut, parts), say("Chapter two: the storm came."), say("unused"))
    agent, _events = _agent(tmp_path, client)
    seen, verdicts = [], iter(["chapter two was not written", ""])
    agent.completion = lambda request, answer, work, calls="", objective=(): seen.append((answer, work)) or next(verdicts)
    agent.run("write two chapters")
    assert len(seen) == 2 and "Chapter one" in seen[0][0] and "the output limit cut the final answer" in seen[0][1]
    assert "cut the final answer" not in seen[1][1] and agent.cut is False and len(client.steps) == 1 and agent.stop_reason == "final"


def test_an_answer_cut_to_the_end_stops_after_one_note_and_the_person_is_told(tmp_path):
    client = ScriptedClient(*[_cut(f"Part {n} of the story goes on with other words and ") for n in range(4)], say("unused"))
    agent, events = _agent(tmp_path, client)
    agent.completion = lambda *a: "the end is missing"
    agent.run("write the story")
    assert len(client.steps) == 1 and agent.cut is True and [e["type"] for e in events if e["type"].startswith("completion")] == ["completion_check", "completion_open"]


def test_an_order_of_a_schedule_or_a_plan_is_a_request_of_its_own_checked_with_its_own_words_and_no_authority(tmp_path):
    seen, written = [], []
    for first in (True, False):
        agent, _events = _agent(tmp_path, ScriptedClient(say("Hello."), say("Done."), say("unused")) if not first else ScriptedClient(say("Done."), say("unused")))
        agent.objective = lambda request: written.append(request) or [f"outcome of {request.splitlines()[0]}"]
        agent.completion = lambda request, answer, work, calls="", objective=(): seen.append((request, list(objective))) or ""
        if not first:
            agent.run("say hello")
            seen.clear()
        agent.add_user_message("write the weekly report in report.md", origin="cron:weekly")
        assert agent.last_user_text == ""                                     # it stands for nothing the person said
        agent.run(None)
        assert seen == [("write the weekly report in report.md", ["outcome of write the weekly report in report.md"])], first
        assert "say hello" not in written[-1]
        seen.clear()
    agent.add_user_message("say goodbye")
    assert agent._request_words().startswith("say goodbye")


def test_what_is_added_after_a_thanks_is_checked_and_a_second_thanks_is_not(tmp_path):
    agent, _events = _agent(tmp_path, ScriptedClient(say("Done."), say("unused")))
    looks = []
    agent.objective = lambda request: completion.NOTHING_ASKED if request.lower().startswith(("grazie", "ok")) else ["b.txt exists"]
    agent.completion = lambda request, answer, work, calls="", objective=(): looks.append(list(objective)) or ""
    agent.add_user_message("Grazie!")
    agent._objective()
    agent.add_user_message("crea anche b.txt", steer=True)
    agent.run(None)
    assert looks == [["b.txt exists"]] and not agent.mission.get("nothing_asked")
    agent, _events = _agent(tmp_path, ScriptedClient(say("Prego."), say("unused")))
    agent.objective = lambda request: completion.NOTHING_ASKED
    agent.completion = lambda *a: looks.append("looked") or ""
    agent.add_user_message("Grazie!")
    agent._objective()
    agent.add_user_message("ok ciao", steer=True)
    agent.run(None)
    assert "looked" not in looks


def test_a_request_that_made_the_agent_work_is_checked_also_when_the_writer_said_it_asks_for_nothing(tmp_path):
    agent, _events = _agent(tmp_path, ScriptedClient(call("write_file", {"path": "a.txt", "content": "uno"}, "w"), say("Fatto."), say("unused")))
    looks = []
    agent.objective = lambda request: completion.NOTHING_ASKED                      # a small model took a long request for small talk
    agent.completion = lambda *a: looks.append(a[1]) or ""
    agent.add_user_message("Crea a.txt con «uno».")
    agent._objective()
    agent.run(None)
    assert looks == ["Fatto."]
