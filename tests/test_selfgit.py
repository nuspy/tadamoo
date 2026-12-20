"""The copy of the sources where TaDaMoo's own changes live: cloned from the person's repository, synced with its master, a change applied as
a branch of a chain with its tests run, taken back with a revert. The person's repository is only read."""
import subprocess

import pytest

from tadamoo import selfgit
from tadamoo.selfgit import Copy, GitError, git


def run(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def origin(tmp_path):
    repo = tmp_path / "origin"
    (repo / "tadamoo").mkdir(parents=True)
    (repo / "tests").mkdir()
    subprocess.run(["git", "init", "--quiet", "--initial-branch", "master", str(repo)], check=True)
    for key, value in (("user.name", "Tester"), ("user.email", "tester@example.invalid"), ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        run(repo, "config", key, value)
    (repo / "tadamoo" / "hello.py").write_text('def hello():\n    return "hi"\n', encoding="utf-8", newline="\n")
    (repo / "tadamoo" / "other.py").write_text("X = 1\n", encoding="utf-8", newline="\n")
    run(repo, "add", "-A")
    run(repo, "commit", "--quiet", "-m", "start")
    return repo


def cloned(origin, tmp_path):
    copy = Copy(tmp_path / "copy", origin)
    copy.create()
    for key, value in (("user.name", "TaDaMoo"), ("user.email", "tadamoo@example.invalid"), ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        run(copy.path, "config", key, value)
    run(copy.path, "rm", "--quiet", "--cached", "-r", ".")              # the files as this configuration writes them
    run(copy.path, "reset", "--quiet", "--hard")
    return copy


DIFF = '''--- a/tadamoo/hello.py
+++ b/tadamoo/hello.py
@@ -1,2 +1,2 @@
 def hello():
-    return "hi"
+    return "hello"
--- /dev/null
+++ b/tests/test_hello.py
@@ -0,0 +1,5 @@
+from tadamoo.hello import hello
+
+
+def test_hello():
+    assert hello() == "hello"
'''
PROPOSAL = {"title": "the whole word", "limit": "better.hello", "capability": {"id": "hello_whole", "what": "Says the whole word.", "when": "always", "tools": ["hello"]},
            "changes": [{"path": "tadamoo/hello.py"}, {"path": "tests/test_hello.py"}]}
GREEN = lambda root, tests: {"ran": True, "passed": True, "summary": "1 passed"}      # noqa: E731
RED = lambda root, tests: {"ran": True, "passed": False, "summary": "1 failed"}       # noqa: E731


def test_the_copy_is_a_clone_of_the_persons_repository_and_where_it_is_comes_from_a_file(origin, tmp_path):
    assert selfgit.settings(tmp_path / "self") is None and Copy.configured(tmp_path / "self") is None      # not set up: nothing is used
    selfgit.write_settings(tmp_path / "self", tmp_path / "copy", origin)
    copy = Copy.configured(tmp_path / "self")
    assert copy.status() == {"exists": False, "path": str(tmp_path / "copy"), "origin": str(origin)}
    status = copy.create()
    assert status["exists"] and status["branch"] == "master" and status["tip"] == "master" and status["clean"] and status["changes"] == []
    assert run(copy.path, "remote", "get-url", "origin") == str(origin) and (copy.path / "tadamoo" / "hello.py").is_file()
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x.txt").write_text("x", encoding="utf-8", newline="\n")
    with pytest.raises(GitError):
        Copy(tmp_path / "full", origin).create()                                      # never into a folder that holds something


def test_master_joins_the_chain_and_a_conflict_stops_the_sync_without_touching_a_file(origin, tmp_path):
    copy = cloned(origin, tmp_path)
    assert copy.sync()["state"] == "current"
    (origin / "tadamoo" / "other.py").write_text("X = 2\n", encoding="utf-8", newline="\n")
    run(origin, "commit", "--quiet", "-am", "other: two")
    assert copy.status()["master_commits_not_in_the_copy"] == 0                        # not fetched yet: the copy does not know
    assert copy.sync()["state"] == "merged" and (copy.path / "tadamoo" / "other.py").read_text(encoding="utf-8").replace("\r\n", "\n") == "X = 2\n"      # no change of its own: it follows master
    done = copy.apply(PROPOSAL, DIFF, GREEN)
    assert done["state"] == "installed"
    (origin / "tadamoo" / "other.py").write_text("X = 3\n", encoding="utf-8", newline="\n")
    run(origin, "commit", "--quiet", "-am", "other: three")
    merged = copy.sync()
    assert merged["state"] == "merged" and "Self-Sync:" in run(copy.path, "log", "-1", "--format=%B")      # a merge commit on the tip, never a rebase
    assert (copy.path / "tadamoo" / "other.py").read_text(encoding="utf-8").replace("\r\n", "\n") == "X = 3\n" and 'return "hello"' in (copy.path / "tadamoo" / "hello.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    (origin / "tadamoo" / "hello.py").write_text('def hello():\n    return "good morning"\n', encoding="utf-8", newline="\n")
    run(origin, "commit", "--quiet", "-am", "hello: good morning")
    before = copy.head()
    conflict = copy.sync()
    assert conflict["state"] == "conflict" and conflict["files"] == ["tadamoo/hello.py"] and copy.head() == before and copy.clean()      # reported, nothing merged
    assert run(origin, "status", "--porcelain") == "" and run(origin, "branch", "--list") .split() == ["*", "master"]                  # the person's repository: only read


def test_an_accepted_proposal_becomes_a_branch_of_the_chain_with_its_tests_run_and_its_lines_in_the_commit(origin, tmp_path):
    copy = cloned(origin, tmp_path)
    seen = []
    done = copy.apply(PROPOSAL, DIFF, lambda root, tests: seen.append((root, tests)) or {"ran": True, "passed": True, "summary": "1 passed in 0.1s"}, {"Self-Author": "a model"})
    assert done["state"] == "installed" and done["branch"] == "self/0001-hello-whole" and done["id"].startswith("sm-") and done["tests"] == "1 passed in 0.1s"
    assert seen == [(copy.path, ["tests/test_hello.py"])] and copy.tip() == "self/0001-hello-whole" and copy.clean()
    assert (copy.path / "tadamoo" / "hello.py").read_text(encoding="utf-8").replace("\r\n", "\n") == 'def hello():\n    return "hello"\n' and (copy.path / "tests" / "test_hello.py").is_file()
    message = run(copy.path, "log", "-1", "--format=%B")
    assert message.startswith("self: hello_whole: Says the whole word")
    for line in ("Self-Mod-Id: " + done["id"], "Self-Limit: better.hello", "Self-Capability: hello_whole", "Self-Tests: 1 passed in 0.1s", "Self-Mode: authorization (accepted by the owner)", "Self-Author: a model"):
        assert line in message, line
    assert copy.changes() == [{"commit": done["commit"], "subject": "self: hello_whole: Says the whole word", "id": done["id"], "limit": "better.hello"}]
    real = selfgit.run_pytest(copy.path, ["tests/test_hello.py"])                      # the tests really run inside the copy
    assert real["ran"] and real["passed"] and "1 passed" in real["summary"]
    assert (origin / "tadamoo" / "hello.py").read_text(encoding="utf-8").replace("\r\n", "\n") == 'def hello():\n    return "hi"\n' and not (origin / "tests" / "test_hello.py").exists()      # the person's tree: untouched
    second = copy.apply({**PROPOSAL, "capability": {**PROPOSAL["capability"], "id": "other_four"}, "changes": [{"path": "tadamoo/other.py"}]},
                        "--- a/tadamoo/other.py\n+++ b/tadamoo/other.py\n@@ -1 +1 @@\n-X = 1\n+X = 4\n", GREEN)
    assert second["branch"] == "self/0002-other-four" and second["base"] == "self/0001-hello-whole" and copy.branches() == ["self/0001-hello-whole", "self/0002-other-four"]      # a chain


def test_tests_that_fail_or_a_change_that_does_not_apply_leave_the_chain_where_it_was(origin, tmp_path):
    copy = cloned(origin, tmp_path)
    before = copy.head()
    failed = copy.apply(PROPOSAL, DIFF, RED)
    assert failed["state"] == "failed" and "its tests fail in the copy: 1 failed" in failed["reason"]
    assert copy.head() == before and copy.branches() == [] and copy.clean() and not (copy.path / "tests" / "test_hello.py").exists()
    stale = copy.apply(PROPOSAL, DIFF.replace('-    return "hi"', '-    return "ciao"'), GREEN)
    assert stale["state"] == "failed" and "does not apply to the copy as it is now" in stale["reason"] and copy.head() == before
    (copy.path / "tadamoo" / "other.py").write_text("X = 9\n", encoding="utf-8", newline="\n")       # something changed the copy outside a commit
    with pytest.raises(GitError):
        copy.apply(PROPOSAL, DIFF, GREEN)


def test_a_change_is_taken_back_with_a_new_commit_and_the_history_stays(origin, tmp_path):
    copy = cloned(origin, tmp_path)
    done = copy.apply(PROPOSAL, DIFF, GREEN)
    back = copy.revert(done["id"])
    assert back["state"] == "reverted" and back["branch"].startswith("self/0002-revert-") and copy.changes() == []
    assert (copy.path / "tadamoo" / "hello.py").read_text(encoding="utf-8").replace("\r\n", "\n") == 'def hello():\n    return "hi"\n' and not (copy.path / "tests" / "test_hello.py").exists()
    assert "self: hello_whole" in run(copy.path, "log", "--format=%s") and "Self-Reverts: " + done["id"] in run(copy.path, "log", "-1", "--format=%B")      # both stay in the history
    with pytest.raises(GitError):
        copy.revert("sm-00000000-9999")


def test_the_command_says_where_the_copy_is_and_syncs_it(origin, tmp_path, capsys):
    assert selfgit.main(["status", "--self-dir", str(tmp_path / "self")]) == 2          # not set up
    selfgit.write_settings(tmp_path / "self", tmp_path / "copy", origin)
    assert selfgit.main(["create", "--self-dir", str(tmp_path / "self")]) == 0 and (tmp_path / "copy" / ".git").exists()
    capsys.readouterr()
    assert selfgit.main(["sync", "--self-dir", str(tmp_path / "self")]) == 0 and '"state": "current"' in capsys.readouterr().out
    assert git(tmp_path / "copy", "rev-parse", "--abbrev-ref", "HEAD") == "master"


def test_accepting_a_proposal_on_the_server_puts_it_in_the_chain_and_it_can_be_taken_back(origin, tmp_path):
    import json
    import time
    from serve.self_study import Studies
    from tadamoo import selflimits, selfstudy

    def reply(*calls, text=None):
        made = [{"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}} for i, (name, args) in enumerate(calls)]
        return {"choices": [{"message": {"role": "assistant", "content": text, **({"tool_calls": made} if made else {})}}]}

    class Model:
        def __init__(self, *replies):
            self.replies = list(replies)

        def chat_completion(self, messages, **kw):
            return self.replies.pop(0)
    (origin / "tadamoo" / "__init__.py").write_text("", encoding="utf-8", newline="\n")
    run(origin, "add", "-A")
    run(origin, "commit", "--quiet", "-m", "package")
    proposal = {"title": "the whole word", "analysis": "it says hi", "plan": "say hello", "tests": ["pytest tests/test_hello.py"], "risks": [],
                "capability": {"name": "hello_whole", "what": "Says the whole word.", "when": "always", "tools": ["hello"]},
                "changes": [{"path": "tadamoo/hello.py", "kind": "edit", "explanation": "the word", "find": 'return "hi"', "replace": 'return "hello"'},
                            {"path": "tests/test_hello.py", "kind": "new", "explanation": "its test", "content": 'from tadamoo.hello import hello\n\n\ndef test_hello():\n    assert hello() == "hello"\n'}]}
    folder = tmp_path / "self"
    key = selflimits.Limits(folder).report("better", "Say the whole word", "hello", "nothing")["key"]
    models = {"self_author": Model(reply(("propose", proposal))), "self_judge": Model(reply(text=json.dumps({"verdict": "approve", "summary": "fine", "problems": [], "risks": [], "risk_class": 1})))}
    studies = Studies(folder, lambda function: models[function], lambda function: function, root=origin)

    def wait(read, state):
        for _ in range(300):
            if (read() or {}).get("state") not in (state, None):
                return read()
            time.sleep(0.1)
        return read()
    studies.start(key)
    assert wait(lambda: selfstudy.read_status(folder, key), "running")["state"] == "ready"
    studies.decide(key, "accept")
    assert studies.install_of(key) is None and studies.rows()[0]["state"] == "accepted"      # no copy set up: the yes is recorded and nothing else happens
    copy = cloned(origin, tmp_path)
    selfgit.write_settings(folder, copy.path, origin)
    studies.decide(key, "accept")
    done = wait(lambda: studies.install_of(key), "installing")
    assert done["state"] == "installed" and done["branch"] == "self/0001-hello-whole" and "passed" in done["tests"], done
    message = run(copy.path, "log", "-1", "--format=%B")
    assert "Self-Limit: " + key in message and "Self-Author: self_author" in message and "Self-Judge: self_judge (approve)" in message
    assert 'return "hello"' in (copy.path / "tadamoo" / "hello.py").read_text(encoding="utf-8").replace("\r\n", "\n") and "hello_whole" in (copy.path / "tadamoo" / "selfmade_register.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert (origin / "tadamoo" / "hello.py").read_text(encoding="utf-8").replace("\r\n", "\n") == 'def hello():\n    return "hi"\n' and not (origin / "tadamoo" / "selfmade_register.py").exists()      # the person's tree: untouched
    assert studies.rows()[0]["install"]["state"] == "installed"
    studies.decide(key, "revert")
    assert studies.install_of(key)["state"] == "reverted" and (copy.path / "tadamoo" / "hello.py").read_text(encoding="utf-8").replace("\r\n", "\n") == 'def hello():\n    return "hi"\n'


def test_a_conflict_gives_its_three_versions_and_the_sync_is_finished_with_the_text_chosen(origin, tmp_path):
    copy = cloned(origin, tmp_path)
    assert copy.apply(PROPOSAL, DIFF, GREEN)["state"] == "installed"
    (origin / "tadamoo" / "hello.py").write_text('def hello():\n    return "good morning"\n', encoding="utf-8", newline="\n")
    run(origin, "commit", "--quiet", "-am", "hello: good morning")
    assert copy.sync()["state"] == "conflict"
    found = copy.conflicts()
    assert [c["path"] for c in found] == ["tadamoo/hello.py"] and copy.clean()                 # read out, and the copy is as it was
    assert 'return "hi"' in found[0]["base"] and 'return "hello"' in found[0]["chain"] and 'return "good morning"' in found[0]["master"]
    assert copy.resolve({}, GREEN)["state"] == "failed" and copy.clean()                       # no text chosen: nothing is kept
    red = copy.resolve({"tadamoo/hello.py": found[0]["master"]}, RED)
    assert red["state"] == "failed" and red["tests_failed"] is True and "the chain's tests fail on the joined files" in red["reason"] and copy.clean()
    seen = []
    done = copy.resolve({"tadamoo/hello.py": 'def hello():\n    return "hello, good morning"\n'}, lambda root, tests: seen.append(tests) or {"ran": True, "passed": True, "summary": "1 passed"}, "a model")
    assert done["state"] == "merged" and done["resolved"] == ["tadamoo/hello.py"] and seen == [["tests/test_hello.py"]]      # the chain's own tests, on the joined files
    assert (copy.path / "tadamoo" / "hello.py").read_text(encoding="utf-8").replace("\r\n", "\n") == 'def hello():\n    return "hello, good morning"\n'
    message = run(copy.path, "log", "-1", "--format=%B")
    assert "Self-Resolved: tadamoo/hello.py" in message and "Self-Resolved-By: a model" in message and copy.sync()["state"] == "current"
    assert (origin / "tadamoo" / "hello.py").read_text(encoding="utf-8").replace("\r\n", "\n") == 'def hello():\n    return "good morning"\n'      # the person's repository: only read


def _waited(studies, busy=("syncing", "joining", "finishing")):
    import time
    for _ in range(600):
        if studies.sync_state().get("state") not in busy and not studies._syncing:
            break
        time.sleep(0.05)
    return studies.sync_state()


class _Joiner:
    """A model that joins the one place of hello.py the way it is told."""

    def __init__(self, text, sure):
        self.text, self.sure, self.calls = text, sure, 0

    def chat_completion(self, messages, **kw):
        import json
        self.calls += 1
        place = {"n": 1, "text": self.text, "sure": self.sure, "why": "both change the word", "question": "" if self.sure else "Which word?"}
        return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [{"id": "c0", "type": "function", "function": {"name": "join", "arguments": json.dumps({"places": [place]})}}]}}]}


def _in_conflict(origin, tmp_path, model):
    from serve.self_study import Studies
    copy = cloned(origin, tmp_path)
    assert copy.apply(PROPOSAL, DIFF, GREEN)["state"] == "installed"
    (origin / "tadamoo" / "hello.py").write_text('def hello():\n    return "good morning"\n', encoding="utf-8", newline="\n")
    run(origin, "commit", "--quiet", "-am", "hello: good morning")
    folder = tmp_path / "self"
    selfgit.write_settings(folder, copy.path, origin)
    studies = Studies(folder, lambda function: model, lambda function: "the-author", root=origin)
    studies.run_tests = GREEN
    return copy, studies


def test_on_the_server_a_model_joins_the_conflict_by_itself_when_it_is_sure(origin, tmp_path):
    from serve.self_study import Studies
    assert Studies(tmp_path / "nowhere", lambda function: None).sync() is None                      # no copy set up
    model = _Joiner('    return "hello, good morning"\n', True)
    copy, studies = _in_conflict(origin, tmp_path, model)
    assert studies.sync("Italian")["state"] in ("syncing", "joining", "finishing", "merged")
    done = _waited(studies)
    assert done["state"] == "merged" and done["resolved"] == ["tadamoo/hello.py"] and done["joined"] == [{"path": "tadamoo/hello.py", "places": 1, "asked": 0}] and model.calls == 1, done
    assert (copy.path / "tadamoo" / "hello.py").read_text(encoding="utf-8").replace("\r\n", "\n") == 'def hello():\n    return "hello, good morning"\n'
    assert "Self-Resolved-By: the-author" in run(copy.path, "log", "-1", "--format=%B") and copy.clean()
    studies.sync()
    assert _waited(studies)["state"] == "current" and model.calls == 1                              # nothing to join: no model is asked
    with pytest.raises(KeyError):
        studies.sync_answer({})


def test_on_the_server_a_place_the_model_is_not_sure_of_waits_for_the_persons_choice(origin, tmp_path):
    model = _Joiner('    return "hello, good morning"\n', False)
    copy, studies = _in_conflict(origin, tmp_path, model)
    studies.sync()
    asking = _waited(studies)
    place = asking["files"][0]["places"][0]
    assert asking["state"] == "asking" and place["question"] == "Which word?" and (place["chain"], place["master"]) == ('    return "hello"\n', '    return "good morning"\n')
    assert copy.clean() and 'return "hello"' in (copy.path / "tadamoo" / "hello.py").read_text(encoding="utf-8")      # nothing is merged while it waits
    with pytest.raises(ValueError):
        studies.sync_answer({"tadamoo/hello.py": {}})                                            # the place has no choice
    with pytest.raises(ValueError):
        studies.sync_answer({"tadamoo/hello.py": {"1": "both"}})
    assert studies.sync_answer({"tadamoo/hello.py": {"1": "master"}})["state"] in ("finishing", "merged")      # the page that asked keeps watching
    done = _waited(studies)
    assert done["state"] == "merged" and done["joined"][0]["asked"] == 1, done
    assert (copy.path / "tadamoo" / "hello.py").read_text(encoding="utf-8").replace("\r\n", "\n") == 'def hello():\n    return "good morning"\n'
    assert "Self-Resolved-By: the-author and the person's choices" in run(copy.path, "log", "-1", "--format=%B")


def test_an_answer_given_after_master_moved_again_is_not_used(origin, tmp_path):
    copy, studies = _in_conflict(origin, tmp_path, _Joiner("x\n", False))
    studies.sync()
    assert _waited(studies)["state"] == "asking"
    (origin / "tadamoo" / "hello.py").write_text('def hello():\n    return "good evening"\n', encoding="utf-8", newline="\n")
    run(origin, "commit", "--quiet", "-am", "hello: good evening")
    studies.sync_answer({"tadamoo/hello.py": {"1": "joined"}})
    done = _waited(studies)
    assert done["state"] == "failed" and "changed since the places were read" in done["reason"] and copy.clean()
