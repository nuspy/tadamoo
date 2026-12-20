"""The gate in front of the local engine while its model is being switched (tadamoo/llm/engine_switch.py).

Between the old model stopping and the new one being loaded there is no local model: a call made then would find nothing loaded and the harness would
load the Machine Default for it, or ask the person which other model to use. While the gate is closed a call to the local engine waits here instead, and goes on
by itself when the switch is over, with the model that is then loaded. Nothing here calls a model.

Every conversation is a process of its own, and the switch is made by a process of its own, so the gate is also read from the switch's journal file: closed while
the journal says a step is running and its heartbeat is recent. A switch whose process died stops holding the gate after `STALE_S`."""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from tadamoo.client import TadamooError

RUNNING = ("planned", "draining", "stopping", "loading", "restarting", "verifying", "resuming")
STALE_S = 180.0                    # a journal whose heartbeat is older than this belongs to a switch that is no longer running


class SwitchWait(TadamooError):
    """A call waited for a model switch that did not end in time."""

    def __init__(self, message: str) -> None:
        super().__init__(503, message)


class Gate:
    def __init__(self, clock: Callable[[], float] = time.monotonic, path: Optional[Path] = None, poll_s: float = 0.5) -> None:
        self._open = threading.Event()
        self._open.set()
        self._lock = threading.Lock()
        self._waiting: Dict[str, Dict[str, Any]] = {}
        self._held: List[Dict[str, Any]] = []          # every call that waited since the gate closed, kept for the journal
        self.why = ""
        self.clock = clock
        self.path, self.poll_s = (Path(path) if path else None), poll_s

    def attach(self, path: Path) -> None:
        """Reads the switch's journal as well: a switch made by another process closes this gate."""
        self.path = Path(path)

    def close(self, why: str) -> None:
        with self._lock:
            self.why = why
            self._held = []
            self._open.clear()

    def open(self) -> None:
        self._open.set()

    def _journal_closed(self) -> bool:
        if self.path is None:
            return False
        try:
            rec = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if rec.get("phase") not in RUNNING or time.time() - float(rec.get("beat") or 0) > STALE_S:
            return False
        self.why = f"switching to {(rec.get('target') or {}).get('label') or 'another model'}"
        return True

    def closed(self) -> bool:
        return not self._open.is_set() or self._journal_closed()

    def wait(self, who: str, limit: float = 1800.0) -> float:
        """Returns at once when the gate is open, else when it opens (the seconds waited); raises `SwitchWait` after `limit` seconds."""
        if not self.closed():
            return 0.0
        key = uuid.uuid4().hex[:8]
        started = self.clock()
        with self._lock:
            row = {"who": who, "since": time.time()}
            self._waiting[key] = row
            self._held.append(row)
        try:
            while self.closed():
                if self.clock() - started > limit:
                    raise SwitchWait(f"the local model is being switched ({self.why}) and was not back in {int(limit)} s")
                if self._open.is_set():
                    time.sleep(self.poll_s)                 # this process does not hold the gate: the journal does, and it is read again
                else:
                    self._open.wait(self.poll_s)
        finally:
            with self._lock:
                self._waiting.pop(key, None)
        return self.clock() - started

    def waiting(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._waiting.values()]

    def held(self) -> List[Dict[str, Any]]:
        """The calls that waited (or wait) since the gate was last closed: who, and since when."""
        with self._lock:
            return [dict(r) for r in self._held]


GATE = Gate()
