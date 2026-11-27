"""The reply length of the model in use: the most tokens one reply of it holds, the answer only, as the person wrote it in the model's record.

Nothing is measured. An earlier method (a text with no end, asked to go on until a cap) measured what the harness can put together by asking
again, not what one inference writes; what it recorded is not used by anything: the numbers it left in old records carry a `Tripwire`, and a
read of one logs who asked and raises. The record is a JSON file by the hash of the model file."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, Optional

VERSION = 3


def record_path(meta_hash: str) -> Path:
    from serve import userdata
    return userdata.path("lengths") / f"{meta_hash}.json"


def identity(facts: dict, size: int | None = None, quant: str | None = None) -> dict:
    """What names the model file: its name, quantization, full path, size and the hash of its meta section."""
    path = facts.get("path") or ""
    try:
        st = Path(path).stat() if path else None
    except OSError:
        st = None
    return {"name": facts.get("name"), "path": str(Path(path).resolve()) if path else None, "quant": quant,
            "size_bytes": size if size is not None else (st.st_size if st else None),
            "modified": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(st.st_mtime)) if st else None,
            "meta_hash": facts.get("meta_hash")}


TRIPWIRE_KEYS = ("first_stop_tokens", "natural_tokens", "natural_words", "reliable_tokens", "reliable_words", "observed_max_tokens")   # what was measured


class TripwireError(RuntimeError):
    """A number that was not to be read was read."""


class Tripwire:
    """A stored number that nothing is meant to read. Any use of it (a comparison, a sum, a format, a conversion) writes who asked to
    `lengths/tripwire.log` and to the server's stderr, and raises `TripwireError`; `.value` is the number, for what writes the record back."""
    __slots__ = ("value", "name")

    def __init__(self, value: Any, name: str) -> None:
        self.value, self.name = value, name

    def _fire(self, *_a: Any, **_k: Any) -> Any:
        where = "".join(traceback.format_stack(limit=14)[:-1])
        text = f"[server] tripwire: {self.name} was read by:\n{where}"
        print(text, file=sys.stderr, flush=True)
        try:
            with open(record_path("tripwire").with_suffix(".log"), "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%dT%H:%M:%S ") + text + "\n")
        except OSError:
            pass
        raise TripwireError(f"{self.name} was read: it is not meant to be used by anything (see lengths/tripwire.log)")

    __int__ = __float__ = __index__ = __bool__ = __str__ = __repr__ = __format__ = __hash__ = _fire
    __eq__ = __ne__ = __lt__ = __le__ = __gt__ = __ge__ = __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = __truediv__ = _fire

    def __deepcopy__(self, memo: Any) -> "Tripwire":
        return self


def arm(record: Optional[dict]) -> Optional[dict]:
    """A copy of the record with a `Tripwire` on the numbers that were measured, in the record and in each of its tries."""
    if not isinstance(record, dict):
        return record
    out = {**record, "rungs": [dict(r) if isinstance(r, dict) else r for r in record.get("rungs") or []]}
    for holder in [out, *[r for r in out["rungs"] if isinstance(r, dict)]]:
        for key in TRIPWIRE_KEYS:
            if holder.get(key) is not None and not isinstance(holder[key], Tripwire):
                holder[key] = Tripwire(holder[key], key)
    return out


def _unwrap(value: Any) -> Any:
    if isinstance(value, Tripwire):
        return value.value
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def read(meta_hash: str) -> Optional[dict]:
    try:
        data = json.loads(record_path(meta_hash).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("version") == VERSION else None


def write(meta_hash: str, record: dict) -> Path:
    path = record_path(meta_hash)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="length.", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2, ensure_ascii=False, default=_unwrap)
    os.replace(tmp, path)
    return path


class Lengths:
    """The record of the model in use, held by the service and read when the model loads."""

    def __init__(self, facts: Callable[[], dict]):
        self.facts = facts
        self.record: Optional[dict] = None
        self.lock = threading.Lock()

    def attach(self) -> Optional[dict]:
        """Read the record of the model in use (None when it has none yet)."""
        key = self.facts().get("meta_hash")
        with self.lock:
            self.record = arm(read(key)) if key else None
            return self.record

    def limit_tokens(self) -> int:
        """Tokens one reply of this model holds, the answer only, as written by hand in its record; 0 when none is written (the general number
        counts then)."""
        return int((self.record or {}).get("manual_limit_tokens") or 0)

    def set_manual(self, limit_tokens: int) -> dict:
        """Writes by hand into the record of the model in use how long a reply it writes (0 clears it), making the record when the model has none
        yet. Returns the summary."""
        facts = self.facts()
        key = facts.get("meta_hash")
        if not key:
            raise ValueError("no model is loaded")
        if limit_tokens < 0:
            raise ValueError("the reply length is a number of tokens")
        with self.lock:
            r = self.record or read(key) or {"version": VERSION, "model": identity(facts), "rungs": []}
            if int(limit_tokens) > 0:
                r["manual_limit_tokens"] = int(limit_tokens)
            else:
                r.pop("manual_limit_tokens", None)
            self.record = r
            write(key, r)
        return self.summary()

    def set(self, record: dict) -> None:
        with self.lock:
            self.record = arm(record)

    def flush(self) -> None:
        r = self.record
        key = ((r or {}).get("model") or {}).get("meta_hash")
        if r and key:
            with self.lock:
                write(key, r)

    def summary(self) -> Dict[str, Any]:
        r = self.record
        if not r:
            return {"known": False, "limit_tokens": 0, "manual_limit_tokens": 0}
        return {"known": True, "limit_tokens": self.limit_tokens(), "manual_limit_tokens": int(r.get("manual_limit_tokens") or 0), "model": r.get("model")}
