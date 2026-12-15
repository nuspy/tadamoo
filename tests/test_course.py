"""The watch on the course of a request: a note to the agent when a signal first appears, a card to the person when it comes back."""
from test_agent_loop import ScriptedClient, call, make, say

from tadamoo import course
from tadamoo.permissions import PermissionLevel, PermissionManager
from tadamoo.tools.registry import EffectClass


def failed(name, text="Error: no such file 12"):
    return {"type": "tool_end", "name": name, "status": "failed", "decision": "executed", "output": text}


class Fake:
    _loop_strikes = 0
    max_turns = 0
    turns: list = []
    context = None
    messages: list = []


def test_the_same_failure_twice_is_a_note_and_twice_more_is_a_card():
    watcher = course.Watcher()
    watcher.observe(failed("read_file", "Error: no such file 12"))
    assert watcher.check(Fake(), 1) is None
    watcher.observe(failed("read_file", "Error: no such file 99"))                      # numbers do not make it another failure
    first = watcher.check(Fake(), 2)
    assert first.stage == "note" and first.kind == "repeat_error" and "read_file failed 2 times" in first.note
    assert watcher.check(Fake(), 3) is None                                              # the cooldown
    watcher.observe(failed("read_file"))
    assert watcher.check(Fake(), 5) is None
    watcher.observe(failed("read_file"))
    second = watcher.check(Fake(), 7)
    assert second.stage == "card" and second.card()["questions"][0]["options"][0]["recommended"]
    assert watcher.check(Fake(), 12) is None                                             # a card is made once for a signal


def test_a_different_tool_or_a_gate_or_a_loop_strike_each_has_its_own_signal():
    watcher = course.Watcher()
    watcher.observe(failed("read_file", "Error: a"))
    watcher.observe(failed("write_file", "Error: a"))
    assert watcher.check(Fake(), 1) is None
    watcher.observe({"type": "gate", "decision": "retry"})
    watcher.observe({"type": "gate", "decision": "retry"})
    assert watcher.check(Fake(), 3).kind == "gate"
    striking = Fake()
    striking._loop_strikes = 1
    assert watcher.check(striking, 6).kind == "loop"


def test_the_matching_lesson_goes_into_the_note_and_its_fix_into_the_first_option():
    watcher = course.Watcher(lambda q: "Lessons from your earlier work (advice):\n- reading a mistyped name. fix: list the folder first")
    watcher.observe(failed("read_file"))
    watcher.observe(failed("read_file"))
    note = watcher.check(Fake(), 1)
    assert "list the folder first" in note.note and note.fix == "list the folder first"
    assert note.card()["questions"][0]["options"][0]["label"] == "Try the lesson"


def test_a_lesson_line_with_a_capital_fix_does_not_break_the_check():
    for word in ("Fix", "FIX", "fix"):
        watcher = course.Watcher(lambda q, w=word: f"Lessons:\n- a mistyped name. {w}: list the folder first")
        watcher.observe(failed("read_file"))
        watcher.observe(failed("read_file"))
        assert watcher.check(Fake(), 1).fix == "list the folder first"
    plain = course.Watcher(lambda q: "Lessons:\n- nothing to add here")
    plain.observe(failed("read_file"))
    plain.observe(failed("read_file"))
    assert plain.check(Fake(), 1).fix == ""


