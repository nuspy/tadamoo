"""Switching the model and/or the load profile of the local engine, as a sequence the harness runs itself.

The model cannot be asked how to do it: while the old model is stopped and the new one is loading there is no local model to ask. So the whole sequence is code, and the
model only says *that* it wants a switch (tadamoo/engine_tools.py), after which nothing here calls a model:

  planned    the target is resolved to a model file and a load profile; a profile or model the server does not know, a server that cannot load, a Loader that is busy are
             refused before anything stops
  draining   the gate (`switch_gate.GATE`) closes for every process: a call to the local engine from now on waits instead of finding nothing loaded; the open tasks and
             conversations are written to the journal; the requests the model is answering are waited for
  stopping   the old model is unloaded, between requests
  loading    the new model is loaded with the profile's values. A different model is loaded by starting the server again (the Loader saves it and the program that started
             the server starts it again; a server that was not started that way is asked to restart): the conversations' processes do not survive that, and this sequence
             does not depend on them, because it runs in a process of its own (tadamoo/engine_switch_job.py)
  verifying  the load has ended, the server serves the file that was asked for, and it answers a request
  resuming   after a restart, the conversations that were working are sent a note that the switch is done and told to go on (their history is kept); the open tasks never left
  done       the gate opens; the calls that waited go on with the new model

If the new model does not load, the model and settings that were running are loaded again (`rolled_back`): the harness does not leave the person without a model, and it never
picks a different one. Every step is written to a journal on disk first, with a heartbeat, so a gate does not stay closed behind a process that died. One switch runs at a time."""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from tadamoo.client import TadamooError
from tadamoo.llm.qwen_loader import QwenLoader
from tadamoo.llm.switch_gate import GATE, RUNNING, STALE_S, Gate

LOADER_BUSY = ("waiting", "stopping", "starting", "calibrating", "measuring", "voice")      # the server's Loader phases in which a job holds it
WORKING = ("busy", "starting", "asking", "blocked")                                         # a conversation's states in which its process was in the middle of something


class SwitchError(TadamooError):
    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(status, message)


@dataclass
class Plan:
    model: str = ""             # a model file's name or path; empty keeps the model that is loaded
    profile: str = ""           # a load profile's name; empty uses the server's default profile's values
    reason: str = ""
    by: str = "user"            # who asked: "user" or "agent"
    session: str = ""           # the conversation that asked, told when it is done
    drain_s: float = 180.0      # how long the requests of the old model are waited for
    load_s: float = 1500.0      # how long the load, restart included, may take
    smoke: bool = True          # ask the loaded model for one word before the switch is called done


