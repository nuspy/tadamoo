"""Making a mod with the model: what is asked of the model (the highest thinking level, the lists of what runs here), the three files written, the build and the load that check it, a
change to a mod that exists, and the tools a conversation gets. A scripted model; real Node and esbuild."""
import json

import pytest

from tadamoo.mods import host as mh
from tadamoo.mods import transpile
from tadamoo.mods.make import MakeError, make_mod, register_mod_tools
from tadamoo.mods.registry import ModRegistry
from tadamoo.tools.registry import ToolRegistry

pytestmark = pytest.mark.skipif(mh.node_path() is None or transpile.esbuild_path() is None, reason="no Node or no esbuild here")

SOURCE = """import type { Register } from 'claude-code'

export const register: Register = on => {
  on('tool.call', { tool: ['Bash', 'PowerShell'] }, ($, e, next) => next({ ...e, command: e.command.trim() }))
  on('session.start', async ($, e, next) => { await $.ui.status('trim on'); return next(e) })
}
"""


class Writer:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def chat_completion(self, messages, **kw):
        self.asked.append((messages, kw))
        return {"choices": [{"message": {"content": self.answers.pop(0)}}]}


def answer(name="trimmer", source=SOURCE, description="trims commands"):
    return json.dumps({"name": name, "description": description, "source": source})


def test_the_model_writes_a_mod_that_is_built_loaded_and_left_off(tmp_path):
    reg = ModRegistry(tmp_path / "mods")
    writer = Writer("```json\n" + answer() + "\n```")
    out = make_mod(writer, reg, "trim the commands the model runs")
    messages, kw = writer.asked[0]
    assert kw["extra"] == {"reasoning_effort": "max"} and "tool.call" in messages[0]["content"] and "fs.read" in messages[0]["content"] and "trim the commands" in messages[1]["content"]
    assert out["name"] == "trimmer" and out["hooks"] == ["tool.call", "session.start"] and out["compat"]["level"] == "full"
    assert (tmp_path / "mods" / "trimmer" / "hooks" / "register.ts").read_text(encoding="utf-8").startswith("import type")
    assert reg.get("trimmer")["version"] == "0.1.0" and reg.enabled("trimmer") is False
    assert [m["id"] for m in reg.specs()] == []                                                 # off for the program until the person says yes


def test_a_mod_is_changed_with_its_source_in_the_prompt_and_its_version_goes_up(tmp_path):
    reg = ModRegistry(tmp_path / "mods")
    make_mod(Writer(answer()), reg, "first")
    writer = Writer(answer(source=SOURCE.replace("trim on", "trim is on"), description="trims, says so"))
    out = make_mod(writer, reg, "say 'trim is on'", name="trimmer")
    assert "trim on" in writer.asked[0][0][1]["content"] and out["name"] == "trimmer"
    assert reg.get("trimmer")["version"] == "0.1.1" and "trim is on" in (tmp_path / "mods" / "trimmer" / "hooks" / "register.ts").read_text(encoding="utf-8")


def test_a_mod_that_does_not_build_or_does_not_load_or_is_not_answered_as_json_is_told_why(tmp_path):
    reg = ModRegistry(tmp_path / "mods")
    with pytest.raises(MakeError, match="transpiler refused|does not load"):
        make_mod(Writer(answer(source="export const register = on => {\n")), reg, "broken")
    with pytest.raises(MakeError, match="does not load"):
        make_mod(Writer(answer(name="norun", source="export const nothing = 1\n")), reg, "no register")
    with pytest.raises(MakeError, match="JSON"):
        make_mod(Writer("here is a mod, I hope you like it"), reg, "chatty")
    with pytest.raises(MakeError, match="no mod"):
        make_mod(Writer(answer()), reg, "change it", name="ghost")


def test_the_tools_a_conversation_gets_write_the_mod_and_turn_it_on_only_when_called(tmp_path):
    reg = ModRegistry(tmp_path / "mods")
    tools, on = ToolRegistry(), []
    register_mod_tools(tools, Writer(answer()), reg, lambda name: on.append(name) or True)
    out = tools.execute("make_mod", {"request": "trim the commands"})
    assert "trimmer" in out and "It is off" in out and "ask_user" in out and on == []
    assert "is on for this conversation" in tools.execute("turn_on_mod", {"name": "trimmer"}) and on == ["trimmer"]
    assert "no mod" in tools.execute("turn_on_mod", {"name": "ghost"}).lower() and tools.get("turn_on_mod").effect.value == "irreversible"
    bad = ToolRegistry()
    register_mod_tools(bad, Writer("not json"), reg, lambda name: True)
    assert bad.execute("make_mod", {"request": "x"}).startswith("The mod was not made")
