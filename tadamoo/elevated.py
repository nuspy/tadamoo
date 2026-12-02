"""The elevated helper of the TaDaMoo supervisor (tools/windows/supervisor/Elevated.cs), seen from Python.

At the `admin` level of code (tadamoo/exec_level.py) a command should run with administrator rights. When this process already has them
(the server started by the supervisor's service) it runs here as usual; when it has not (the server started as a normal program, the
`tadamoo` terminal) the command is handed to the supervisor, which starts it with its service's full rights and no UAC prompt, and the
answer comes back in the same shape as a local run. Without the supervisor the command runs here, without elevation, as before.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from tadamoo import exec_level

PIPE = r"\\.\pipe\tadamoo-supervisor"
CHECK_EVERY_S = 30.0

_lock = threading.Lock()
_checked = (0.0, False)


def _ask(req: Dict[str, Any], timeout: Optional[float]) -> Dict[str, Any]:
    """One JSON line to the supervisor and its answer; raises OSError when it does not answer within `timeout` seconds."""
    box: Dict[str, Any] = {}

    def talk() -> None:
        try:
            with open(PIPE, "r+b", buffering=0) as pipe:
                pipe.write((json.dumps(req) + "\n").encode("utf-8"))
                data = b""
                while not data.endswith(b"\n"):
                    chunk = pipe.read(65536)
                    if not chunk:
                        break
                    data += chunk
            box["answer"] = json.loads(data.decode("utf-8") or "{}")
        except (OSError, ValueError) as exc:
            box["error"] = exc

    thread = threading.Thread(target=talk, daemon=True, name="supervisor-pipe")
    thread.start()
    thread.join(timeout)
    if "answer" in box:
        return box["answer"]
    raise OSError(str(box.get("error") or "the supervisor did not answer in time"))


def available() -> bool:
    """Whether the supervisor answers and runs elevated (asked again at most every CHECK_EVERY_S seconds)."""
    global _checked
    if os.name != "nt":
        return False
    with _lock:
        at, ok = _checked
        if time.monotonic() - at < CHECK_EVERY_S:
            return ok
    try:
        ok = bool(_ask({"cmd": "status"}, 3.0).get("elevated"))
    except OSError:
        ok = False
    with _lock:
        _checked = (time.monotonic(), ok)
    return ok


def wanted() -> bool:
    """The code should run elevated and only the supervisor can give it that."""
    return exec_level.current() == "admin" and not exec_level.is_elevated() and available()


def run(argv: Optional[List[str]] = None, command_line: Optional[str] = None, cwd: str = "", env: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None, stdin_text: Optional[str] = None, max_output: int = 0, cancel: Optional[threading.Event] = None) -> Dict[str, Any]:
    """Runs a program through the supervisor: `argv`, or `command_line` (the program and its raw arguments as one string). The answer has
    exit_code, stdout, stderr, timed_out, cancelled, truncated and seconds; a supervisor that does not answer is exit_code -1 with the reason."""
    rid = uuid.uuid4().hex
    req: Dict[str, Any] = {"cmd": "run", "id": rid, "cwd": cwd}
    if argv:
        req["argv"] = list(argv)
    else:
        exe, _, args = (command_line or "").strip().partition(" ")
        req["exe"], req["args"] = exe.strip('"'), args
    if env is not None:
        req["env"] = dict(env)
    if timeout is not None and timeout != float("inf"):
        req["timeout_s"] = float(timeout)
    if stdin_text is not None:
        req["stdin"] = stdin_text
    if max_output:
        req["max_output"] = int(max_output)
    box: Dict[str, Any] = {}
    thread = threading.Thread(target=lambda: box.update(answer=_try(req)), daemon=True, name="supervisor-run")
    thread.start()
    while thread.is_alive():
        thread.join(0.2)
        if cancel is not None and cancel.is_set():
            try:
                _ask({"cmd": "cancel", "id": rid}, 5.0)
            except OSError:
                pass
            thread.join(10.0)
            break
    out = box.get("answer") or {"exit_code": -1, "stdout": "", "stderr": "the supervisor did not answer", "cancelled": bool(cancel and cancel.is_set())}
    if "error" in out:
        out = {"exit_code": -1, "stdout": "", "stderr": f"the supervisor refused the run: {out['error']}"}
    return out


def _try(req: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return _ask(req, None)
    except OSError as exc:
        return {"exit_code": -1, "stdout": "", "stderr": f"the supervisor did not answer: {exc}"}
