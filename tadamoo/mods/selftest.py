"""A small mod that tries everything this program says it answers, to know that it does: `python -m tadamoo.mods selftest`.

The mod below is written for this check. It hooks each event the bridge raises and makes each call on `$` that `compat.py` lists, with the arguments a mod written for Claude Code
uses; the check drives the events as a conversation would and reads what came back. A name that `compat.py` lists and that is not tried here fails the test of this file, so a claim
of support cannot be added without a probe for it.
"""
from __future__ import annotations

import json
import tempfile
import textwrap
import time
from pathlib import Path
from typing import Any, Callable, Dict, List

from tadamoo.mods import compat
from tadamoo.mods.bridge import ModBridge

MOD = r"""
import { atom, read, update } from 'claude-code'
const cell = atom({ plugin: 'selftest', key: 'cell' }, 1)
export const register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'selftest', description: 'tries the calls' })
    void $.ui.open({ id: 'self', title: 'Self test' })
    return next(e)
  })
  on('prompt.submit', ($, e, next) => next({ ...e, text: e.text + '!' }))
  on('prompt.compose', async ($, e, next) => { const out = await next(e); return { sections: [...out.sections, { id: 'selftest:s', text: 'SELFTEST', scope: 'session' }] } })
  on('tool.call', { tool: 'Read' }, ($, e, next) => next(e))
  on('tool.check', { tool: 'Read' }, ($, e, next) => next(e))
  on('turn.start', ($, e, next) => next(e))
  on('turn.complete', ($, e, next) => next(e))
  on('session.end', ($, e, next) => next(e))
  on('skill.start', ($, e, next) => next(e))
  on('skill.end', ($, e, next) => next(e))
  on('plan.start', ($, e, next) => next(e))
  on('ui.render', { component: 'Pane', requestId: 'self' }, async ($, e) => {
    const { Box, Text } = $.ui.resolve(e)
    return { component: 'Box', props: {}, children: [{ component: 'Text', props: {}, children: ['cell ' + (await read($, cell))] }] }
  })
  on('command.run', { command: 'selftest' }, async $ => {
    const r = {}
    const t = async (name, fn) => { try { r[name] = (await fn()) ?? null } catch (err) { r[name] = 'ERR ' + err.message } }
    await t('ui.status', () => $.ui.status('self'))
    await t('ui.toast', () => $.ui.toast('self'))
    await t('ui.notice', () => $.ui.notice('self', 'id'))
    await t('ui.log', () => $.ui.log('self'))
    await t('ui.panes', async () => (await $.ui.panes()).length)
    await t('ui.invalidate', () => $.ui.invalidate({ event: 'ui.render' }))
    await t('ui.close', () => $.ui.close({ id: 'none' }))
    await t('session.cwd', () => $.session.cwd())
    await t('session.root', () => $.session.root())
    await t('session.id', () => $.session.id())
    await t('session.surface', () => $.session.surface())
    await t('session.surfaces', () => $.session.surfaces())
    await t('session.version', () => $.session.version())
    await t('session.messages', () => $.session.messages())
    await t('session.turns', () => $.session.turns())
    await t('session.model', () => $.session.model())
    await t('session.usage', () => $.session.usage())
    await t('tool.list', () => $.tool.list())
    await t('env.get', () => $.env.get('TADAMOO_SELFTEST_NOTHING'))
    await t('settings.read', () => $.settings.read())
    await t('command.list', () => $.command.list())
    await t('fs.write', () => $.fs.write('selftest-note.txt', 'hello'))
    await t('fs.read', () => $.fs.read('a.txt'))
    await t('fs.list', async () => (await $.fs.list('.')).map(x => x.name))
    await t('fs.exists', () => $.fs.exists('a.txt'))
    await t('fs.stat', async () => (await $.fs.stat('a.txt')).kind)
    await t('fs.ancestors', async () => (await $.fs.ancestors({ names: ['AGENTS.md'] })).length)
    await t('store.set', () => $.store.set('k', 5))
    await t('store.get', () => $.store.get('k'))
    await t('store.keys', () => $.store.keys())
    await t('store.delete', () => $.store.delete('k'))
    await t('state.set', async () => (await $.state.set({ plugin: 'selftest', key: 'x', value: 2 })).isSet)
    await t('state.get', async () => (await $.state.get({ plugin: 'selftest', key: 'x' })).value)
    await t('clock.now', async () => typeof (await $.clock.now()))
    await t('clock.sleep', () => $.clock.sleep(1))
    await t('clock.after', async () => { let hit = false; $.clock.after(1, () => { hit = true }); await $.clock.sleep(30); return hit })
    await t('clock.every', async () => { let n = 0; const h = $.clock.every(2, () => { n += 1 }); await $.clock.sleep(30); h.cancel(); return n > 1 })
    await t('process.run', async () => (await $.process.run(['echo', 'hi'])).exitCode)
    await t('http.fetch', async () => (await $.http.fetch('https://example.org/')).ok)
    await t('model.complete', async () => (await $.model.complete({ model: 'm', prompt: 'p' })).text)
    await t('ui.resolve', () => typeof $.ui.resolve({}).Box)
    await t('update', () => update($, cell, v => v + 1))
    return { text: JSON.stringify(r) }
  })
}
"""

