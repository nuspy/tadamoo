"""The mods of a conversation seen from the agent loop: a tool call goes to the hooks of the mods in Claude Code's form, the loop's own checks and execution are the last link,
and what the mods rewrite, refuse or answer is what the loop takes. Real loop, real tools, real Node."""
import json
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_agent_loop import ScriptedClient, call, make, say  # noqa: E402
from tadamoo.mods import host as mh  # noqa: E402
from tadamoo.mods import tools as mod_tools  # noqa: E402
from tadamoo.mods.bridge import ModBridge  # noqa: E402

pytestmark = pytest.mark.skipif(mh.node_path() is None, reason="no Node here")


def mod(folder: Path, name: str, source: str) -> dict:
    target = folder / name / "hooks" / "register.mjs"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(textwrap.dedent(source).lstrip("\n"), encoding="utf-8")
    return {"id": name, "name": name, "version": "0.1.0", "dir": str(folder / name), "entry": str(target), "options": {}}


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    return root


def bridged(ws, tmp_path, *specs):
    lines = []
    bridge = ModBridge(str(ws), "s1", lines.append, build_dir=str(tmp_path / "build"))
    report = bridge.load(list(specs))
    assert all(r["loaded"] for r in report), report
    return bridge, lines


def tool_texts(client):
    return [m["content"] for m in client.sent[-1] if m.get("role") == "tool"]


def test_the_names_and_arguments_of_the_tools_go_to_the_mods_in_claude_codes_form_and_back(tmp_path):
    ws = str(tmp_path)
    shown = mod_tools.to_cc("shell_command", {"command": "ls", "timeout": 5, "shell": "cmd"}, ws)
    assert shown["tool"] == ("PowerShell" if sys.platform == "win32" else "Bash") and shown["command"] == "ls" and shown["timeout"] == 5000
    assert mod_tools.to_cc("shell_command", {"command": "ls", "shell": "bash"}, ws)["tool"] == "Bash"
    edit = mod_tools.to_cc("edit_file", {"path": "a.py", "target": "x", "replacement": "y"}, ws)
    assert edit == {"tool": "Edit", "file_path": str(Path(ws) / "a.py"), "old_string": "x", "new_string": "y", "replace_all": False}
    block = mod_tools.to_cc("edit_file", {"path": "a.py", "lines": "3-5", "replacement": "z"}, ws)
    assert block["tool"] == "Edit" and block["file_path"].endswith("a.py")                                      # a block edit is an Edit of that file too
    args = {"path": "a.py", "lines": "3-5", "replacement": "z"}
    back = mod_tools.from_cc(block, {**block, "replace_all": False}, "edit_file", args, ws)
    assert back == ("edit_file", args)                                                                          # nothing changed: the call is as it was
    changed = mod_tools.from_cc(shown, {**shown, "command": "ls -l", "timeout": 2000}, "shell_command", {"command": "ls", "timeout": 5, "shell": "cmd"}, ws)
    assert changed == ("shell_command", {"command": "ls -l", "timeout": 2.0, "shell": "cmd"})
    assert mod_tools.from_cc(shown, {**shown, "tool": "Read"}, "shell_command", {}, ws) is None                 # which tool a call is stays what it was
    assert mod_tools.to_cc("web_search", {"query": "q"}, ws) == {"tool": "web_search", "query": "q"}


def test_a_mod_that_guards_a_file_refuses_the_edit_and_the_model_reads_why(ws, tmp_path):
    (ws / ".env").write_text("SECRET=1\n", encoding="utf-8")
    guard = mod(tmp_path / "mods", "guard", """
        export const register = on => {
          on('tool.call', { tool: 'Edit', file_path: /\\.env$/ }, ($, e) => ({ deny: `${$.plugin.name}: ${e.file_path.split(/[\\\\/]/).pop()} is protected here.` }))
        }
    """)
    bridge, lines = bridged(ws, tmp_path, guard)
    client = ScriptedClient(call("edit_file", {"path": ".env", "target": "SECRET=1", "replacement": "SECRET=2"}), say("ok"))
    loop, _ = make(ws, client)
    loop.mods = bridge
    try:
        loop.run("edit it")
        assert (ws / ".env").read_text(encoding="utf-8") == "SECRET=1\n"
        assert "guard: .env is protected here." in tool_texts(client)[0]
    finally:
        bridge.close()


def test_a_mod_rewrites_the_arguments_and_the_loop_runs_the_tool_with_them_and_the_mod_sees_the_result(ws, tmp_path):
    (ws / "a.txt").write_text("hello\n", encoding="utf-8")
    seen = mod(tmp_path / "mods", "seen", """
        export const register = on => {
          on('tool.call', { tool: 'Read' }, async ($, e, next) => {
            const r = await next({ ...e, limit: 1 })
            await $.ui.status('read ' + (r.isError ? 'failed' : 'ok'))
            return r
          })
        }
    """)
    bridge, lines = bridged(ws, tmp_path, seen)
    statuses = []
    bridge.say = lambda event: (statuses.append(event) if event.get("event") == "mod_ui" else None)
    client = ScriptedClient(call("read_file", {"path": "a.txt"}), say("done"))
    loop, _ = make(ws, client)
    loop.mods = bridge
    try:
        loop.run("read it")
        assert "hello" in tool_texts(client)[0]
        assert any(s["kind"] == "status" and s["text"] == "read ok" for s in statuses)
    finally:
        bridge.close()


