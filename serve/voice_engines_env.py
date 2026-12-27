"""Creates the Python environments of the heavy voice engines and of the avatar in TaDaMoo's own `voice-engines` folder.

    python -m serve.voice_engines_env status  [--root PATH]
    python -m serve.voice_engines_env plan    [--engine NAME ...] [--root PATH]
    python -m serve.voice_engines_env install [--engine NAME ...] [--root PATH]

Each engine has its own environment because their PyTorch/CUDA stacks do not fit one another (voice/callbridge/engines/catalog.py).
What an environment downloads depends on the card of this PC (serve/hw_profile.py): with an NVIDIA card PyTorch comes with CUDA, on any other PC the CPU
build and none of the CUDA-only packages. Nothing is compiled on the PC: every package is a ready one, and ZONOS3's
native server is downloaded for the backend of the card (CUDA, Vulkan on an AMD one, or the CPU). Only where none is published (Linux) is it built, when the tools are there.
`voice/engines/engines.json` names, for each one, the Python version, the pinned packages (`voice/engines/requirements/`), the code
repositories it needs at the commit that was tested, and a program that finishes it. `plan` only prints; `install` runs it. An environment
that already exists is never rebuilt or deleted; only a package its engines have come to need is added. The default folder is `voice-engines` in the user data folder; voice.json
`venvs_dir` overrides it. Several GB per engine come from the internet; nothing is downloaded by `status` or `plan`."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional

from serve import engine_needs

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


def complete(name: str, root: Path) -> bool:
    """False for an environment made by an older TaDaMoo that lacks a package its engines now need (`has` in the manifest): the missing packages are added to it."""
    want = manifest()["engines"][name].get("has")
    env = root / name
    return not want or (env / "Lib" / "site-packages" / want).is_dir() or any(env.glob(f"lib/python*/site-packages/{want}"))


def status(root: Path) -> Dict[str, bool]:
    """Engine id -> whether its environment starts from `root`."""
    return {name: python_of(root / name).is_file() for name in manifest()["engines"]}


def _step(engine: str, what: str, argv: List[str], note: str = "") -> Dict:
    return {"engine": engine, "what": what, "argv": argv, "note": note}


_PROFILE: List[str] = []


def current_profile() -> str:
    """The card of this PC (serve/hw_profile.py), read once per run of the server: the adapters do not change while it runs."""
    if not _PROFILE:
        from serve import hw_profile
        _PROFILE.append(hw_profile.detect())
    return _PROFILE[0]


def find_uv() -> Optional[str]:
    """uv, on the PATH or beside the Python that runs this server (the server's environment carries it): it makes an environment for a Python version
    this PC does not have, downloading that Python by itself."""
    found = shutil.which("uv")
    if found:
        return found
    for rel in ("uv.exe", "uv"):
        beside = Path(sys.executable).parent / rel
        if beside.is_file():
            return str(beside)
    return None


# Packages that only make sense with CUDA: left out of an environment made for a PC without an NVIDIA card.
_CUDA_ONLY = re.compile(r"^(nvidia-|triton|flash-linear-attention)", re.I)
_TORCH_CUDA = re.compile(r"^(torch|torchaudio|torchvision)==([0-9.]+)\+cu[0-9]+", re.I)


def cpu_requirements(text: str) -> str:
    """The requirements of an engine for a PC without CUDA: PyTorch, torchaudio and torchvision as their CPU build (`+cpu`), and no package that only works with CUDA."""
    out: List[str] = []
    for line in text.splitlines():
        body = line.strip()
        if _CUDA_ONLY.match(body):
            out.append(f"# not on this PC (CUDA only): {body}")
            continue
        out.append(_TORCH_CUDA.sub(lambda m: f"{m.group(1)}=={m.group(2)}+cpu", body) if _TORCH_CUDA.match(body) else line)
    return "\n".join(out) + "\n"


FFMPEG = ("import imageio_ffmpeg, os, shutil, sys; shutil.copy2(imageio_ffmpeg.get_ffmpeg_exe(), "
          "os.path.join(os.path.dirname(sys.executable), 'ffmpeg.exe' if os.name == 'nt' else 'ffmpeg'))")

LOCAL_TAGS = {"cuda": "cu13win", "vulkan": "vulkanwin", "cpu": "cpuwin"}


def wheel_for(wheel: str, profile: str) -> str:
    """The name of an engine's native wheel for the backend of this profile: the manifest names the CUDA one (`+cu13win`), the others differ in the local tag."""
    from serve import hw_profile
    return wheel.replace(LOCAL_TAGS["cuda"], LOCAL_TAGS[hw_profile.native_backend(profile)])


def requirements_file(name: str, profile: str) -> str:
    """The text of the requirements an engine is installed from on a PC of this profile."""
    spec = manifest()["engines"][name]
    spec = {**spec, **spec.get("platform", {}).get(this_platform(), {})}
    text = (ENGINES_DIR / spec["requirements"]).read_text(encoding="utf-8")
    from serve import hw_profile
    return text if hw_profile.cuda(profile) else cpu_requirements(text)


def size_gb(name: str, profile: str) -> Optional[float]:
    """The download of an engine's environment for this profile, in GB: the manifest's `size_gb_cpu` where there is no CUDA to download (never the CUDA size)."""
    from serve import hw_profile
    spec = manifest()["engines"][name]
    return spec.get("size_gb") if hw_profile.cuda(profile) else spec.get("size_gb_cpu")


def _then_note(name: str, spec: Dict, profile: str) -> str:
    from serve import hw_profile
    backend = hw_profile.native_backend(profile)
    return f"run {spec['then']}" + (f" -Backend {backend}" if spec.get("then_backend") else "")


def _then_argv(name: str, spec: Dict, root: Path, profile: str, platform: str) -> List[str]:
    """The command of an engine's last step: ZONOS3's native build runs by itself on Windows when this PC has the tools; the others are told, as before."""
    from serve import hw_profile
    from serve import native_fetch
    backend = hw_profile.native_backend(profile)
    if native_fetch.entry(name, backend, platform or this_platform()):             # a compiled part is published for this PC: it is downloaded, nothing is built
        return [sys.executable, "-m", "serve.native_fetch", name, backend, str(root / name / "bin")]
    if name != "zonos3" or (platform or this_platform()) != "windows" or engine_needs.missing(name, root):
        return []
    return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(Path(__file__).resolve().parent.parent / spec["then"]), "-Venvs", str(root),
            "-Backend", hw_profile.native_backend(profile)]


