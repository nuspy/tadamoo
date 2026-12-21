"""Loads and unloads the decision engines as they are needed.

Each engine that is loaded is a worker process (`worker.py`) in the `decision` Python environment, so unloading it gives the whole GPU memory back,
CUDA context included. The first question for an engine loads it; an engine with `idle_minutes` is unloaded after that long without a question
(0 keeps it loaded). One thread watches the clock. A question that does not answer in time ends its worker: the next question starts a new one.
"""
from __future__ import annotations

import json
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

WORKER = Path(__file__).with_name("worker.py")
IDLE_DEFAULT_MINUTES = 5.0
LOAD_TIMEOUT_S = 180.0
SCORE_TIMEOUT_S = 30.0
REAP_EVERY_S = 10.0


class DecisionError(RuntimeError):
    """A decision engine could not answer: a message fit for the person."""


class _Worker:
    def __init__(self, proc: Any, key: tuple) -> None:
        self.proc, self.key = proc, key
        self.lines: "queue.Queue[Optional[str]]" = queue.Queue()
        self.lock = threading.Lock()
        self.info: Dict[str, Any] = {}
        self.last_used = time.monotonic()
        self.requests = 0
        self.loading = True
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        try:
            for line in self.proc.stdout:
                self.lines.put(line)
        finally:
            self.lines.put(None)

    def ask(self, req: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        try:
            self.proc.stdin.write(json.dumps(req) + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError):
            raise DecisionError("The decision engine stopped.") from None
        try:
            line = self.lines.get(timeout=timeout)
        except queue.Empty:
            raise DecisionError("The decision engine did not answer in time.") from None
        if line is None:
            raise DecisionError("The decision engine stopped.")
        reply = json.loads(line)
        if not reply.get("ok"):
            raise DecisionError(str(reply.get("error") or "The decision engine failed."))
        return reply

    def stop(self) -> None:
        try:
            self.ask({"op": "quit"}, 3.0)
        except (DecisionError, ValueError):
            pass
        try:
            self.proc.wait(timeout=3.0)
        except Exception:
            self.proc.kill()


def _spawn(argv: List[str], log: Optional[Path]) -> Any:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    err = open(log, "ab") if log else subprocess.DEVNULL
    return subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, text=True, encoding="utf-8", bufsize=1, creationflags=flags)


class Runtime:
    def __init__(self, python: Callable[[], Path], log_dir: Optional[Path] = None, spawn: Callable[[List[str], Optional[Path]], Any] = _spawn) -> None:
        self._python, self._log_dir, self._spawn = python, log_dir, spawn
        self._workers: Dict[str, _Worker] = {}
        self._idle: Dict[str, float] = {}
        self._lock = threading.RLock()
        self._watcher: Optional[threading.Thread] = None

    # -- asking -------------------------------------------------------------------------------------------

    def score(self, engine: Dict[str, Any], messages: List[Dict[str, str]], letters: List[str], timeout: float = SCORE_TIMEOUT_S) -> Dict[str, float]:
        """The probability of each letter as the answer, from the engine (loaded first if it is not)."""
        worker = self._ready(engine)
        with worker.lock:
            worker.last_used = time.monotonic()
            try:
                reply = worker.ask({"op": "score", "messages": messages, "letters": letters}, timeout)
            except DecisionError:
                self.unload(engine["id"])
                raise
            worker.last_used = time.monotonic()
            worker.requests += 1
        return {**reply["probs"], "_ms": reply.get("ms", 0)}

    def load(self, engine: Dict[str, Any]) -> Dict[str, Any]:
        return dict(self._ready(engine).info)

    def _ready(self, engine: Dict[str, Any]) -> _Worker:
        key = (str(engine.get("model") or ""), str(engine.get("device") or "cuda"))
        pid = str(engine["id"])
        with self._lock:
            self._idle[pid] = float(engine.get("idle_minutes", IDLE_DEFAULT_MINUTES))
            worker = self._workers.get(pid)
            if worker is not None and (worker.key != key or worker.proc.poll() is not None):
                self.unload(pid)
                worker = None
            if worker is None:
                worker = self._start(pid, key)
        with worker.lock:
            if worker.loading:
                try:
                    worker.info = worker.ask({"op": "load", "path": key[0], "device": key[1]}, LOAD_TIMEOUT_S)
                except DecisionError:
                    self.unload(pid)
                    raise
                worker.loading = False
        self._watch()
        return worker

    def _start(self, pid: str, key: tuple) -> _Worker:
        if not key[0] or not Path(key[0]).is_dir():
            raise DecisionError(f"The model folder {key[0] or '(none)'} is not there.")
        python = self._python()
        if not Path(python).is_file():
            raise DecisionError("The decision environment is not installed yet.")
        log = None
        if self._log_dir:
            self._log_dir.mkdir(parents=True, exist_ok=True)
            log = self._log_dir / f"decision-{pid}.log"
        worker = _Worker(self._spawn([str(python), str(WORKER)], log), key)
        self._workers[pid] = worker
        return worker

    # -- leaving ------------------------------------------------------------------------------------------

    def unload(self, pid: str) -> bool:
        with self._lock:
            worker = self._workers.pop(pid, None)
        if worker is None:
            return False
        worker.stop()
        return True

    def unload_all(self) -> None:
        for pid in list(self._workers):
            self.unload(pid)

    def reap(self, now: Optional[float] = None) -> List[str]:
        """Unloads the engines that have been idle longer than their minutes; returns their ids."""
        now = time.monotonic() if now is None else now
        gone = []
        for pid, worker in list(self._workers.items()):
            minutes = self._idle.get(pid, IDLE_DEFAULT_MINUTES)
            if minutes > 0 and not worker.loading and now - worker.last_used > minutes * 60 and worker.lock.acquire(blocking=False):
                worker.lock.release()
                if self.unload(pid):
                    gone.append(pid)
        return gone

    def _watch(self) -> None:
        with self._lock:
            if self._watcher is not None and self._watcher.is_alive():
                return

            def loop() -> None:
                while self._workers:
                    time.sleep(REAP_EVERY_S)
                    self.reap()
            self._watcher = threading.Thread(target=loop, name="decision-reaper", daemon=True)
            self._watcher.start()

    # -- looking ------------------------------------------------------------------------------------------

    def status(self) -> Dict[str, Dict[str, Any]]:
        out = {}
        now = time.monotonic()
        for pid, worker in list(self._workers.items()):
            out[pid] = {"state": "loading" if worker.loading else "loaded", "idle_s": round(now - worker.last_used), "requests": worker.requests,
                        "vram_mb": worker.info.get("vram_mb", 0), "load_s": worker.info.get("load_s", 0), "device": worker.info.get("device", worker.key[1]),
                        "idle_minutes": self._idle.get(pid, IDLE_DEFAULT_MINUTES)}
        return out
