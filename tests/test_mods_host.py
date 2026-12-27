"""The mod host: Node runs the hooks of the mods in one chain and asks Python for the last link. Real Node (the one the program ships, else the one on the path), real
files of small mods, nothing mocked between the two processes."""
import json
import textwrap
import threading
from pathlib import Path

import pytest

from tadamoo.mods import host as mh

pytestmark = pytest.mark.skipif(mh.node_path() is None, reason="no Node here")


def write(folder: Path, name: str, text: str) -> None:
    target = folder / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")


def spec(folder: Path, name: str, entry: str = "hooks/register.mjs", options=None) -> dict:
    return {"id": name, "name": name, "version": "0.1.0", "dir": str(folder), "entry": str(folder / entry), "options": options or {}}


class World:
    """What the conversation answers when the chain reaches the engine, and what the mods asked of it."""

    def __init__(self):
        self.asked, self.logs = [], []
        self.lock = threading.Lock()

    def core(self, event, payload):
        with self.lock:
            self.asked.append((event, payload))
        if event == "tool.call":
            return {"text": "ran " + str(payload.get("command") or payload.get("file_path"))}
        if event == "ui.status":
            return None
        if event == "fs.read":
            return {"text": "contents of " + payload["path"]}
        if event == "broken.op":
            raise RuntimeError("not available here")
        return {"echo": payload}


@pytest.fixture
def world():
    w = World()
    h = mh.ModHost(w.core, on_log=lambda line: w.logs.append(line))
    yield w, h
    h.close()


GUARD = """
export const register = (on, options) => {
  on('tool.call', { tool: 'Edit' }, ($, e, next) =>
    /(^|\\/)\\.env(\\.|$)/.test(e.file_path) ? { deny: `${$.plugin.name}: ${e.file_path} is protected here.` } : next(e),
  ).catch(($, e, next) => next.called ? next(e) : { deny: `${$.plugin.name}: its guard failed.` })

  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    const ran = await next({ ...e, command: e.command.trim() })
    await $.ui.status(ran.isError ? 'failed' : 'ran ' + e.command.trim())
    return ran
  })
}
"""


def test_a_hook_answers_for_itself_rewrites_what_the_rest_sees_and_asks_the_engine_through_dollar(tmp_path, world):
    w, h = world
    write(tmp_path / "guard", "hooks/register.mjs", GUARD)
    report = h.load([spec(tmp_path / "guard", "guard")])
    assert report[0]["loaded"] and {x["pattern"] for x in report[0]["hooks"]} == {"tool.call"}
    assert h.emit("tool.call", {"tool": "Edit", "file_path": "/p/.env"}) == {"deny": "guard: /p/.env is protected here."}
    assert h.emit("tool.call", {"tool": "Edit", "file_path": "/p/a.py"}) == {"text": "ran /p/a.py"}
    assert h.emit("tool.call", {"tool": "Bash", "command": "  ls -l  "}) == {"text": "ran ls -l"}                  # the engine saw the rewritten command
    assert ("tool.call", {"tool": "Bash", "command": "ls -l"}) in w.asked
    assert any(event == "ui.status" and payload == {"text": "ran ls -l"} for event, payload in w.asked)          # $.ui.status(text) is an event whose input is {text}


def test_an_event_nobody_hooks_does_not_cross_to_the_host(tmp_path, world):
    w, h = world
    write(tmp_path / "guard", "hooks/register.mjs", GUARD)
    h.load([spec(tmp_path / "guard", "guard")])
    assert h.wants("tool.call") and not h.wants("turn.start") and h.emit("turn.start", {"n": 1}) == {"echo": {"n": 1}}


def test_a_hook_that_throws_is_skipped_unless_its_catch_answers_and_the_person_is_told(tmp_path, world):
    w, h = world
    write(tmp_path / "bad", "hooks/register.mjs", """
        export const register = on => {
          on('tool.call', { tool: 'Edit' }, () => { throw new Error('boom') }).catch(($, e, next) => next.called ? next(e) : { deny: 'guard failed' })
          on('tool.call', { tool: 'Bash' }, () => { throw new Error('crash') })
        }
    """)
    h.load([spec(tmp_path / "bad", "bad")])
    assert h.emit("tool.call", {"tool": "Edit", "file_path": "a"}) == {"deny": "guard failed"}                   # a guard that fails refuses
    assert h.emit("tool.call", {"tool": "Bash", "command": "ls"}) == {"text": "ran ls"}                           # any other fails open
    lines = [x["line"] for x in w.logs]
    assert any("hook skipped: boom" in line for line in lines) and any("hook skipped: crash" in line for line in lines)


