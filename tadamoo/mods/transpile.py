"""Builds a mod's hooks module into one JavaScript file before the host reads it (esbuild, kept in `addons/esbuild`).

The host runs without the right to start a process, so this side does it: the module and every file of the mod it imports (TypeScript, JSX, `./x.js` for `x.ts`,
files that import each other) are bundled into one ES module in a folder of its own, and the host loads that. JSX compiles against the globals `h` and `Fragment`, as the
mods are written; `claude-code` stays an import that is empty at run time. Without esbuild the host still reads plain `.js` and strips the types of `.ts` files itself,
and refuses the JSX ones.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]


class TranspileError(RuntimeError):
    pass


def esbuild_path() -> Optional[str]:
    for name in ("esbuild.exe", "esbuild"):
        found = ROOT / "addons" / "esbuild" / name
        if found.is_file():
            return str(found)
    return None


def build(entry: "str | Path", out_dir: "str | Path", folder: "str | Path | None" = None) -> Optional[str]:
    """The bundle of the module `entry` in `out_dir`, or None when there is no esbuild. TranspileError says what esbuild refused, or which file outside the mod's
    `folder` (its own, by default) the module imports: a mod is made of its own files."""
    exe = esbuild_path()
    if exe is None:
        return None
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / (Path(entry).stem + ".bundle.mjs")
    args = [exe, str(entry), "--bundle", "--format=esm", "--target=es2022", "--platform=neutral", "--jsx=transform", "--jsx-factory=h", "--jsx-fragment=Fragment",
            "--external:claude-code", "--external:claude-code/*", f"--outfile={out}", f"--metafile={out}.json", "--log-level=error", "--sourcemap=inline"]
    done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=120)
    if done.returncode != 0:
        raise TranspileError((done.stderr or done.stdout or "esbuild failed").strip()[:600])
    home = Path(folder or Path(entry).parent.parent).resolve()
    try:
        used = list(json.loads(Path(f"{out}.json").read_text(encoding="utf-8")).get("inputs") or {})
    except (OSError, ValueError):
        used = []
    for name in used:
        target = (Path(name) if Path(name).is_absolute() else Path.cwd() / name).resolve()
        if home != target and home not in target.parents:
            raise TranspileError(f"{name} is outside the mod's folder")
    return str(out)
