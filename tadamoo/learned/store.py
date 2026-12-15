"""The library of learned capabilities in the user's data folder: the settings, the traces of finished tasks, and for each kind of
request what it cost and whether it is worth learning.

    <user data>/learned/
      settings.json
      traces/<key>/<trace id>.json      the traces of one kind of request
      traces/<key>/worth.json           its numbers (never the arguments) and its card
      tally.json                        how many finished tasks taught something, and why the others did not

Several conversations use one library: every write is atomic and made under a lock of its own file. The settings are read again on every
call, so a change reaches a running conversation without a restart."""
from __future__ import annotations

import hashlib
import json
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from tadamoo.audit import file_lock
from tadamoo.lessons import write_atomic

SETTINGS_FILE, TRACES, WORTH_FILE, TALLY_FILE = "settings.json", "traces", "worth.json", "tally.json"
DEFAULTS: Dict[str, Any] = {
    "enabled": False,             # the whole feature: off means nothing is recorded, measured or kept
    "traces_needed": 3,           # traces of the same request before a recipe may become active
    "min_saved_turns": 2,         # model turns a recipe must save to be worth having
    "max_params": 4,              # more values than this to recognise in a sentence: never run directly
    "max_open_params": 1,         # more free values (text, path, list) than this: never run directly
    "max_dispersion": 0.34,       # share of the times the same request was done in another way, above which it is not learned
    "trace_days": 30,             # a trace that did not become a capability is dropped after this
    "traces_kept": 5,             # the newest traces kept for one kind of request
}
RANGES = {"traces_needed": (2, 5), "min_saved_turns": (1, 10), "max_params": (0, 12), "max_open_params": (0, 6), "max_dispersion": (0.0, 1.0),
          "trace_days": (1, 365), "traces_kept": (2, 20)}
SEEN_KEPT = 50


def key_of(signature: str) -> str:
    return hashlib.sha1(signature.encode("utf-8")).hexdigest()[:16]


def _valid(name: str, value: Any) -> bool:
    """Whether `value` may be the setting `name`: its type, and its range when it has one."""
    default = DEFAULTS.get(name)
    if default is None or isinstance(value, bool) != isinstance(default, bool) or not isinstance(value, (bool, int, float)):
        return False
    if isinstance(default, int) and not isinstance(value, int):
        return False
    low, high = RANGES.get(name, (None, None))
    return low is None or low <= value <= high


def _read(path: Path) -> Optional[Dict[str, Any]]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


