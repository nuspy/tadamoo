"""Making and changing a mod with the model, from a conversation: `make_mod` writes it, builds it, loads it once to see that it registers, and leaves it off; `turn_on_mod` is the person's
yes for this conversation.

The model that writes a mod asks at the highest thinking level the route offers, as skills and plans are written. The mod is written to the mods folder like any other and is off for
the program until the person turns it on (Connectors > Mods); for the conversation that asked, it is on only after `turn_on_mod`, which the permission of the conversation puts to
the person. What the mod hooks is written in the answer, with what of it does not run here.
"""
from __future__ import annotations

from tadamoo import function_levels
import json
import re
import tempfile
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from tadamoo.mods import compat, transpile
from tadamoo.mods.host import ModHost
from tadamoo.mods.registry import ID, ModError, ModRegistry, read_mod

SYSTEM = """You write mods: small TypeScript modules that change how a coding assistant behaves or looks. Answer with one JSON object and nothing else:
{"name": "kebab-case-name", "description": "one line", "source": "the whole text of hooks/register.ts"}

The module is an ES module that exports `register`:
  import type { Register } from 'claude-code'
  export const register: Register = (on, options) => { on('tool.call', { tool: 'Bash' }, async ($, e, next) => next(e)) }
A hook is ($, e, next): `e` is the event's input, frozen; `next(e)` (or `next({ ...e, x })`) runs what is beneath and resolves to the event's result; returning without `next` answers for itself.
A guard is `on(...).catch(($, e, next) => next.called ? next(e) : { deny: 'why' })`. A matcher is a partial of `e`: a value, a RegExp, a list (any of) or a nested object.
The module has no DOM, no Node, no timers of its own and no network: everything outside it is a call on `$`, spelled noun then method.
These events are raised here: {events}.
These calls on `$` are answered here: {calls}.
`import { atom, read, update } from 'claude-code'` keeps values: `const n = atom({ plugin: 'name', key: 'n' } as const, 0)`; `await read($, n)`; `await update($, n, v => v + 1)`.
Drawing: a hook on `ui.render` with `{ component: 'Pane', requestId: id }` (a pane opened with `$.ui.open({ id, title })`) or `{ component: 'AbovePrompt' }` returns JSX; `const { Box, Text, Button } = $.ui.resolve(e)`.
Tool names in `e.tool` are Claude Code's: `Bash` or `PowerShell`, `Read`, `Write`, `Edit`; other tools keep their own name.
Write only what was asked. Do not use anything that is not in the lists above."""


class MakeError(ValueError):
    pass


def _prompt(request: str, existing: str) -> str:
    return (f"Change this mod as asked.\n\nThe mod's present source:\n```ts\n{existing}\n```\n\nWhat to change:\n{request}" if existing else f"Write a mod that does this:\n{request}")