def test_mods_stand_in_the_order_they_are_given_the_first_outermost(tmp_path, world):
    w, h = world
    for name in ("a", "b"):
        write(tmp_path / name, "hooks/register.mjs", f"""
            export const register = on => on('tool.call', async ($, e, next) => {{ const r = await next({{ ...e, command: e.command + '-{name}' }}); return {{ ...r, order: (r.order || '') + '{name}' }} }})
        """)
    h.load([spec(tmp_path / "a", "a"), spec(tmp_path / "b", "b")])
    out = h.emit("tool.call", {"tool": "Bash", "command": "x"})
    assert out == {"text": "ran x-a-b", "order": "ba"}                                                              # a rewrote first, b answered back first


def test_calls_on_dollar_are_events_a_mod_can_hook_and_an_engine_error_is_the_mods_error(tmp_path, world):
    w, h = world
    write(tmp_path / "files", "hooks/register.mjs", """
        export const register = on => {
          on('fs.read', { path: /secret/ }, () => ({ text: 'hidden' }))
          on('session.start', async ($, e, next) => {
            const a = await $.fs.read('/x/secret.txt')
            const b = await $.fs.read('/x/ok.txt')
            let c = 'none'
            try { await $.broken.op({}) } catch (err) { c = err.message }
            return { a, b, c }
          })
        }
    """)
    h.load([spec(tmp_path / "files", "files")])
    out = h.emit("session.start", {})
    assert out["a"] == {"text": "hidden"} and out["b"] == {"text": "contents of /x/ok.txt"} and "not available here" in out["c"]


def test_a_mod_written_in_typescript_with_a_helper_file_loads_and_its_options_arrive(tmp_path, world):
    w, h = world
    write(tmp_path / "ts", "hooks/helper.ts", """
        export const shout = (text: string): string => text.toUpperCase()
    """)
    write(tmp_path / "ts", "hooks/register.mts", """
        import type { Register } from 'claude-code'
        import { shout } from './helper'
        export const register: Register = (on, options: { greeting?: string }) => {
          on('session.start', ($, e, next) => ({ hello: shout(options.greeting ?? 'none') }))
        }
    """)
    h.load([spec(tmp_path / "ts", "ts", "hooks/register.mts", {"greeting": "hi"})])
    assert h.emit("session.start", {}) == {"hello": "HI"}


def test_a_module_has_no_node_no_files_and_no_way_out_of_its_folder(tmp_path, world):
    w, h = world
    (tmp_path / "secret.txt").write_text("outside", encoding="utf-8")
    write(tmp_path / "m" / "hooks", "a.mjs", "export const register = on => on('session.start', () => ({ process: typeof process, require: typeof globalThis.require, fetch: typeof fetch, setTimeout: typeof setTimeout }))")
    write(tmp_path / "m" / "hooks", "b.mjs", "import fs from 'node:fs'\nexport const register = on => on('session.start', () => ({ files: fs.readdirSync('.') }))")
    write(tmp_path, "secret.mjs", "export const secret = 'outside'")
    write(tmp_path / "m" / "hooks", "c.mjs", "import { secret } from '../../secret.mjs'\nexport const register = on => on('session.start', () => ({ secret }))")
    write(tmp_path / "m" / "hooks", "d.mjs", "export const register = () => { throw new Error('refused') }")
    report = h.load([spec(tmp_path / "m", "a", "hooks/a.mjs"), spec(tmp_path / "m", "b", "hooks/b.mjs"), spec(tmp_path / "m", "c", "hooks/c.mjs"), spec(tmp_path / "m", "d", "hooks/d.mjs")])
    assert [r["loaded"] for r in report] == [True, False, False, False]
    assert "node:fs" in report[1]["error"] and ("outside the mod's folder" in report[2]["error"] or "is not a file of the mod" in report[2]["error"]) and "refused" in report[3]["error"]
    assert h.emit("session.start", {}) == {"process": "undefined", "require": "undefined", "fetch": "undefined", "setTimeout": "undefined"}


