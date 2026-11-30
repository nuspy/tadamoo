"""The calls a mod makes on `$` that this program answers: files inside what a mod may touch, what it keeps between sessions, a command through the agent's own gate, the model with the
conversation's profile, and the refusal of what is not here. Real Node, the bridge, nothing in between mocked but the agent's gate and the model."""
import json
import textwrap
from pathlib import Path

import pytest

from tadamoo.mods import host as mh
from tadamoo.mods.bridge import ModBridge

pytestmark = pytest.mark.skipif(mh.node_path() is None, reason="no Node here")


def mod(folder: Path, name: str, source: str) -> dict:
    target = folder / name / "hooks" / "register.mjs"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(textwrap.dedent(source).lstrip("\n"), encoding="utf-8")
    return {"id": name, "name": name, "version": "0.1.0", "dir": str(folder / name), "entry": str(target), "options": {}, "data": str(folder / ".data" / name)}


@pytest.fixture
def world(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "a.txt").write_text("hello", encoding="utf-8")
    (ws / "sub").mkdir()
    (tmp_path / "outside.txt").write_text("secret", encoding="utf-8")
    events, tools, asked = [], [], []
    bridge = ModBridge(str(ws), "s1", events.append, build_dir=str(tmp_path / "build"))

    def gate(name, args):
        tools.append((name, args))
        return True, f"ran {name}"
    bridge.call_tool = gate

    class Model:
        def chat_completion(self, messages, **kw):
            asked.append((messages, kw))
            return {"choices": [{"message": {"content": "an answer"}}], "usage": {"prompt_tokens": 3, "completion_tokens": 2}}
    bridge.model_client = Model()
    yield bridge, ws, tools, asked, events, tmp_path
    bridge.close()


def probe(bridge, tmp_path, body: str) -> dict:
    spec = mod(tmp_path / "mods", "probe", "export const register = on => on('session.start', async ($, e, next) => {\n" + body + "\n})\n")
    assert all(r["loaded"] for r in bridge.load([spec]))
    return bridge.host.emit("session.start", {})


def test_files_inside_the_workspace_are_read_listed_and_stated_and_the_rest_is_refused(world):
    bridge, ws, tools, asked, events, tmp_path = world
    out = probe(bridge, tmp_path, """
        const text = await $.fs.read('a.txt')
        const list = await $.fs.list('.')
        const stat = await $.fs.stat('a.txt')
        const has = await $.fs.exists('a.txt'), none = await $.fs.exists('nothing')
        let outside = 'read'; try { await $.fs.read('../outside.txt') } catch (err) { outside = err.message }
        let missing = 'read'; try { await $.fs.read('nothing.txt') } catch (err) { missing = err.message }
        return { text, names: list.map(x => x.name), kind: stat.kind, size: stat.size, has, none, outside, missing }
    """)
    assert out["text"] == "hello" and out["names"] == ["a.txt", "sub"] and out["kind"] == "file" and out["size"] == 5 and out["has"] is True and out["none"] is False
    assert "outside what a mod may read" in out["outside"] and "ENOENT" in out["missing"]


def test_a_write_to_the_workspace_goes_through_the_agents_own_tool_and_one_to_the_mods_data_folder_does_not(world):
    bridge, ws, tools, asked, events, tmp_path = world
    out = probe(bridge, tmp_path, """
        await $.fs.write('new.txt', 'text')
        let escaped = 'wrote'; try { await $.fs.write('../x.txt', 'no') } catch (err) { escaped = err.message }
        return { escaped }
    """)
    assert tools and tools[0][0] == "write_file" and tools[0][1]["content"] == "text" and tools[0][1]["path"].endswith("new.txt")
    assert "outside what a mod may write" in out["escaped"]


def test_what_a_mod_keeps_stays_in_its_own_folder_between_loads(world):
    bridge, ws, tools, asked, events, tmp_path = world
    probe(bridge, tmp_path, "await $.store.set('count', 3); await $.store.set('other', { a: [1, 2] }); return {}")
    out = probe(bridge, tmp_path, "const count = await $.store.get('count'); await $.store.delete('other'); return { count, keys: await $.store.keys(), none: await $.store.get('other') ?? null }")
    assert out == {"count": 3, "keys": ["count"], "none": None}
    assert json.loads((tmp_path / "mods" / ".data" / "probe" / "store.json").read_text(encoding="utf-8")) == {"count": 3}


def test_a_command_and_a_page_go_through_the_agents_tools_and_the_model_answers_with_its_profile(world):
    bridge, ws, tools, asked, events, tmp_path = world
    out = probe(bridge, tmp_path, """
        const run = await $.process.run(['git', 'status', '--short'])
        const page = await $.http.fetch('https://example.org/')
        let post = 'sent'; try { await $.http.fetch('https://example.org/', { method: 'POST', body: 'x' }) } catch (err) { post = err.message }
        const answer = await $.model.complete({ model: 'any', prompt: 'say hi', system: 'be brief', maxTokens: 20 })
        return { run, page, post, answer }
    """)
    assert ("shell_command", {"command": "git status --short"}) in tools and ("browse_url", {"url": "https://example.org/"}) in tools
    assert out["run"]["exitCode"] == 0 and out["page"]["ok"] is True and "plain GET" in out["post"]
    assert out["answer"] == {"isAnswered": True, "text": "an answer", "usage": {"inputTokens": 3, "outputTokens": 2}}
    messages, kw = asked[0]
    assert messages == [{"role": "system", "content": "be brief"}, {"role": "user", "content": "say hi"}] and kw["max_tokens"] == 20


def test_a_call_not_answered_here_is_an_error_of_the_call_and_the_ui_lines_leave_the_process(world):
    bridge, ws, tools, asked, events, tmp_path = world
    out = probe(bridge, tmp_path, """
        let other = 'ok'; try { await $.audio.play({ asset: 'x' }) } catch (err) { other = err.message }
        await $.ui.toast('hello', { timeoutMs: 1000 }); await $.ui.status('busy'); await $.ui.status(undefined)
        const start = await $.clock.now(); await $.clock.sleep(5)
        return { other, started: typeof start, cwd: await $.session.cwd(), id: await $.session.id() }
    """)
    assert "not available here" in out["other"] and out["started"] == "number" and out["cwd"].endswith("ws") and out["id"] == "s1"
    ui = [(e["kind"], e["text"]) for e in events if e.get("event") == "mod_ui"]
    assert ui == [("toast", "hello"), ("status", "busy"), ("status", None)]
