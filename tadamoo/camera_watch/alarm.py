"""The alarm's actions, in order, with every outside effect behind `Effects` so the sequence can be run without a phone, a siren or a server.

    1. the notice in the app, at once
    2. the call to the emergency service, after the person's yes when `confirm.required` is on (and no answer in time means a call or none, as set)
    3. when that call has ended, whatever came of it: the siren at the top volume with the spoken lines between its bursts, until `stop` or `max_s`
       (the call to the owner runs at the same time, once the call to the emergency service is over)
A second alarm is not started while one runs or during `cooldown_s` after it."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, Optional, Protocol

from . import texts

BURST_S = 6.0               # a siren burst between two spoken lines
MAX_S = 600.0               # the siren and the lines stop by themselves after this
COOLDOWN_S = 600.0


class Effects(Protocol):
    def notify(self, title: str, text: str) -> None: ...
    def confirm(self, question: str, timeout_s: float) -> Optional[bool]: ...      # True yes, False no, None no answer in time
    def call(self, number: str, language: str, lines: Dict[str, str]) -> Dict[str, Any]: ...   # {"status": "ended"|"failed"|"unknown", "error"?}
    def speak(self, text: str, language: str) -> None: ...
    def siren_on(self, max_volume: bool) -> None: ...
    def siren_off(self) -> None: ...
    def restore_volume(self) -> None: ...                  # the volume and the mute as they were before the siren
    def log(self, text: str) -> None: ...


class Alarm:
    def __init__(self, effects: Effects, settings: Callable[[], Dict[str, Any]], clock: Callable[[], float] = time.time,
                 burst_s: float = BURST_S, max_s: float = MAX_S, cooldown_s: float = COOLDOWN_S) -> None:
        self.fx, self.settings, self.clock = effects, settings, clock
        self.burst_s, self.max_s, self.cooldown_s = burst_s, max_s, cooldown_s
        self.state = "idle"                       # idle | confirming | calling | deterring
        self.last: Dict[str, Any] = {}
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._ended_at = 0.0
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def trigger(self, why: str, camera: str = "") -> bool:
        """Starts the actions; False when one is running or the last one ended less than `cooldown_s` ago."""
        with self._lock:
            if self.running or self.clock() - self._ended_at < self.cooldown_s:
                return False
            self._stop.clear()
            self.last = {"at": self.clock(), "why": why, "camera": camera, "steps": []}
            self._thread = threading.Thread(target=self._run, args=(why, camera), daemon=True, name="alarm")
            self._thread.start()
            return True

    def stop(self) -> None:
        self._stop.set()

    def join(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def _step(self, text: str) -> None:
        self.last["steps"].append({"t": round(self.clock() - self.last["at"], 1), "text": text})
        self.fx.log(text)

    def _run(self, why: str, camera: str) -> None:
        cfg = self.settings()["alarm"]
        try:
            if cfg["notify_app"]:
                self._safe(self.fx.notify, "Allarme: persone in casa" if why == "people" else f"Allarme: {why}", f"{camera} — {why}".strip(" —"))
                self._step("notice sent")
            police = self._emergency_call(cfg["emergency_call"], why)
            owner_thread = self._owner_call(cfg["owner_call"], police)
            self._deter(cfg)
            if owner_thread is not None:
                owner_thread.join(120)
        finally:
            self._safe(self.fx.siren_off)
            self._safe(self.fx.restore_volume)
            self.state = "idle"
            self._ended_at = self.clock()
            self._step("alarm ended")

    def _safe(self, fn: Callable, *args: Any) -> Any:
        try:
            return fn(*args)
        except Exception as e:
            self._step(f"{getattr(fn, '__name__', 'step')} failed: {type(e).__name__}: {e}")
            return None

    def _emergency_call(self, e: Dict[str, Any], why: str) -> str:
        """"done", "failed", or "" when no call was made."""
        if not e["enabled"] or self._stop.is_set():
            return ""
        if e["confirm"]["required"]:
            self.state = "confirming"
            self._step(f"asking the person before calling {e['number']}")
            answer = self._safe(self.fx.confirm, f"Persone in casa. Chiamo il {e['number']}?", float(e["confirm"]["timeout_s"]))
            if answer is False or (answer is None and e["confirm"]["on_timeout"] == "cancel"):
                self._step("the call was not confirmed")
                return ""
            self._step("confirmed" if answer else "no answer in time: calling")
        self.state = "calling"
        self._step(f"calling {e['number']}")
        res = self._safe(self.fx.call, e["number"], e["language"], texts.emergency(e["language"], e["address"], e["situation"])) or {"status": "failed"}
        self._step(f"call to {e['number']}: {res.get('status')}" + (f" ({res['error']})" if res.get("error") else ""))
        return "done" if res.get("status") == "ended" else "failed"

    def _owner_call(self, o: Dict[str, Any], police: str) -> Optional[threading.Thread]:
        if not o["enabled"] or self._stop.is_set():
            return None

        def go() -> None:
            lines = texts.owner(o["language"], police)
            res = self._safe(self.fx.call, o["number"], o["language"], {"alert": lines["alert"], "repeat": lines["alert"], "bye": lines["bye"]}) or {}
            self._step(f"call to the owner: {res.get('status')}")

        t = threading.Thread(target=go, daemon=True, name="alarm-owner")
        t.start()
        return t

    def _deter(self, cfg: Dict[str, Any]) -> None:
        siren, msg = cfg["siren"], cfg["messages"]
        lines: List[str] = (msg["texts"] or texts.deterrent(msg["language"])) if msg["enabled"] else []
        if (not siren["enabled"] and not lines) or self._stop.is_set():
            return
        self.state = "deterring"
        self._step("siren and lines start")
        if not lines:
            self._safe(self.fx.siren_on, siren["max_volume"])           # no lines: one siren without a break
            self._stop.wait(self.max_s)
            return
        end = self.clock() + self.max_s
        i = 0
        while not self._stop.is_set() and self.clock() < end:
            if siren["enabled"]:
                self._safe(self.fx.siren_on, siren["max_volume"])
                self._stop.wait(self.burst_s)
                self._safe(self.fx.siren_off)
            if not self._stop.is_set():
                self._safe(self.fx.speak, lines[i % len(lines)], msg["language"])
                i += 1
                self._stop.wait(msg["pause_s"])
