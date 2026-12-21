"""A recording of what the person did: a folder in the user data, `learn/<id>/`, with

    meta.json      who, when, the language, what the recorder could and could not see
    events.jsonl   one event per line; `t` is the seconds from the start; lines may be out of order by a fraction of a second (read them with `read`, which sorts)
    status.json    what the recorder says about itself while it runs (state, seconds, events, notes)
    control.jsonl  commands for the recorder, one per line: pause, resume, mark, stop (appended by the server, read by the recorder)
    frames/        small pictures of the elements, kept for the review and removed on the person's say

Event kinds: `window` (app, title, pid, elevated, browser, blind), `page` (url, title: the page a browser shows, when it changes), `click` (button, x, y, element), `text` (field, value, or secret true without a value), `key` (a special key or
a shortcut), `focus`, `value`, `wait`, `narration` (the sentence said and its times), `mark` (variable, loop_start, loop_end, wait, pause, resume, gap), `end`.
An element is {role, name, id, cls, pw, pid, app, window, rect, path} and, in a browser, `web` {role, name, dom_id}; `path` goes from the window down to the element as {role, name}."""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

DIR = "learn"
KINDS = ("window", "page", "click", "text", "key", "focus", "value", "wait", "narration", "mark", "end")


def root() -> Path:
    from serve import userdata
    return Path(userdata.path(DIR))


def new_id(name: str = "") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30]
    return time.strftime("%Y%m%d-%H%M%S") + ("-" + slug if slug else "") + "-" + uuid.uuid4().hex[:4]


def folder(rec_id: str, base: Optional[Path] = None) -> Path:
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}(-[a-z0-9-]*)?-[0-9a-f]{4}", rec_id):
        raise ValueError("not the id of a recording")
    return (base or root()) / rec_id


class EventLog:
    """Appends events; safe to use from several threads."""

    def __init__(self, path: Path, started: Optional[float] = None) -> None:
        self.path = path
        self.t0 = started if started is not None else time.monotonic()
        self._lock = threading.Lock()
        self.count = 0
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(path, "a", encoding="utf-8")

    def now(self) -> float:
        return round(time.monotonic() - self.t0, 3)

    def add(self, kind: str, t: Optional[float] = None, **fields: Any) -> None:
        if kind not in KINDS:
            raise ValueError(f"unknown event kind {kind}")
        line = json.dumps({"kind": kind, "t": self.now() if t is None else round(t, 3), **fields}, ensure_ascii=False)
        with self._lock:
            self._file.write(line + "\n")
            self._file.flush()
            self.count += 1

    def close(self) -> None:
        with self._lock:
            self._file.close()


def read(path: Path) -> List[Dict[str, Any]]:
    """The events of a log, in time order (events written while a slow lookup ran can be a little late in the file)."""
    out: List[Dict[str, Any]] = []
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue                                        # the last line of a run that was cut short
    return sorted(out, key=lambda e: e.get("t", 0))


def write_json(path: Path, data: Dict[str, Any]) -> None:
    """Writes the file whole or not at all; on Windows the replace fails for a moment while someone is reading the old file, so it is tried again."""
    tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    for attempt in range(40):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            time.sleep(0.05)
    tmp.replace(path)


def read_json(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def listing(base: Optional[Path] = None) -> List[Dict[str, Any]]:
    """The recordings, newest first, with what meta.json and status.json say."""
    b = base or root()
    out = []
    if b.is_dir():
        for d in sorted((x for x in b.iterdir() if x.is_dir()), reverse=True):
            meta, status = read_json(d / "meta.json"), read_json(d / "status.json")
            if meta:
                out.append({"id": d.name, **meta, "state": status.get("state", "unknown"), "events": status.get("events", 0), "seconds": status.get("seconds", 0)})
    return out


def commands(path: Path, seen: int) -> "tuple[List[Dict[str, Any]], int]":
    """The commands appended to control.jsonl after the first `seen` lines, and the new count."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return [], seen
    out = []
    for line in lines[seen:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out, len(lines)


def send(rec: Path, **command: Any) -> None:
    with open(rec / "control.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(command, ensure_ascii=False) + "\n")


def iter_kinds(events: List[Dict[str, Any]], *kinds: str) -> Iterator[Dict[str, Any]]:
    return (e for e in events if e.get("kind") in kinds)
