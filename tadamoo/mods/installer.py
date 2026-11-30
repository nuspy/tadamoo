"""Getting a mod onto this PC and off it, from a folder or a GitHub repository, as Claude Code's marketplaces describe them.

A source is a folder, `owner/repo` or a git address. It is a mod (`.claude-plugin/plugin.json` and `hooks/hooks.json` with `modules`), or a marketplace
(`.claude-plugin/marketplace.json` listing plugins by a path inside the repository): only the entries that are mods are offered. Installing copies the mod to the mods folder
under its own name, replacing an earlier copy of it (an update; its data stays). Pressing install is the person's decision to have the mod here: what it may do is the program's, as for any mod.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from tadamoo.mods import compat
from tadamoo.mods.registry import ID, ModError, ModRegistry, read_mod

GITHUB = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}$")
IGNORE = shutil.ignore_patterns(".git", "node_modules", "__pycache__")


def _json(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _origin(source: str, folder: Path) -> Dict[str, Any]:
    """Where a mod came from: the address and the commit, when it came from a repository."""
    text = (source or "").strip()
    url = f"https://github.com/{text}.git" if GITHUB.match(text) and not Path(text).is_dir() else text if text.startswith(("https://", "git@")) or (text.endswith(".git") and not Path(text).is_dir()) else ""
    commit = ""
    if url:
        done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=folder, capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        commit = done.stdout.strip() if done.returncode == 0 else ""
    return {"source": text, **({"url": url, "commit": commit} if url and commit else {})}


def fetch(source: str, into: Path) -> Path:
    """The folder `source` names, on this PC: a folder as it is, a repository cloned (shallow) into `into`."""
    text = (source or "").strip()
    if not text:
        raise ModError("name a folder or a GitHub repository (owner/repo)")
    folder = Path(text)
    if folder.is_dir():
        return folder.resolve()
    url = f"https://github.com/{text}.git" if GITHUB.match(text) else text if text.startswith(("https://", "git@")) or text.endswith(".git") else ""
    if not url:
        raise ModError(f"{text!r} is neither a folder nor owner/repo nor a git address")
    target = into / "repo"
    done = subprocess.run(["git", "clone", "--depth", "1", "--quiet", url, str(target)], capture_output=True, text=True, timeout=300,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode != 0:
        raise ModError("git could not fetch it: " + (done.stderr or done.stdout or "no reason given").strip()[:300])
    return target


def candidates(folder: Path) -> List[Dict[str, Any]]:
    """The mods in a source: the folder itself when it is one, else the entries of its marketplace that are."""
    own = read_mod(folder)
    if own is not None:
        return [{"name": own["name"], "description": own["description"], "version": own["version"], "path": folder}]
    out: List[Dict[str, Any]] = []
    for entry in (_json(folder / ".claude-plugin" / "marketplace.json").get("plugins") or []):
        if not isinstance(entry, dict) or not isinstance(entry.get("source"), str):
            continue
        path = (folder / entry["source"]).resolve()
        if folder.resolve() not in path.parents and path != folder.resolve():
            continue
        mod = read_mod(path) if path.is_dir() else None
        if mod is not None:
            out.append({"name": mod["name"], "description": str(entry.get("description") or mod["description"]), "version": mod["version"], "path": path})
    return out


def search(source: str, query: str = "") -> List[Dict[str, Any]]:
    """The mods a source offers, each with how much of it runs here."""
    with tempfile.TemporaryDirectory(prefix="tadamoo-mods-") as tmp:
        found = candidates(fetch(source, Path(tmp)))
        needle = (query or "").strip().lower()
        return [{"name": c["name"], "description": c["description"], "version": c["version"], "compat": compat.scan(c["path"])}
                for c in found if not needle or needle in c["name"].lower() or needle in c["description"].lower()]


def install(registry: ModRegistry, source: str, name: str = "") -> Dict[str, Any]:
    """Installs a mod from a source into the registry's folder (an earlier copy of the same name is replaced); returns its facts and its compatibility."""
    with tempfile.TemporaryDirectory(prefix="tadamoo-mods-") as tmp:
        found = candidates(fetch(source, Path(tmp)))
        if not found:
            raise ModError("there is no mod there: a mod has .claude-plugin/plugin.json and hooks/hooks.json with a module")
        if name:
            found = [c for c in found if c["name"] == name]
            if not found:
                raise ModError(f"there is no mod named {name!r} there")
        elif len(found) > 1:
            raise ModError("it offers several mods, name one: " + ", ".join(c["name"] for c in found))
        chosen = found[0]
        origin = _origin(source, Path(tmp) / "repo") if (Path(tmp) / "repo").is_dir() else {"source": (source or "").strip()}         # a repository is told by its commit
        ident = re.sub(r"[^A-Za-z0-9._-]", "-", str(chosen["name"])).strip("-.")[:64]
        if not ID.match(ident or ""):
            raise ModError("the mod's name cannot be a folder name here")
        registry.root.mkdir(parents=True, exist_ok=True)
        target = registry.root / ident
        staging = registry.root / f".{ident}.new"
        shutil.rmtree(staging, ignore_errors=True)
        shutil.copytree(chosen["path"], staging, ignore=IGNORE)
        if read_mod(staging) is None:
            shutil.rmtree(staging, ignore_errors=True)
            raise ModError("the copy is not a mod")
        shutil.rmtree(target, ignore_errors=True)
        staging.rename(target)
        (target / ".tadamoo-source.json").write_text(json.dumps({**origin, "name": chosen["name"]}), encoding="utf-8")
    mod = registry.get(ident)
    return {"mod": {k: v for k, v in mod.items() if k != "entry"}, "compat": compat.scan(target)}


def remove(registry: ModRegistry, ident: str, purge: bool = False) -> Dict[str, Any]:
    registry.get(ident)
    shutil.rmtree(registry.root / ident, ignore_errors=True)
    registry.forget(ident)
    if purge:
        shutil.rmtree(registry.root / ".data" / ident, ignore_errors=True)
    return {"removed": ident}
