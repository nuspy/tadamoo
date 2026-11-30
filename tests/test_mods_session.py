"""The mods in a conversation: the prompt goes through `prompt.submit`, the system prompt through `prompt.compose`, the turns and the session are told to the mods, and a slash command
a mod registered runs its hook. A real `Session` with a scripted model and real Node."""
import sys
import textwrap
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_nextsteps import Model, reply, session_with  # noqa: E402
from tadamoo.mods import host as mh  # noqa: E402
from tadamoo.mods.bridge import ModBridge  # noqa: E402

pytestmark = pytest.mark.skipif(mh.node_path() is None, reason="no Node here")


def mod(folder: Path, name: str, source: str) -> dict:
    target = folder / name / "hooks" / "register.mjs"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(textwrap.dedent(source).lstrip("\n"), encoding="utf-8")
    return {"id": name, "name": name, "version": "0.1.0", "dir": str(folder / name), "entry": str(target), "options": {}}


def attach(session, tmp_path, *specs):
    bridge = ModBridge(str(tmp_path / "ws"), "s1", session.emit, build_dir=str(tmp_path / "build"))
    assert all(r["loaded"] for r in bridge.load(list(specs)))
    session.mods = session.agent.mods = bridge
    return bridge


def user_texts(model):
    return [m["content"] for call in model.sent for m in call if m.get("role") == "user"]


class Seen(Model):
    def __init__(self, *steps):
        super().__init__(*steps)
        self.sent = []

    def chat_completion(self, messages, tools=None, on_delta=None, **kwargs):
        self.sent.append([dict(m) for m in messages])
        return super().chat_completion(messages, tools, on_delta, **kwargs)


def test_a_mod_rewrites_the_prompt_adds_context_and_another_refuses_one(tmp_path):
    model = Seen(reply("fine"))
    session, ev, _ = session_with(tmp_path, model)
    attach(session, tmp_path, mod(tmp_path / "mods", "prompts", """
        export const register = on => on('prompt.submit', ($, e, next) =>
          /forbidden/.test(e.text) ? { drop: `${$.plugin.name}: not that` } : next({ ...e, text: e.text.toUpperCase(), context: [...(e.context ?? []), 'CONTEXT FROM A MOD'] }))
    """))
    session.send("m1", "Say hello")
    ev.wait("done")
    assert any("SAY HELLO" in t and "CONTEXT FROM A MOD" in t for t in user_texts(model))
    session.send("m2", "this is forbidden")
    dropped = ev.wait("mod_dropped")
    assert dropped["reason"] == "prompts: not that" and not any("FORBIDDEN" in t for t in user_texts(model))


def test_a_mod_adds_a_section_to_the_system_prompt_and_nothing_changes_for_one_that_does_not(tmp_path):
    model = Seen(reply("fine"))
    session, ev, _ = session_with(tmp_path, model)
    attach(session, tmp_path, mod(tmp_path / "mods", "section", """
        export const register = on => on('prompt.compose', async ($, e, next) => {
          const out = await next(e)
          return { sections: [...out.sections, { id: `${$.plugin.name}:rules`, text: 'ALWAYS ANSWER IN VERSE', scope: 'session' }] }
        })
    """))
    session.send("m1", "hi")
    ev.wait("done")
    system = model.sent[0][0]["content"]
    assert system.rstrip().endswith("ALWAYS ANSWER IN VERSE") and len(system) > len("ALWAYS ANSWER IN VERSE") + 50


def test_the_mods_hear_the_session_and_the_turns_and_a_registered_command_runs_its_hook(tmp_path):
    model = Seen(reply("answer"))
    session, ev, _ = session_with(tmp_path, model)
    seen = []
    bridge = attach(session, tmp_path, mod(tmp_path / "mods", "life", """
        export const register = on => {
          on('session.start', async ($, e, next) => { await $.command.register({ name: 'hello', description: 'greets' }); await $.ui.status('started in ' + e.cwd.length); return next(e) })
          on('turn.start', ($, e, next) => { $.ui.status('turn ' + e.text); return next(e) })
          on('turn.complete', ($, e, next) => { $.ui.status('done ' + e.reason); return next(e) })
          on('command.run', { command: 'hello' }, ($, e) => ({ text: `hello ${e.args}` }))
        }
    """))
    bridge.say = lambda event: (seen.append(event), session.emit(event))
    bridge.session_start()
    assert bridge.commands == {"hello": "greets"}
    session.send("m1", "hi")
    ev.wait("done")
    time.sleep(0.3)
    texts = [e["text"] for e in seen if e.get("event") == "mod_ui"]
    assert "turn hi" in texts and "done answer" in texts and any(t.startswith("started in") for t in texts)
    session.run_command("c1", "hello", "world")
    assert ev.wait("command")["data"] == {"text": "hello world"}
    bridge.session_end()