class Journal:
    """The record of the switch that is running or ran last, a JSON file written whole at every step."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def read(self) -> Optional[Dict[str, Any]]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def write(self, rec: Dict[str, Any]) -> None:
        rec["beat"] = time.time()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def running(self) -> Optional[Dict[str, Any]]:
        """The record of a switch that is running now: a running phase and a heartbeat that is not stale."""
        rec = self.read()
        return rec if rec and rec.get("phase") in RUNNING and time.time() - float(rec.get("beat") or 0) <= STALE_S else None


def base(path: str) -> str:
    return os.path.basename(str(path).replace("\\", "/")).lower()


class EngineSwitcher:
    def __init__(self, loader: QwenLoader, journal: Journal, gate: Gate = GATE, collect: Optional[Callable[[], List[Dict[str, Any]]]] = None,
                 on_event: Optional[Callable[[Dict[str, Any]], None]] = None, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, poll_s: float = 2.0) -> None:
        self.loader, self.journal, self.gate = loader, journal, gate
        self.collect, self.on_event = collect, on_event            # collect: the open work to write down before the model stops
        self.sleep, self.clock, self.poll_s = sleep, clock, poll_s
        self._lock = threading.Lock()
        self._beat_at = 0.0

    # ---- what there is to switch to ---------------------------------------------------------------------------

    def describe(self) -> Dict[str, Any]:
        """The model that is loaded, the models and the load profiles the person has: what a switch can name."""
        st = self.loader.status() or {}
        served = self.loader.served() if st.get("loaded") else {}
        prof = self.loader.profiles()
        return {"loaded": bool(st.get("loaded")), "loading": bool(st.get("loading")), "current": served.get("path") or served.get("id") or "",
                "models": [{"name": m.get("name"), "path": m.get("path"), "quant": m.get("quant")} for m in self.loader.models()],
                "profiles": [{"name": p.get("name"), "model": p.get("model") or ""} for p in prof.get("load", []) if isinstance(p, dict)],
                "default_profile": prof.get("default") or "", "switch": self.state()}

    def state(self) -> Dict[str, Any]:
        rec = self.journal.read() or {}
        return {"phase": rec.get("phase") or "none", "running": self.journal.running() is not None, "waiting_calls": len(self.gate.waiting()),
                "last": rec.get("summary") or rec.get("error") or ""}

    def _resolve_model(self, name: str) -> str:
        listed = self.loader.models()
        if os.path.isabs(name) or name.lower().endswith(".basalt"):
            known = [m["path"] for m in listed if base(m.get("path") or "") == base(name)]
            return known[0] if known and not os.path.isabs(name) else name
        low = name.lower()
        hits = [m for m in listed if low in (str(m.get("name") or "").lower(), str(m.get("id") or "").lower(), base(m.get("path") or "")[:-len(".basalt")])]
        if len(hits) == 1:
            return str(hits[0]["path"])
        names = ", ".join(sorted(str(m.get("name")) for m in listed)) or "none listed"
        raise SwitchError((f"{len(hits)} models are called {name!r}" if hits else f"the server has no model called {name!r}") + f"; the models it lists: {names}")

    def _target(self, plan: Plan, current_path: str) -> Tuple[Dict[str, Any], str, str]:
        """(load values, model file, a label for the person) of what the plan names."""
        if not plan.model and not plan.profile:
            raise SwitchError("name a model, a load profile or both")
        prof = self.loader.profiles()
        loads = {str(p.get("name")).lower(): p for p in prof.get("load", []) if isinstance(p, dict)}
        chosen = None
        if plan.profile:
            chosen = loads.get(plan.profile.lower())
            if chosen is None:
                raise SwitchError(f"there is no load profile called {plan.profile!r}; the profiles: " + (", ".join(p["name"] for p in loads.values()) or "none"))
        else:
            chosen = loads.get(str(prof.get("default") or "").lower())          # a model without a profile: the default profile's values
        values = dict((chosen or {}).get("values") or {})
        model = self._resolve_model(plan.model) if plan.model else (chosen or {}).get("model") or current_path
        if not model:
            raise SwitchError("the profile names no model and none is loaded: name the model as well")
        return values, model, f"{base(model)}" + (f" with the profile {plan.profile}" if plan.profile else "")

    # ---- the sequence ------------------------------------------------------------------------------------------

    def run(self, plan: Plan, rec_id: str = "") -> Dict[str, Any]:
        """Switches; returns the journal's record, with `summary`. Raises `SwitchError` when the switch did not happen or was undone.
        `rec_id`: the id of the record the caller wrote to hold the gate while this process started."""
        if not self._lock.acquire(blocking=False):
            raise SwitchError("a model switch is already running")
        try:
            live = self.journal.running()
            if live and live.get("id") != rec_id:
                raise SwitchError("a model switch is already running")
            return self._run(plan, rec_id)
        finally:
            self.gate.open()
            self._lock.release()

    def _step(self, rec: Dict[str, Any], phase: str, message: str) -> None:
        rec["phase"] = phase
        rec["steps"].append({"phase": phase, "at": time.time(), "message": message})
        self.journal.write(rec)
        self._beat_at = time.time()
        if self.on_event is not None:
            self.on_event({"event": "engine_switch", "phase": phase, "message": message, "id": rec["id"]})

    def _beat(self, rec: Dict[str, Any]) -> None:
        """The heartbeat that keeps the gate closed for the other processes while a long wait goes on."""
        if time.time() - self._beat_at >= 5.0:
            self._beat_at = time.time()
            self.journal.write(rec)

    def _run(self, plan: Plan, rec_id: str) -> Dict[str, Any]:
        st = self.loader.status()
        if st is None:
            raise SwitchError("the server does not answer, so there is nothing to switch")
        if st.get("loading") or st.get("phase") in LOADER_BUSY:
            raise SwitchError(f"the Loader is busy ({st.get('phase') or 'loading'}): a load or a calibration is running; wait for it to end")
        served = self.loader.served() if st.get("loaded") else {}
        info_code, info = self.loader.call("GET", "/api/loader")
        if info_code == 200 and not info.get("config"):             # such a server cannot load a model: stopping the old one would leave the person without one
            raise SwitchError("the server was started without a config file, so it cannot load another model: nothing was stopped")
        fields = set(info.get("fields") or []) if info_code == 200 else set()           # the config file holds more than the Loader sets (the model's own path, for one)
        now = (info.get("values") if info_code == 200 else {}) or {}
        previous = {"model": served.get("path") or (info.get("model_path") if info_code == 200 else "") or "",
                    "values": {k: now.get(k) for k in fields} if fields else dict(now),      # a field the file lacks is unset again: the load keeps what the file holds otherwise
                    "loaded": bool(st.get("loaded"))}
        values, model, label = self._target(plan, previous["model"])
        rec: Dict[str, Any] = {"id": rec_id or f"sw-{int(time.time())}", "plan": asdict(plan), "phase": "planned", "started": time.time(), "steps": [], "previous": previous,
                               "target": {"model": model, "values": values, "label": label}, "held": [], "waited": [], "error": "", "summary": "", "restarted": False}
        self._step(rec, "planned", f"to {label}" + (f": {plan.reason}" if plan.reason else ""))
        try:
            return self._sequence(rec, plan, values, model, label, previous)
        except SwitchError as exc:
            if rec["phase"] in RUNNING:
                rec["error"] = str(exc)
                self._step(rec, "failed", str(exc))
            raise

    def _sequence(self, rec: Dict[str, Any], plan: Plan, values: Dict[str, Any], model: str, label: str, previous: Dict[str, Any]) -> Dict[str, Any]:
        self.gate.close(f"switching to {label}")
        rec["held"] = self.collect() if self.collect is not None else []
        self._step(rec, "draining", f"{len(rec['held'])} open items written down; the calls to the local engine wait from now on")
        if previous["loaded"]:
            self._drain(plan)
            self._step(rec, "stopping", "unloading " + (base(previous["model"]) or "the model"))
            self._unload(plan)
        try:
            self._get_loaded(rec, plan, values, model, label)
        except SwitchError as exc:
            if not previous["loaded"] or not previous["model"]:
                raise
            rec["error"] = str(exc)
            self._step(rec, "loading", f"the new model did not load ({exc}); loading {base(previous['model'])} again")
            try:
                self._get_loaded(rec, plan, previous["values"], previous["model"], base(previous["model"]), smoke=False)
            except SwitchError as again:
                raise SwitchError(f"{exc}. The model that was running could not be loaded again either: {again}") from None
            rec["waited"] = self.gate.held()
            rec["summary"] = f"The switch to {label} did not happen ({exc}); {base(previous['model'])} is loaded again."
            self._resume(rec, plan, rec["summary"])
            self._step(rec, "rolled_back", rec["summary"])
            raise SwitchError(rec["summary"]) from None
        rec["waited"] = self.gate.held()
        took = int(time.time() - rec["started"])
        rec["summary"] = (f"The local engine now runs {label} (switched in {took} s, checked: the server serves that file and answered a request). "
                          f"{len(rec['waited'])} call(s) waited and go on with it; {len([h for h in rec['held'] if h.get('kind') == 'task'])} open task(s) were written down before the old model stopped and are still open.")
        self._resume(rec, plan, rec["summary"])
        self._step(rec, "done", rec["summary"])
        return rec

    def _drain(self, plan: Plan) -> None:
        end = self.clock() + plan.drain_s
        while True:
            n = self.loader.in_flight()
            if n is None:
                raise SwitchError("the server does not say what it is answering, so the model was not stopped")
            if n <= 0:
                return
            if self.clock() >= end:
                raise SwitchError(f"{n} request(s) are still being answered after {int(plan.drain_s)} s, so the model was not stopped")
            self.sleep(self.poll_s)

    def _unload(self, plan: Plan) -> None:
        end = self.clock() + plan.drain_s
        while True:
            code, data = self.loader.unload()
            status = (data or {}).get("status")
            if code == 200 and status != "busy":
                break
            if code not in (200, 409) or self.clock() >= end:
                message = ((data or {}).get("error") or {}).get("message") if isinstance(data, dict) else ""
                raise SwitchError(message or f"the server would not unload the model (answered {code}, {status or 'no status'})")
            self.sleep(self.poll_s)                                   # a request came in between the drain and the unload: wait for it
        for _ in range(60):
            st = self.loader.status() or {}
            if not st.get("loaded") and not st.get("loading"):
                return
            self.sleep(self.poll_s)
        raise SwitchError("the model still shows as loaded after it was unloaded")

    def _get_loaded(self, rec: Dict[str, Any], plan: Plan, values: Dict[str, Any], model: str, label: str, smoke: Optional[bool] = None) -> None:
        """Gets `model` loaded with `values`, through whatever the server needs: a reload inside it, or a restart of the server that the program starting it answers by
        starting it again with the new model (and, when that start loads nothing, one more load). Then checks what is served."""
        self._step(rec, "loading", f"loading {label}")
        end = self.clock() + plan.load_s
        need_post, posted, idle, seen_down = True, 0, 0, False
        while True:
            if self.clock() >= end:
                raise SwitchError(f"the model was not loaded after {int(plan.load_s)} s")
            self._beat(rec)
            st = self.loader.status()
            if st is None:                                            # the server does not answer: it is starting again
                if not posted:
                    raise SwitchError("the server does not answer")
                seen_down, rec["restarted"], need_post, idle = True, True, False, 0
                self.sleep(self.poll_s)
                continue
            if st.get("loading") or st.get("phase") in LOADER_BUSY:
                idle = 0
                self.sleep(self.poll_s)
                continue
            if st.get("loaded"):
                break
            if need_post:
                code, data = self.loader.call("POST", "/api/loader/load", {"model": model, "values": values}, timeout=60.0)
                error = (data.get("error") or {}) if isinstance(data, dict) else {}
                if code in (200, 202):
                    posted += 1
                    status = (data or {}).get("status")
                    need_post = False
                    if status == "restarting":                        # the server ends itself; the program that started it starts it again with this model
                        rec["restarted"] = True
                        self._step(rec, "restarting", f"the server restarts to load {label}")
                    elif status == "saved" and "model_on_restart" in ((data or {}).get("notes") or []):
                        rec["restarted"] = True
                        self._step(rec, "restarting", f"the server is restarted to load {label}")
                        self.loader.call("POST", "/api/admin/restart", {}, timeout=30.0)
                elif error.get("code") == "busy":
                    self.sleep(self.poll_s)
                else:
                    raise SwitchError(error.get("message") or f"the server refused the load (it answered {code})")
                continue
            # posted, nothing loaded, nothing loading, the server answers
            if seen_down:                                             # it came back without a model (a start that loads nothing by itself): ask again
                need_post, seen_down = True, False
                continue
            if st.get("phase") == "failed" and st.get("error"):
                raise SwitchError(str(st["error"]))
            idle += 1
            if idle > 5:
                raise SwitchError("the load stopped without a model")
            self.sleep(self.poll_s)
        self._step(rec, "verifying", f"{label} is loaded; checking it")
        served = self.loader.served()
        want, ident = base(model), str(served.get("id") or "").lower()
        if base(served.get("path") or "") != want and ident not in (want, want[:-len(".basalt")]):
            raise SwitchError(f"the server serves {served.get('path') or served.get('id') or 'nothing'}, not {base(model)}")
        if plan.smoke if smoke is None else smoke:
            code, data = self.loader.call("POST", "/v1/chat/completions", {"model": served.get("id") or "", "messages": [{"role": "user", "content": "Reply with the word ok."}],
                                                                           "max_tokens": 4, "temperature": 0}, timeout=180.0)
            if code != 200 or not (data.get("choices") if isinstance(data, dict) else None):
                raise SwitchError(f"the loaded model did not answer a request (the server said {code})")

    def _resume(self, rec: Dict[str, Any], plan: Plan, summary: str) -> None:
        """After a restart the conversations' processes are gone: the ones that were working, and the one that asked, are sent a note and go on from their history."""
        if not rec.get("restarted"):
            return                                                    # a reload inside the server: the conversations were never stopped, their calls waited at the gate
        sessions = {h["id"]: h for h in rec.get("held") or [] if h.get("kind") == "session" and h.get("state") in WORKING}
        if plan.session:
            sessions.setdefault(plan.session, {"id": plan.session, "kind": "session", "state": "asked"})
        if not sessions:
            return
        self._step(rec, "resuming", f"{len(sessions)} conversation(s) told to go on")
        for sid, row in sessions.items():
            text = (f"[harness] The local model switch you asked for is done. {summary} Go on with the task you were on." if sid == plan.session else
                    f"[harness] The local model was switched while you were working, so your last turn was cut off; everything you wrote is kept. {summary} Go on with the task you were on.")
            code, _ = self.loader.call("POST", f"/api/agent/sessions/{sid}/send", {"text": text}, timeout=30.0)
            row["resumed"] = code in (200, 202)
        rec["resumed"] = [s for s, r in sessions.items() if r.get("resumed")]

    # ---- a process that died in the middle -----------------------------------------------------------------------

    def recover(self) -> Optional[Dict[str, Any]]:
        """Called when a harness starts: a journal that says a switch was running whose heartbeat has stopped (its process died) is finished from the engine's own state:
        a model that is loaded and is the target ends it as done; otherwise the target is loaded, and if that cannot be, the previous model."""
        rec = self.journal.read()
        if not rec or rec.get("phase") not in RUNNING or self.journal.running() is not None or not self._lock.acquire(blocking=False):
            return None
        try:
            plan = Plan(**{k: v for k, v in (rec.get("plan") or {}).items() if k in Plan.__dataclass_fields__})
            target, previous = rec.get("target") or {}, rec.get("previous") or {}
            self.gate.close("finishing a model switch whose process ended")
            st = self.loader.status()
            if st is None:
                rec["error"] = "the server did not answer"
                self._step(rec, "failed", rec["error"])
                return rec
            served = self.loader.served() if st.get("loaded") else {}
            try:
                if st.get("loaded") and base(served.get("path") or "") == base(target.get("model") or ""):
                    rec["summary"] = f"The local engine runs {target.get('label')}: the switch had ended when its process stopped."
                    self._step(rec, "done", rec["summary"])
                elif st.get("loaded"):
                    rec["error"] = "the old model is still loaded: the switch had not stopped it"
                    self._step(rec, "failed", rec["error"])
                else:
                    self._get_loaded(rec, plan, target.get("values") or {}, target.get("model") or "", target.get("label") or "", smoke=False)
                    rec["summary"] = f"The local engine runs {target.get('label')}: the harness finished the switch after its process stopped."
                    self._step(rec, "done", rec["summary"])
            except SwitchError as exc:
                rec["error"] = str(exc)
                if previous.get("model"):
                    try:
                        self._get_loaded(rec, plan, previous.get("values") or {}, previous["model"], base(previous["model"]), smoke=False)
                        self._step(rec, "rolled_back", f"{exc}; {base(previous['model'])} is loaded again")
                    except SwitchError as again:
                        self._step(rec, "failed", f"{exc}; and the previous model did not load either: {again}")
                else:
                    self._step(rec, "failed", str(exc))
            return rec
        finally:
            self.gate.open()
            self._lock.release()
