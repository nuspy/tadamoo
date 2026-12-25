"""The desktop helper: runs in the person's own session and does, for TaDaMoo's server, what only that session can do.

    python -m tadamoo.desktop.helper              serve the pipe until the session ends (the scheduled task starts it at login)
    python -m tadamoo.desktop.helper --register   create or update the scheduled task that starts it at this user's login
    python -m tadamoo.desktop.helper --unregister remove that task

One request per connection: {"op", "args"} in, {"ok", "result" | "error"} out, as JSON. The operations are a closed list: open an address
(http, https, mailto) or an existing file or folder, start a program with its window, and the computer tools' primitives. What may be
done at all is decided by the server's permissions before it asks; the helper only refuses what is not on its list.
"""
from __future__ import annotations

import argparse
import base64
import dataclasses
import json
import logging
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from multiprocessing.connection import Listener
from pathlib import Path
from typing import Any, Dict, List, Optional

from tadamoo.desktop import TASK_NAME, URL_SCHEMES, data_dir, info_file, key_file, pipe_address, session_id

log = logging.getLogger("tadamoo.desktop")
RUN_WAIT_MAX_S = 3600
# what the computer tools' backend may be asked for: its primitives and the facts it states
OPS = ("ping", "open_url", "open_path", "run_visible", "computer_facts", "computer", "learn_start", "browser_window", "restart")
COMPUTER_METHODS = frozenset(("can_see_cursor", "monitors", "capture", "windows", "focus", "ui_tree", "cursor", "move_to", "button", "wheel", "key", "char",
                              "click", "drag", "scroll", "press", "type_into", "set_value", "lists", "scroll_to", "type_focus", "clipboard_get", "clipboard_set", "tree_note"))


def _plain(value: Any) -> Any:
    """A backend's answer as JSON: dataclasses as objects, tuples as lists, bytes as base64."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    return value


class Helper:
    def __init__(self) -> None:
        self._backends: Dict[str, Any] = {}
        self._lock = threading.Lock()

    def backend(self, choice: str) -> Any:
        from tadamoo.computer.backend import pick_backend
        with self._lock:
            if choice not in self._backends:
                tools = data_dir() / "tools" / "agent-desktop"
                self._backends[choice] = pick_backend(choice if choice in ("auto", "agent-desktop", "native") else "auto", tools)
            return self._backends[choice]

    def do(self, op: str, args: Dict[str, Any]) -> Any:
        if op == "ping":
            return {"session": session_id(), "pid": os.getpid(), "user": os.environ.get("USERNAME", ""), "ops": list(OPS)}
        if op == "open_url":
            url = str(args.get("url") or "")
            if url.split(":", 1)[0].lower() not in URL_SCHEMES:
                raise ValueError("only http, https and mailto addresses are opened")
            os.startfile(url)                                       # type: ignore[attr-defined]
            return "opened"
        if op == "open_path":
            path = Path(str(args.get("path") or ""))
            if not path.is_absolute() or not path.exists():
                raise ValueError(f"there is no file or folder at {path}")
            os.startfile(str(path))                                 # type: ignore[attr-defined]
            return "opened"
        if op == "run_visible":
            command = args.get("command")
            if not isinstance(command, list) or not command or not all(isinstance(c, str) for c in command):
                raise ValueError("command: a list of the program and its arguments")
            cwd = str(args.get("cwd") or "") or None
            from tadamoo.browser_shared import minimized_start
            proc = subprocess.Popen(command, cwd=cwd, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0), **minimized_start(bool(args.get("minimized"))))
            if not args.get("wait"):
                return {"pid": proc.pid}
            try:
                return {"pid": proc.pid, "exit_code": proc.wait(timeout=min(float(args.get("timeout") or RUN_WAIT_MAX_S), RUN_WAIT_MAX_S))}
            except subprocess.TimeoutExpired:
                return {"pid": proc.pid, "exit_code": None, "running": True}
        if op == "learn_start":                                       # the recorder of Learn a Skill, in this session (it watches this person's screen), with no console window
            command = args.get("command")
            if not isinstance(command, list) or command[1:3] != ["-m", "tadamoo.learn.recorder"] or not all(isinstance(c, str) for c in command):
                raise ValueError("command: the Python, -m, tadamoo.learn.recorder and its arguments")
            proc = subprocess.Popen(command, cwd=str(args.get("cwd") or "") or None, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0))
            return {"pid": proc.pid}
        if op == "browser_window":                                    # a minimized browser window is painted for a picture, or minimized again
            from tadamoo.desktop import window
            return window.set_state(int(args.get("pid") or 0), str(args.get("state") or ""), str(args.get("title") or ""))
        if op == "restart":                                           # the helper starts again, with the code that is on disk now: the scheduled task does it after this one ends
            subprocess.Popen(["cmd", "/c", f'timeout /t 3 /nobreak >nul & schtasks /run /tn "{TASK_NAME}"'], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            threading.Timer(1.0, lambda: os._exit(0)).start()
            return "restarting"
        if op == "computer_facts":
            b = self.backend(str(args.get("choice") or "auto"))
            return {"name": b.name, "gestures": bool(b.gestures), "clipboard": bool(b.clipboard), "unavailable": b.unavailable()}
        if op == "computer":
            method = str(args.get("method") or "")
            if method not in COMPUTER_METHODS:
                raise ValueError(f"'{method}' is not a computer primitive")
            b = self.backend(str(args.get("choice") or "auto"))
            attr = getattr(b, method)
            call_args = [tuple(a) if isinstance(a, list) and len(a) == 2 and all(isinstance(x, int) for x in a) else a for a in args.get("args") or []]
            return _plain(attr(*call_args) if callable(attr) else attr)
        raise ValueError(f"'{op}' is not something the desktop helper does")

    def serve(self) -> None:
        key = secrets.token_bytes(32)
        listener = Listener(pipe_address(), family="AF_PIPE", authkey=key)
        _write_private(key_file(), key)
        _write_private(info_file(), json.dumps({"pid": os.getpid(), "session": session_id(), "pipe": pipe_address(), "started": time.time()}).encode("utf-8"))
        log.info("desktop helper: serving %s in session %d", pipe_address(), session_id())
        while True:
            try:
                conn = listener.accept()
            except Exception as e:                                  # a client with a wrong key, or one that gave up: the next one is served
                log.info("desktop helper: a connection was refused (%s)", type(e).__name__)
                continue
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn: Any) -> None:
        try:
            request = json.loads(conn.recv_bytes(1 << 20).decode("utf-8"))
            op, args = str(request.get("op") or ""), request.get("args") if isinstance(request.get("args"), dict) else {}
            try:
                reply = {"ok": True, "result": self.do(op, args)}
            except Exception as e:
                reply = {"ok": False, "error": f"{type(e).__name__}: {e}"}
                log.info("desktop helper: %s failed: %s", op, reply["error"])
            conn.send_bytes(json.dumps(reply).encode("utf-8"))
        except Exception:
            pass
        finally:
            conn.close()


def _write_private(path: Path, data: bytes) -> None:
    """A file in the user's data folder, replaced in one step (its folder is the user's own: other users cannot read it)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name, suffix=".tmp")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def task_xml(pythonw: str, root: str, user: str) -> str:
    """The scheduled task: at this user's logon, in their session, without elevation, started again a minute after it ends badly."""
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")    # noqa: E731
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>TaDaMoo: opens pages, files and windows on this desktop for the TaDaMoo service.</Description></RegistrationInfo>
  <Triggers><LogonTrigger><Enabled>true</Enabled><UserId>{esc(user)}</UserId></LogonTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>{esc(user)}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <RestartOnFailure><Interval>PT1M</Interval><Count>999</Count></RestartOnFailure>
    <Hidden>true</Hidden>
  </Settings>
  <Actions Context="Author"><Exec><Command>{esc(pythonw)}</Command><Arguments>-m tadamoo.desktop.helper</Arguments><WorkingDirectory>{esc(root)}</WorkingDirectory></Exec></Actions>
