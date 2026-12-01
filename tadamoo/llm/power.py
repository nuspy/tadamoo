"""The models that run on this PC and unload by themselves when nobody asks them: what a call does before it reaches one (wake it, start it again) and how long it keeps one.

LM Studio keeps its own timer: the request carries `ttl` in seconds and LM Studio unloads the model when that time passes without a request, then loads it again on the next
one. vLLM has a sleep mode (`POST /sleep?level=1`, `POST /wake_up`, `GET /is_sleeping`) that is there only when the server was started with it; the idle side
(serve/local_power.py) closes the process when it is not. llama.cpp is started and stopped by TaDaMoo itself.
Every function here is best effort: a failure is left to the call itself, which then says what is wrong.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

DEFAULT_VLLM = "http://127.0.0.1:8000/v1"
START_WAIT_S = 300.0


def root_of(base_url: str) -> str:
    """The address of the server itself: the provider's base address without its `/v1`."""
    base = (base_url or "").strip().rstrip("/")
    return base[:-3] if base.endswith("/v1") else base


def _http(method: str, url: str, timeout: float = 5.0) -> tuple:
    """(status, JSON body or {}); status 0 when nothing answers."""
    req = urllib.request.Request(url, data=b"" if method == "POST" else None, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            try:
                return resp.status, (json.loads(raw) if raw.strip() else {})
            except ValueError:
                return resp.status, {}
    except urllib.error.HTTPError as exc:
        return exc.code, {}
    except (urllib.error.URLError, OSError, ValueError):
        return 0, {}


def lmstudio_ttl(prov: Dict[str, Any]) -> Optional[int]:
    """The seconds LM Studio keeps the model without a request, for a provider set to unload when idle; None otherwise."""
    if prov.get("type") != "lmstudio" or not prov.get("auto_unload"):
        return None
    return max(60, int(float(prov.get("idle_minutes") or 10) * 60))


def vllm_up(root: str) -> bool:
    return _http("GET", root + "/health", 3.0)[0] == 200


def vllm_sleeping(root: str) -> Optional[bool]:
    """True or False when the server has the sleep endpoints, None when it has not (it was not started with sleep mode)."""
    status, body = _http("GET", root + "/is_sleeping", 3.0)
    return bool(body.get("is_sleeping")) if status == 200 else None


def vllm_sleep(root: str) -> bool:
    return _http("POST", root + "/sleep?level=1", 60.0)[0] == 200


def vllm_wake(root: str) -> bool:
    return _http("POST", root + "/wake_up", 120.0)[0] == 200


def _wait(until: Callable[[], bool], seconds: float, poll: float = 2.0, sleep: Callable[[float], None] = time.sleep) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if until():
            return True
        sleep(poll)
    return until()


def start_detached(command: str) -> None:
    """A command of the person's, run on its own: it keeps going when the conversation that asked for it ends."""
    flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if sys.platform == "win32" else 0
    subprocess.Popen(command, shell=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=flags, start_new_session=sys.platform != "win32")


def _vllm_ready(prov: Dict[str, Any]) -> None:
    root = root_of(prov.get("base_url") or DEFAULT_VLLM)
    if not vllm_up(root):
        command = str(prov.get("start_command") or "").strip()
        if command:
            start_detached(command)
            _wait(lambda: vllm_up(root), START_WAIT_S)
        return
    if vllm_sleeping(root):
        vllm_wake(root)


def _llamacpp_ready(prov: Dict[str, Any], server_url: str, api_key: Optional[str]) -> None:
    """llama-server is started by this server with the settings it saved; it is asked to do it again when it was stopped for being idle."""
    root = root_of(prov.get("base_url") or "")
    if not root or _http("GET", root + "/health", 3.0)[0] == 200 or not server_url:
        return
    req = urllib.request.Request(root_of(server_url).rstrip("/") + "/api/llamacpp/start-saved", data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {api_key}"} if api_key else {})})
    try:
        urllib.request.urlopen(req, timeout=30).read()
    except (urllib.error.URLError, OSError, ValueError):
        pass                                             # already starting, or nothing saved to start: the wait below tells
    _wait(lambda: _http("GET", root + "/health", 3.0)[0] == 200, 180.0)


def before_call(prov: Dict[str, Any], ledger: Any, server_url: str = "", api_key: Optional[str] = None) -> None:
    """Called before a request goes to a provider: the idle time starts again, and a model that was put to sleep or closed is brought back."""
    try:
        if not prov.get("auto_unload"):
            return
        ledger.touch(prov["id"])
        if prov.get("type") == "vllm":
            _vllm_ready(prov)
        elif prov.get("type") == "llamacpp":
            _llamacpp_ready(prov, server_url, api_key)
    except Exception:                                    # the call itself says what is wrong
        pass


def listener_pids(port: int) -> list:
    try:
        import psutil
        return sorted({c.pid for c in psutil.net_connections(kind="tcp") if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port and c.pid})
    except Exception:
        return []


def close_listener(port: int, name_has: str = "vllm") -> list:
    """Ends the program that listens on the port, and what it started, but only when its command line names `name_has`: another program on that port is left alone.
    Returns the pids ended."""
    ended: list = []
    try:
        import psutil
    except ImportError:
        return ended
    for pid in listener_pids(port):
        try:
            proc = psutil.Process(pid)
            if name_has not in " ".join(proc.cmdline()).lower():
                continue
            family = proc.children(recursive=True) + [proc]
            for p in family:
                try:
                    p.terminate()
                except psutil.Error:
                    pass
            _, alive = psutil.wait_procs(family, timeout=15)
            for p in alive:
                try:
                    p.kill()
                except psutil.Error:
                    pass
            ended.append(pid)
        except psutil.Error:
            continue
    return ended


def port_of(base_url: str, default: int) -> int:
    try:
        return urlparse(base_url).port or default
    except ValueError:
        return default
