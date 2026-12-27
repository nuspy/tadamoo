"""The models on this PC that unload by themselves when nobody uses them, and the server in standby that loads the Machine Default when a prompt comes.

`Power.check` runs every half minute for the providers set to unload when idle (Models > Providers):
* TaDaMoo (this server): the engine ends between requests, as `Service.unload` does, after the minutes set; with no provider "TaDaMoo (this server)" in the
  list it still does, after the default minutes, so a model nobody uses never keeps the memory;
* llama.cpp: llama-server, which this server started, is stopped;
* vLLM: it is put to sleep (`/sleep`), which frees the GPU and keeps the server, or, when it was not started with sleep mode, closed;
* LM Studio keeps its own timer: every request carries `ttl` (tadamoo/llm/power.py), so nothing is done here.
`wake_default` is what a prompt does to a server in standby: the Machine Default loads, but only when the chat function points at the local engine; with a provider
outside the PC chosen for it, the prompt goes there and the PC keeps its GPU.
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from tadamoo.llm import power
from tadamoo.llm.store import IDLE_DEFAULT_MINUTES

CHECK_EVERY_S = 30.0
THIS_SERVER = {"id": "", "type": "basalt", "name": "TaDaMoo (this server)", "auto_unload": True, "idle_minutes": IDLE_DEFAULT_MINUTES}


class Power:
    def __init__(self, registry: Any, ledger: Any, svc: Any, llama: Optional[Callable[[], Any]] = None, clock: Callable[[], float] = time.time,
                 log: Callable[[str], None] = lambda text: print(f"[server] {text}", flush=True)) -> None:
        self.registry, self.ledger, self.svc, self.clock, self.log = registry, ledger, svc, clock, log
        self.llama = llama
        self.started = clock()
        self.asleep: Dict[str, float] = {}                 # vLLM providers put to sleep by this server -> when

    def _idle_s(self, prov: Dict[str, Any]) -> float:
        return float(prov.get("idle_minutes") or IDLE_DEFAULT_MINUTES) * 60.0

    def _quiet_since(self, prov: Dict[str, Any]) -> float:
        """How long the provider has had no request: from the last one, or from when this server started when it has had none since."""
        return self.clock() - max(self.ledger.last_used(prov["id"]), self.started)

    def check(self) -> List[str]:
        """One pass; the actions taken, as short words (for the log and the tests)."""
        done: List[str] = []
        provs = list(self.registry.load().get("providers", []))
        if not any(p.get("type") == "basalt" for p in provs):
            provs.append(THIS_SERVER)
        for prov in provs:
            if not prov.get("auto_unload"):
                continue
            kind, idle = prov.get("type"), self._idle_s(prov)
            try:
                if kind == "basalt":
                    if self.svc.unload(idle_for=idle) == "unloaded":
                        done.append("basalt:unloaded")
                elif kind == "llamacpp" and self.llama is not None:
                    mgr = self.llama()
                    if mgr._alive() and self._quiet_since(prov) >= idle:
                        mgr.stop()
                        self.log(f"llama.cpp stopped after {idle / 60:g} min idle")
                        done.append("llamacpp:stopped")
                elif kind == "vllm" and self._quiet_since(prov) >= idle:
                    done.extend(self._vllm(prov))
            except Exception as exc:                       # a program that does not answer must not stop the others from being looked at
                self.log(f"unload when idle: {prov.get('name') or kind}: {exc}")
        return done

    def _vllm(self, prov: Dict[str, Any]) -> List[str]:
        root = power.root_of(prov.get("base_url") or power.DEFAULT_VLLM)
        if not power.vllm_up(root):
            return []
        sleeping = power.vllm_sleeping(root)
        if sleeping:
            return []
        if sleeping is False and power.vllm_sleep(root):
            self.asleep[prov["id"]] = self.clock()
            self.log(f"vLLM put to sleep after {self._idle_s(prov) / 60:g} min idle")
            return ["vllm:asleep"]
        ended = power.close_listener(power.port_of(root, 8000))        # no sleep mode in this server: its process is closed
        if ended:
            self.log(f"vLLM closed after {self._idle_s(prov) / 60:g} min idle (it was not started with sleep mode)")
            return ["vllm:closed"]
        return []

    def run(self, stop: Optional[threading.Event] = None) -> None:
        stop = stop or threading.Event()
        while not stop.wait(CHECK_EVERY_S):
            self.check()

    def start(self) -> threading.Thread:
        thread = threading.Thread(target=self.run, daemon=True, name="unload-when-idle")
        thread.start()
        return thread


def chat_is_local(registry: Any) -> bool:
    """Whether the Primary model is the engine of this server and the chat function is on it, not on a provider outside the PC."""
    try:
        return registry.basalt_primary() and registry.resolve_route("chat")[0] is None
    except Exception:
        return False


FAILED_START = "start-failed.json"


def remember_failed_start(model: str, why: str) -> None:
    """A start asked to load `model` ended on an error: no model loads by itself until the Loader's next Load."""
    from serve import userdata
    try:
        userdata.path(FAILED_START).write_text(json.dumps({"model": model, "error": why, "at": time.time()}), encoding="utf-8")
    except OSError:
        pass


def failed_start() -> Optional[Dict[str, Any]]:
    """{"model", "error", "at"} of the start that failed and was not followed by a Load or a ready server; None otherwise."""
    from serve import userdata
    try:
        data = json.loads(userdata.path(FAILED_START).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def forget_failed_start() -> None:
    from serve import userdata
    try:
        userdata.path(FAILED_START).unlink()
    except OSError:
        pass


def load_at_start(svc: Any, registry: Any) -> bool:
    """The server started with no model (standby): when the Primary model is this engine and the chat is on it, the Machine Default loads
    now, as the first prompt would make it load. Nothing happens when the chat is on a provider outside the PC."""
    if not chat_is_local(registry):
        print("[server] standby: the chat is on a provider, no model loads at start", flush=True)
        return False
    if (failed := failed_start()) is not None:
        print(f"[server] standby: the start of {failed.get('model')} failed ({failed.get('error')}); no model loads until the Loader's Load", flush=True)
        return False
    print("[server] standby: the chat is on this engine, the Machine Default loads now", flush=True)
    return wake_default(svc, registry)


def wake_default(svc: Any, registry: Any, wait_s: float = 900.0, sleep: Callable[[float], None] = time.sleep) -> bool:
    """A prompt reached a server in standby: loads the Machine Default and waits for it. False (and nothing loads) when the chat function is not on the local engine."""
    from serve import engine_host, loader_api
    if not chat_is_local(registry) or failed_start() is not None:
        return False
    if engine_host.HOST.active():                       # another engine serves the local model: loading the default would stop it
        return True
    if not getattr(svc, "standby", False):
        return True
    if not loader_api.sup_of(svc).busy():
        try:
            engine_host.HOST.stop()
            loader_api.autoload(svc)
        except loader_api.Refused:
            return False
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        if not getattr(svc, "standby", False) and svc.loaded():
            return True
        sleep(1.0)
    return False
