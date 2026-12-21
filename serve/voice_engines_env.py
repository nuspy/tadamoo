"""Creates the Python environments of the heavy voice engines and of the avatar in TaDaMoo's own `voice-engines` folder.

    python -m serve.voice_engines_env status  [--root PATH]
    python -m serve.voice_engines_env plan    [--engine NAME ...] [--root PATH]
    python -m serve.voice_engines_env install [--engine NAME ...] [--root PATH]

Each engine has its own environment because their PyTorch/CUDA stacks do not fit one another (voice/callbridge/engines/catalog.py).
`voice/engines/engines.json` names, for each one, the Python version, the pinned packages (`voice/engines/requirements/`), the code
repositories it needs at the commit that was tested, and a program that finishes it. `plan` only prints; `install` runs it. An environment
that already exists is never touched, rebuilt or deleted. The default folder is `voice-engines` in the user data folder; voice.json
`venvs_dir` overrides it. Several GB per engine come from the internet; nothing is downloaded by `status` or `plan`."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional

HERE = Path(__file__).resolve().parent
ENGINES_DIR = HERE.parent / "voice" / "engines"
MANIFEST = ENGINES_DIR / "engines.json"
REPO_ROOT = HERE.parent


def manifest() -> Dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def default_root() -> Path:
    from serve import userdata, voice_settings
    named = voice_settings._read().get("venvs_dir")
    return Path(named) if isinstance(named, str) and os.path.isabs(named) else Path(userdata.path("voice-engines"))


def python_of(env: Path) -> Path:
    for rel in ("Scripts/python.exe", "bin/python"):
        if (env / rel).is_file():
            return env / rel
    return env / "Scripts" / "python.exe"


def status(root: Path) -> Dict[str, bool]:
    """Engine id -> whether its environment starts from `root`."""
    return {name: python_of(root / name).is_file() for name in manifest()["engines"]}


def _step(engine: str, what: str, argv: List[str], note: str = "") -> Dict:
    return {"engine": engine, "what": what, "argv": argv, "note": note}


def this_platform() -> str:
    return "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux"


def plan(names: List[str], root: Path, base_python: str = "", have_uv: Optional[bool] = None, platform: str = "") -> List[Dict]:
    """The steps that make the environments of `names` (all when empty) under `root`, in order. An engine's `platform` entry for this
    platform (windows, linux, macos) replaces its keys of the same name."""
    data = manifest()
    engines = data["engines"]
    chosen = names or list(engines)
    unknown = [n for n in chosen if n not in engines]
    if unknown:
        raise ValueError(f"unknown engine {', '.join(unknown)}; known: {', '.join(engines)}")
    uv = shutil.which("uv") if have_uv is None else (have_uv and "uv")
    base = base_python or sys.executable
    steps: List[Dict] = []
    for name in chosen:
        spec, env = dict(engines[name]), root / name
        spec.update(spec.get("platform", {}).get(platform or this_platform(), {}))
        if python_of(env).is_file():
            steps.append(_step(name, "exists", [], f"{env} is already there: left as it is"))
            continue
        py = str(python_of(env))
        version = spec["python"]
        if spec.get("overlay"):
            steps.append(_step(name, "environment", [base, "-m", "venv", "--system-site-packages", str(env)],
                               "on top of the voice environment's Python and its packages"))
        elif not base_python and f"{sys.version_info[0]}.{sys.version_info[1]}" == version:        # no launcher needed: this Python is the one it wants
            steps.append(_step(name, "environment", [sys.executable, "-m", "venv", str(env)]))
        elif uv:
            steps.append(_step(name, "environment", [str(uv), "venv", "--python", version, str(env)]))
        elif (platform or this_platform()) == "windows":
            steps.append(_step(name, "environment", ["py", f"-{version}", "-m", "venv", str(env)]))
        else:
            steps.append(_step(name, "environment", [f"python{version}", "-m", "venv", str(env)]))
        index = data["index"].get(spec.get("index", ""), "")
        req = str(ENGINES_DIR / spec["requirements"])
        if uv:
            argv = [str(uv), "pip", "install", "--python", py, "-r", req, "--index-strategy", "unsafe-best-match"]
        else:
            argv = [py, "-m", "pip", "install", "-r", req]
        steps.append(_step(name, "packages", argv + (["--extra-index-url", index] if index else [])))
        for wheel in spec.get("wheels", []):
            have = (root / "wheels" / wheel).is_file()
            note = "" if have else f"{root / 'wheels' / wheel} is not there: build it with tools/windows/qwentts-cpp/build-wheel.ps1"
            steps.append(_step(name, "wheel", [py, "-m", "pip", "install", str(root / "wheels" / wheel)] if have else [], note))
        for repo in spec.get("repos", []):
            target = root / repo["dir"]
            if not target.is_dir():
                steps.append(_step(name, "clone", ["git", "clone", repo["url"], str(target)]))
                steps.append(_step(name, "checkout", ["git", "-C", str(target), "checkout", repo["commit"]]))
                if repo.get("submodules"):
                    steps.append(_step(name, "submodules", ["git", "-C", str(target), "submodule", "update", "--init", "--recursive"]))
            if repo.get("editable"):
                steps.append(_step(name, "editable", [py, "-m", "pip", "install", "-e", str(target), "--no-deps"]))
        if spec.get("then"):
            steps.append(_step(name, "then", [], f"run {spec['then']}"))
    return steps


def install(names: List[str], root: Path, run: Callable[[List[str]], int] = lambda argv: subprocess.call(argv),
            base_python: str = "", have_uv: Optional[bool] = None) -> Dict[str, str]:
    """Runs the steps; an engine whose step fails stops there. Returns engine -> "ok", "exists" or the failed step."""
    root.mkdir(parents=True, exist_ok=True)
    out: Dict[str, str] = {}
    for step in plan(names, root, base_python, have_uv):
        engine = step["engine"]
        if step["what"] == "exists":
            out[engine] = "exists"
            continue
        out.setdefault(engine, "ok")
        if out[engine] != "ok":
            continue
        if step["note"]:
            print(f"[{engine}] {step['note']}")
        if not step["argv"]:
            continue
        print(f"[{engine}] {step['what']}: {' '.join(step['argv'])}")
        code = run(step["argv"])
        if code != 0:
            out[engine] = f"{step['what']} failed (code {code})"
    return out


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="python -m serve.voice_engines_env", description=__doc__.split("\n")[0])
    p.add_argument("action", choices=("status", "plan", "install"))
    p.add_argument("--engine", action="append", default=[], help="an engine id (repeatable); default: all")
    p.add_argument("--root", help="the environments folder")
    args = p.parse_args(argv)
    root = Path(args.root) if args.root else default_root()
    if args.action == "status":
        for name, there in status(root).items():
            print(f"{name:10} {'installed' if there else 'missing'}  {root / name}")
        return 0
    if args.action == "plan":
        for s in plan(args.engine, root):
            print(f"[{s['engine']}] {s['what']}: {' '.join(s['argv']) or s['note']}")
        return 0
    result = install(args.engine, root)
    for name, state in result.items():
        print(f"{name}: {state}")
    return 0 if all(v in ("ok", "exists") for v in result.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
