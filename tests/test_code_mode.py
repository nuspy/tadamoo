"""Code Mode (tadamoo/scripting): run_script on a real agent built as a session builds it, with no model. The script reaches the tools as
functions and as groups (notes, projects, mcp...), each call goes through the agent's gate without entering the model's messages and leaves
its size and the script in the audit; the script is free Python unless code is kept contained; ai() asks the conversation's model; an error
says the line; the Python signatures come from the schemas; tool_help answers for every tool; a conversation's capability index follows
what another process installs; the switch reaches the session; the usage log measures each model call; the Halfway injection."""
import json
from pathlib import Path

import pytest

from tadamoo import capabilities as cap
from tadamoo import exec_level, scripting
from tadamoo.llm.usage import UsageLog, per_request
from tadamoo.memory import MemoryStore, known_projects
from tadamoo.stack import AgentConfig, build_agent
from tadamoo.tools.registry import EffectClass


class Model:
    def __init__(self):
        self.asked = []

    def chat_completion(self, messages, **kw):
        self.asked.append(messages[-1]["content"])
        return {"choices": [{"message": {"role": "assistant", "content": "SHORT: " + messages[-1]["content"][:20]}}], "usage": {"total_tokens": 7}}


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.setenv("TADAMOO_DATA", str(tmp_path / "data"))
    work = tmp_path / "work"
    work.mkdir()
    (work / "a.txt").write_text("hello from a", encoding="utf-8")
    (work / "b.txt").write_text("hello from b", encoding="utf-8")
    model = Model()
    built = build_agent(AgentConfig(workspace=str(work), permission_mode="auto", code_mode=True), client=model)
    exec_level.configure(None)
    yield built.agent, work, built, model
    exec_level.configure(None)


def run(agent, code, **kw):
    return agent.tools.get("run_script").handler(code=code, **kw)


def test_a_script_chains_tools_and_only_its_result_comes_back(agent):
    a, work, built, _ = agent
    before = len(a.messages)
    out = run(a, "texts = [read_file(path=n) for n in ('a.txt', 'b.txt')]\nresult(' | '.join(t.strip().splitlines()[-1] for t in texts))")
    assert "hello from a" in out and "hello from b" in out and "[script: 2 tool calls (read_file ×2)" in out
    assert len(a.messages) == before                                     # nothing of the calls entered the model's messages
    kept = list((work / ".tadamoo" / "run").glob("*/code.py"))
    assert kept and "read_file" in kept[0].read_text(encoding="utf-8")
    calls = [r["details"] for r in built.audit.records if r["action"] == "tool_executed" and r["details"]["tool"] == "read_file"]
    assert len(calls) == 2 and all(c["script"] and c["result_chars"] > 0 for c in calls)        # measured, and marked as a script's


def test_free_python_by_default_and_contained_when_the_person_keeps_code_contained(agent):
    a, work, _, _ = agent
    assert a.tools.get("run_script").effect == EffectClass.IRREVERSIBLE                     # the levels that ask before code ask for the script
    exec_level.configure(lambda: "free")
    out = run(a, "open('free.txt', 'w').write('yes')\nresult('done')")
    assert out.startswith("done") and (work / "free.txt").read_text(encoding="utf-8") == "yes"
    exec_level.configure(lambda: "contained")
    out = run(a, "open('x.txt', 'w').write('no')")
    assert "cannot write files by itself" in out and not (work / "x.txt").exists()
    out = run(a, "write_file(path='y.txt', content='yes')\nresult('done')")
    assert out.startswith("done") and (work / "y.txt").read_text(encoding="utf-8") == "yes"
    out = run(a, "import socket\nsocket.create_connection(('example.com', 80))")
    assert "cannot do this by itself" in out


def test_an_error_says_the_line_and_a_refused_tool_raises_tool_error(agent):
    a, _, _, _ = agent
    out = run(a, "x = 1\ny = x / 0")
    assert "ZeroDivisionError" in out and "line 2" in out
    out = run(a, "try:\n    read_file(path='nope.txt')\nexcept ToolError as e:\n    result('refused: ' + str(e)[:40])")
    assert out.startswith("refused:")