PROBED = frozenset({
    "tool.call", "tool.check", "prompt.submit", "prompt.compose", "session.start", "session.end", "turn.start", "turn.complete", "skill.start", "skill.end", "plan.start", "command.run", "ui.render",
    "ui.status", "ui.toast", "ui.notice", "ui.log", "ui.open", "ui.close", "ui.panes", "ui.invalidate", "ui.resolve",
    "session.cwd", "session.root", "session.id", "session.surface", "session.surfaces", "session.version", "session.messages", "session.turns", "session.model", "session.usage",
    "tool.list", "fs.ancestors", "clock.after", "clock.every", "env.get", "settings.read", "command.register", "command.list",
    "fs.read", "fs.write", "fs.list", "fs.exists", "fs.stat", "store.get", "store.set", "store.delete", "store.keys", "state.get", "state.set",
    "clock.now", "clock.sleep", "process.run", "http.fetch", "model.complete",
})


def _wait(cond: Callable[[], bool], seconds: float = 5.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def run() -> List[Dict[str, Any]]:
    """Runs the check; one `{name, ok, detail}` per thing tried."""
    results: List[Dict[str, Any]] = []

    def ok(name: str, good: bool, detail: Any = "") -> None:
        results.append({"name": name, "ok": bool(good), "detail": str(detail)[:200]})

    with tempfile.TemporaryDirectory(prefix="tadamoo-selftest-") as tmp:
        root = Path(tmp)
        ws = root / "ws"
        ws.mkdir()
        (ws / "a.txt").write_text("hello", encoding="utf-8")
        (ws / "AGENTS.md").write_text("rules", encoding="utf-8")
        folder = root / "mods" / "selftest"
        (folder / "hooks").mkdir(parents=True)
        (folder / "hooks" / "register.mjs").write_text(textwrap.dedent(MOD).lstrip("\n"), encoding="utf-8")
        events: List[Dict[str, Any]] = []
        bridge = ModBridge(str(ws), "selftest", events.append, build_dir=str(root / "build"))
        tools: List[Any] = []
        bridge.call_tool = lambda name, args: (tools.append((name, args)) or (True, "ran " + name))
        bridge.info = {"messages": lambda: [], "turns": lambda: 1, "model": lambda: "m", "usage": lambda: {}, "tools": lambda: [{"name": "read_file"}]}

        class Model:
            def chat_completion(self, messages, **kw):
                return {"choices": [{"message": {"content": "answer"}}], "usage": {}}
        bridge.model_client = Model()
        try:
            report = bridge.load([{"id": "selftest", "name": "selftest", "version": "1", "dir": str(folder), "entry": str(folder / "hooks" / "register.mjs"), "options": {},
                                   "data": str(root / "data")}])
            ok("the mod loads", report[0]["loaded"], report[0].get("error", ""))
            if not report[0]["loaded"]:
                return results
            bridge.session_start()
            ok("session.start registers a command", bridge.commands == {"selftest": "tries the calls"}, bridge.commands)
            ok("prompt.submit rewrites", bridge.submit("hi")["text"] == "hi!")
            sections = bridge.compose([{"id": "intro", "text": "A", "scope": "shared"}], ["read_file"])
            ok("prompt.compose adds a section", sections[-1] == {"id": "selftest:s", "text": "SELFTEST", "scope": "session"})
            ok("tool.check passes", bridge.tool_check("1", "read_file", {"path": "a.txt"})["decision"] == "allow")
            ok("turn.start and turn.complete are heard", bridge.turn_start("t", "x") is None and bridge.turn_complete("t", "answer", "x") is None)
            ok("skill.start, skill.end and plan.start are heard", bridge.skill_start("s", {}) is None and bridge.skill_end("s", True, "done") is None and bridge.plan_start("p1") is None)
            ok("ui.render draws a pane", _wait(lambda: "pane:self" in bridge.trees), list(bridge.trees))
            got = json.loads(bridge.run_command("selftest", "") or "{}")
            for name in sorted(compat.CALLS - {"ui.open", "ui.render"}):
                if name in got and isinstance(got[name], str) and got[name].startswith("ERR"):
                    ok(f"$.{name}", False, got[name])
                elif name in got:
                    ok(f"$.{name}", True, got[name])
            ok("fs.read gives the file", got.get("fs.read") == "hello")
            ok("clock.after and clock.every fire", got.get("clock.after") is True and got.get("clock.every") is True)
            ok("process.run goes through the gate", ("shell_command", {"command": "echo hi"}) in tools and got.get("process.run") == 0)
            ok("http.fetch goes through the gate", any(t[0] == "browse_url" for t in tools))
            ok("model.complete answers", got.get("model.complete") == "answer")
            ok("update redraws the pane", _wait(lambda: "cell 2" in json.dumps(bridge.trees.get("pane:self", {}))), bridge.trees.get("pane:self"))
            bridge.session_end()
        finally:
            bridge.close()
    return results