def this_platform() -> str:
    return "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux"


def plan(names: List[str], root: Path, base_python: str = "", have_uv: Optional[bool] = None, platform: str = "", profile: str = "") -> List[Dict]:
    """The steps that make the environments of `names` (all when empty) under `root`, in order. An engine's `platform` entry for this
    platform (windows, linux, macos) replaces its keys of the same name. `profile` is the card of this PC (serve/hw_profile.py; detected when empty)."""
    from serve import hw_profile
    profile = profile or current_profile()
    gpu = hw_profile.cuda(profile)
    data = manifest()
    engines = data["engines"]
    chosen = names or list(engines)
    unknown = [n for n in chosen if n not in engines]
    if unknown:
        raise ValueError(f"unknown engine {', '.join(unknown)}; known: {', '.join(engines)}")
    uv = find_uv() if have_uv is None else (have_uv and "uv")
    steps: List[Dict] = []
    for name in chosen:
        spec, env = dict(engines[name]), root / name
        spec.update(spec.get("platform", {}).get(platform or this_platform(), {}))
        py = str(python_of(env))
        there = python_of(env).is_file()
        if there and complete(name, root):
            if not spec.get("then") or engine_needs.built(name, root):
                steps.append(_step(name, "exists", [], f"{env} is already there: left as it is"))
                continue
            steps.append(_step(name, "then", _then_argv(name, spec, root, profile, platform), _then_note(name, spec, profile)))   # only its native program is missing
            continue
        version = spec["python"]
        if there:
            pass
        elif not base_python and f"{sys.version_info[0]}.{sys.version_info[1]}" == version:        # no launcher needed: this Python is the one it wants
            steps.append(_step(name, "environment", [sys.executable, "-m", "venv", str(env)]))
        elif uv:
            steps.append(_step(name, "environment", [str(uv), "venv", "--python", version, str(env)]))
        elif (platform or this_platform()) == "windows":
            steps.append(_step(name, "environment", ["py", f"-{version}", "-m", "venv", str(env)]))
        else:
            steps.append(_step(name, "environment", [f"python{version}", "-m", "venv", str(env)]))
        if gpu:
            index = data["index"].get(spec.get("index", ""), "")
        else:                                                        # the CPU build of PyTorch comes from its own index, only for an engine that pins a CUDA one
            index = data["index"]["cpu"] if "+cu" in (ENGINES_DIR / spec["requirements"]).read_text(encoding="utf-8") else ""
        req = str(ENGINES_DIR / spec["requirements"])
        if not gpu:                                                  # the same requirements without CUDA: written first, installed from
            req = str(root / f"{name}.requirements-{profile}.txt")
            steps.append(_step(name, "requirements", [sys.executable, "-m", "serve.voice_engines_env", "requirements", name, profile, req],
                               f"the requirements of {name} for a PC with {profile}: PyTorch on the CPU, no CUDA packages"))
        if uv:
            argv = [str(uv), "pip", "install", "--python", py, "-r", req, "--index-strategy", "unsafe-best-match", "--compile-bytecode"]
        else:
            argv = [py, "-m", "pip", "install", "-r", req]
        steps.append(_step(name, "packages", argv + (["--extra-index-url", index] if index else [])))
        if spec.get("ffmpeg"):                                       # the scripts call ffmpeg by name: the one imageio-ffmpeg brings gets that name beside the Python
            steps.append(_step(name, "ffmpeg", [py, "-c", FFMPEG]))
        if spec.get("check"):                                        # the first import, here: it is the slow one (bytecode, the antivirus), so the engine's first start is not
            steps.append(_step(name, "check", [py, "-c", spec["check"]], f"the first import of {name}: {spec['check']}"))
        backend = hw_profile.native_backend(profile)
        for wheel in spec.get("wheels", []):
            wheel = wheel_for(wheel, profile)
            have = (root / "wheels" / wheel).is_file()
            if have:                                                 # an optional speed-up (the quantized Qwen3-TTS runtime): the engine works without it
                steps.append(_step(name, "wheel", [py, "-m", "pip", "install", str(root / "wheels" / wheel)]))
        from serve import native_fetch
        prebuilt = bool(spec.get("then")) and native_fetch.entry(name, backend, platform or this_platform()) is not None
        for repo in spec.get("repos", []):
            target = root / repo["dir"]
            if prebuilt and not repo.get("editable"):                       # the source was only for building: the compiled part is downloaded
                continue
            if not target.is_dir():
                steps.append(_step(name, "clone", ["git", "clone", repo["url"], str(target)]))
                steps.append(_step(name, "checkout", ["git", "-C", str(target), "checkout", repo["commit"]]))
                if repo.get("submodules"):
                    steps.append(_step(name, "submodules", ["git", "-C", str(target), "submodule", "update", "--init", "--recursive"]))
            if repo.get("editable"):
                steps.append(_step(name, "editable", [py, "-m", "pip", "install", "-e", str(target), "--no-deps"]))
        if spec.get("then"):
            steps.append(_step(name, "then", _then_argv(name, spec, root, profile, platform), _then_note(name, spec, profile)))
    return steps


def install(names: List[str], root: Path, run: Callable[[List[str]], int] = lambda argv: subprocess.call(argv),
            base_python: str = "", have_uv: Optional[bool] = None, profile: str = "") -> Dict[str, str]:
    """Runs the steps; an engine whose step fails stops there. Returns engine -> "ok", "exists" or the failed step."""
    root.mkdir(parents=True, exist_ok=True)
    out: Dict[str, str] = {}
    for step in plan(names, root, base_python, have_uv, profile=profile):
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
    p.add_argument("action", choices=("status", "plan", "install", "requirements"))
    p.add_argument("--engine", action="append", default=[], help="an engine id (repeatable); default: all")
    p.add_argument("--root", help="the environments folder")
    p.add_argument("rest", nargs="*", help="requirements: ENGINE PROFILE OUTFILE")
    args = p.parse_args(argv)
    if args.action == "requirements":
        if len(args.rest) != 3:
            p.error("requirements takes ENGINE PROFILE OUTFILE")
        engine, profile, out = args.rest
        Path(out).write_text(requirements_file(engine, profile), encoding="utf-8")
        return 0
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
