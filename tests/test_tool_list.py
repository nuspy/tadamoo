"""Frequent tools whole, the others as a list of the prompt run through use_tool: the starting set follows the counts of real use, a listed
tool leaves the definitions and stays registered, and a use_tool call is run as a call of the tool it names."""
import json
import time

from test_agent_loop import ScriptedClient, call, make, say

from tadamoo import tool_list
from tadamoo.permissions import PermissionLevel, PermissionManager
from tadamoo.tools.registry import EffectClass, ToolRegistry


def registry_with(*names):
    reg = ToolRegistry()
    for name in names:
        reg.register(name, f"Does {name}. More words that only the whole definition carries.", {"type": "object", "properties": {"x": {"type": "string", "description": "a value"}}, "required": []},
                     EffectClass.PURE, lambda x="", _n=name: f"{_n} ran with {x!r}")
    return reg


def test_the_starting_set_is_the_most_called_tools_and_the_ones_that_find_the_others():
    names = ["read_file", "write_file", "plan_pause", "docx_edit", "ask_user", "tool_help", "use_tool", "find_capability", "voice_say"]
    assert tool_list.starting_set(names, {"docx_edit": 50, "plan_pause": 3, "read_file": 1}, keep=2) == sorted(["docx_edit", "plan_pause", "ask_user", "tool_help", "use_tool", "find_capability"])
    assert tool_list.starting_set(names, {}, keep=2) == sorted(["read_file", "write_file", "ask_user", "tool_help", "use_tool", "find_capability"])      # no counts yet: the known order
    assert "voice_say" not in tool_list.starting_set(names, {}, keep=50)                 # never counted and not in the known order: listed, not defined
    assert tool_list.starting_set(["read_file"], {}, keep=5) == ["read_file"]


def test_the_tools_of_no_use_alone_are_defined_together():
    browser = ["browser_open", "browser_read", "browser_click", "browser_type", "browser_press", "browser_select", "browser_upload"]
    names = ["read_file", "browser_tabs", "computer_click", "computer_key", *browser]
    assert tool_list.starting_set(names, {"read_file": 9, "browser_open": 5}, keep=2) == sorted(["read_file", *browser])      # what opens a page comes with what acts on it
    assert tool_list.starting_set(names, {"read_file": 9, "browser_open": 5}, keep=1) == ["read_file"]
    assert tool_list.starting_set(["browser_open", "read_file"], {"browser_open": 5}, keep=1) == ["browser_open"]      # only the registered ones


def test_the_counts_are_kept_in_a_file_and_the_first_time_they_come_from_the_audit_ledgers(tmp_path):
    usage = tool_list.Usage(tmp_path / "tools" / "usage.json")
    assert usage.counts() == {}
    ledger = tmp_path / "harness" / "abc"
    ledger.mkdir(parents=True)
    rows = [{"timestamp": time.time(), "action": "tool_executed", "details": {"tool": "read_file"}}] * 3 + [
        {"timestamp": time.time(), "action": "permission_granted", "details": {"tool": "read_file"}},
        {"timestamp": time.time() - 90 * 86400, "action": "tool_executed", "details": {"tool": "old_tool"}},
        {"timestamp": time.time(), "action": "tool_executed", "details": {"tool": "edit_file"}}]
    (ledger / "audit.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n", encoding="utf-8")
    assert usage.seed(tmp_path / "harness") == 4 and usage.counts() == {"read_file": 3, "edit_file": 1}      # only calls that ran, only the recent ones
    assert usage.seed(tmp_path / "harness") == 0                                        # a tally is there: the ledgers are not read again
    for _ in range(tool_list.FLUSH_EVERY):
        usage.add("edit_file")
    assert usage.counts()["edit_file"] == 1 + tool_list.FLUSH_EVERY
    usage.add("write_file")
    usage.flush()
    assert tool_list.Usage(usage.path).counts() == {"read_file": 3, "edit_file": 1 + tool_list.FLUSH_EVERY, "write_file": 1}
    reg = registry_with("read_file")
    reg.on_call = usage.add
    reg.execute("read_file", {})
    usage.flush()
    assert usage.counts()["read_file"] == 4                                             # every call that runs is counted