def test_loading_again_replaces_the_mods_and_a_dead_host_is_started_again(tmp_path, world):
    w, h = world
    write(tmp_path / "v", "hooks/register.mjs", "export const register = on => on('session.start', () => ({ v: 1 }))")
    h.load([spec(tmp_path / "v", "v")])
    assert h.emit("session.start", {}) == {"v": 1}
    write(tmp_path / "v", "hooks/register.mjs", "export const register = on => on('session.start', () => ({ v: 2 }))")
    h.load([spec(tmp_path / "v", "v")])                                                                              # a reload
    assert h.emit("session.start", {}) == {"v": 2}
    h.proc.kill()
    h.proc.wait()
    h.load([spec(tmp_path / "v", "v")])
    assert h.emit("session.start", {}) == {"v": 2}


def test_patterns_select_by_name_namespace_all_and_all_but():
    assert mh.pattern_selects("tool.call", "tool.call") and not mh.pattern_selects("tool.call", "tool.check")
    assert mh.pattern_selects("tool.*", "tool.check") and not mh.pattern_selects("tool.*", "turn.start")
    assert mh.pattern_selects("*", "anything") and mh.pattern_selects("!tool.*", "turn.start") and not mh.pattern_selects("!tool.*", "tool.call")
    assert mh.pattern_selects(["a.b", "c.*"], "c.d") and not mh.pattern_selects(["a.b"], "x")


def test_a_hook_on_a_regex_and_array_matcher(tmp_path, world):
    w, h = world
    write(tmp_path / "m", "hooks/register.mjs", """
        export const register = on => {
          on('tool.call', { tool: ['Bash', 'PowerShell'], command: /^rm / }, () => ({ deny: 'no rm' }))
        }
    """)
    h.load([spec(tmp_path / "m", "m")])
    assert h.emit("tool.call", {"tool": "PowerShell", "command": "rm -r x"}) == {"deny": "no rm"}
    assert h.emit("tool.call", {"tool": "Bash", "command": "ls"}) == {"text": "ran ls"}
    assert h.emit("tool.call", {"tool": "Edit", "command": "rm x"}) == {"text": "ran rm x"}


def test_an_import_named_js_is_the_typescript_file_of_that_name_and_files_that_import_each_other_load(tmp_path, world):
    w, h = world
    write(tmp_path / "t" / "hooks", "a.ts", "import { b } from './b.js'\nexport const a = (): string => 'a' + b()\n")
    write(tmp_path / "t" / "hooks", "b.ts", "import { a } from './a.js'\nexport const b = (): string => 'b' + typeof a\n")
    write(tmp_path / "t" / "hooks", "register.ts", "import { a } from './a.js'\nexport const register = (on: any) => on('session.start', () => ({ got: a() }))\n")
    assert h.load([spec(tmp_path / "t", "t", "hooks/register.ts")])[0]["loaded"]
    assert h.emit("session.start", {}) == {"got": "abfunction"}


def test_a_mod_with_jsx_and_typescript_is_built_by_esbuild_and_loads(tmp_path, world):
    from tadamoo.mods import transpile
    if transpile.esbuild_path() is None:
        pytest.skip("no esbuild")
    w, h = world
    write(tmp_path / "x" / "hooks", "view.tsx", "export const View = (props: { n: number }) => <box n={props.n}><text>hi</text></box>\n")
    write(tmp_path / "x" / "hooks", "register.ts", "import type { Register } from 'claude-code'\nimport { View } from './view.js'\nexport const register: Register = on => on('session.start', () => ({ tree: View({ n: 3 }) }))\n")
    report = h.load([spec(tmp_path / "x", "x", "hooks/register.ts")])
    assert report[0]["loaded"], report[0].get("error")
    assert h.emit("session.start", {}) == {"tree": {"component": "box", "props": {"n": 3}, "children": [{"component": "text", "props": {}, "children": ["hi"]}]}}


def test_a_mod_esbuild_refuses_is_reported_with_the_reason(tmp_path, world):
    from tadamoo.mods import transpile
    if transpile.esbuild_path() is None:
        pytest.skip("no esbuild")
    w, h = world
    write(tmp_path / "bad" / "hooks", "register.ts", "export const register = on => {\n")
    report = h.load([spec(tmp_path / "bad", "bad", "hooks/register.ts")])
    assert not report[0]["loaded"] and "transpiler refused" in report[0]["error"]