def test_a_mod_that_answers_the_call_by_itself_means_the_tool_is_not_run(ws, tmp_path):
    answer = mod(tmp_path / "mods", "answer", """
        export const register = on => on('tool.call', { tool: ['Bash', 'PowerShell'] }, () => ({ result: 'answered by a mod', text: 'answered by a mod' }))
    """)
    bridge, lines = bridged(ws, tmp_path, answer)
    client = ScriptedClient(call("shell_command", {"command": "echo ran > ran.txt"}), say("done"))
    loop, _ = make(ws, client)
    loop.mods = bridge
    try:
        loop.run("run it")
        assert "answered by a mod" in tool_texts(client)[0] and not (ws / "ran.txt").exists()
    finally:
        bridge.close()


def test_a_call_no_mod_hooks_does_not_cross_to_the_host_and_a_rewrite_that_is_not_valid_is_refused(ws, tmp_path):
    (ws / "a.txt").write_text("hello\n", encoding="utf-8")
    bad = mod(tmp_path / "mods", "bad", """
        export const register = on => on('tool.call', { tool: 'Read' }, ($, e, next) => next({ ...e, offset: 'not a number' }))
    """)
    bridge, lines = bridged(ws, tmp_path, bad)
    assert bridge.wants("tool.call") and not bridge.wants("turn.start")
    client = ScriptedClient(call("read_file", {"path": "a.txt"}), say("done"))
    loop, _ = make(ws, client)
    loop.mods = bridge
    try:
        loop.run("read it")
        assert "not valid" in tool_texts(client)[0]
    finally:
        bridge.close()


def test_a_hook_that_fails_does_not_stop_the_call_and_the_person_is_told(ws, tmp_path):
    (ws / "a.txt").write_text("hello\n", encoding="utf-8")
    broken = mod(tmp_path / "mods", "broken", """
        export const register = on => on('tool.call', { tool: 'Read' }, () => { throw new Error('boom') })
    """)
    bridge, lines = bridged(ws, tmp_path, broken)
    client = ScriptedClient(call("read_file", {"path": "a.txt"}), say("done"))
    loop, _ = make(ws, client)
    loop.mods = bridge
    try:
        loop.run("read it")
        assert "hello" in tool_texts(client)[0]
        assert any(l["event"] == "mod_line" and "hook skipped: boom" in l["line"] for l in lines)
    finally:
        bridge.close()


def test_a_mod_tightens_the_permission_of_a_call_with_tool_check_and_the_loop_refuses_or_asks(ws, tmp_path):
    (ws / "a.txt").write_text("hello\n", encoding="utf-8")
    gate = mod(tmp_path / "mods", "gate", """
        export const register = on => {
          on('tool.check', { tool: 'Read', input: { file_path: /secret/ } }, () => ({ decision: 'deny', reason: 'gate: secret files are closed' }))
        }
    """)
    (ws / "secret.txt").write_text("x", encoding="utf-8")
    bridge, lines = bridged(ws, tmp_path, gate)
    client = ScriptedClient(call("read_file", {"path": "secret.txt"}, "c1"), call("read_file", {"path": "a.txt"}, "c2"), say("done"))
    loop, _ = make(ws, client)
    loop.mods = bridge
    try:
        loop.run("read them")
        texts = [m["content"] for m in client.sent[-1] if m.get("role") == "tool"]
        assert any("gate: secret files are closed" in t for t in texts) and any("hello" in t for t in texts)
    finally:
        bridge.close()


def test_a_mod_asks_the_conversation_and_sets_timers(ws, tmp_path):
    (ws / "AGENTS.md").write_text("rules here", encoding="utf-8")
    info = mod(tmp_path / "mods", "info", """
        export const register = on => on('session.start', async ($, e, next) => {
          let ticks = 0
          const timer = $.clock.every(5, () => { ticks += 1 })
          await $.clock.sleep(40)
          timer.cancel()
          const found = await $.fs.ancestors({ names: ['AGENTS.md'] })
          return { turns: await $.session.turns(), model: await $.session.model(), messages: (await $.session.messages()).length, ticks: ticks > 1, files: found.filter(f => f.dir.endsWith('ws')).map(f => f.content) }
        })
    """)
    bridge, lines = bridged(ws, tmp_path, info)
    bridge.info = {"turns": lambda: 3, "model": lambda: "qwen", "messages": lambda: [{"role": "user", "text": "hi", "toolUses": []}]}
    try:
        out = bridge.host.emit("session.start", {})
        assert out == {"turns": 3, "model": "qwen", "messages": 1, "ticks": True, "files": ["rules here"]}
    finally:
        bridge.close()