def test_a_failing_course_check_does_not_end_the_turn_and_is_recorded(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    agent, _ = make(ws, ScriptedClient(say("done")))
    recorded = []

    class Ledger:
        def record(self, actor, action, details):
            recorded.append((action, details))

    class Broken(course.Watcher):
        def check(self, agent, step):
            raise IndexError("list index out of range")
    agent.audit, agent.course = Ledger(), Broken()
    agent.run("hello")
    assert agent.stop_reason != "error" and agent.messages[-1]["content"] == "done"
    assert any(a == "course_error" and "IndexError" in d["traceback"] for a, d in recorded)


def test_a_near_fold_is_told_once():
    class Ctx:
        mask_at, budget_tokens = 0.7, 1000

        def estimate_tokens(self, messages):
            return 640

    agent = Fake()
    agent.context = Ctx()
    watcher = course.Watcher()
    got = watcher.check(agent, 1)
    assert got.kind == "fold" and got.problem == "64%" and watcher.check(agent, 9) is None


def test_the_fold_note_gives_the_numbers_and_whether_compaction_is_on():
    class Comp:
        enabled, threshold = True, 0.85

    class Ctx:
        mask_at, budget_tokens, compaction = 0.7, 1000, Comp()

        def estimate_tokens(self, messages):
            return 640

    agent = Fake()
    agent.context = Ctx()
    note = course.Watcher().check(agent, 1).note
    assert "64% of the window" in note and "from 70%" in note and "folded into a record from 85%" in note and "nearly full" not in note
    Ctx.compaction.enabled = False
    agent.context = Ctx()
    assert "compaction is off" in course.Watcher().check(agent, 1).note


def test_the_loop_tells_the_agent_and_then_asks_the_person_and_ends_the_turn_there(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    steps = [call("read_file", {"path": f"missing{i}.txt"}, f"c{i}") for i in range(8)] + [say("never reached")]
    client = ScriptedClient(*steps)
    agent, _ = make(ws, client, permissions=PermissionManager(level=PermissionLevel.DEFAULT))
    asked = []

    def ask_user(questions, intro=""):
        asked.append((questions, intro))
        agent.request_end_turn()
        return "The questions are on the user's screen."
    agent.tools.register("ask_user", "asks", {"type": "object", "properties": {}}, EffectClass.PURE, ask_user)
    agent.course = course.Watcher()
    seen = []
    agent.on_event = seen.append
    agent.run("read the missing files")
    kinds = [(e["kind"], e["stage"]) for e in seen if e.get("type") == "course_check"]
    assert kinds[0] == ("repeat_error", "note") and kinds[-1] == ("repeat_error", "card")
    assert agent.stop_reason == "asked" and asked and asked[0][1].startswith("I keep running into the same problem")
    assert any("Course check" in str(m.get("content")) for m in agent.messages if m.get("role") == "user")


def test_at_the_auto_level_the_loop_never_asks_the_person_and_the_agent_changes_course(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    steps = [call("read_file", {"path": f"missing{i}.txt"}, f"c{i}") for i in range(8)] + [say("done")]
    agent, _ = make(ws, ScriptedClient(*steps), permissions=PermissionManager(level=PermissionLevel.AUTO))
    asked = []
    agent.tools.register("ask_user", "asks", {"type": "object", "properties": {}}, EffectClass.PURE, lambda questions, intro="": asked.append(intro))
    agent.course = course.Watcher()
    seen = []
    agent.on_event = seen.append
    agent.run("read the missing files")
    stages = [e["stage"] for e in seen if e.get("type") == "course_check"]
    assert stages and set(stages) == {"note"} and not asked and agent.stop_reason != "asked"
    assert any("Course check" in str(m.get("content")) for m in agent.messages if m.get("role") == "user")


def test_a_command_that_ends_with_a_code_other_than_zero_is_a_failure_and_a_clean_one_is_not():
    bad = '{"exit_code": 2, "stdout": "", "stderr": "python: can\'t open file \'C:\\\\x\\\\missing_script.py\': [Errno 2] No such file", "success": false}'
    watcher = course.Watcher()
    for _ in range(2):
        watcher.observe({"type": "tool_end", "name": "shell_command", "status": "completed", "decision": "executed", "output": bad})
    note = watcher.check(Fake(), 1)
    assert note.kind == "repeat_error" and "shell_command failed 2 times" in note.note
    ok = course.Watcher()
    for _ in range(3):
        ok.observe({"type": "tool_end", "name": "shell_command", "status": "completed", "decision": "executed", "output": '{"exit_code": 0, "stdout": "fine"}'})
    assert ok.check(Fake(), 1) is None


def test_failures_in_a_row_with_different_messages_are_a_signal_until_something_is_written():
    watcher = course.Watcher()
    for text in ("python: can't open file x", "python3: command not found", "'py' is not recognized"):
        watcher.observe({"type": "tool_end", "name": "shell_command", "status": "completed", "decision": "executed",
                         "output": '{"exit_code": 1, "stdout": "", "stderr": "' + text + '"}'})
    got = watcher.check(Fake(), 1)
    assert got.kind == "streak" and "3 calls in a row failed" in got.note
    fixed = course.Watcher()
    for _ in range(2):
        fixed.observe(failed("shell_command", "Error: a"))
    fixed.observe({"type": "tool_end", "name": "edit_file", "status": "completed", "decision": "executed", "output": "ok"})
    fixed.observe(failed("shell_command", "Error: b"))
    assert fixed.streak == 1