def test_a_listed_tool_leaves_the_definitions_stays_registered_and_is_named_in_the_prompt():
    reg = registry_with("read_file", "write_file", "plan_pause", "plan_start", "docx_edit", "ask_user", "find_capability")
    before = len(json.dumps(reg.schemas()))
    listed = tool_list.apply(reg, {"read_file": 9, "write_file": 5}, keep=2)
    assert listed == ["docx_edit", "plan_pause", "plan_start"] and reg.listed_names() == listed
    defined = [s["function"]["name"] for s in reg.schemas()]
    assert defined == sorted(["ask_user", "find_capability", "read_file", "tool_help", "use_tool", "write_file"]) or set(defined) == {"ask_user", "find_capability", "read_file", "tool_help", "use_tool", "write_file"}
    assert reg.get("plan_pause") is not None and reg.execute("plan_pause", {"x": "1"}) == "plan_pause ran with '1'"      # still registered: a call runs as before
    text = tool_list.block(reg)
    assert text.startswith("You also have these 3 tools.") and "- docx_edit: Does docx_edit." in text and "- plan_pause: Does plan_pause.\n- plan_start: Does plan_start." in text
    assert "More words" not in text and "tool_help" in text and "use_tool" in text       # one line each; how to use them
    assert "plan_pause" in reg.describe("plan_pause") and '"x"' in reg.describe("plan_pause")      # tool_help still gives the whole definition
    assert 'use_tool(name="plan_pause"' in reg.describe("plan_pause") and "use_tool(name=" not in reg.describe("read_file")      # and how to run it from there
    assert tool_list.block(registry_with("read_file")) == "" and len(json.dumps(reg.schemas())) < before + 1200
    use = next(s["function"] for s in reg.schemas() if s["function"]["name"] == "use_tool")
    assert use["parameters"]["properties"]["arguments"]["type"] == "string"              # a string: every model can write it


def test_use_tool_is_read_as_a_call_of_the_tool_it_names():
    assert tool_list.unwrap({"name": "plan_pause", "arguments": '{"x": "1"}'}) == ("plan_pause", {"x": "1"}, "")
    assert tool_list.unwrap({"name": " plan_pause ", "arguments": {"x": "1"}, "description": "Pauses the plan"}) == ("plan_pause", {"x": "1", "description": "Pauses the plan"}, "")
    assert tool_list.unwrap({"name": "plan_pause"}) == ("plan_pause", {}, "") and tool_list.unwrap({"name": "plan_pause", "arguments": ""})[1] == {}
    for bad, why in (({"arguments": "{}"}, "needs `name`"), ({"name": "x", "arguments": "{not json"}, "are not a JSON object"), ({"name": "x", "arguments": "[1]"}, "must be one JSON object")):
        assert why in tool_list.unwrap(bad)[2]


def test_the_agent_runs_a_listed_tool_through_use_tool_with_the_tools_own_permission_and_record(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    client = ScriptedClient(call("use_tool", {"name": "write_file", "arguments": json.dumps({"path": "a.txt", "content": "A"})}, "c1"),
                            call("use_tool", {"name": "no_such_tool", "arguments": "{}"}, "c2"), say("done"), say("unused"))
    agent, _ = make(ws, client, permissions=PermissionManager(level=PermissionLevel.AUTO))
    listed = tool_list.apply(agent.tools, {"read_file": 5}, keep=1)
    assert "write_file" in listed and "write_file" not in [s["function"]["name"] for s in agent.tools.schemas()]
    seen = []
    agent.on_event = seen.append
    agent.run("write a.txt")
    assert (ws / "a.txt").read_text(encoding="utf-8") == "A"                             # the tool itself ran
    started = [e["name"] for e in seen if e.get("type") == "tool_start"]
    assert started == ["write_file", "use_tool"]                                         # seen, checked and recorded as the tool it is; the call that names no tool stays what it was
    results = [m["content"] for m in client.sent[-1] if m.get("role") == "tool"]
    assert "There is no tool 'no_such_tool'" in results[1]
    sent_tools = [t["function"]["name"] for t in client.tools_sent[0]] if getattr(client, "tools_sent", None) else None
    assert sent_tools is None or "write_file" not in sent_tools
