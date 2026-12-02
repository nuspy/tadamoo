"""Code Mode (tadamoo/scripting): run_script on a real agent built as a session builds it, with no model. The script reaches the tools as
functions and each call goes through the agent's gate without entering the model's messages; the script cannot write a file by itself;
an error says the line; the Python signatures come from the schemas; tool_help answers for every tool; the switch reaches the session."""
import json
from pathlib import Path

import pytest

from tadamoo import scripting
from tadamoo.stack import AgentConfig, build_agent


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.setenv("TADAMOO_DATA", str(tmp_path / "data"))
    work = tmp_path / "work"
    work.mkdir()
    (work / "a.txt").write_text("hello from a", encoding="utf-8")
    (work / "b.txt").write_text("hello from b", encoding="utf-8")
    built = build_agent(AgentConfig(workspace=str(work), permission_mode="auto", code_mode=True))
    yield built.agent, work


def run(agent, code, **kw):
    return agent.tools.get("run_script").handler(code=code, **kw)


def test_a_script_chains_tools_and_only_its_result_comes_back(agent):
    a, work = agent
    events = []
    a.on_event = events.append if hasattr(a, "on_event") else None
    before = len(a.messages)
    out = run(a, "texts = [read_file(path=n) for n in ('a.txt', 'b.txt')]\nresult(' | '.join(t.strip().splitlines()[-1] for t in texts))")
    assert "hello from a" in out and "hello from b" in out and "[script: 2 tool calls (read_file ×2)" in out
    assert len(a.messages) == before                                     # nothing of the calls entered the model's messages
    kept = list((work / ".tadamoo" / "run").glob("*/code.py"))
    assert kept and "read_file" in kept[0].read_text(encoding="utf-8")


def test_the_script_cannot_write_by_itself_but_can_through_a_tool(agent):
    a, work = agent
    out = run(a, "open('x.txt', 'w').write('no')")
    assert "cannot write files by itself" in out and not (work / "x.txt").exists()
    out = run(a, "write_file(path='y.txt', content='yes')\nresult('done')")
    assert out.startswith("done") and (work / "y.txt").read_text(encoding="utf-8") == "yes"
    out = run(a, "import socket\nsocket.create_connection(('example.com', 80))")
    assert "cannot do this by itself" in out


def test_an_error_says_the_line_and_a_refused_tool_raises_tool_error(agent):
    a, _ = agent
    out = run(a, "x = 1\ny = x / 0")
    assert "ZeroDivisionError" in out and "line 2" in out
    out = run(a, "try:\n    read_file(path='nope.txt')\nexcept ToolError as e:\n    result('refused: ' + str(e)[:40])")
    assert out.startswith("refused:")


def test_signatures_tools_list_and_tool_help(agent):
    a, _ = agent
    sig = scripting.python_signature(a.tools.get("read_file"))
    assert sig.startswith("read_file(path: str")
    assert "Python (in run_script): read_file(" in a.tools.get("tool_help").handler(name="read_file")
    out = run(a, "result(tools_list('read'))")
    assert "read_file(" in out
    assert "There is no tool" in a.tools.get("tool_help").handler(name="no_such_tool_x")


def test_the_switch_reaches_the_session_command():
    src = (Path(__file__).resolve().parents[1] / "serve" / "agent_sessions.py").read_text(encoding="utf-8")
    assert 'get("code_mode") is True' in src and '"--code-mode"' in src
    assert build_agent.__module__ == "tadamoo.stack"
