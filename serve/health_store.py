"""The health data of the watch and of Watch_ECG, kept on the PC for the `watch-health` plugin (skills/plugins/watch-health).

`POST /api/health/ingest` takes {"source": "watch" | "watch_ecg", "records": [{"kind", "at", "id"?, "data"}]} and answers {stored, duplicate, rejected}. `at` is the time of the
measurement in milliseconds since 1970. A kind is a short lowercase name (`vitals`, `ecg_report`, `hrv`, `event`, `spo2`, `temperature`, `protocol`...): the PC does not know the kinds
beforehand, it keeps what it is sent. `GET /api/health` says what is kept (per kind: records, first and last time).

Files: <user data>/health/<kind>.jsonl, one record per line, appended and never rewritten: {"at", "source", "id"?, "data"}. The plugin reads the same files and imports nothing of the server.
A record sent twice (same source, kind, time and id) is kept once, so a client may send again what it is not sure arrived.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

KIND = re.compile(r"[a-z][a-z0-9_]{0,31}")
SOURCE = re.compile(r"[a-z][a-z0-9_]{0,31}")
RECORDS_MAX = 2000                      # per request
RECORD_BYTES_MAX = 1 << 18              # one record: an ECG report with its numbers is far below this
FUTURE_MS = 24 * 3600 * 1000            # a clock that is a day ahead is a wrong clock, not a measurement
SEEN_KEEP = 20000                       # how many of the latest keys of a kind are remembered for the duplicates

NL = b"\n"
_lock = threading.Lock()
_seen: Dict[str, set] = {}


def folder(data: Path) -> Path:
    return Path(data) / "health"


def _key(source: str, at: int, rid: str) -> str:
    return f"{source}|{at}|{rid}"


def _load_seen(path: Path, kind: str) -> set:
    if kind in _seen and _seen[kind] is not None:
        return _seen[kind]
    keys = set()
    for rec in tail(path, SEEN_KEEP):
        keys.add(_key(str(rec.get("source", "")), int(rec.get("at", 0)), str(rec.get("id", ""))))
    _seen[kind] = keys
    return keys


def forget() -> None:
    """Drops what is remembered about the duplicates (a new data folder, a test)."""
    with _lock:
        _seen.clear()


def tail(path: Path, count: int) -> List[Dict[str, Any]]:
    """The last `count` records of a file, oldest first. Reads from the end in blocks, so a year of data costs what the answer costs."""
    if count <= 0:
        return []
    try:
        pos = path.stat().st_size
    except OSError:
        return []
    data = b""
    with open(path, "rb") as fh:
        while pos > 0 and data.count(NL) <= count:
            step = min(1 << 16, pos)
            pos -= step
            fh.seek(pos)
            data = fh.read(step) + data
    lines = data.split(NL)
    if pos > 0:
        lines = lines[1:]                 # the first line of what was read may be cut
    out: List[Dict[str, Any]] = []
    for line in [x for x in lines if x.strip()][-count:]:
        try:
            rec = json.loads(line)
        except ValueError:
            continue                      # a line cut by a crash is skipped, the rest is read
        if isinstance(rec, dict):
            out.append(rec)
    return out


def _check(rec: Any, now_ms: int) -> str:
    """'' when the record can be kept, else the reason."""
    if not isinstance(rec, dict):
        return "a record is a JSON object"
    kind = rec.get("kind")
    if not isinstance(kind, str) or not KIND.fullmatch(kind):
        return "kind: a short lowercase name"
    at = rec.get("at")
    if isinstance(at, bool) or not isinstance(at, int) or at <= 0:
        return "at: milliseconds since 1970"
    if at > now_ms + FUTURE_MS:
        return "at: the time is in the future"
    if not isinstance(rec.get("data"), dict):
        return "data: a JSON object"
    rid = rec.get("id", "")
    if not isinstance(rid, (str, int)) or isinstance(rid, bool) or len(str(rid)) > 80:
        return "id: a short string"
    if len(json.dumps(rec.get("data"), separators=(",", ":"))) > RECORD_BYTES_MAX:
        return "data: too large"
    return ""


def ingest(data: Path, body: Any, now_ms: int | None = None) -> Dict[str, Any]:
    """Keeps the records of a request. A request that is not well formed raises ValueError; a record that is not is reported in `rejected` and the others are kept."""
    if not isinstance(body, dict):
        raise ValueError("send a JSON object {source, records}")
    source = body.get("source")
    if not isinstance(source, str) or not SOURCE.fullmatch(source):
        raise ValueError("source: a short lowercase name (watch, watch_ecg)")
    records = body.get("records")
    if not isinstance(records, list) or len(records) > RECORDS_MAX:
        raise ValueError(f"records: a list of at most {RECORDS_MAX}")
    now = int(time.time() * 1000) if now_ms is None else now_ms
    stored = dup = 0
    rejected: List[Dict[str, Any]] = []
    root = folder(data)
    by_kind: Dict[str, List[str]] = {}
    with _lock:
        for i, rec in enumerate(records):
            why = _check(rec, now)
            if why:
                rejected.append({"index": i, "reason": why})
                continue
            kind, at, rid = rec["kind"], rec["at"], str(rec.get("id", ""))
            seen = _load_seen(root / f"{kind}.jsonl", kind)
            key = _key(source, at, rid)
            if key in seen:
                dup += 1
                continue
            seen.add(key)
            line = {"at": at, "source": source, **({"id": rec["id"]} if "id" in rec else {}), "data": rec["data"]}
            by_kind.setdefault(kind, []).append(json.dumps(line, ensure_ascii=False, separators=(",", ":")))
            stored += 1
        if by_kind:
            root.mkdir(parents=True, exist_ok=True)
            for kind, lines in by_kind.items():
                with open(root / f"{kind}.jsonl", "ab") as fh:
                    fh.write(("\n".join(lines) + "\n").encode("utf-8"))
                    fh.flush()
                    os.fsync(fh.fileno())
    return {"stored": stored, "duplicate": dup, "rejected": rejected}


def overview(data: Path) -> Dict[str, Any]:
    """What is kept: per kind the number of records and the first and last time."""
    kinds: Dict[str, Any] = {}
    root = folder(data)
    if root.is_dir():
        for path in sorted(root.glob("*.jsonl")):
            first = tail_first(path)
            last = tail(path, 1)
            with open(path, "rb") as fh:
                count = sum(1 for line in fh if line.strip())
            kinds[path.stem] = {"records": count, "first": first.get("at") if first else None, "last": last[0].get("at") if last else None}
    return {"kinds": kinds}


def tail_first(path: Path) -> Dict[str, Any] | None:
    try:
        with open(path, "rb") as fh:
            for line in fh:
                if line.strip():
                    rec = json.loads(line)
                    return rec if isinstance(rec, dict) else None
    except (OSError, ValueError):
        return None
    return None