def _parse(text: str) -> Dict[str, Any]:
    body = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", body, re.S)
    if fenced:
        body = fenced.group(1)
    try:
        data = json.loads(body[body.index("{"): body.rindex("}") + 1])
    except ValueError:
        raise MakeError("the model did not answer with the mod as JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("source"), str) or not data["source"].strip():
        raise MakeError("the answer has no source")
    return data


def write_mod(registry: ModRegistry, name: str, description: str, source: str) -> Path:
    """Writes the three files of a mod into the mods folder (the program's switch for it stays off) and returns its folder."""
    ident = re.sub(r"[^A-Za-z0-9._-]", "-", name).strip("-.")[:64].lower()
    if not ID.match(ident or ""):
        raise MakeError(f"{name!r} cannot be the name of a mod")
    folder = registry.root / ident
    old = (folder / ".claude-plugin" / "plugin.json").is_file()
    (folder / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    (folder / "hooks").mkdir(exist_ok=True)
    manifest = json.loads((folder / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")) if old else {"name": ident, "version": "0.1.0"}
    manifest["description"] = description[:300]
    if old:
        parts = str(manifest.get("version") or "0.1.0").split(".")
        manifest["version"] = ".".join(parts[:-1] + [str(int(parts[-1]) + 1 if parts[-1].isdigit() else 1)])
    (folder / ".claude-plugin" / "plugin.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    (folder / "hooks" / "hooks.json").write_text(json.dumps({"modules": ["./register.ts"]}), encoding="utf-8")
    (folder / "hooks" / "register.ts").write_text(source if source.endswith("\n") else source + "\n", encoding="utf-8")
    if not old:
        registry.set_enabled(ident, False)                                   # a mod the model wrote is off until the person turns it on
    return folder


def check(folder: Path) -> Dict[str, Any]:
    """Builds the mod and loads it once to see that it registers; what its hooks are, and what of it does not run here."""
    mod = read_mod(folder)
    if mod is None:
        raise MakeError("what was written is not a mod")
    with tempfile.TemporaryDirectory(prefix="tadamoo-make-") as tmp:
        host = ModHost(lambda event, payload, plugin="": None, build_dir=tmp)
        try:
            report = host.load([{k: v for k, v in mod.items() if k not in ("config", "description")}])[0]
        finally:
            host.close()
    if not report.get("loaded"):
        raise MakeError("it does not load: " + str(report.get("error"))[:500])
    return {"hooks": [h["pattern"] for h in report.get("hooks") or []], "compat": compat.scan(folder)}


def make_mod(client: Any, registry: ModRegistry, request: str, name: str = "") -> Dict[str, Any]:
    """Has the model write (or change, with `name`) a mod, at the highest thinking level, and checks it. Returns `{name, folder, hooks, compat}`; MakeError says what is wrong."""
    if not isinstance(request, str) or not request.strip():
        raise MakeError("say what the mod should do")
    existing = ""
    if name:
        try:
            current = registry.get(name)
        except ModError:
            raise MakeError(f"there is no mod {name!r} to change") from None
        existing = Path(current["entry"]).read_text(encoding="utf-8")
    system = SYSTEM.replace("{events}", ", ".join(sorted(compat.EVENTS))).replace("{calls}", ", ".join(sorted(compat.CALLS)))
    reply = client.chat_completion(messages=[{"role": "system", "content": system}, {"role": "user", "content": _prompt(request.strip(), existing)}],
                                   extra=function_levels.extra("mod_author"), timeout=900.0)
    text = ((reply.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    data = _parse(text)
    folder = write_mod(registry, name or str(data.get("name") or "new-mod"), str(data.get("description") or request)[:300], data["source"])
    try:
        checked = check(folder)
    except MakeError as exc:
        raise MakeError(f"the mod was written to {folder.name} but {exc}") from None
    return {"name": folder.name, "folder": str(folder), **checked}


def register_mod_tools(registry: Any, client: Any, mods: ModRegistry, set_on: Callable[[str], bool]) -> None:
    """Adds `make_mod` and `turn_on_mod` to the tools of a conversation. `set_on(name)` turns the mod on for this conversation (the server's switch)."""
    from tadamoo.tools.registry import EffectClass

    def make_mod_tool(request: str, name: str = "") -> str:
        try:
            out = make_mod(client, mods, request, name)
        except (MakeError, ModError) as exc:
            return f"The mod was not made: {exc}"
        level = out["compat"]["level"]
        gaps = ", ".join(out["compat"]["missing_events"] + out["compat"]["missing_calls"])
        return (f"Mod {out['name']} written to {out['folder']} and it loads. It hooks: {', '.join(out['hooks']) or 'nothing'}. Here it runs {level}"
                f"{' (not answered here: ' + gaps + ')' if gaps else ''}. It is off. Ask the person with ask_user whether to turn it on for this conversation, and only if they say yes call turn_on_mod.")

    def turn_on_mod_tool(name: str) -> str:
        try:
            mods.get(name)
        except ModError as exc:
            return str(exc)
        return f"The mod {name} is on for this conversation." if set_on(name) else "The mod could not be turned on from here: the person turns it on in Connectors > Mods."

    registry.register(
        "make_mod", "Writes a mod (a small module that changes how this assistant behaves or looks: a pane, a band, a status line, a toast, a slash command, a hook on tool calls or on prompts) from a "
                    "description, with the model at its highest thinking level, builds it and checks that it loads. With `name`, changes that mod. The mod is off until the person says yes.",
        {"type": "object", "properties": {"request": {"type": "string", "description": "What the mod should do, or what to change"}, "name": {"type": "string", "description": "An existing mod to change"}},
         "required": ["request"]}, EffectClass.REVERSIBLE, make_mod_tool)
    registry.register(
        "turn_on_mod", "Turns a mod on for this conversation. Only after the person said yes to turning it on.",
        {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}, EffectClass.IRREVERSIBLE, turn_on_mod_tool)


def server_switch(sid: str) -> Callable[[str], bool]:
    """`set_on` for a process of a conversation: asks the server (with the conversation's own id and token) to turn the mod on for it."""
    import os

    def set_on(name: str) -> bool:
        url, key = os.environ.get("TADAMOO_URL", "").rstrip("/"), os.environ.get("TADAMOO_API_KEY", "")
        if not url:
            return False
        req = urllib.request.Request(f"{url}/api/agent/sessions/{sid}/mods", data=json.dumps({"mods": {name: True}}).encode(), method="POST",
                                     headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})})
        try:
            with urllib.request.urlopen(req, timeout=15):
                return True
        except OSError:
            return False
    return set_on
