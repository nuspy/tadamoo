"""Makes sure the model a function points at is loaded: the narrow interface to the Qwen Loader that the routes use.

The Loader stays a thing of its own (it loads and starts the weights); a function that is routed to this server asks only this:
*is the model there, and if not, load it with the profile of the route*. The rules:

* already loaded: use it as it is (a route's profile is not applied over a model that is up: reloading loses the conversation);
* loading: wait for it, and say who is waiting;
* nothing loaded: load with the route's profile, else the default profile (Machine Default), and wait; a server that would load its
  last model by itself on the first request is not left to do it;
* the Loader refuses (another big model holds the memory, a load is already running): the refusal is the answer, in the Loader's words;
* never unloads by itself: the only thing that stops a model is `EngineSwitcher` (tadamoo/llm/engine_switch.py), for a switch the person agreed to;
* while that switch runs (`switch_gate.GATE` closed) a call waits here and then finds the new model loaded.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from tadamoo.client import TadamooError
from tadamoo import control_secret
from tadamoo.llm.switch_gate import GATE


class QwenNotReady(TadamooError):
    def __init__(self, message: str) -> None:
        super().__init__(409, message)


class QwenLoader:
    def __init__(self, endpoint: str, api_key: Optional[str] = None, wait_s: float = 900.0, poll_s: float = 2.0,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 on_wait: Optional[Callable[[str], None]] = None) -> None:
        self.endpoint, self.api_key = endpoint.rstrip("/"), api_key
        self.wait_s, self.poll_s, self.sleep, self.clock = wait_s, poll_s, sleep, clock
        self.on_wait = on_wait                           # told what the wait is for ("loading the model for the Chat")

    def _call(self, method: str, path: str, body: Optional[Dict[str, Any]] = None, timeout: float = 10.0) -> Tuple[int, Dict[str, Any]]:
        headers = {"User-Agent": "TaDaMoo/loader"}            # named, so the server answers as for its own piece (the model, not the agent for outside programs)
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        headers.update(control_secret.header_for(self.endpoint))
        data = None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode("utf-8"), "application/json"
        req = urllib.request.Request(self.endpoint + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read().decode("utf-8") or "{}")
            except ValueError:
                return exc.code, {}
        except (urllib.error.URLError, OSError, ValueError):
            return 0, {}

    def call(self, method: str, path: str, body: Optional[Dict[str, Any]] = None, timeout: float = 10.0) -> Tuple[int, Dict[str, Any]]:
        """One request to the server's own API: (HTTP status, JSON body); status 0 when the server does not answer."""
        return self._call(method, path, body, timeout)

    def status(self) -> Optional[Dict[str, Any]]:
        """What the server says of its local model. Another engine that serves in place of Basalt-Plus (Strata) counts as the loaded model: loading
        one for it would stop it."""
        code, data = self._call("GET", "/api/loader/status")
        if code != 200:
            return None
        other = data.get("hosted") if isinstance(data, dict) else None
        return {**data, **{k: other[k] for k in ("loaded", "loading", "max_context") if k in other}} if isinstance(other, dict) else data

    def profiles(self) -> Dict[str, Any]:
        """The server's load profiles: {"load": [{"name", "values", "model"}], "default": name}."""
        code, data = self._call("GET", "/api/profiles")
        return data if code == 200 and isinstance(data, dict) else {}

    def models(self) -> List[Dict[str, Any]]:
        """The model files the server lists as ready to load: {"name", "path", ...}."""
        code, data = self._call("GET", "/api/models", timeout=30.0)
        if code != 200:
            return []
        return [m for m in data.get("models") or [] if isinstance(m, dict) and m.get("role") == "model" and m.get("status") == "ready"]

    def served(self) -> Dict[str, Any]:
        """What the server answers to /v1/models for the loaded model ({} when none): its id and the file it came from."""
        code, data = self._call("GET", "/v1/models")
        rows = data.get("data") if code == 200 and isinstance(data, dict) else None
        return dict(rows[0]) if rows else {}

    def in_flight(self) -> Optional[int]:
        """The requests the model is answering or has queued; None when the server does not say."""
        code, data = self._call("GET", "/v1/status")
        if code != 200 or not isinstance(data, dict):
            return None
        n = (data.get("activity") or {}).get("in_flight", data.get("in_flight"))
        return int(n) if isinstance(n, (int, float)) else None

    def unload(self) -> Tuple[int, Dict[str, Any]]:
        """Asks the server to unload the model between requests; only `EngineSwitcher` calls it."""
        return self._call("POST", "/api/control/unload", {}, timeout=60.0)

    def _profile_values(self, name: str) -> Tuple[Dict[str, Any], str]:
        """(values, model file) of a load profile: the route's, else the server's default."""
        code, data = self._call("GET", "/api/profiles")
        if code != 200:
            return {}, ""
        loads = {p["name"]: p for p in data.get("load", []) if isinstance(p, dict)}
        chosen = loads.get(name) or loads.get(data.get("default") or "")
        if chosen is None:
            return {}, ""
        return dict(chosen.get("values") or {}), chosen.get("model") or ""

    def ensure(self, route: Optional[Dict[str, Any]] = None) -> str:
        """Returns what was done ("loaded", "waited", "started") or raises `QwenNotReady` with the reason."""
        GATE.wait("load the model")                       # a model is being switched: what is loaded after it is the one this call uses
        st = self.status()
        if st is None:
            return "unknown"                              # the server does not answer: the call itself will say so
        if st.get("loaded") and not st.get("loading"):
            return "loaded"
        did = "waited"
        if not st.get("loading"):                         # nothing loaded: the route's profile, else the default one (Machine Default), never the server's last model
            values, model = self._profile_values(str((route or {}).get("profile") or ""))
            body: Dict[str, Any] = {"values": values, "force": True}      # nobody is there to confirm: load even when memory is tight
            if model:
                body["model"] = model
            code, data = self._call("POST", "/api/loader/load", body, timeout=30.0)
            if code not in (200, 202):
                error = (data.get("error") or {}) if isinstance(data, dict) else {}
                if error.get("code") == "busy":
                    did = "waited"                        # a load is already running (someone else started it): wait for it
                else:
                    raise QwenNotReady(error.get("message") or f"the model could not be loaded (the Loader answered {code})")
            else:
                did = "started"
        if self.on_wait:
            self.on_wait("loading the model")
        end = self.clock() + self.wait_s
        while self.clock() < end:
            st = self.status()
            if st and st.get("loaded") and not st.get("loading"):
                return did
            self.sleep(self.poll_s)
        raise QwenNotReady("the model did not finish loading in time")
