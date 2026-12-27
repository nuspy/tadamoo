"""What an engine needs on this PC beyond its download. Nothing is compiled on a person's PC: the one engine with a native program (ZONOS3's server) downloads it ready made.
Only where none is published for the system (Linux today) is the program built, and then the compilers must be there."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Dict, List, Optional

from serve import userdata

# environment -> where its built part is, as a pattern under voice-engines (checked on a finished install)
BUILT = {"zonos3": "zonos3/bin/*"}
NEEDS_BUILD = tuple(BUILT)


def environment_of(engine: str) -> str:
    """The environment an engine of the voice catalog runs in (musetalk -> avatar, zonos3full -> zonos3), or the name itself."""
    from serve import voice_engines_env
    for name, spec in voice_engines_env.manifest()["engines"].items():
        if engine == name or engine in spec.get("serves", []):
            return name
    return engine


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


COMPILER = "a C++ compiler (Visual Studio Build Tools with the C++ workload)" if os.name == "nt" else "a C++ compiler (gcc or clang)"
TOOLS: Dict[str, Callable[[], bool]] = {
    COMPILER: _compiler,
    "CMake": lambda: bool(shutil.which("cmake")),
    "Ninja": lambda: bool(shutil.which("ninja")),
    "Rust (cargo)": _cargo,
}
BUILD_TOOLS = {"zonos3": list(TOOLS)}                           # what building each one takes (names of TOOLS)


def built(engine: str, root: Optional[Path] = None) -> bool:
    """True when the engine has its native part (or needs none here): `root` is the folder of the engines' environments, voice-engines of the user data by default."""
    env = environment_of(engine)
    pattern = BUILT.get(env)
    if not pattern:
        return True
    return any(p.is_file() for p in (root or userdata.path("voice-engines")).glob(pattern))


def missing(engine: str, root: Optional[Path] = None) -> List[str]:
    """The tools this PC lacks to make `engine` run: empty for an engine that needs no build here, or whose native part is already built."""
    env = environment_of(engine)
    if env not in BUILD_TOOLS or built(engine, root) or published(env):
        return []
    return [name for name in BUILD_TOOLS[env] if name in TOOLS and not TOOLS[name]()]


def published(env: str) -> bool:
    """True when the compiled part of `env` is published for this PC's platform and backend: it is downloaded, so no compiler is needed."""
    from serve import hw_profile, native_fetch
    return native_fetch.entry(env, hw_profile.native_backend(hw_profile.detect())) is not None
