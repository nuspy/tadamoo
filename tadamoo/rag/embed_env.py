"""The Python environment for the knowledge archives' embeddings and Docling (embed_client.py, ingest/docling_worker.py): a separate virtual environment with
torch, transformers and docling. `uv`, which TaDaMoo carries, makes it and fetches the Python it needs; without uv it is built from a Python already on this PC. Set up on request (Settings > Knowledge, "Install the embeddings environment"),
never forced on every install: torch alone is a few GB, and someone who does not use the knowledge archives' semantic search does not need it.

Pinned: torch 2.9.1+cu130, from PyTorch's own index for CUDA 13 (download.pytorch.org/whl/cu130) — the build already measured and used on this GPU for other
work (docs/media/speed.md), checked live against the real index before it was pinned here. A PC with no NVIDIA card gets the same version as the CPU build
(2.9.1+cpu, from download.pytorch.org/whl/cpu): no CUDA library is downloaded where it cannot be used. transformers and docling are not pinned: pure-Python packages
with no CUDA build of their own, and embed_worker.py already tolerates more than one transformers version."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

MIN_MINOR, MAX_MINOR = 10, 14             # torch 2.9.1+cu130 has Windows wheels for cp310 through cp314
TORCH = "torch==2.9.1+cu130"
TORCH_INDEX = "https://download.pytorch.org/whl/cu130"
TORCH_CPU = "torch==2.9.1+cpu"
TORCH_CPU_INDEX = "https://download.pytorch.org/whl/cpu"


def torch_pin(device: str = "") -> tuple[str, str]:
    """The PyTorch to install and the index it comes from: the `device` the person chose (`gpu` or `cpu`), else by the card of this PC (serve/hw_profile.py)."""
    from serve import hw_profile
    return (TORCH, TORCH_INDEX) if device == "gpu" or (not device and hw_profile.cuda(hw_profile.detect())) else (TORCH_CPU, TORCH_CPU_INDEX)
PACKAGES = ("transformers", "docling")
PROBE_S = 20.0
UV_PYTHON = "3.12"
INSTALL_S = 3600.0                        # torch alone is a few GB: a slow connection needs real time


class EmbedEnvError(RuntimeError):
    pass


def _run(argv: List[str], timeout: float, env: Optional[Dict[str, str]] = None) -> subprocess.CompletedProcess:
    import os
    kwargs: Dict[str, Any] = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace", "stdin": subprocess.DEVNULL, "timeout": timeout}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.run(argv, env={**os.environ, **(env or {})}, **kwargs)


def _candidate_pythons() -> List[str]:
    """Every Python this PC's launcher (or PATH, elsewhere) knows of, newest first; version filtering happens in `find_python`."""
    if sys.platform == "win32":
        try:
            out = _run(["py", "-0p"], 15.0).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        return [m.group(1) for m in re.finditer(r"(\S.*?python(?:w)?\.exe)\s*$", out, re.M) if Path(m.group(1)).is_file()]
    found = [shutil.which(f"python3.{m}") for m in range(MAX_MINOR, MIN_MINOR - 1, -1)]
    return [f for f in found if f]


def find_python(candidates: Optional[List[str]] = None) -> str:
    """A Python 3.10-3.14 already on this PC, newest first; "" when there is none. Only for a copy of TaDaMoo without uv."""
    for exe in candidates if candidates is not None else _candidate_pythons():
        try:
            out = _run([exe, "-c", "import sys; print(sys.version_info[0], sys.version_info[1])"], PROBE_S).stdout.split()
        except (OSError, subprocess.SubprocessError, ValueError):
            continue
        if len(out) == 2 and out[0] == "3" and MIN_MINOR <= int(out[1]) <= MAX_MINOR:
            return exe
    return ""


def python_in(root: Path) -> Optional[Path]:
    """The interpreter of the virtual environment at `root` (Windows or POSIX layout), or None."""
    for rel in ("Scripts/python.exe", "bin/python"):
        if (Path(root) / rel).is_file():
            return Path(root) / rel
    return None


