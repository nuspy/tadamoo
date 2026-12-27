"""Process runner for the agent's shell commands.

This is containment of resources and of the environment, not an isolation boundary: a command still
runs with the user's file and network rights. On Windows each command runs in its own job object with a memory
and process cap, and everything it started is killed when it ends or times out. The deny list stops the obvious system-changing tools
wherever they appear as a command word (after `&&`, `|`, `cmd /c`, `powershell -c`, ...), and every
decision to run a command belongs to the permission layer in front of it.
"""
from __future__ import annotations

import contextlib
import math
import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

from tadamoo import elevated, exec_level

from .jobs import CREATE_SUSPENDED, CommandJob

DEFAULT_DENY_COMMANDS = {"reg", "regedit", "schtasks", "sc", "netsh", "runas", "bcdedit", "diskpart", "vssadmin", "wmic"}
WRAPPERS = {"cmd", "powershell", "pwsh", "bash", "sh", "wsl", "start", "call", "env", "sudo", "nohup", "command", "time"}
SAFE_ENV_KEYS = {
    "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC", "PATHEXT", "PYTHONPATH", "USERPROFILE", "HOME",
    "APPDATA", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "LANG", "LC_ALL", "TERM",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS",
}
MAX_TIMEOUT = 600.0
DEFAULT_MAX_MEMORY = 4 << 30      # per command, all its processes together (Windows)
DEFAULT_MAX_PROCESSES = 64
CANCEL_POLL = 0.2                 # how often a running command looks at the cancel event
_SEGMENT_SPLIT = re.compile(r"&&|\|\||[;&|\n\r`<>]|\$\(")
_scope = threading.local()


class CancelScope:
    """What a block of `cancel_scope` tells afterwards: whether a command in it was ended by the event."""

    def __init__(self, event: Optional[threading.Event], tap: Optional[Callable[[str, bytes], None]] = None) -> None:
        self.event = event
        self.tap = tap
        self.cancelled = False


@contextlib.contextmanager
def cancel_scope(event: Optional[threading.Event], tap: Optional[Callable[[str, bytes], None]] = None) -> Iterator[CancelScope]:
    """Commands started by this thread inside the block end, with everything they started, soon after `event` is set. `tap(stream, bytes)`
    sees the output ("out" or "err") as it is written."""
    before = getattr(_scope, "state", None)
    state = _scope.state = CancelScope(event, tap)
    try:
        yield state
    finally:
        _scope.state = before


def cancelled() -> bool:
    """Whether the tool call this thread is running has been told to stop (the person pressed Stop)."""
    state = getattr(_scope, "state", None)
    return bool(state is not None and state.event is not None and state.event.is_set())


def safe_environment(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() in SAFE_ENV_KEYS}
    if extra:
        env.update(extra)
    return env


def command_words(command: str) -> List[str]:
    """Lower-cased stems of every word that can be a program name in the command line."""
    words: List[str] = []
    for segment in _SEGMENT_SPLIT.split(command):
        tokens = [t.strip("\"'()") for t in segment.split()]
        wrapped = False
        for i, tok in enumerate(tokens):
            stem = Path(tok.replace("\\", "/")).stem.lower()
            if i == 0 or wrapped:
                words.append(stem)
            if stem in WRAPPERS:
                wrapped = True
    return words


def blocked_reason(command: str) -> Optional[str]:
    for word in command_words(command):
        if word in DEFAULT_DENY_COMMANDS:
            return (f"Command '{word}' is blocked by sandbox security policy. The programs it blocks, wherever they appear in a command: "
                    f"{', '.join(sorted(DEFAULT_DENY_COMMANDS))}.")
    return None


def kill_tree(proc: "subprocess.Popen[bytes]") -> None:
    try:
        if os.name == "nt":
            from serve.util.wintree import kill_tree as close_tree     # not taskkill /T: it can close a stranger that has the number of a program that ended
            close_tree(proc.pid)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


class _Capped(threading.Thread):
    """Drains a pipe, keeping at most `limit` bytes so a noisy command cannot fill memory."""

    def __init__(self, stream: Any, limit: int, tap: Optional[Callable[[bytes], None]] = None) -> None:
        super().__init__(daemon=True)
        self.stream, self.limit, self.tap = stream, limit, tap
        self.data = bytearray()
        self.truncated = False

    def run(self) -> None:
        for chunk in iter(lambda: self.stream.read1(8192) if hasattr(self.stream, "read1") else self.stream.read(8192), b""):
            if self.tap is not None:
                self.tap(chunk)
            room = self.limit - len(self.data)
            if room > 0:
                self.data += chunk[:room]
            if len(chunk) > max(room, 0):
                self.truncated = True


