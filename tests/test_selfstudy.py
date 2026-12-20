"""The study of a limit of TaDaMoo: the author reads the sources and proposes, a program makes the diff and runs the proposal's tests beside the
sources, the judge reads it, and what is kept for the person. Nothing of the sources is ever written."""
import json
import time

import pytest

from serve.self_study import Studies
from tadamoo import selflimits, selfstudy


def reply(*calls, text=None):
    """A model's reply: tool calls (name, arguments) or text."""
    made = [{"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}} for i, (name, args) in enumerate(calls)]
    return {"choices": [{"message": {"role": "assistant", "content": text, **({"tool_calls": made} if made else {})}}], "usage": {"prompt_tokens": 100, "completion_tokens": 10}}


class Scripted:
    """A model that gives its replies in order and keeps what it was sent."""

    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    def chat_completion(self, messages, **kw):
        self.sent.append([dict(m) for m in messages])
        return self.replies.pop(0)


def verdict(word, problems=(), summary="ok"):
    return reply(text=json.dumps({"verdict": word, "summary": summary, "problems": list(problems), "risks": ["none seen"], "risk_class": 1}))


HELLO = 'def hello():\n    return "hi"\n'
TOOL = {"path": "tadamoo/tools/bye.py", "kind": "new", "explanation": "the new tool", "content": 'from tadamoo.tools.hello import hello\n\nNAME = "bye"\n\n\ndef bye():\n    return hello() + " and bye"\n'}
CAPABILITY = {"name": "bye", "what": "Says goodbye to the person.", "when": "the person asks for a goodbye", "tools": ["bye"]}
REGISTER = "tadamoo/selfmade_register.py"
TEST = {"path": "tests/test_bye.py", "kind": "new", "explanation": "its test", "content": 'from tadamoo.tools.bye import bye\n\n\ndef test_bye_says_both():\n    assert bye() == "hello and bye"\n'}
EDIT = {"path": "tadamoo/tools/hello.py", "kind": "edit", "explanation": "the whole word", "find": 'return "hi"', "replace": 'return "hello"'}
PROPOSAL = {"title": "bye", "analysis": "there is no bye", "plan": "add it", "changes": [TOOL, EDIT, TEST], "capability": CAPABILITY, "tests": ["python -m pytest tests/test_bye.py"], "risks": ["none"]}
ROW = {"key": "missing.bye", "kind": "missing", "what": "Say goodbye", "tool": "bye", "alternative": "say it by hand", "times": 1, "waiting": [{"request": "say bye"}]}


@pytest.fixture
def root(tmp_path):
    src = tmp_path / "src-root"
    for folder in ("tadamoo/tools", "tests", "src", "docs"):
        (src / folder).mkdir(parents=True)
    (src / "tadamoo" / "__init__.py").write_text("", encoding="utf-8")
    (src / "tadamoo" / "tools" / "__init__.py").write_text("", encoding="utf-8")
    (src / "tadamoo" / "tools" / "hello.py").write_text(HELLO, encoding="utf-8")
    (src / "tadamoo" / "core.py").write_text("X = 1\n", encoding="utf-8")
    (src / "src" / "engine.cpp").write_text("int main() {}\n", encoding="utf-8")
    return src


def test_the_author_reads_only_the_sources_it_may_and_nothing_outside_them(root):
    assert selfstudy.list_dir(root, ".").splitlines() == ["tadamoo/", "tests/", "docs/"]
    assert "hello.py  " in selfstudy.list_dir(root, "tadamoo/tools") and "tools/" in selfstudy.list_dir(root, "tadamoo")
    assert selfstudy.read_file(root, "tadamoo/tools/hello.py").splitlines()[:2] == ["1\tdef hello():", '2\t    return "hi"']
    assert selfstudy.read_file(root, "tadamoo/tools/hello.py", start=2, lines=1).splitlines()[0] == '2\t    return "hi"'
    assert selfstudy.search(root, r"def \w+\(", "tadamoo") == "tadamoo/tools/hello.py:1: def hello():" and selfstudy.search(root, "nothing-like-this") == "(no line matches)"
    for bad in ("src/engine.cpp", "../outside.txt", "C:/Windows/win.ini", ".git/config"):
        with pytest.raises(ValueError):
            selfstudy.read_file(root, bad)
    with pytest.raises(ValueError):
        selfstudy.search(root, "(unclosed")


def test_a_change_becomes_a_diff_made_from_the_files_as_they_are_or_is_sent_back_with_the_reason(root):
    changes = selfstudy.build_changes(root, [TOOL, EDIT, TEST])
    by = {c["path"]: c for c in changes}
    assert by["tadamoo/tools/hello.py"]["diff"].splitlines()[:2] == ["--- a/tadamoo/tools/hello.py", "+++ b/tadamoo/tools/hello.py"]
    assert '-    return "hi"' in by["tadamoo/tools/hello.py"]["diff"] and '+    return "hello"' in by["tadamoo/tools/hello.py"]["diff"]
    assert (by["tadamoo/tools/hello.py"]["added"], by["tadamoo/tools/hello.py"]["removed"]) == (1, 1) and by["tadamoo/tools/bye.py"]["diff"].startswith("--- /dev/null")
    assert selfstudy.check_changes(changes) == {"applies": True, "compiles": True, "syntax_errors": [], "risk_class": 1, "files": 3, "added": 13, "removed": 1}
    core = selfstudy.build_changes(root, [{"path": "tadamoo/core.py", "kind": "edit", "explanation": "x", "find": "X = 1", "replace": "X = (2"}])
    checked = selfstudy.check_changes(core)
    assert checked["risk_class"] == 2 and checked["compiles"] is False and checked["syntax_errors"][0].startswith("tadamoo/core.py: line 1")      # the core, and Python that does not compile
    for bad, why in (({**EDIT, "find": "return 'nothing like this'"}, "0 times"), ({**EDIT, "find": "h"}, "2 times"), ({**TOOL, "path": "tadamoo/tools/hello.py"}, "already exists"),
                     ({**TOOL, "path": "src/engine.cpp"}, "not in the sources you may use"), ({**EDIT, "path": "tadamoo/tools/none.py"}, "does not exist"),
                     ({**EDIT, "replace": 'return "hi"'}, "leave the file as it is")):
        with pytest.raises(ValueError) as err:
            selfstudy.build_changes(root, [bad])
        assert why in str(err.value), (why, str(err.value))
    assert (root / "tadamoo" / "tools" / "hello.py").read_text(encoding="utf-8") == HELLO and not (root / "tadamoo" / "tools" / "bye.py").exists()      # nothing was written


def test_the_author_studies_with_its_tools_and_a_proposal_that_does_not_apply_goes_back_to_it(root, monkeypatch):
    wrong = {**PROPOSAL, "changes": [{**EDIT, "find": "return 'hi'"}]}
    model = Scripted(reply(("list_dir", {"path": "tadamoo/tools"})), reply(("read_file", {"path": "tadamoo/tools/hello.py"}), ("search", {"pattern": "hello"})),
                     reply(text="I think the change is clear."), reply(("propose", wrong), ("read_file", {"path": "tadamoo/core.py"})), reply(("propose", PROPOSAL)))
    seen = []
    made = selfstudy.author(ROW, model, root, on_step=seen.append)
    assert [s["tool"] for s in made["steps"]] == ["list_dir", "read_file", "search", "propose", "propose"] and seen == made["steps"]
    assert "0 times" in made["steps"][3]["error"] and "error" not in made["steps"][4]
    assert made["proposal"]["title"] == "bye" and [c["path"] for c in made["proposal"]["changes"]] == ["tadamoo/tools/bye.py", "tadamoo/tools/hello.py", "tests/test_bye.py", REGISTER]
    assert made["tokens"] == {"prompt_tokens": 500, "completion_tokens": 50, "calls": 5}
    first = model.sent[0]
    assert first[0]["content"] == selfstudy.AUTHOR_SYSTEM and "What was needed: Say goodbye" in first[1]["content"] and "say bye" in first[1]["content"]
    assert f"You have {selfstudy.READ_BUDGET} reading calls" in first[1]["content"]
    assert "a proposal written as text is not read" in model.sent[3][-1]["content"]                       # text instead of the tool: reminded
    back = [m["content"] for m in model.sent[4] if m["role"] == "tool"][-2:]
    assert back[0].startswith("Not accepted: change 1: the text to find is in tadamoo/tools/hello.py 0 times") and back[1].startswith("Not run:")      # the call after a refused proposal is not run
    monkeypatch.setattr(selfstudy, "READ_BUDGET", 2)
    monkeypatch.setattr(selfstudy, "WARN_LEFT", 1)
    greedy = Scripted(reply(("list_dir", {"path": "tadamoo"})), reply(("list_dir", {"path": "tests"})), reply(("read_file", {"path": "tadamoo/core.py"})), reply(("propose", PROPOSAL)))
    made = selfstudy.author(ROW, greedy, root)
    assert made["steps"][2]["error"].startswith("Error: not run. Your 2 reading calls are used up") and made["proposal"]["title"] == "bye"
    assert any(m["role"] == "user" and "reading calls left" in m["content"] for m in greedy.sent[1])       # told when few are left
    with pytest.raises(selfstudy.StudyError):
        selfstudy.author(ROW, Scripted(reply(text="a"), reply(text="b"), reply(text="c")), root)            # it never used the tool


def test_a_change_of_code_carries_what_the_harness_will_know_it_can_do_written_by_the_program(root):
    from tadamoo import selfmade
    made = selfstudy.author(ROW, Scripted(reply(("propose", PROPOSAL))), root)
    assert made["proposal"]["capability"] == {"id": "bye", "what": "Says goodbye to the person.", "when": "the person asks for a goodbye", "tools": ["bye"], "limit": "missing.bye"}
    written = made["proposal"]["changes"][-1]
    assert (written["path"], written["kind"], written["by_program"]) == (REGISTER, "new", True) and selfmade.read(written["after"]) == [made["proposal"]["capability"]]
    compile(written["after"], REGISTER, "exec")                                 # the register is code like the rest: it ships with it
    assert made["checks"]["risk_class"] == 1 and not (root / REGISTER).exists()   # the entry alone does not make a leaf change a core one; nothing was written
    for wrong, why in (({k: v for k, v in PROPOSAL.items() if k != "capability"}, "capability: an object with name, what, when and tools"),
                       ({**PROPOSAL, "capability": {**CAPABILITY, "when": ""}}, "capability.when"),
                       ({**PROPOSAL, "capability": {**CAPABILITY, "tools": ["farewell"]}}, "no source registers a tool with that name"),
                       ({**PROPOSAL, "changes": [TOOL, EDIT, TEST, {"path": REGISTER, "kind": "new", "explanation": "x", "content": "CAPABILITIES = []\n"}]}, "is written by the program")):
        model = Scripted(reply(("propose", wrong)), reply(("propose", PROPOSAL)))
        again = selfstudy.author(ROW, model, root)
        assert why in again["steps"][0]["error"] and again["proposal"]["capability"]["id"] == "bye", why      # sent back with the reason, then accepted
    (root / REGISTER).write_text(selfmade.with_entry("", selfmade.entry({**CAPABILITY, "name": "older", "tools": ["hello"]})), encoding="utf-8")
    made = selfstudy.author(ROW, Scripted(reply(("propose", PROPOSAL))), root)
    written = made["proposal"]["changes"][-1]
    assert written["kind"] == "edit" and [e["id"] for e in selfmade.read(written["after"])] == ["older", "bye"] and written["diff"].startswith("--- a/" + REGISTER)
    better = {**PROPOSAL, "changes": [EDIT], "capability": {**CAPABILITY, "name": "older", "what": "Says the whole word.", "tools": ["hello"]}}      # a tool made better: its entry says what it does now
    (root / "tadamoo" / "tools" / "names.py").write_text('NAMES = ("hello",)\n', encoding="utf-8")
    made = selfstudy.author(ROW, Scripted(reply(("propose", better))), root)
    assert [(e["id"], e["what"]) for e in selfmade.read(made["proposal"]["changes"][-1]["after"])] == [("older", "Says the whole word.")]
    none = selfstudy.author(ROW, Scripted(reply(("propose", {**PROPOSAL, "changes": [], "capability": None}))), root)
    assert none["proposal"]["changes"] == [] and none["proposal"]["capability"] is None      # no change of code: nothing new to know


def test_the_proposals_tests_run_beside_the_sources_and_the_sources_stay_as_they_are(root, tmp_path):
    changes = selfstudy.build_changes(root, [TOOL, EDIT, TEST])
    kept = tmp_path / "changed-files"
    good = selfstudy.run_tests(root, changes, kept)
    assert good["ran"] and good["passed"] and "1 passed" in good["summary"] and good["tests"] == ["tests/test_bye.py"]
    assert (kept / "tadamoo" / "tools" / "bye.py").is_file() and (kept / "tadamoo" / "tools" / "hello.py").read_text(encoding="utf-8") == 'def hello():\n    return "hello"\n'
    without_edit = selfstudy.run_tests(root, selfstudy.build_changes(root, [TOOL, TEST]))                 # the test needs the edit: without it, it fails
    assert without_edit["ran"] and not without_edit["passed"] and "1 failed" in without_edit["summary"] and "hi and bye" in without_edit["output"]
    assert selfstudy.run_tests(root, selfstudy.build_changes(root, [EDIT])) == {"ran": False, "passed": False, "summary": "the proposal brings no test file", "output": ""}
    assert (root / "tadamoo" / "tools" / "hello.py").read_text(encoding="utf-8") == HELLO and not (root / "tests" / "test_bye.py").exists()


def test_the_judge_reads_the_proposal_the_diff_and_the_tests_outcome_and_a_reply_that_is_not_a_verdict_is_none(root):
    made = selfstudy.author(ROW, Scripted(reply(("propose", PROPOSAL))), root)
    made["trial"] = {"ran": True, "passed": True, "summary": "1 passed", "output": "", "tests": ["tests/test_bye.py"]}
    model = Scripted(reply(text='Here it is:\n```json\n{"verdict": "revise", "summary": "nearly", "problems": ["the word is odd"], "risks": [], "risk_class": 2}\n```'), reply(text="looks fine to me"))
    read = selfstudy.judge(ROW, made, model, root)
    assert (read["verdict"], read["summary"], read["problems"], read["risk_class"]) == ("revise", "nearly", ["the word is odd"], 2)
    sent = model.sent[0][1]["content"]
    assert "Change to " + REGISTER not in sent                                 # the program's own entry is told in words, not as a change to judge
    for part in ("What was needed: Say goodbye", "The proposal: bye", "```diff\n--- /dev/null", "PASSED (1 passed)", "every edit applies", "tadamoo/tools/hello.py after the change",
                 "What the harness will tell its model it can do once this is installed", "- what: Says goodbye to the person.", "- tools: bye"):
        assert part in sent, part
    assert selfstudy.judge(ROW, made, model, root)["verdict"] == "unread"


def test_a_study_goes_back_to_the_author_once_when_the_judge_asks_or_its_tests_fail(root, tmp_path):
    result = selfstudy.study(ROW, Scripted(reply(("propose", PROPOSAL))), Scripted(verdict("approve")), root=root)
    assert result["judge"]["verdict"] == "approve" and [r["verdict"] for r in result["rounds"]] == ["approve"] and result["checks"]["tests"]["passed"] is True
    assert result["key"] == "missing.bye" and result["limit"]["what"] == "Say goodbye" and result["author"]["tokens"]["calls"] == 1
    better = {**PROPOSAL, "title": "bye, corrected"}
    author = Scripted(reply(("propose", PROPOSAL)), reply(("propose", better)))
    seen = []
    result = selfstudy.study(ROW, author, Scripted(verdict("revise", ["name the tool goodbye"]), verdict("approve")), root=root, on_step=seen.append)
    assert [r["verdict"] for r in result["rounds"]] == ["revise", "approve"] and result["proposal"]["title"] == "bye, corrected"
    assert "name the tool goodbye" in author.sent[1][-1]["content"] and "call `propose` with the whole proposal corrected" in author.sent[1][-1]["content"]
    assert [s["tool"] for s in seen] == ["propose", "tests", "judge", "propose", "tests", "judge"]
    broken = {**PROPOSAL, "changes": [TOOL, TEST]}                                                         # without the edit its own test fails
    author = Scripted(reply(("propose", broken)), reply(("propose", PROPOSAL)))
    result = selfstudy.study(ROW, author, Scripted(verdict("approve"), verdict("approve")), root=root, trial_dir=tmp_path / "t")
    assert len(result["rounds"]) == 2 and "they FAILED" in author.sent[1][-1]["content"] and result["checks"]["tests"]["passed"] is True      # the judge's yes did not hide the failing tests
    author = Scripted(reply(("propose", PROPOSAL)), reply(("propose", {**broken, "title": "bye, made worse"})))
    result = selfstudy.study(ROW, author, Scripted(verdict("revise", ["drop the edit"]), verdict("approve")), root=root, trial_dir=tmp_path / "t2")
    assert result["proposal"]["title"] == "bye" and result["judge"]["verdict"] == "revise" and result["checks"]["tests"]["passed"] is True      # a correction that breaks its tests is not what the person reads
    assert [r.get("kept", True) for r in result["rounds"]] == [True, False] and (tmp_path / "t2" / "tadamoo" / "tools" / "hello.py").is_file()
    earlier = {"proposal": result["proposal"]}                                 # the person read it and says how to rework it
    author = Scripted(reply(("propose", {**PROPOSAL, "title": "bye, as asked"})))
    again = selfstudy.study(ROW, author, Scripted(verdict("approve")), root=root, rework=selfstudy.rework_notes("say farewell instead of bye", earlier))
    told = author.sent[0][-1]["content"]
    assert again["proposal"]["title"] == "bye, as asked" and "What the person asks:\nsay farewell instead of bye" in told and "The proposal they read: bye" in told
    assert "+++ b/tadamoo/tools/bye.py" in told and "selfmade_register.py" not in told and "nothing of that proposal was installed" in told
    nothing = {**PROPOSAL, "changes": [], "analysis": "it can be done already"}
    result = selfstudy.study(ROW, Scripted(reply(("propose", nothing))), Scripted(verdict("approve")), root=root)
    assert result["proposal"]["changes"] == [] and result["checks"]["tests"]["ran"] is False


def test_what_is_kept_for_the_person_and_the_servers_studies(root, tmp_path):
    folder = tmp_path / "self"
    limits = selflimits.Limits(folder)
    row = limits.report("missing", "Say goodbye", "bye", "say it by hand", "s1")
    limits.decide(row["key"], "study")
    models = {"self_author": Scripted(reply(("list_dir", {"path": "tadamoo"})), reply(("propose", PROPOSAL))), "self_judge": Scripted(verdict("approve", summary="it does what is asked"))}
    studies = Studies(folder, lambda function: models[function], lambda function: function + " model", root=root)
    with pytest.raises(KeyError):
        studies.start("missing.nothing")
    assert studies.start(row["key"])["state"] == "running"
    for _ in range(200):
        if (selfstudy.read_status(folder, row["key"]) or {}).get("state") != "running":
            break
        time.sleep(0.1)
    assert selfstudy.read_status(folder, row["key"])["state"] == "ready"
    shown = studies.rows()[0]
    assert shown["state"] == "proposed" and shown["study"]["state"] == "ready"
    assert {k: shown["proposal"][k] for k in ("title", "files", "risk_class", "verdict", "tests_passed")} == {
        "title": "bye", "files": ["tadamoo/tools/bye.py", "tadamoo/tools/hello.py", "tests/test_bye.py", REGISTER], "risk_class": 1, "verdict": "approve", "tests_passed": True}
    assert studies.proposal(row["key"])["proposal"]["capability"]["what"] == "Says goodbye to the person."
    whole = studies.proposal(row["key"])
    assert whole["models"] == {"author": "self_author model", "judge": "self_judge model"} and whole["judge"]["summary"] == "it does what is asked"
    assert all("after" not in c for c in whole["proposal"]["changes"]) and "+    return \"hello\"" in (selfstudy.folder_of(folder, row["key"]) / selfstudy.PATCH).read_text(encoding="utf-8")
    assert (selfstudy.folder_of(folder, row["key"]) / "changed-files" / "tadamoo" / "tools" / "bye.py").is_file()      # the changed files, kept beside the proposal
    assert (root / "tadamoo" / "tools" / "hello.py").read_text(encoding="utf-8") == HELLO and not (root / "tadamoo" / "tools" / "bye.py").exists()      # the sources: untouched
    models["self_author"].replies.append(reply(("propose", {**PROPOSAL, "title": "bye, reworked"})))
    models["self_judge"].replies.append(verdict("approve"))
    studies.start(row["key"], notes="use the whole word")                      # the third answer: rework it, and how
    for _ in range(200):
        if (selfstudy.read_status(folder, row["key"]) or {}).get("state") != "running":
            break
        time.sleep(0.1)
    reworked = studies.proposal(row["key"])
    assert (reworked["proposal"]["title"], reworked["reworked"]) == ("bye, reworked", "use the whole word") and "What the person asks:\nuse the whole word" in models["self_author"].sent[-1][-1]["content"]
    with pytest.raises(ValueError):
        studies.decide(row["key"], "install")
    studies.decide(row["key"], "accept")
    assert studies.rows()[0]["state"] == "accepted" and (root / "tadamoo" / "tools" / "hello.py").read_text(encoding="utf-8") == HELLO      # a yes installs nothing
    studies.decide(row["key"], "refuse")
    assert studies.rows()[0]["state"] == "other"
    failing = Studies(folder, lambda function: Scripted(reply(text="a"), reply(text="b"), reply(text="c")), root=root)
    failing.start(row["key"])
    for _ in range(100):
        if (selfstudy.read_status(folder, row["key"]) or {}).get("state") != "running":
            break
        time.sleep(0.1)
    status = selfstudy.read_status(folder, row["key"])
    assert status["state"] == "failed" and "never called propose" in status["error"] and failing.rows()[0]["state"] == "study"


def test_the_conversation_asks_the_server_to_start_the_study_when_the_person_chooses_develop(tmp_path):
    from tadamoo.tools.registry import ToolRegistry
    limits, registry, started = selflimits.Limits(tmp_path), ToolRegistry(), []
    asker = selflimits.register(registry, limits, request=lambda: "say bye")
    answers = iter([selflimits.DEVELOP, selflimits.NO])
    asker.ask, asker.session, asker.study = (lambda payload: next(answers)), "s1", started.append
    said = registry.get("self_report_limit").handler(kind="missing", what="Say goodbye", tool="bye", alternative="say it by hand")
    assert started == ["missing.bye"] and "Its study has started" in said["next"] and "Settings > Memories > Lessons" in said["next"]
    assert limits.rows()[0]["state"] == "study" and limits.rows()[0]["waiting"][0]["request"] == "say bye"
    limits.decide("missing.bye", "proposed")                                  # a proposal waits for the person: met again, only "in the meantime?" is asked
    asker.ask = lambda payload: selflimits.YES if payload["facts"]["step"] == "meanwhile" else "unexpected"
    again = registry.get("self_report_limit").handler(kind="missing", what="Say goodbye", tool="bye", alternative="say it by hand")
    assert again["meanwhile"] is True and started == ["missing.bye"]
    assert "- The development of these is asked for and is not there yet." in selflimits.prompt_lines(limits) and "bye: Say goodbye" in selflimits.prompt_lines(limits)

    def refuses(key):
        raise OSError("the server does not answer")
    other = selflimits.Limits(tmp_path / "b")
    registry2 = ToolRegistry()
    asker2 = selflimits.register(registry2, other)
    answers2 = iter([selflimits.DEVELOP, selflimits.YES])
    asker2.ask, asker2.study = (lambda payload: next(answers2)), refuses
    said = registry2.get("self_report_limit").handler(kind="missing", what="Say goodbye", tool="bye", alternative="say it by hand")
    assert "its study is started from Settings > Memories > Lessons" in said["next"] and other.rows()[0]["state"] == "study"
