"""The Python environments of the heavy voice engines, made from the interface: which exist, which a model needs, and an installation that runs in the background with
its progress and a way to stop it (the steps are those of serve/voice_engines_env.py, from voice/engines/engines.json). The environment of an engine is made by itself when
a model that runs in it has been downloaded (the hook on the downloader), and by a button in the app at any time. An installation that fails or is stopped removes
the environment it was making: an environment that is there is whole. Only one installation runs at a time; the others wait their turn."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from serve import downloads, engine_needs
from serve import voice_engines_env as env

LOG_LINES = 200
PARTIAL = ".installing"            # next to the environment's folder, while it is being made: a folder with this beside it is a half-made one


class Refused(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code = status, code


def _state() -> dict:
    return {"phase": "idle", "engines": [], "engine": None, "step": None, "step_index": 0, "steps_total": 0, "log": [], "error": None, "warnings": [],
            "started": None, "finished": None}


class Installer:
    def __init__(self, root: Callable[[], Path] = env.default_root):
        self._root = root
        self._lock = threading.Lock()
        self._state = _state()
        self._cancel = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._waiting: list[str] = []

    # ---- what there is
    def installed(self, name: str) -> bool:
        base = self._root()
        return env.python_of(base / name).is_file() and not (base / (name + PARTIAL)).exists() and engine_needs.built(name, base)       # an engine built here is not installed without its program

    def listing(self) -> list[dict]:
        """The engines with the size of their environment for the card of this PC, and whether the engine is slow there (the avatar is not real time on a CPU)."""
        data, profile = env.manifest()["engines"], env.current_profile()
        return [{"id": n, "name": s.get("name", n), "python": s.get("python"), "size_gb": env.size_gb(n, profile), "serves": list(s.get("serves", [])),
                 "installed": self.installed(n), "builds": s.get("then") if profile in ("blackwell", "nvidia") or not s.get("then_needs_cuda") else None,
                 "slow_on_cpu": bool(s.get("slow_on_cpu")) and profile not in ("blackwell", "nvidia"), "profile": profile} for n, s in data.items()]

    def env_for(self, engine: str) -> str | None:
        """The environment a catalog engine runs in (xtts -> xtts, qwen3tts -> dia, ...), or None for an engine that needs none."""
        for name, spec in env.manifest()["engines"].items():
            if engine in spec.get("serves", []):
                return name
        return None

    # ---- the run
    def status(self) -> dict:
        with self._lock:
            s = dict(self._state)
            s["log"] = list(s["log"][-LOG_LINES:])
            s["waiting"] = list(self._waiting)
            s["parts"] = [dict(p) for p in s.get("parts") or []]
            return s

    def running(self) -> bool:
        with self._lock:
            return self._state["phase"] == "running"

    def start(self, names: list[str]) -> dict:
        known = env.manifest()["engines"]
        bad = [n for n in names if n not in known]
        if not names or bad:
            raise Refused(400, "unknown_engine", f"unknown engine {', '.join(bad) or '(none given)'}; known: {', '.join(known)}")
        todo = [n for n in names if not self.installed(n)]
        with self._lock:
            if self._state["phase"] == "running":
                self._waiting += [n for n in todo if n not in self._waiting and n not in self._state["engines"]]
                return self._snapshot()
            if not todo:
                return self._snapshot()
            self._cancel.clear()
            self._state = _state() | {"phase": "running", "engines": list(todo), "started": time.time()}
        self._thread = threading.Thread(target=self._run, args=(todo,), name="engine-install", daemon=True)
        self._thread.start()
        return self.status()

    def _snapshot(self) -> dict:
        s = dict(self._state)
        s["log"] = list(s["log"][-LOG_LINES:])
        s["waiting"] = list(self._waiting)
        s["parts"] = [dict(p) for p in s.get("parts") or []]
        return s

    def cancel(self) -> bool:
        with self._lock:
            running = self._state["phase"] == "running"
            self._waiting.clear()
        if not running:
            return False
        self._cancel.set()
        self._kill()
        return True

    def _line(self, text: str) -> None:
        with self._lock:
            self._state["log"].append(text.rstrip())
            del self._state["log"][:-LOG_LINES * 2]

    def _set(self, **kw) -> None:
        with self._lock:
            self._state.update(kw)

    def _kill(self) -> None:
        proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=30)
            else:
                import signal
                os.killpg(proc.pid, signal.SIGTERM)
        except Exception:                                              # noqa: BLE001 (the process was already gone)
            pass

    def _exec(self, argv: list[str]) -> int:
        kw = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {"start_new_session": True}
        self._proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", **kw)
        for line in self._proc.stdout:
            if line.strip():
                self._line(line)
        return self._proc.wait()

    def _run(self, names: list[str]) -> None:
        base = self._root()
        base.mkdir(parents=True, exist_ok=True)
        made: list[str] = []
        try:
            for name in names:
                folder = base / name
                if (base / (name + PARTIAL)).exists() and folder.exists():          # a half-made one from a run that did not end: made again from nothing
                    shutil.rmtree(folder, ignore_errors=True)
                steps = [s for s in env.plan([name], base, self._base_python(name)) if s["what"] != "exists"]
                estimate = int((env.size_gb(name, env.current_profile()) or 0) * 1e9)
                self._set(engine=name, steps_total=len(steps), step_index=0, bytes_total=estimate, bytes_done=0, estimated=True,
                          parts=[{"name": s["what"], "state": "pending"} for s in steps])
                stop_measure = self._measure(folder, estimate)
                (base / (name + PARTIAL)).write_text("1")
                made.append(name)
                for i, step in enumerate(steps, 1):
                    if self._cancel.is_set():
                        raise _Stopped()
                    self._set(step=step["what"], step_index=i)
                    self._part(i - 1, "running")
                    if step["note"]:
                        self._line(f"[{name}] {step['note']}")
                        if not step["argv"]:
                            with self._lock:
                                self._state["warnings"].append(f"{name}: {step['note']}")
                    if not step["argv"]:
                        continue
                    self._line(f"[{name}] {step['what']}")
                    code = self._exec(step["argv"])
                    if self._cancel.is_set():
                        raise _Stopped()
                    if code != 0:
                        self._part(i - 1, "failed")
                        raise _Failed(f"{name}: {step['what']} failed (code {code})")
                    self._part(i - 1, "done")
                stop_measure.set()
                if not engine_needs.built(name, base):                       # the environment is there and stays; what is missing is told by name
                    made.remove(name)
                    (base / (name + PARTIAL)).unlink(missing_ok=True)
                    lacking = engine_needs.missing(name, base)
                    raise _Failed(f"{name}: its native program is not built" + (f" and this PC lacks: {', '.join(lacking)}" if lacking else ": run its build step again"))
                (base / (name + PARTIAL)).unlink(missing_ok=True)
                made.remove(name)
            self._finish("done")
        except _Stopped:
            self._clean(base, made)
            self._finish("cancelled")
        except _Failed as e:
            self._clean(base, made)
            self._finish("failed", error=str(e))
        except Exception as e:                                                         # noqa: BLE001 (any other failure is told, not swallowed)
            self._clean(base, made)
            self._finish("failed", error=f"{type(e).__name__}: {e}")
        finally:
            self._proc = None
            self._next()

    def _part(self, index: int, state: str) -> None:
        with self._lock:
            parts = self._state.get("parts") or []
            if 0 <= index < len(parts):
                parts[index]["state"] = state

    def _measure(self, folder: Path, total: int) -> threading.Event:
        """Fills the bar with what the environment's folder weighs now against its expected size: the log of uv and pip says no bytes."""
        stop = threading.Event()

        def size() -> int:
            n = 0
            for dirpath, _dirs, files in os.walk(folder):
                for f in files:
                    try:
                        n += os.path.getsize(os.path.join(dirpath, f))
                    except OSError:
                        pass
            return n

        def loop() -> None:
            while not stop.wait(2.0) and not self._cancel.is_set() and self._state["phase"] == "running":
                done = size()
                self._set(bytes_done=min(done, total) if total else done)
        threading.Thread(target=loop, name="engine-install-size", daemon=True).start()
        return stop

    def _base_python(self, name: str) -> str:
        """The Python an overlay environment (the avatar's) is made on top of: the voice service's, not the one that runs this server."""
        if not env.manifest()["engines"][name].get("overlay"):
            return ""
        from serve import ROOT
        for rel in ("Scripts/python.exe", "bin/python"):
            p = Path(ROOT) / "voice" / "venv" / rel
            if p.is_file():
                return str(p)
        given = os.environ.get("TADAMOO_VOICE_PYTHON", "")
        if given and Path(given).is_file():
            return given
        raise _Failed(f"{name}: it is made on top of the voice service's Python, which is not installed here")

    def _clean(self, base: Path, made: list[str]) -> None:
        for name in made:
            shutil.rmtree(base / name, ignore_errors=True)
            (base / (name + PARTIAL)).unlink(missing_ok=True)

    def _finish(self, phase: str, error: str | None = None) -> None:
        self._set(phase=phase, finished=time.time(), error=error, engine=None)

    def _next(self) -> None:
        with self._lock:
            waiting, self._waiting = [n for n in self._waiting if not self.installed(n)], []
            phase = self._state["phase"]
        if waiting and phase == "done":
            self.start(waiting)

    # ---- after a model
    def after_download(self, entry_id: str) -> None:
        """A model has been downloaded: the environment it runs in is made if it is not there."""
        from serve import decision_catalog, voice_catalog
        if decision_catalog.find(entry_id) is not None:                                         # a decision model runs in the `decision` environment, kernels included
            if not self.installed(decision_catalog.ENVIRONMENT):
                self.start([decision_catalog.ENVIRONMENT])
            return
        entry = voice_catalog.find(entry_id)
        name = self.env_for(entry["engine"]) if entry and entry["selectable"] else None        # a file for a client (the web page) runs in no environment here
        if name and not self.installed(name):
            self.start([name])


class _Stopped(Exception):
    pass


class _Failed(Exception):
    pass


INSTALLER = Installer()
downloads.ON_DONE.append(INSTALLER.after_download)


def info() -> dict:
    return {"engines": INSTALLER.listing(), "job": INSTALLER.status(), "python": f"{sys.version_info[0]}.{sys.version_info[1]}"}


def install(req) -> dict:
    """POST {"engines": [ids], "confirm": true}: the person has seen the sizes and said go."""
    if not isinstance(req, dict) or req.get("confirm") is not True:
        raise Refused(409, "confirm", "an installation starts only when the person confirms it: send confirm: true")
    names = req.get("engines")
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise Refused(400, "engines", "engines: a list of environment ids")
    return INSTALLER.start(names)


def cancel(_req=None) -> dict:
    INSTALLER.cancel()
    return INSTALLER.status()
