"""The tools that let the model ask for the local engine to switch its model or its load profile.

The model only says that it wants the switch and to what. The sequence itself (the calls wait, the old model stops, the new one loads, the load is checked, the open work
goes on) is code that nothing asks a model about (tadamoo/llm/engine_switch.py): during the switch there is no local model to ask. The person does not answer anything:
the switch exists so that the work can change model when they are not at the computer, so it is made at the model's word, in an attended and in an unattended run alike. The
switch runs in a process of its own (tadamoo/engine_switch_job.py), because a different model means a new start of the server and no conversation's process survives that."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from dataclasses import asdict
from typing import Any, Callable, Dict, List, Optional

from tadamoo.client import TadamooError
from tadamoo.llm.engine_switch import EngineSwitcher, Plan
from tadamoo.tools.registry import EffectClass, ToolRegistry

def open_tasks(board: Any) -> Callable[[], List[Dict[str, Any]]]:
    """What a switch writes down before the old model stops: the task register's open tasks, each as it stands."""
    def collect() -> List[Dict[str, Any]]:
        try:
            rows = board.view()
        except Exception:                      # the register is the harness's own file: a switch does not stop because it cannot be read
            return []
        return [{"kind": "task", "id": r.get("id"), "title": r.get("title"), "state": r.get("state")} for r in rows]
    return collect


def spawn_job(endpoint: str, journal: str, rec_id: str, api_key: Optional[str]) -> None:
    """Starts the process that runs the switch, detached: it outlives this conversation and the server."""
    env = dict(os.environ)
    if api_key:
        env["TADAMOO_SWITCH_KEY"] = api_key
    kwargs: Dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen([sys.executable, "-m", "tadamoo.engine_switch_job", "--endpoint", endpoint, "--journal", journal, "--id", rec_id], env=env,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, **kwargs)


_RECOVERED = threading.Event()


class EngineTools:
    def __init__(self, switcher: EngineSwitcher, endpoint: str, api_key: Optional[str], tasks: Callable[[], List[Dict[str, Any]]],
                 session_id: Callable[[], str]) -> None:
        self.switcher, self.endpoint, self.api_key, self.tasks, self.session_id = switcher, endpoint, api_key, tasks, session_id
        self.spawn: Callable[[str, str, str, Optional[str]], None] = spawn_job

    def recover_once(self) -> None:
        """A switch whose process died is ended from the engine's own state: once for the process, on a thread of its own (it may wait for a load)."""
        if _RECOVERED.is_set():
            return
        _RECOVERED.set()
        threading.Thread(target=self.switcher.recover, name="engine-switch-recover", daemon=True).start()


def _listing(d: Dict[str, Any]) -> str:
    rows = [f"Loaded now: {d['current'] or 'nothing'}" + (" (a model is loading)" if d["loading"] else "")]
    rows.append("Models you can switch to: " + (", ".join(f"{m['name']}" + (f" ({m['quant']})" if m.get("quant") else "") for m in d["models"]) or "none listed"))
    rows.append("Load profiles: " + (", ".join(p["name"] + (f" [{p['model']}]" if p["model"] else "") for p in d["profiles"]) or "none")
                + (f"; the default is {d['default_profile']}" if d["default_profile"] else ""))
    sw = d["switch"]
    rows.append(f"The last switch: {sw['phase']}" + (f" - {sw['last']}" if sw["last"] else "") + (f"; {sw['waiting_calls']} call(s) are waiting" if sw["waiting_calls"] else ""))
    return "\n".join(rows)


def register_engine_tools(registry: ToolRegistry, switcher: EngineSwitcher, endpoint: str, api_key: Optional[str],
                          tasks: Callable[[], List[Dict[str, Any]]], session_id: Callable[[], str]) -> EngineTools:
    tools = EngineTools(switcher, endpoint, api_key, tasks, session_id)
    registry.engine_tools = tools                                                # type: ignore[attr-defined]

    def local_models() -> str:
        try:
            return _listing(switcher.describe())
        except TadamooError as exc:
            return f"The local engine cannot be asked: {exc}"

    def switch_local_model(model: str = "", profile: str = "", reason: str = "") -> str:
        model, profile = (model or "").strip(), (profile or "").strip()
        if not model and not profile:
            return "Name the model, the load profile, or both (local_models lists them). Nothing changed."
        if switcher.journal.running() is not None:
            return "A model switch is already running; it is not started twice. Wait for it (local_models says how it stands)."
        what = (model or "the loaded model") + (f" with the load profile {profile}" if profile else "")
        plan = Plan(model=model, profile=profile, reason=reason.strip(), by="agent", session=tools.session_id())
        rec_id = f"sw-{int(time.time())}"
        # the first record closes the gate for every process before the one that does the work has started
        switcher.journal.write({"id": rec_id, "phase": "planned", "plan": asdict(plan), "steps": [], "target": {"label": what}, "held": tools.tasks(), "started": time.time()})
        try:
            tools.spawn(tools.endpoint, str(switcher.journal.path), rec_id, tools.api_key)
        except OSError as exc:
            rec = switcher.journal.read() or {}
            rec.update(phase="failed", error=f"the process that makes the switch did not start: {exc}")
            switcher.journal.write(rec)
            return f"The switch did not start: {exc}. Nothing changed."
        return (f"The switch to {what} is started and the harness makes it by itself (the old model stops, the new one loads and is checked). Your next calls wait for it. "
                "Do nothing else in this turn: end it with one short sentence. If the server has to start again for it, this conversation stops and the harness tells you to go on "
                "when the new model is ready; local_models says how the switch ended.")

    obj = lambda props, req: {"type": "object", "properties": props, "required": req}
    registry.register("local_models", "Says which model the local engine has loaded, which models and load profiles there are to switch to, and how the last switch ended.",
                      obj({}, []), EffectClass.PURE, local_models)
    registry.register("switch_local_model",
                      "Switches the model and/or the load profile of the local engine (the one running this conversation) when the work needs another model or other settings. "
                      "Say only what to switch to: the harness does the whole change by itself, without asking anyone (the calls to the engine wait, the old model stops, the new one "
                      "loads and is checked, the open work goes on). Use local_models first for the names. 'model' is a model's name or file; 'profile' is a load profile's name; "
                      "give either or both. After it returns, end your turn: you are talking to the new model when you go on.",
                      obj({"model": {"type": "string"}, "profile": {"type": "string"}, "reason": {"type": "string", "description": "Why, in a sentence: the person sees it"}}, []),
                      EffectClass.REVERSIBLE, switch_local_model)
    return tools