def test_the_groups_reach_notes_projects_and_mcp(agent):
    a, work, _, _ = agent
    out = run(a, "notes.add('the build uses cmake presets', 'build')\nresult(notes.search('cmake presets'))")
    assert "cmake presets" in out
    out = run(a, "result(projects.list())")
    assert work.name in out
    a.tools.register("srv__echo", "Echoes.", {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
                     EffectClass.PURE, lambda text: "echo " + text)
    out = run(a, "result(mcp.srv.echo(text='hi'))")
    assert out.startswith("echo hi")
    out = run(a, "try:\n    notes.nothing()\nexcept AttributeError as e:\n    result(str(e))")
    assert "notes has: add, forget, search" in out
    listing = run(a, "result(tools_list('notes'))")
    assert "notes.search(query: str, limit: int = None)" in listing


def test_ai_asks_the_conversation_model_once_for_the_same_text(agent):
    a, _, _, model = agent
    out = run(a, "x = ai('Shorten {t}', t='a long text')\ny = ai('Shorten {t}', t='a long text')\nresult(x + ' / ' + y)")
    assert out.startswith("SHORT: Shorten a long text") and model.asked.count("Shorten a long text") == 1


def test_signatures_tools_list_and_tool_help(agent):
    a, _, _, _ = agent
    sig = scripting.python_signature(a.tools.get("read_file"))
    assert sig.startswith("read_file(path: str")
    assert "Python (in run_script): read_file(" in a.tools.get("tool_help").handler(name="read_file")
    out = run(a, "result(tools_list('read'))")
    assert "read_file(" in out
    assert "There is no tool" in a.tools.get("tool_help").handler(name="no_such_tool_x")


def test_a_conversation_index_follows_what_another_process_installs(tmp_path):
    home, ws = tmp_path / "home", tmp_path / "ws"
    for p in (home, ws):
        p.mkdir()
    mine = cap.CapabilityIndex(tmp_path / "caps", ws, home=home, appdata=tmp_path / "none")
    assert not mine.follow() and mine.changes() == ""
    d = home / ".claude" / "skills" / "fresh-skill"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: fresh-skill\ndescription: Turns notes into a table.\n---\nDo it.\n", encoding="utf-8")
    cap.CapabilityIndex(tmp_path / "caps", ws, home=home, appdata=tmp_path / "none")       # the server, after the install, writes the index
    assert mine.follow() and "skill:fresh-skill" in mine.changes()
    assert not mine.follow()                                                                # nothing new: the folders are not read again


def test_the_project_registry_lists_projects_and_reads_their_notes_read_only(tmp_path):
    store = MemoryStore(tmp_path / "memory" / "aaa.db", tmp_path / "proj-one")
    store.add_memory("the deploy goes through the staging cluster", "deploy")
    known = known_projects(tmp_path / "memory")
    assert known["aaa.db"]["name"] == "proj-one" and known["aaa.db"]["notes"] == 1
    other = MemoryStore.read_only(tmp_path / "memory" / "aaa.db")
    assert other.search("staging cluster")[0]["content"].startswith("the deploy")
    with pytest.raises(Exception):
        other.add_memory("no")
    other.close()
    store.close()


def test_usage_rows_carry_ms_and_join_the_audit_per_request(tmp_path):
    log = UsageLog(tmp_path / "u.jsonl")
    log.record("p1", "Cloud", "m", "chat", 100, 10, 50, session="s1", request="r1", ms=1200)
    audit = [{"action": "tool_executed", "details": {"_session": "s1", "_request": "r1", "result_chars": 3000, "script": "x"}},
             {"action": "tool_executed", "details": {"_session": "s1", "_request": "r1", "result_chars": 500}},
             {"action": "script_run", "details": {"_session": "s1", "_request": "r1"}}]
    (line,) = per_request(list(log.rows()), audit)
    assert (line["ms"], line["tool_calls"], line["result_chars"], line["script_calls"], line["script_chars"], line["scripts"]) == (1200, 2, 3500, 1, 3000, 1)


def test_the_halfway_injection_brings_two_notes_and_counts_the_rest(tmp_path, monkeypatch):
    monkeypatch.setenv("TADAMOO_DATA", str(tmp_path / "data"))
    work = tmp_path / "w"
    work.mkdir()
    built = build_agent(AgentConfig(workspace=str(work), permission_mode="auto"), client=Model())
    try:
        for text in ("kernel parity tests compare against the cpu reference", "the parity test of each kernel uses random inputs",
                     "a new kernel gets a parity test and a microbench", "parity of the decode kernel was checked on real geometry",
                     "the attention kernel parity failed once on sm_120", "the docs folder has no file over 300 lines", "commits are small",
                     "the installer goes in program files", "voice uses xtts", "the roadmap is a json file"):
            built.memory.add_memory(text, "note")
        found = len(built.memory.relevant("kernel parity test", limit=50, min_score=built.memory_min_score, budget_tokens=10 ** 9))
        assert found > 2
        body = built.retrieved_message("kernel parity test")["content"]
        assert body.count("\n- ") + body.startswith("- ") == 2 and f"[memory] {found - 2} more project notes" in body
    finally:
        built.close()


def test_the_switch_reaches_the_session_command():
    src = (Path(__file__).resolve().parents[1] / "serve" / "agent_sessions.py").read_text(encoding="utf-8")
    assert 'get("code_mode") is True' in src and '"--code-mode"' in src
    assert build_agent.__module__ == "tadamoo.stack"