class Library:
    def __init__(self, root: "str | Path", clock: Callable[[], float] = time.time) -> None:
        self.root, self.clock = Path(root), clock
        self._lock = threading.RLock()

    def _locked(self):
        self.root.mkdir(parents=True, exist_ok=True)
        return file_lock(self.root / ".lock")

    # -- settings ------------------------------------------------------------------------------------------

    def settings(self) -> Dict[str, Any]:
        """The defaults with what the file says over them; a value of the wrong type or out of its range is left at its default."""
        return {**DEFAULTS, **{name: value for name, value in (_read(self.root / SETTINGS_FILE) or {}).items() if _valid(name, value)}}

    def enabled(self) -> bool:
        return bool(self.settings()["enabled"])

    def set(self, **changes: Any) -> Dict[str, Any]:
        """Changes settings and returns them all; a name or a value that is not valid raises ValueError and nothing is written."""
        for name, value in changes.items():
            if name not in DEFAULTS:
                raise ValueError(f"'{name}' is not a setting")
            if not _valid(name, value):
                raise ValueError(f"'{name}' cannot be {value!r}")
        with self._lock, self._locked():
            kept = {**{k: v for k, v in (_read(self.root / SETTINGS_FILE) or {}).items() if k in DEFAULTS}, **changes}
            write_atomic(self.root / SETTINGS_FILE, json.dumps(kept, indent=1))
        return self.settings()

    # -- traces --------------------------------------------------------------------------------------------

    def _folder(self, signature: str) -> Path:
        return self.root / TRACES / key_of(signature)

    def signatures(self) -> List[str]:
        """Every kind of request the library has numbers for."""
        folder = self.root / TRACES
        found = [(_read(p / WORTH_FILE) or {}).get("signature") for p in sorted(folder.iterdir())] if folder.is_dir() else []
        return [s for s in found if isinstance(s, str) and s]

    def traces(self, signature: str) -> List[Dict[str, Any]]:
        """The traces kept for one kind of request, oldest first."""
        folder = self._folder(signature)
        found = [_read(p) for p in folder.glob("trc_*.json")] if folder.is_dir() else []
        return sorted((t for t in found if t), key=lambda t: t.get("ts") or 0)

    def keep_trace(self, trace: Dict[str, Any]) -> None:
        """Keeps a trace; the oldest beyond `traces_kept` and those older than `trace_days` go."""
        settings, folder = self.settings(), self._folder(trace["signature"])
        with self._lock, self._locked():
            write_atomic(folder / f"{trace['id']}.json", json.dumps(trace, ensure_ascii=False, default=str))
            kept = self.traces(trace["signature"])
            old = self.clock() - settings["trace_days"] * 86400
            for gone in [t for t in kept if (t.get("ts") or 0) < old] + kept[:-int(settings["traces_kept"])]:
                (folder / f"{gone['id']}.json").unlink(missing_ok=True)

    def _trace_path(self, trace_id: str) -> Optional[Path]:
        folder = self.root / TRACES
        return next(iter(folder.glob(f"*/{trace_id}.json")), None) if folder.is_dir() and trace_id.startswith("trc_") else None

    def drop_trace(self, trace_id: str) -> bool:
        """Removes one trace (the person said the answer was wrong, or deleted it)."""
        with self._lock, self._locked():
            path = self._trace_path(trace_id)
            if path is None:
                return False
            path.unlink(missing_ok=True)
            return True

    def settle(self, trace_id: str) -> bool:
        """Marks a trace as no longer waiting for the person's next message: they went on without correcting it."""
        with self._lock, self._locked():
            path = self._trace_path(trace_id)
            trace = _read(path) if path is not None else None
            if trace is None:
                return False
            write_atomic(path, json.dumps({**trace, "settled": True}, ensure_ascii=False, default=str))
            return True

    def drop_traces(self, signature: str) -> int:
        """Removes the traces of one kind of request; its numbers stay."""
        with self._lock, self._locked():
            gone = list(self._folder(signature).glob("trc_*.json"))
            for path in gone:
                path.unlink(missing_ok=True)
            return len(gone)

    def forget(self, signature: str) -> bool:
        """Removes everything kept for one kind of request: its traces, its numbers and its card."""
        with self._lock, self._locked():
            folder = self._folder(signature)
            if not folder.is_dir():
                return False
            shutil.rmtree(folder, ignore_errors=True)
            return True

    def clear_traces(self) -> None:
        """Removes every trace and every number."""
        with self._lock, self._locked():
            shutil.rmtree(self.root / TRACES, ignore_errors=True)
            (self.root / TALLY_FILE).unlink(missing_ok=True)

    # -- numbers and card ----------------------------------------------------------------------------------

    def worth(self, signature: str) -> Dict[str, Any]:
        """`{signature, request, seen: [{ts, turns, tokens, seconds, taught}], card}` for one kind of request."""
        found = _read(self._folder(signature) / WORTH_FILE) or {}
        return {"signature": signature, "request": str(found.get("request") or ""), "seen": [s for s in found.get("seen") or [] if isinstance(s, dict)],
                "card": found.get("card") if isinstance(found.get("card"), dict) else None}

    def change(self, signature: str, apply: Callable[[Dict[str, Any]], None]) -> Dict[str, Any]:
        """Reads the numbers and the card of one kind of request, lets `apply` change them, and writes them, as one step."""
        with self._lock, self._locked():
            found = self.worth(signature)
            apply(found)
            found["seen"] = found["seen"][-SEEN_KEPT:]
            write_atomic(self._folder(signature) / WORTH_FILE, json.dumps(found, ensure_ascii=False, default=str))
            return found

    # -- why tasks taught nothing --------------------------------------------------------------------------

    def tally(self) -> Dict[str, int]:
        """How many finished tasks taught nothing, by reason, and how many did (`taught`)."""
        return {str(k): int(v) for k, v in (_read(self.root / TALLY_FILE) or {}).items() if isinstance(v, int)}

    def count(self, reason: str) -> None:
        with self._lock, self._locked():
            found = self.tally()
            found[reason] = found.get(reason, 0) + 1
            write_atomic(self.root / TALLY_FILE, json.dumps(found, indent=1, sort_keys=True))