class Runtime:
    """One venv, under `base`, with torch (CUDA 13), transformers and docling installed; built from a Python already on this PC."""

    def __init__(self, base: Path, runner: Callable[..., Any] = _run) -> None:
        self.base = Path(base)
        self.venv = self.base / "venv"
        self._run = runner

    def _venv_python(self) -> Optional[Path]:
        return python_in(self.venv)

    @property
    def unfinished(self) -> Path:
        """There while the environment is being made: one that was cut short is not taken for a ready one."""
        return self.base / "unfinished"

    def installed(self) -> bool:
        return self._venv_python() is not None and not self.unfinished.is_file()

    def ready_python(self) -> Optional[Path]:
        return self._venv_python() if self.installed() else None

    def info(self) -> Dict[str, Any]:
        py = "" if self._uv() else find_python()
        return {"installed": self.installed(), "python_found": bool(py or self._uv()), "python": py}

    @staticmethod
    def _uv() -> Optional[str]:
        from serve.voice_engines_env import find_uv
        return find_uv()

    def _install_uv(self, uv: str, say: Callable[[str], None], device: str) -> None:
        """With uv: its own Python, and every package in one go (downloaded in parallel, all agreeing with one another). One that was cut short goes on from what it has."""
        self.base.mkdir(parents=True, exist_ok=True)
        self.unfinished.write_text("", encoding="utf-8")
        if self._venv_python() is None:
            say(f"Python {UV_PYTHON}")
            done = self._run([uv, "venv", "--python", UV_PYTHON, str(self.venv)], 900.0)
            if done.returncode != 0:
                raise EmbedEnvError(f"Python {UV_PYTHON} could not be set up: {(done.stderr or done.stdout).strip()[-600:]}")
        torch, index = torch_pin(device)
        say(f"{torch}, {', '.join(PACKAGES)}")
        done = self._run([uv, "pip", "install", "--python", str(self._venv_python()), torch, "torchvision", "accelerate", *PACKAGES, "--extra-index-url", index,
                          "--index-strategy", "unsafe-best-match", "--compile-bytecode"], INSTALL_S * 4)
        if done.returncode != 0:
            raise EmbedEnvError(f"The packages could not be installed: {(done.stderr or done.stdout).strip()[-800:]}")
        self.unfinished.unlink(missing_ok=True)

    def install(self, say: Callable[[str], None] = lambda text: None, device: str = "") -> None:
        """Creates the venv (from a Python 3.10-3.14 on this PC) and installs torch, transformers and docling into it. Raises EmbedEnvError with the reason;
        a failed pip install removes the venv, so a later try starts clean."""
        uv = self._uv()
        if uv:
            return self._install_uv(uv, say, device)
        py = find_python()
        if not py:
            raise EmbedEnvError("No Python 3.10, 3.11, 3.12, 3.13 or 3.14 was found on this PC. Install one from python.org, then try again.")
        self.base.mkdir(parents=True, exist_ok=True)
        say(f"Python found: {py}")
        done = self._run([py, "-m", "venv", str(self.venv)], 120.0)
        if done.returncode != 0:
            raise EmbedEnvError(f"Could not create the virtual environment: {(done.stderr or done.stdout).strip()[:400]}")
        say("Virtual environment created")
        pip_py = self._venv_python()
        if pip_py is None:
            raise EmbedEnvError("The virtual environment was created without a usable python")
        done = self._run([str(pip_py), "-m", "pip", "install", "--upgrade", "pip"], 180.0)
        say("pip ready" if done.returncode == 0 else "pip: using the venv's own version")
        torch, index = torch_pin(device)
        say(f"installing {torch} from {index} (this can take a while)")
        done = self._run([str(pip_py), "-m", "pip", "install", torch, "--index-url", index], INSTALL_S)
        if done.returncode != 0:
            shutil.rmtree(self.venv, ignore_errors=True)
            raise EmbedEnvError(f"pip install {torch} failed: {(done.stderr or done.stdout).strip()[-800:]}")
        say("torch installed")
        done = self._run([str(pip_py), "-m", "pip", "install", *PACKAGES], 900.0)
        if done.returncode != 0:
            shutil.rmtree(self.venv, ignore_errors=True)
            raise EmbedEnvError(f"pip install {' '.join(PACKAGES)} failed: {(done.stderr or done.stdout).strip()[-800:]}")
        say(f"{', '.join(PACKAGES)} installed")

    def remove(self) -> None:
        shutil.rmtree(self.venv, ignore_errors=True)

    def probe(self) -> str:
        """`cuda`, `cpu` or "" (torch missing or broken): what this venv's own torch reports, asked fresh each time."""
        py = self._venv_python()
        if py is None:
            return ""
        try:
            done = self._run([str(py), "-c", "import torch; print('cuda' if torch.cuda.is_available() else 'cpu')"], 120.0)
        except (OSError, subprocess.SubprocessError):
            return ""
        last = (done.stdout or "").strip().splitlines()[-1:] or [""]
        return last[0] if done.returncode == 0 and last[0] in ("cuda", "cpu") else ""


_SHARED: Optional[Runtime] = None


def own_venv() -> Optional[Path]:
    """The interpreter of our own embeddings environment when it is installed: it has torch, transformers and docling, so it embeds and reads documents."""
    return shared().ready_python()



def shared() -> Runtime:
    """The one runtime of this process, in the tools folder of the user data."""
    global _SHARED
    if _SHARED is None:
        from serve.userdata import path as userdata_path
        _SHARED = Runtime(userdata_path("tools") / "embeddings")
    return _SHARED
