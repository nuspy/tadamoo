"""What the server uses to run a recording of Learn a Skill: start the recorder in the person's own session, give it commands, read how it is doing.

The server can run as a service, in session 0, where it sees no screen: the recorder is started through the desktop helper (tadamoo/desktop), which runs in the person's session.
Where the server itself runs in that session it starts the recorder directly. The recorder writes `status.json` twice a second; a state that has not been refreshed for ten seconds
is a recorder that is gone."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from tadamoo.learn import draft as drafts, events, narration, publish as publishing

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
    def __init__(self, base: Optional[Path] = None, spawn: Callable[[List[str], str], int] = _spawn, python: str = "", speech: Any = None, skills: Any = None) -> None:
        self._base, self._spawn, self.python = base, spawn, python or sys.executable
        self._speech = speech
        self.skills: Any = skills
        self._narrating: set = set()
        self._lock = threading.Lock()

    @property
    def speech(self) -> Any:
        if self._speech is None:
            from serve import voice_stt
            self._speech = voice_stt.VoiceSpeech()
        return self._speech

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
            recordings.append({**item, "state": state, "narration": events.read_json(self.base / item["id"] / "narration.json")})
        return {"active": rec, "status": self._status(self.base / rec) if rec else None, "recordings": recordings[:30], "platform": sys.platform}

    # ---- commands
    def start(self, name: str = "", lang: str = "it", mic: bool = True) -> Dict[str, Any]:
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
            self._spawn([self.python, "-m", "tadamoo.learn.recorder", "--dir", str(rec), "--lang", lang] + ([] if mic else ["--no-mic"]), str(ROOT))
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
                self.narrate_later(rec_id)
                return {"id": rec_id, **status}
            time.sleep(0.2)
        raise LearnError("timeout", "the recorder did not stop in time", 504)


    # ---- the voice: the sentences the recorder kept become `narration` events
    def narrate_later(self, rec_id: str) -> bool:
        """Starts the transcription of a recording's sentences in the background (False when there are none or it is already running)."""
        rec = self.base / rec_id
        if not (rec / "voice" / "utterances.jsonl").is_file():
            return False
        with self._lock:
            if rec_id in self._narrating:
                return False
            self._narrating.add(rec_id)
        threading.Thread(target=self._narrate_thread, args=(rec_id,), name="learn-narration", daemon=True).start()
        return True

    def _narrate_thread(self, rec_id: str) -> None:
        try:
            self.narrate(rec_id)
        finally:
            with self._lock:
                self._narrating.discard(rec_id)

    def narrate(self, rec_id: str) -> Dict[str, Any]:
        """The words of each sentence, from the voice service one file at a time, written as events at the time the sentence began. What was done before is not done again."""
        rec = self.base / rec_id
        status_file = rec / "narration.json"
        items = []
        for line in (rec / "voice" / "utterances.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                items.append(json.loads(line))
            except ValueError:
                continue
        have = {e.get("audio") for e in events.read(rec / "events.jsonl") if e.get("kind") == "narration"}
        todo = [i for i in items if i["file"] not in have]
        lang = events.read_json(rec / "meta.json").get("lang") or ""
        total, done = len(items), len(items) - len(todo)

        def say(state: str, reason: str = "") -> Dict[str, Any]:
            status = {"state": state, "done": done, "total": total, "reason": reason}
            events.write_json(status_file, status)
            return status
        if not todo:
            return say("done")
        say("running")
        try:
            self.speech.check()
        except Exception as e:                                           # noqa: BLE001 (SpeechError says why the recognizer is not there)
            return say("unavailable", str(e))
        log = events.EventLog(rec / "events.jsonl")
        try:
            for item in todo:
                try:
                    text = str(self.speech.transcribe(rec / item["file"], lang) or "").strip()
                except Exception as e:                                   # noqa: BLE001
                    return say("unavailable", str(e))
                done += 1
                if text:
                    log.add("narration", t=item["t"], end=item["end"], text=text, keywords=narration.keywords(text), audio=item["file"])
                say("running")
        finally:
            log.close()
        return say("done")


MANAGER = LearnManager()


def info(_req: Any = None) -> Dict[str, Any]:
    return MANAGER.info()


def start(req: Dict[str, Any]) -> Dict[str, Any]:
    return MANAGER.start(str(req.get("name") or "")[:60], "en" if req.get("lang") == "en" else "it", req.get("mic") is not False)


def narrate(req: Dict[str, Any]) -> Dict[str, Any]:
    rec_id = str(req.get("id") or "")
    try:
        events.folder(rec_id, MANAGER.base)
    except ValueError:
        raise LearnError("bad_id", "not the id of a recording", 400) from None
    if not (MANAGER.base / rec_id).is_dir():
        raise LearnError("no_recording", "there is no such recording", 404)
    return {"id": rec_id, "started": MANAGER.narrate_later(rec_id)}


def stop(_req: Any = None) -> Dict[str, Any]:
    return MANAGER.stop()


def pause(_req: Any = None) -> Dict[str, Any]:
    return MANAGER.command("pause")


def resume(_req: Any = None) -> Dict[str, Any]:
    return MANAGER.command("resume")


def _recording(req: Dict[str, Any]) -> Path:
    rec_id = str(req.get("id") or "")
    try:
        rec = events.folder(rec_id, MANAGER.base)
    except ValueError:
        raise LearnError("bad_id", "not the id of a recording", 400) from None
    if not (rec / "events.jsonl").is_file():
        raise LearnError("no_recording", "there is no such recording", 404)
    if MANAGER.active() == rec_id:
        raise LearnError("busy", "this recording is still going on")
    return rec


def _view(rec: Path, draft: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": rec.name, "draft": draft, "blockers": drafts.blockers(draft), "questions": drafts.questions(draft), "published": events.read_json(rec / "published.json") or None}


def draft(req: Dict[str, Any]) -> Dict[str, Any]:
    rec = _recording(req)
    return _view(rec, drafts.load(rec, rebuild=bool(req.get("rebuild"))))


def draft_edit(req: Dict[str, Any]) -> Dict[str, Any]:
    rec = _recording(req)
    try:
        work = drafts.edit(drafts.load(rec), req.get("op") if isinstance(req.get("op"), dict) else {})
    except drafts.DraftError as e:
        raise LearnError("draft", str(e), 400) from None
    drafts.save(rec, work)
    return _view(rec, work)


def draft_answer(req: Dict[str, Any]) -> Dict[str, Any]:
    rec = _recording(req)
    choice = req.get("choice")
    try:
        work = drafts.answer(drafts.load(rec), str(req.get("question") or ""), choice if isinstance(choice, int) and not isinstance(choice, bool) else None, str(req.get("text") or ""))
    except drafts.DraftError as e:
        raise LearnError("draft", str(e), 400) from None
    drafts.save(rec, work)
    return _view(rec, work)


def publish(req: Dict[str, Any]) -> Dict[str, Any]:
    """The reviewed draft becomes (or updates) a personal skill."""
    rec = _recording(req)
    work = drafts.load(rec)
    try:
        spec, script = publishing.build(work)
    except drafts.DraftError as e:
        raise LearnError("undecided", str(e), 400) from None
    if MANAGER.skills is None:
        from serve import userdata
        from tadamoo.personal_skills.store import PersonalSkills
        MANAGER.skills = PersonalSkills(userdata.path("personal-skills"))
    from tadamoo.personal_skills.store import SkillError
    before = events.read_json(rec / "published.json")
    try:
        saved = MANAGER.skills.save(spec, script, before.get("slug") if before else None)
    except SkillError as e:
        raise LearnError("skill", str(e), 400) from None
    events.write_json(rec / "published.json", {"slug": saved["slug"], "when": time.strftime("%Y-%m-%dT%H:%M:%S")})
    return {"id": rec.name, "slug": saved["slug"], "name": spec["name"]}


def frame(req: Dict[str, Any]) -> Dict[str, Any]:
    """The small picture of a step, as base64 PNG, for the review page."""
    import base64
    import re
    rec = _recording(req)
    name = str(req.get("file") or "")
    if not re.fullmatch(r"frames/\d{4}\.png", name) or not (rec / name).is_file():
        raise LearnError("no_frame", "there is no such picture", 404)
    return {"png": base64.b64encode((rec / name).read_bytes()).decode("ascii")}


def elevate(_req: Any = None) -> Dict[str, Any]:
    return MANAGER.command("elevate")


def mark(req: Dict[str, Any]) -> Dict[str, Any]:
    return MANAGER.command("mark", name=str(req.get("name") or "variable"), label=str(req.get("label") or "")[:80])
