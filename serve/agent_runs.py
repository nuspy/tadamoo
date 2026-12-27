"""Starts the agent from the server's pages, watches it and stops it.

The agent is the separate process `python -m tadamoo`; this only launches it with the choices made on the page,
keeps its progress lines in a log, reads its result file, and records how it ended. A run that is still going when the server ends is killed with it.
"""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Any, Dict, List, Optional

from serve import ROOT
from serve.approvals import ApprovalBoard
from serve.util.files import write_json
from tadamoo.taskboard import TaskBoard
from serve.util import peer
from serve.util.winjob import contain

MODES = ("plan", "read_only", "default", "auto")
KEEP_RUNS = 50
SHOWN_CHARS = 300
LOG_TAIL_BYTES = 65_536
RUNS_FILE = "agent_runs.json"


class RunError(ValueError):
    """A run that cannot be started or stopped: a message fit for the person, and a code the page can translate."""

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


class RunBusy(RunError):
    pass


def _kill_tree(proc: "subprocess.Popen[bytes]") -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        else:
            import signal
            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


class AgentRunner:
    def __init__(self, directory: str | Path, endpoint: str, api_key: str = "", boards: Optional[Callable[[Any], TaskBoard]] = None,
                 board: Optional[ApprovalBoard] = None, python: Optional[str] = None, root: Path = ROOT,
                 persistence_file: Optional[Path] = None) -> None:
        self.directory = Path(directory)
        self.endpoint = endpoint
        self.api_key = api_key
        self.boards = boards                                    # the register of the folder a run works in
        self.board = board
        self.persistence_file = persistence_file                # the person's choice for "work until done": a run reads it as a conversation does
        self.python = python or sys.executable
        self.root = Path(root)
        self._lock = threading.RLock()
        self._procs: Dict[str, "subprocess.Popen[bytes]"] = {}
        self.runs: List[Dict[str, Any]] = self._load()
        peer.add_provider(self.agent_pids)

    # -- records ---------------------------------------------------------------------------------------

    def _load(self) -> List[Dict[str, Any]]:
        try:
            data = json.loads((self.directory / RUNS_FILE).read_text(encoding="utf-8"))
            runs = data.get("runs") if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            runs = None
        runs = [r for r in (runs or []) if isinstance(r, dict) and r.get("id")]
        for run in runs:
            if run.get("status") == "running":              # the server ended while it ran, and took it along
                run["status"], run["ended"] = "interrupted", run.get("ended") or time.time()
        return runs[-KEEP_RUNS:]

    def _save(self) -> None:
        write_json(self.directory / RUNS_FILE, {"schema": "1.0", "runs": self.runs[-KEEP_RUNS:]})

    def _log_path(self, run_id: str) -> Path:
        return self.directory / "runs" / f"{run_id}.log"

    def _result_path(self, run_id: str) -> Path:
        return self.directory / "runs" / f"{run_id}.json"

    def _pid_path(self, run_id: str) -> Path:
        return self.directory / "runs" / f"{run_id}.pid"

    def agent_pids(self) -> List[int]:
        """The process ids of the agents running now, as each one wrote them."""
        with self._lock:
            ids = [rid for rid, proc in self._procs.items() if proc.poll() is None]
        out: List[int] = []
        for rid in ids:
            try:
                out.append(int(self._pid_path(rid).read_text(encoding="ascii").strip()))
            except (OSError, ValueError):
                continue
        return out

    def view(self) -> Dict[str, Any]:
        with self._lock:
            runs = [dict(r) for r in reversed(self.runs)]
            return {"runs": runs, "active": next((r["id"] for r in runs if r["status"] == "running"), None)}

    def get(self, run_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return next((dict(r) for r in self.runs if r["id"] == run_id), None)

    def log(self, run_id: str, lines: int = 300) -> Dict[str, Any]:
        if self.get(run_id) is None:
            raise RunError("That run is not in the list any more.", "gone")
        path = self._log_path(run_id)
        try:
            size = path.stat().st_size
            with open(path, "rb") as f:
                f.seek(max(0, size - LOG_TAIL_BYTES))
                text = f.read().decode("utf-8", errors="replace")
        except OSError:
            return {"text": "", "truncated": False}
        tail = text.splitlines()[-max(1, min(int(lines), 2000)):]
        return {"text": "\n".join(tail), "truncated": size > LOG_TAIL_BYTES or len(tail) < len(text.splitlines())}

    # -- going back ------------------------------------------------------------------------------------

    def _workspace_of(self, run_id: str) -> tuple:
        run = self.get(run_id)
        if run is None:
            raise RunError("That run is not in the list any more.", "gone")
        path = Path(run["workspace"])
        if not path.is_dir():
            raise RunError("The folder of that run is not there any more.", "folder_not_found")
        from tadamoo.stack import data_dir_for                # imported here: the pages do not need the agent to be installed
        return path, data_dir_for(path)

    def checkpoints(self, run_id: str) -> List[Dict[str, Any]]:
        """The checkpoints of the folder a run worked in, with what happened after each (see tadamoo.rewind)."""
        from tadamoo.rewind import checkpoint_report
        path, data = self._workspace_of(run_id)
        return [{**cp, "after": cp["after"][-8:]} for cp in checkpoint_report(data, path)]

    def rewind(self, run_id: str, checkpoint_id: Any) -> Dict[str, Any]:
        """Puts the files back to a checkpoint; a run still working is stopped first, and the actions that stay done are returned as `not_undone`."""
        from tadamoo.rewind import checkpoint_report, rewind
        path, data = self._workspace_of(run_id)
        with self._lock:
            for r in [r for r in self.runs if r["status"] == "running"]:
                try:
                    self.stop(r["id"])
                except RunError:
                    pass
            target = next((c for c in checkpoint_report(data, path) if c["id"] == checkpoint_id), None)
            if target is None:
                raise RunError("That checkpoint is not there any more.", "no_checkpoint")
            try:
                return {**rewind(data, path, checkpoint_id), "not_undone": target["not_undone"]}
            except (OSError, ValueError) as exc:
                raise RunError(f"Could not go back: {exc}", "rewind_failed") from None

    # -- starting and stopping -------------------------------------------------------------------------

    @staticmethod
    def check_workspace(workspace: Any) -> Path:
        if not isinstance(workspace, str) or not workspace.strip():
            raise RunError("Choose the folder the agent works in.", "folder_missing")
        path = Path(workspace.strip()).expanduser()
        if not path.is_absolute():
            raise RunError("Give the full path of the folder, for example D:\\projects\\site.", "folder_relative")
        if not path.is_dir():
            raise RunError(f"That folder does not exist: {path}", "folder_not_found")
        return path.resolve()

    def command(self, run_id: str, goal: str, path: Path, mode: str, max_turns: int, rules: List[str]) -> List[str]:
        """The agent's process for one run, with the choices made on the page."""
        command = [self.python, "-m", "tadamoo", f"--prompt={goal.strip()}", "--workspace", str(path), "--endpoint", self.endpoint,
                   "--permission-mode", mode, "--max-turns", str(max_turns), "--progress", "--result-file", str(self._result_path(run_id)),
                   "--run-id", run_id, "--ask-server",
                   "--pid-file", str(self._pid_path(run_id))]
        if self.persistence_file:
            command += ["--persistence-file", str(self.persistence_file)]
        for rule in rules:
            command += ["--allow", rule.strip()]
        return command

    def start(self, workspace: Any, goal: Any, mode: Any = "auto", allow: Any = None, max_turns: Any = -1) -> Dict[str, Any]:
        path = self.check_workspace(workspace)
        if not isinstance(goal, str) or not goal.strip():
            raise RunError("Write what the agent should do.", "goal_missing")
        if mode not in MODES:
            raise RunError("The mode must be one of: " + ", ".join(MODES) + ".", "bad_mode")
        rules = allow if isinstance(allow, list) else []
        if any(not isinstance(r, str) or not r.strip() or len(r) > 200 or "\n" in r for r in rules):
            raise RunError("Allow rules are lines of text.", "bad_rules")
        if not isinstance(max_turns, int) or isinstance(max_turns, bool) or max_turns == 0 or max_turns < -1:
            raise RunError("The number of steps is -1 for no limit, or a whole number from 1.", "bad_steps")

        with self._lock:
            run_id = secrets.token_hex(3)
            log_path = self._log_path(run_id)
            log_path.parent.mkdir(parents=True, exist_ok=True)
            command = self.command(run_id, goal, path, mode, max_turns, rules)
            env = dict(os.environ)
            env.update({"PYTHONUTF8": "1", "PYTHONPATH": str(self.root), "TADAMOO_COMPRESS": "1"})
            if self.api_key:
                env["TADAMOO_API_KEY"] = self.api_key
            flags = (subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if os.name == "nt" else 0
            with open(log_path, "wb") as log:
                try:
                    proc = subprocess.Popen(command, cwd=str(self.root), env=env, stdin=subprocess.DEVNULL, stdout=log,
                                            stderr=subprocess.STDOUT, creationflags=flags, start_new_session=(os.name != "nt"))
                except OSError as exc:
                    raise RunError(f"The agent could not be started: {exc.strerror or exc}", "start_failed") from None
            contain(proc)
            run = {"id": run_id, "workspace": str(path), "goal": goal.strip()[:SHOWN_CHARS], "mode": mode, "status": "running",
                   "started": time.time(), "ended": None, "exit_code": None, "summary": "", "stop_reason": "", "pid": proc.pid,
                   "allow": [r.strip() for r in rules]}
            self.runs.append(run)
            self._procs[run_id] = proc
            self._save()
        threading.Thread(target=self._watch, args=(run_id, proc), daemon=True).start()
        return dict(run)

    def stop(self, run_id: str) -> Dict[str, Any]:
        with self._lock:
            run = next((r for r in self.runs if r["id"] == run_id), None)
            proc = self._procs.get(run_id)
            if run is None:
                raise RunError("That run is not in the list any more.", "gone")
            if run["status"] != "running" or proc is None:
                raise RunError("That run is not running.", "not_running")
            run["stop_requested"] = True
        _kill_tree(proc)
        return self.get(run_id) or {}

    def _watch(self, run_id: str, proc: "subprocess.Popen[bytes]") -> None:
        code = proc.wait()
        try:
            text = self._log_path(run_id).read_bytes()[-LOG_TAIL_BYTES:].decode("utf-8", errors="replace")
        except OSError:
            text = ""
        try:
            result = json.loads(self._result_path(run_id).read_text(encoding="utf-8"))
            result = result if isinstance(result, dict) else {}
        except (OSError, json.JSONDecodeError):
            result = {}
        with self._lock:
            run = next((r for r in self.runs if r["id"] == run_id), None)
            self._procs.pop(run_id, None)
            if run is None:
                return
            stopped, workspace = bool(run.pop("stop_requested", False)), run["workspace"]
            run["ended"], run["exit_code"] = time.time(), code
            run["stop_reason"] = str(result.get("stop_reason") or "")
            run["summary"] = str(result.get("final_output") or result.get("error") or "")[:SHOWN_CHARS]
            if stopped:
                run["status"] = "stopped"
            elif code == 0:
                run["status"] = "done"
            else:
                run["status"] = "failed"
                run["summary"] = run["summary"] or _last_line(text)
            self._save()
        if self.board:
            self.board.refuse_all(run_id)
        self._close_task(run_id, stopped, workspace)

    def _close_task(self, run_id: str, stopped: bool, workspace: str) -> None:
        """The agent reports its own end (a finished run's task is deleted, a failed one stays blocked, with the reason); when it could not (it was killed or crashed) it is ended here:
        a stopped run's task is deleted, any other is blocked."""
        if self.boards is None:
            return
        board, task_id = self.boards(workspace), f"agent-{run_id}"
        if any(t["id"] == task_id for t in board.view()):
            board.report(task_id, "closed" if stopped else "failed", "" if stopped else "The agent ended without saying how.")


def _last_line(text: str) -> str:
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    return lines[-1][:SHOWN_CHARS] if lines else ""
