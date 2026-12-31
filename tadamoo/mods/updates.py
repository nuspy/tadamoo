"""Keeping up: what changed in the API the mods are written against, and which installed mods have a newer version.

Claude Code's declaration of the mod API changes between versions (names are added). `check_api` reads a copy of it, lists the names this program has not seen before and the ones that went
away, and says how many of all of them are answered here (`compat.py`). `check_mods` asks the repository of each mod installed from one whether its newest commit is the one installed.
`run` does both and keeps the answer in the mods folder; `due` says whether a day has passed, for the clock that checks by itself. Nothing is changed by a check: it only says.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from tadamoo.mods import compat
from tadamoo.mods.registry import ModRegistry
from serve.userdata import write_whole

FILE = ".updates.json"
TYPES = ".cc-types.d.ts"
DAY_S = 24 * 3600
REPO = "https://github.com/anthropics/claude-code.git"
_NAME = re.compile(r"^\s*'([a-z][a-zA-Z]*\.[a-zA-Z.]+)':", re.M)
_VERSION = re.compile(r"Written by Claude Code ([0-9][0-9A-Za-z.\-]*)")


def _git(*args: str, cwd: Optional[Path] = None, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def names_in(text: str) -> List[str]:
    """The names of the events and calls a declaration file lists."""
    return sorted(set(_NAME.findall(text)))


def fetch_types(registry: ModRegistry) -> Optional[Path]:
    """The newest declaration file of Claude Code's mods, from its repository (a shallow clone, only the file kept). None when it cannot be had."""
    with tempfile.TemporaryDirectory(prefix="tadamoo-cc-") as tmp:
        done = _git("clone", "--depth", "1", "--quiet", "--filter=blob:none", "--sparse", REPO, str(Path(tmp) / "r"))
        if done.returncode != 0:
            return None
        repo = Path(tmp) / "r"
        _git("sparse-checkout", "set", "mods/types", cwd=repo)
        source = repo / "mods" / "types" / "claude-code.d.ts"
        if not source.is_file():
            return None
        registry.root.mkdir(parents=True, exist_ok=True)
        target = registry.root / TYPES
        shutil.copyfile(source, target)
        return target


def check_api(registry: ModRegistry, types: Optional[Path] = None, fetch: bool = False) -> Dict[str, Any]:
    """Compares the declaration with what was seen before and with what is answered here."""
    path = types or (Path(os.environ["TADAMOO_CC_TYPES"]) if os.environ.get("TADAMOO_CC_TYPES") else None)
    if path is None and fetch:
        path = fetch_types(registry)
    if path is None and (registry.root / TYPES).is_file():
        path = registry.root / TYPES
    if path is None or not Path(path).is_file():
        return {"checked": False, "why": "no copy of Claude Code's declaration of the mod API is here (it is fetched from its repository when a check runs with the network)"}
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    names = set(names_in(text))
    seen_file = registry.root / ".api-seen.json"
    try:
        seen = set(json.loads(seen_file.read_text(encoding="utf-8")).get("names") or [])
    except (OSError, ValueError):
        seen = set()
    answered = names & (compat.EVENTS | compat.CALLS)
    version = (_VERSION.search(text[:2000]) or [None, ""])[1] if _VERSION.search(text[:2000]) else ""
    out = {"checked": True, "version": version, "names": len(names), "answered": len(answered), "new": sorted(names - seen) if seen else [], "gone": sorted(seen - names) if seen else []}
    registry.root.mkdir(parents=True, exist_ok=True)
    seen_file.write_text(json.dumps({"names": sorted(names), "version": version}), encoding="utf-8")
    return out


def source_of(folder: Path) -> Dict[str, Any]:
    try:
        data = json.loads((folder / ".tadamoo-source.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def check_mods(registry: ModRegistry) -> List[Dict[str, Any]]:
    """The mods installed from a repository, each with whether its repository has moved on."""
    out: List[Dict[str, Any]] = []
    for mod in registry.installed():
        src = source_of(Path(mod["dir"]))
        url = src.get("url")
        if not url or not src.get("commit"):
            continue
        done = _git("ls-remote", url, "HEAD", timeout=60)
        latest = done.stdout.split()[0] if done.returncode == 0 and done.stdout.strip() else ""
        out.append({"id": mod["id"], "name": mod["name"], "source": src.get("source"), "installed": src["commit"][:10], "latest": latest[:10], "update": bool(latest) and latest != src["commit"],
                    **({} if latest else {"why": "the repository did not answer"})})
    return out


def last(registry: ModRegistry) -> Dict[str, Any]:
    try:
        return json.loads((registry.root / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def due(registry: ModRegistry, now: Optional[float] = None) -> bool:
    return (now if now is not None else time.time()) - float(last(registry).get("at") or 0) >= DAY_S


def run(registry: ModRegistry, fetch: bool = True, types: Optional[Path] = None) -> Dict[str, Any]:
    """Looks at both and keeps what it found."""
    result = {"at": time.time(), "api": check_api(registry, types, fetch=fetch), "mods": check_mods(registry)}
    result["pending"] = sum(1 for m in result["mods"] if m.get("update")) + (1 if result["api"].get("new") else 0)
    registry.root.mkdir(parents=True, exist_ok=True)
    write_whole(registry.root / FILE, json.dumps(result, ensure_ascii=False, indent=1))
    return result