</Task>
"""


def register(start: bool = True) -> str:
    """Creates or updates the scheduled task for the user running this, and starts it now unless asked not to."""
    root = str(Path(__file__).resolve().parents[2])
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
    user = f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}".strip("\\")
    with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False, encoding="utf-16") as f:
        f.write(task_xml(str(pythonw), root, user))
        xml = f.name
    try:
        done = subprocess.run(["schtasks", "/Create", "/TN", TASK_NAME, "/XML", xml, "/F"], capture_output=True, text=True, errors="replace")
    finally:
        os.unlink(xml)
    if done.returncode:
        raise RuntimeError(f"the scheduled task was not created: {(done.stderr or done.stdout).strip()}")
    if start:
        subprocess.run(["schtasks", "/Run", "/TN", TASK_NAME], capture_output=True, text=True, errors="replace")
    return f"scheduled task «{TASK_NAME}» ready for {user}"


def unregister() -> str:
    done = subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], capture_output=True, text=True, errors="replace")
    return "removed" if done.returncode == 0 else (done.stderr or done.stdout).strip()


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tadamoo.desktop.helper")
    ap.add_argument("--register", action="store_true", help="create or update the scheduled task that starts the helper at this user's login")
    ap.add_argument("--no-start", action="store_true", help="with --register: do not start it now")
    ap.add_argument("--unregister", action="store_true", help="remove the scheduled task")
    a = ap.parse_args(argv)
    if a.register:
        print(register(start=not a.no_start))
        return 0
    if a.unregister:
        print(unregister())
        return 0
    logs = data_dir() / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=str(logs / "desktop-helper.log"), level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        Helper().serve()
    except OSError as e:                                        # the pipe is taken: another helper of this user already serves it
        log.info("desktop helper: not started (%s)", e)
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