def _feed(proc: "subprocess.Popen[bytes]", text: str) -> None:
    """Gives the command its input on stdin from a thread, so a command that never reads cannot stall the caller."""
    def write() -> None:
        try:
            proc.stdin.write(text.encode("utf-8"))
            proc.stdin.close()
        except (OSError, ValueError):
            pass
    threading.Thread(target=write, daemon=True).start()


class ProcessSandbox:
    def __init__(self, workspace_root: str | Path, timeout: Optional[float] = 30.0, max_output_bytes: int = 50_000,
                 max_memory_bytes: Optional[int] = DEFAULT_MAX_MEMORY, max_processes: Optional[int] = DEFAULT_MAX_PROCESSES) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.timeout = timeout
        self.max_output_bytes = max_output_bytes
        self.max_memory_bytes = max_memory_bytes
        self.max_processes = max_processes

    def run(
        self,
        command: str,
        extra_env: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        stdin_text: Optional[str] = None,
        argv: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Runs `command` through the shell. With `argv`, that program runs instead (no shell), while the deny list still judges `command`."""
        result: Dict[str, Any] = {"exit_code": 0, "stdout": "", "stderr": "", "success": True, "blocked": False,
                                  "timed_out": False, "truncated": False}
        if not command.strip():
            return result
        free = not exec_level.contained()
        reason = None if free else blocked_reason(command)
        if reason:
            return {**result, "exit_code": -1, "stderr": reason, "success": False, "blocked": True}

        wanted = timeout if timeout is not None else self.timeout
        if wanted is None and not free:
            wanted = 30.0
        limit = math.inf if free and wanted is None else min(max(float(wanted), 1.0), MAX_TIMEOUT) if not free else max(float(wanted), 1.0)
        if free and elevated.wanted():                   # the admin level, and only the supervisor can give it: the command runs there
            shell = None if argv is not None else f'{os.environ.get("COMSPEC", "cmd.exe")} /c "{command}"'
            got = elevated.run(argv=argv, command_line=shell, cwd=str(self.workspace_root), env={**os.environ, **(extra_env or {})},
                               timeout=None if limit == math.inf else limit, stdin_text=stdin_text, max_output=self.max_output_bytes)
            code = got.get("exit_code", -1)
            return {**result, "exit_code": code, "stdout": got.get("stdout", ""), "stderr": got.get("stderr", ""), "success": code == 0,
                    "timed_out": bool(got.get("timed_out")), "truncated": bool(got.get("truncated"))}
        popen_args: Dict[str, Any] = {}
        job = CommandJob(None, None) if free else CommandJob(self.max_memory_bytes, self.max_processes)
        if os.name == "nt":
            popen_args["creationflags"] = (subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
                                           | (CREATE_SUSPENDED if job.active else 0))
        else:
            popen_args["start_new_session"] = True
        try:
            proc = subprocess.Popen(
                argv if argv is not None else command, shell=argv is None, cwd=str(self.workspace_root), env=({**os.environ, **(extra_env or {})} if free else safe_environment(extra_env)),
                stdin=subprocess.DEVNULL if stdin_text is None else subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, **popen_args,
            )
        except Exception as exc:
            job.close()
            return {**result, "exit_code": -1, "stderr": str(exc), "success": False}
        if job.active:
            job.attach(proc)
        scope = getattr(_scope, "state", None)
        tap = getattr(scope, "tap", None)
        out = _Capped(proc.stdout, self.max_output_bytes, (lambda data: tap("out", data)) if tap else None)
        err = _Capped(proc.stderr, self.max_output_bytes, (lambda data: tap("err", data)) if tap else None)
        out.start()
        err.start()
        if stdin_text is not None:
            _feed(proc, stdin_text)
        cancel = scope.event if scope is not None else None
        end = time.monotonic() + limit
        while True:
            try:
                proc.wait(timeout=max(0.0, min(CANCEL_POLL, end - time.monotonic())))
                break
            except subprocess.TimeoutExpired:
                pass
            if cancel is not None and cancel.is_set():
                result["cancelled"] = scope.cancelled = True
            elif time.monotonic() >= end:
                result["timed_out"] = True
            else:
                continue
            kill_tree(proc)                           # first, while the tree can still be followed: the Python of the Microsoft Store starts outside the job
            job.kill()
            proc.wait()
            break
        job.close()                                   # whatever the command left running ends here
        out.join(5)
        err.join(5)
        stderr = err.data.decode("utf-8", errors="replace")
        if result["timed_out"]:
            stderr = (stderr + f"\nCommand timed out after {limit:g} seconds").strip()
        elif result.get("cancelled"):
            stderr = (stderr + "\nCommand stopped: the run was cancelled").strip()
        code = -1 if result["timed_out"] or result.get("cancelled") else proc.returncode
        return {**result, "exit_code": code, "stdout": out.data.decode("utf-8", errors="replace"), "stderr": stderr,
                "success": code == 0, "truncated": out.truncated or err.truncated}
