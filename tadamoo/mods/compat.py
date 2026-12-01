"""How much of a mod this program runs: the events it hooks and the calls it makes on `$`, against what is implemented.

A mod is read, not run: the names in `on('...')` and in `$.noun.method(` are taken from its source, and each is compared with what the bridge answers. A mod whose names are all
answered is `full`; one that has some that are not is `partial` and says which; one that hooks nothing this program raises is `none`. What is implemented is written here, in one place,
and a test of the bridge keeps it true. The names are those of the API the mods are written against.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List

# events of the conversation raised by the bridge
EVENTS = frozenset({
    "tool.call", "tool.check", "prompt.submit", "prompt.compose", "session.start", "session.end", "turn.start", "turn.complete", "skill.start", "skill.end", "plan.start", "command.run", "ui.render",
})
# the calls on `$` that are answered (each one is also an event a mod may hook)
CALLS = frozenset({
    "ui.status", "ui.toast", "ui.notice", "ui.log", "ui.open", "ui.close", "ui.panes", "ui.invalidate", "ui.resolve",
    "session.cwd", "session.root", "session.id", "session.surface", "session.surfaces", "session.version", "session.messages", "session.turns", "session.model", "session.usage",
    "tool.list", "fs.ancestors", "clock.after", "clock.every",
    "env.get", "settings.read", "command.register", "command.list",
    "fs.read", "fs.write", "fs.list", "fs.exists", "fs.stat",
    "store.get", "store.set", "store.delete", "store.keys", "state.get", "state.set",
    "clock.now", "clock.sleep", "process.run", "http.fetch", "model.complete",
})
RUNTIME = frozenset({"atom", "derive", "memberOf", "read", "update", "tier"})            # what `import { ... } from 'claude-code'` has at run time
SKIP = {"node_modules", ".claude-plugin", "types", "dist"}
SUFFIXES = (".ts", ".tsx", ".js", ".mjs", ".mts", ".jsx", ".cjs", ".cts")

_ON = re.compile(r"""\bon\(\s*(['"`])([A-Za-z0-9_.*!:-]+)\1""")
_CALL = re.compile(r"\$\.([a-z][A-Za-z]*)\.([a-z][A-Za-z]*)\b")


def _sources(folder: Path) -> List[Path]:
    out: List[Path] = []
    for path in folder.rglob("*"):
        if path.is_file() and path.suffix in SUFFIXES and not path.name.endswith(".d.ts") and ".test." not in path.name \
                and not any(part in SKIP for part in path.relative_to(folder).parts):
            out.append(path)
    return out


def _event_ok(name: str) -> bool:
    return name in EVENTS or name in CALLS


def scan(folder: "str | Path") -> Dict[str, Any]:
    """`{events, calls, missing_events, missing_calls, level}` for the mod in `folder`."""
    folder = Path(folder)
    events, calls = set(), set()
    for path in _sources(folder):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        events.update(m.group(2) for m in _ON.finditer(text))
        calls.update(f"{m.group(1)}.{m.group(2)}" for m in _CALL.finditer(text))
    wildcard = {e for e in events if "*" in e or e.startswith("!")}
    missing_events = sorted(e for e in events - wildcard if not _event_ok(e))
    missing_calls = sorted(c for c in calls if c not in CALLS)
    partial = bool(missing_events or missing_calls or any(e.startswith("classic") for e in wildcard))
    served = sorted(e for e in events - wildcard if _event_ok(e))
    level = "partial" if partial else "full" if (served or calls) else "none"
    if partial and not served and not (calls & CALLS):
        level = "none"
    return {"events": sorted(events), "calls": sorted(calls), "missing_events": missing_events, "missing_calls": missing_calls, "level": level}
