"""The watch program: one worker for each enabled camera, the alarm, the sending of recordings, and a status file the Settings page reads.

The settings are read again every second, so switching the watch or the alarm on or off in Settings > Smart Home takes effect at once."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from . import settings, upload
from .alarm import Alarm
from .frames import FrameGrabber
from .motion import MotionDetector
from .person import PersonDetector, ensure_model
from .recorder import RamRecorder

TURN_S = 1.0
UPLOAD_EVERY_S = 30.0
FRAME_FPS = 2.0
FRAME_WIDTH = 960
PERSON_GAP_S = 2.0              # a person out of sight for less than this is still the same visit
STALL_S = 120.0                 # the main loop stuck for this long: the program ends and is started again


class Watchdog(threading.Thread):
    """Ends the program when its main loop has not come round for `limit` seconds, so that Windows starts it again."""

    def __init__(self, limit: float = STALL_S, on_stall: Optional[Callable[[], None]] = None, clock: Callable[[], float] = time.time) -> None:
        super().__init__(daemon=True, name="watchdog")
        self.limit, self.clock = limit, clock
        self.on_stall = on_stall or (lambda: os._exit(3))
        self.last = clock()
        self._off = False

    def beat(self) -> None:
        self.last = self.clock()

    def stop(self) -> None:
        self._off = True

    def check(self) -> bool:
        """True (after calling `on_stall`) when the loop is stuck; also True once it was stopped, which ends the thread."""
        if self._off:
            return True
        if self.clock() - self.last > self.limit:
            self.on_stall()
            return True
        return False

    def run(self) -> None:
        while not self.check():
            time.sleep(5)


class Persistence:
    """True once a person has been in view for `seconds`, allowing short gaps."""

    def __init__(self, seconds: float, gap: float = PERSON_GAP_S) -> None:
        self.seconds, self.gap = seconds, gap
        self.first: Optional[float] = None
        self.last = 0.0

    def feed(self, seen: bool, now: float) -> bool:
        if not seen:
            return False
        if self.first is None or now - self.last > self.gap:
            self.first = now
        self.last = now
        return now - self.first >= self.seconds


class CameraWorker:
    def __init__(self, cam: Dict[str, Any], doc: Dict[str, Any], folder: Path, people: Optional[PersonDetector], alarm: Alarm) -> None:
        self.cam, self.people, self.alarm = cam, people, alarm
        self.key = (cam["url"], cam.get("user"), cam.get("password"), json.dumps(doc["watch"], sort_keys=True))
        url, w = settings.stream_url(cam), doc["watch"]
        self.motion = MotionDetector(w["motion_area"])
        self.persist = Persistence(doc["alarm"]["person_seconds"])
        self.recorder = RamRecorder(url, folder / "recordings", cam["id"], w["pre_s"], w["post_s"], w["max_s"])
        self.grabber = FrameGrabber(url, self.on_frame, FRAME_FPS, FRAME_WIDTH)
        self.state = {"motion": False, "person": False, "motion_at": 0.0, "person_at": 0.0}
        self.armed = False
        self.confidence = doc["alarm"]["person_confidence"]
        self._detect_lock = threading.Lock()

    def start(self) -> None:
        self.recorder.start()
        self.grabber.start()

    def stop(self) -> None:
        self.grabber.stop()
        self.recorder.stop()

    def on_frame(self, frame, now: float) -> None:
        moved = self.motion.feed(frame)
        self.state["motion"] = moved
        if moved:
            self.state["motion_at"] = now
            self.recorder.start_event("motion")
        seen = False
        if self.people is not None and (moved or self.armed):
            with self._detect_lock:
                self.people.confidence = self.confidence
                seen = bool(self.people.people(frame))
        self.state["person"] = seen
        if seen:
            self.state["person_at"] = now
            self.recorder.start_event("person")
        if self.armed and self.persist.feed(seen, now):
            self.alarm.trigger("people", self.cam["name"])

    def status(self) -> Dict[str, Any]:
        now = time.time()
        return {"id": self.cam["id"], "name": self.cam["name"], "frame_age_s": round(now - self.grabber.last, 1) if self.grabber.last else None,
                "error": self.grabber.error or self.recorder.error, "motion": self.state["motion"], "person": self.state["person"],
                "recording": self.recorder.recording, "motion_share": round(self.motion.share, 3)}


class Watch:
    def __init__(self, directory: Path | str, effects: Any, model_dir: Path | str | None = None) -> None:
        self.dir = Path(directory)
        self.folder = self.dir / "camera_watch"
        self.model_dir = Path(model_dir) if model_dir else self.folder / "models"
        self.alarm = Alarm(effects, lambda: settings.load(self.dir))
        self.workers: Dict[str, CameraWorker] = {}
        self._people: Optional[PersonDetector] = None
        self._people_error = ""
        self._upload_at = 0.0
        self._upload_result: Dict[str, Any] = {}
        self.effects = effects
        self._stop = threading.Event()
        self.watchdog = Watchdog()

    def _detector(self, confidence: float) -> Optional[PersonDetector]:
        if self._people is None and not self._people_error:
            try:
                self._people = PersonDetector(ensure_model(self.model_dir), confidence)
            except Exception as e:
                self._people_error = f"{type(e).__name__}: {e}"
        return self._people

    def turn(self) -> Dict[str, Any]:
        doc = settings.load(self.dir)
        wanted = {c["id"]: c for c in doc["cameras"] if c["enabled"]} if doc["watch"]["on"] else {}
        for cid in list(self.workers):
            if cid not in wanted or self.workers[cid].key != self._key(wanted[cid], doc):
                self.workers.pop(cid).stop()
        for cid, cam in wanted.items():
            if cid not in self.workers:
                w = CameraWorker(cam, doc, self.folder, self._detector(doc["alarm"]["person_confidence"]), self.alarm)
                self.workers[cid] = w
                w.start()
        for w in self.workers.values():
            w.armed = doc["alarm"]["armed"]
            w.confidence = doc["alarm"]["person_confidence"]
        if not doc["alarm"]["armed"] and self.alarm.running:
            self.alarm.stop()
        self._upload(doc)
        status = self._status(doc)
        self._write_status(status)
        return status

    @staticmethod
    def _key(cam: Dict[str, Any], doc: Dict[str, Any]) -> tuple:
        return (cam["url"], cam.get("user"), cam.get("password"), json.dumps(doc["watch"], sort_keys=True))

    def _upload(self, doc: Dict[str, Any]) -> None:
        now = time.time()
        if now - self._upload_at < UPLOAD_EVERY_S:
            return
        self._upload_at = now
        up = doc["watch"]["upload"]
        folder = self.folder / "recordings"
        if not folder.exists():
            return
        for sub in [folder, *[p for p in folder.iterdir() if p.is_dir() and p.name != "sent"]]:
            if up["enabled"]:
                self._upload_result = upload.round_(sub, up["target"], doc["watch"]["keep_days"])
            else:
                limit = now - doc["watch"]["keep_days"] * 86400
                for p in sub.glob("*.mp4"):
                    if p.stat().st_mtime < limit:
                        p.unlink()

    def _status(self, doc: Dict[str, Any]) -> Dict[str, Any]:
        return {"pid": os.getpid(), "updated": time.time(), "on": doc["watch"]["on"], "armed": doc["alarm"]["armed"],
                "cameras": [w.status() for w in self.workers.values()],
                "person_detector": "ready" if self._people is not None else (self._people_error or "off"),
                "alarm": {"state": self.alarm.state, "last": self.alarm.last}, "upload": self._upload_result}

    def _write_status(self, status: Dict[str, Any]) -> None:
        target = self.dir / settings.STATUS_FILE
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, target)

    def run(self) -> None:
        self.watchdog.start()
        while not self._stop.is_set():
            try:
                self.turn()
            except Exception as e:
                self.effects.log(f"turn failed: {type(e).__name__}: {e}")
            self.watchdog.beat()
            self._stop.wait(TURN_S)
        self.watchdog.stop()
        for w in self.workers.values():
            w.stop()

    def stop(self) -> None:
        self._stop.set()
        self.alarm.stop()
