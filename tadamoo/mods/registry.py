"""The mods installed on this PC and which are on where.

A mod is a folder of the mods folder with `.claude-plugin/plugin.json` and `hooks/hooks.json` (`{"modules": ["./register.ts"]}`), as in Claude Code. The person turns a mod on or off for
the whole program (`state.json`, a mod installed is on), and then for a conversation, a plan or a skill, each of which keeps only what differs: a key absent follows the level
above, `true` or `false` is its own. `specs` works out the mods a component has on, in the order they were installed, as the host takes them.
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

STATE = "state.json"
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class ModError(ValueError):
    pass


def _json(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_mod(folder: Path) -> Optional[Dict[str, Any]]:
    """The facts of the mod in `folder`, or None when it is not one (a manifest and a hooks module are needed)."""
    manifest = _json(folder / ".claude-plugin" / "plugin.json")
    hooks = _json(folder / "hooks" / "hooks.json")
    modules = hooks.get("modules")
    if not manifest.get("name") or not isinstance(modules, list) or not modules or not isinstance(modules[0], str):
        return None
    entry = (folder / "hooks" / modules[0]).resolve()
    inside = str(entry).lower().startswith(str(folder.resolve()).lower())
    if not inside or not entry.is_file():
        return None
    options = {}
    for key, spec in (manifest.get("userConfig") or {}).items() if isinstance(manifest.get("userConfig"), dict) else []:
        if isinstance(spec, dict) and "default" in spec:
            options[key] = spec["default"]
    return {"id": folder.name, "name": str(manifest["name"]), "version": str(manifest.get("version") or "0"), "description": str(manifest.get("description") or ""),
            "dir": str(folder.resolve()), "entry": str(entry), "options": options, "config": manifest.get("userConfig") if isinstance(manifest.get("userConfig"), dict) else {}}


class ModRegistry:
    def __init__(self, root: "str | Path") -> None:
        self.root = Path(root)
        self._lock = threading.Lock()

    # -- what is installed ----------------------------------------------------------------------------------------------------------

    def installed(self) -> List[Dict[str, Any]]:
        if not self.root.is_dir():
            return []
        found = []
        for folder in sorted((p for p in self.root.iterdir() if p.is_dir() and ID.match(p.name)), key=lambda p: p.stat().st_mtime):
            mod = read_mod(folder)
            if mod is not None:
                found.append(mod)
        return found

    def get(self, ident: str) -> Dict[str, Any]:
        for mod in self.installed():
            if mod["id"] == ident:
                return mod
        raise ModError(f"there is no mod {ident!r}")

    # -- on and off -----------------------------------------------------------------------------------------------------------------

    def _state(self) -> Dict[str, bool]:
        raw = _json(self.root / STATE).get("enabled")
        return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, bool)} if isinstance(raw, dict) else {}

    def enabled(self, ident: str) -> bool:
        return self._state().get(ident, True)

    def set_enabled(self, ident: str, on: Any) -> Dict[str, Any]:
        if not isinstance(on, bool):
            raise ModError("enabled: true or false")
        mod = self.get(ident)
        with self._lock:
            state = self._state()
            state[ident] = on
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = self.root / (STATE + ".tmp")
            tmp.write_text(json.dumps({"enabled": state}, indent=1), encoding="utf-8")
            os.replace(tmp, self.root / STATE)
        return {**mod, "enabled": on}

    def forget(self, ident: str) -> None:
        """Drops what the program remembers of a mod that is gone."""
        with self._lock:
            state = self._state()
            if state.pop(ident, None) is not None:
                tmp = self.root / (STATE + ".tmp")
                tmp.write_text(json.dumps({"enabled": state}, indent=1), encoding="utf-8")
                os.replace(tmp, self.root / STATE)

    def listing(self) -> List[Dict[str, Any]]:
        state = self._state()
        return [{**{k: v for k, v in m.items() if k != "entry"}, "enabled": state.get(m["id"], True)} for m in self.installed()]

    # -- what a component has on ----------------------------------------------------------------------------------------------------

    def specs(self, levels: Iterable[Optional[Dict[str, Any]]] = ()) -> List[Dict[str, Any]]:
        """The mods a component has on, as the host takes them: the program's on/off, then each level's own (plan, conversation, skill), the last one winning."""
        wanted = dict(self._state())
        for level in levels:
            for key, value in (level or {}).items():
                if isinstance(value, bool):
                    wanted[key] = value
        return [{**{k: v for k, v in m.items() if k != "config" and k != "description"}, "data": str(self.root / ".data" / m["id"])}
                for m in self.installed() if wanted.get(m["id"], True)]
