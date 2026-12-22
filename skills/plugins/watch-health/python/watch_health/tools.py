"""The tools of the watch-health plugin: they read what the watch and Watch_ECG sent to the PC (serve/health_store.py keeps it).

The files are <user data>/health/<kind>.jsonl, one JSON object per line: {"at": ms since 1970, "source", "id"?, "data": {...}}. The plugin imports nothing of TaDaMoo: it reads those files and
answers with plain numbers and their age, so the model can say how old a value is. Nothing here writes, and nothing leaves the PC.
"""
from __future__ import annotations

import json
import re
import statistics
import time
from pathlib import Path
from typing import Any, Dict, List

KIND = re.compile(r"[a-z][a-z0-9_]{0,31}")
LIMIT_MAX = 500
TAIL_MAX = 200000                 # the most records ever read back for one question


def _folder(host) -> Path:
    return Path(host.data_dir) / "health"


def _tail(path: Path, count: int) -> List[Dict[str, Any]]:
    """The last `count` records of a file, oldest first, read from the end in blocks."""
    if count <= 0:
        return []
    try:
        pos = path.stat().st_size
    except OSError:
        return []
    data = b""
    with open(path, "rb") as fh:
        while pos > 0 and data.count(b"\n") <= count:
            step = min(1 << 16, pos)
            pos -= step
            fh.seek(pos)
            data = fh.read(step) + data
    lines = data.split(b"\n")
    if pos > 0:
        lines = lines[1:]
    out = []
    for line in [x for x in lines if x.strip()][-count:]:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and isinstance(rec.get("at"), int):
            out.append(rec)
    return out


def _since(path: Path, since_ms: int, limit: int) -> List[Dict[str, Any]]:
    """The records from `since_ms` on, at most the last `limit`: the tail is widened until it reaches back past `since_ms` or the file is all read."""
    count = max(limit, 64)
    while True:
        rows = _tail(path, count)
        if len(rows) < count or rows[0]["at"] < since_ms or count >= TAIL_MAX:
            break
        count *= 4
    return [r for r in rows if r["at"] >= since_ms][-limit:]


def _kind(kind: Any) -> str:
    if not isinstance(kind, str) or not KIND.fullmatch(kind):
        raise ValueError("kind: a short lowercase name such as vitals, ecg_report, hrv, event")
    return kind


def _age(at: int, now: int) -> str:
    secs = max(0, (now - at) // 1000)
    if secs < 90:
        return f"{secs} s"
    if secs < 5400:
        return f"{secs // 60} min"
    if secs < 172800:
        return f"{secs // 3600} h"
    return f"{secs // 86400} days"


def _shown(rec: Dict[str, Any], now: int) -> Dict[str, Any]:
    return {"at": rec["at"], "age": _age(rec["at"], now), "source": rec.get("source", ""), "data": rec.get("data", {})}


def register_tools(registry, host) -> None:
    def clock() -> int:
        return int(time.time() * 1000)

    def health_overview() -> Dict[str, Any]:
        root, now, kinds = _folder(host), clock(), {}
        if root.is_dir():
            for path in sorted(root.glob("*.jsonl")):
                last = _tail(path, 1)
                with open(path, "rb") as fh:
                    count = sum(1 for line in fh if line.strip())
                kinds[path.stem] = {"records": count, "last_at": last[0]["at"] if last else None, "last_age": _age(last[0]["at"], now) if last else None}
        return {"kinds": kinds, "note": "an empty list means the watch has sent nothing yet" if not kinds else ""}

    def health_now() -> Dict[str, Any]:
        """The newest record of each kind, with its age: what is known about the person right now, and how stale it is."""
        root, now, latest = _folder(host), clock(), {}
        if root.is_dir():
            for path in sorted(root.glob("*.jsonl")):
                last = _tail(path, 1)
                if last:
                    latest[path.stem] = _shown(last[0], now)
        return {"now": now, "latest": latest}

    def health_recent(kind: str, hours: float = 24, limit: int = 50) -> Dict[str, Any]:
        kind = _kind(kind)
        limit = max(1, min(int(limit), LIMIT_MAX))
        now = clock()
        rows = _since(_folder(host) / f"{kind}.jsonl", now - int(float(hours) * 3600_000), limit)
        return {"kind": kind, "hours": hours, "count": len(rows), "records": [_shown(r, now) for r in rows]}

    def health_stats(kind: str, field: str, hours: float = 24) -> Dict[str, Any]:
        kind = _kind(kind)
        now = clock()
        rows = _since(_folder(host) / f"{kind}.jsonl", now - int(float(hours) * 3600_000), TAIL_MAX)
        values = [float(r["data"][field]) for r in rows if isinstance(r.get("data"), dict) and isinstance(r["data"].get(field), (int, float)) and not isinstance(r["data"].get(field), bool)]
        if not values:
            return {"kind": kind, "field": field, "hours": hours, "count": 0, "note": "no numbers for this field in the period"}
        return {"kind": kind, "field": field, "hours": hours, "count": len(values), "min": min(values), "max": max(values), "mean": round(statistics.fmean(values), 2),
                "median": statistics.median(values), "first_age": _age(rows[0]["at"], now), "last_age": _age(rows[-1]["at"], now)}

    for name, handler in (("health_overview", health_overview), ("health_now", health_now), ("health_recent", health_recent), ("health_stats", health_stats)):
        registry.register(name=name, description="", parameters={}, effect=None, handler=handler)
