"""What the server uses to run a recording of Learn a Skill: start the recorder in the person's own session, give it commands, read how it is doing.

The server can run as a service, in session 0, where it sees no screen: the recorder is started through the desktop helper (tadamoo/desktop), which runs in the person's session.
Where the server itself runs in that session it starts the recorder directly. The recorder writes `status.json` twice a second; a state that has not been refreshed for ten seconds
is a recorder that is gone."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from tadamoo.learn import events

ACTIVE = ("starting", "recording", "paused")
STALE_S = 10.0
START_WAIT_S = 25.0
ROOT = Path(__file__).resolve().parents[2]


class LearnError(Exception):
    def __init__(self, code: str, message: str, status: int = 409):
        super().__init__(message)
        self.code, self.status = code, status


def _spawn(argv: List[str], cwd: str) -> int:
    from tadamoo import desktop
    if desktop.outside_desktop():
        from tadamoo.desktop import bridge
        try:
            if "learn_start" not in (bridge.call("ping").get("ops") or []):
                raise LearnError("helper_old", "the desktop helper runs older code and does not know how to start the recorder: it is restarted by the next local release, or by signing out and in")
            return int(bridge.call("learn_start", {"command": argv, "cwd": cwd})["pid"])
        except bridge.DesktopUnavailable as e:
            raise LearnError("no_helper", f"the desktop helper is not running ({e}): it starts when the person signs in") from None
    return subprocess.Popen(argv, cwd=cwd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)).pid


class LearnManager:
    def __init__(self, base: Optional[Path] = None, spawn: Callable[[List[str], str], int] = _spawn, python: str = "") -> None:
        self._base, self._spawn, self.python = base, spawn, python or sys.executable

    @property
    def base(self) -> Path:
        return self._base or events.root()

    # ---- state
    def _status(self, rec: Path) -> Dict[str, Any]:
        status = events.read_json(rec / "status.json")
        if status.get("state") in ACTIVE:
            try:
                age = time.time() - (rec / "status.json").stat().st_mtime
            except OSError:
                age = 1e9
            if age > STALE_S and status.get("state") != "starting":
                status["state"] = "lost"
            elif age > START_WAIT_S + STALE_S:
                status["state"] = "lost"
        return status

    def active(self) -> Optional[str]:
        for item in events.listing(self.base):
            if item.get("state") in ACTIVE and self._status(self.base / item["id"]).get("state") in ACTIVE:
                return item["id"]
        return None

    def info(self) -> Dict[str, Any]:
        rec = self.active()
        recordings = []
        for item in events.listing(self.base):
            state = self._status(self.base / item["id"]).get("state", item.get("state"))
            recordings.append({**item, "state": state})
        return {"active": rec, "status": self._status(self.base / rec) if rec else None, "recordings": recordings[:30], "platform": sys.platform}

    # ---- commands
    def start(self, name: str = "", lang: str = "it") -> Dict[str, Any]:
        if os.name != "nt":
            raise LearnError("platform", "Learn a Skill records on Windows for now", 400)
        if self.active():
            raise LearnError("busy", "a recording is already running")
        rec_id = events.new_id(name)
        rec = self.base / rec_id
        rec.mkdir(parents=True)
        events.write_json(rec / "meta.json", {"name": name, "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "started_epoch": time.time(), "lang": lang, "version": 1})
        events.write_json(rec / "status.json", {"state": "starting", "seconds": 0, "events": 0})
        try:
            self._spawn([self.python, "-m", "tadamoo.learn.recorder", "--dir", str(rec), "--lang", lang], str(ROOT))
        except LearnError:
            events.write_json(rec / "status.json", {"state": "failed", "notes": ["no_recorder"]})
            raise
        end = time.time() + START_WAIT_S
        while time.time() < end:
            state = events.read_json(rec / "status.json")
            if state.get("state") == "recording":
                return {"id": rec_id, **state}
            if state.get("state") == "failed":
                raise LearnError("hook_failed", "the recorder could not install its keyboard and mouse hooks: an antivirus may be guarding them. Add an exception for the program or switch the antivirus off while recording", 500)
            time.sleep(0.2)
        raise LearnError("timeout", "the recorder did not start in time", 504)

    def command(self, cmd: str, **fields: Any) -> Dict[str, Any]:
        rec_id = self.active()
        if not rec_id:
            raise LearnError("idle", "no recording is running", 409)
        events.send(self.base / rec_id, cmd=cmd, **fields)
        return {"id": rec_id, "sent": cmd}

    def stop(self) -> Dict[str, Any]:
        rec_id = self.active()
        if not rec_id:
            raise LearnError("idle", "no recording is running", 409)
        events.send(self.base / rec_id, cmd="stop")
        end = time.time() + 20
        while time.time() < end:
            status = events.read_json(self.base / rec_id / "status.json")
            if status.get("state") in ("stopped", "failed"):
                return {"id": rec_id, **status}
            time.sleep(0.2)
        raise LearnError("timeout", "the recorder did not stop in time", 504)


MANAGER = LearnManager()


def info(_req: Any = None) -> Dict[str, Any]:
    return MANAGER.info()


def start(req: Dict[str, Any]) -> Dict[str, Any]:
    return MANAGER.start(str(req.get("name") or "")[:60], "en" if req.get("lang") == "en" else "it")


def stop(_req: Any = None) -> Dict[str, Any]:
    return MANAGER.stop()


def pause(_req: Any = None) -> Dict[str, Any]:
    return MANAGER.command("pause")


def resume(_req: Any = None) -> Dict[str, Any]:
    return MANAGER.command("resume")


def elevate(_req: Any = None) -> Dict[str, Any]:
    return MANAGER.command("elevate")


def mark(req: Dict[str, Any]) -> Dict[str, Any]:
    return MANAGER.command("mark", name=str(req.get("name") or "variable"), label=str(req.get("label") or "")[:80])
