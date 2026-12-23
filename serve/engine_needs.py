"""What an engine needs on this PC beyond its download. An engine that is built from source on the PC (ZONOS3's native server) needs compilers; one whose
program is already built needs nothing."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Dict, List

from serve import userdata

# engine -> the folder of voice-engines that holds its built program
BUILT = {"zonos3": "zonos3/bin"}
NEEDS_BUILD = ("zonos3",)


def _kind(engine: str) -> str:
    """The family of engines that share one build: the light and the complete ZONOS3 are the same program."""
    return "zonos3" if engine.startswith("zonos3") else engine


def _visual_studio() -> bool:
    vswhere = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if not vswhere.is_file():
        return False
    try:
        out = subprocess.run([str(vswhere), "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                             capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(out)


def _cargo() -> bool:
    return bool(shutil.which("cargo")) or (Path.home() / ".cargo" / "bin" / ("cargo.exe" if os.name == "nt" else "cargo")).is_file()


def _compiler() -> bool:
    return _visual_studio() if os.name == "nt" else bool(shutil.which("cc") or shutil.which("gcc") or shutil.which("clang"))


TOOLS: Dict[str, Callable[[], bool]] = {
    "a C++ compiler (Visual Studio Build Tools with the C++ workload)" if os.name == "nt" else "a C++ compiler (gcc or clang)": _compiler,
    "CMake": lambda: bool(shutil.which("cmake")),
    "Ninja": lambda: bool(shutil.which("ninja")),
    "Rust (cargo)": _cargo,
}


def built(engine: str, root: Path | None = None) -> bool:
    """True when the engine has its native program (or needs none): `root` is the folder of the engines' environments, voice-engines of the user data by default."""
    folder = BUILT.get(_kind(engine))
    if not folder:
        return True
    where = (root or userdata.path("voice-engines")) / folder
    return where.is_dir() and any(p.is_file() for p in where.iterdir())


def missing(engine: str) -> List[str]:
    """The tools this PC lacks to make `engine` run: empty for an engine that needs no build here, or whose program is already built."""
    if _kind(engine) not in NEEDS_BUILD or built(engine):
        return []
    return [name for name, have in TOOLS.items() if not have()]
