"""Notices and questions that a program on this PC leaves for the person: the camera watch's alarm, and the question before it calls the emergency service.

They are listed with the other things that wait (`serve/actions.py`, source `alert`), so the web page, the desktop app and the Android app show them.
A notice (`kind: info`) is only removed from the list; a question (`kind: confirm`) takes one of its options, and the program that asked reads the answer
with `get`. The board is a file of the user data folder."""
from __future__ import annotations

import json
import os
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

FILE = "alerts.json"
KINDS = ("info", "confirm")
KEEP_S = 7 * 86400
MAX = 200
REMOVE = {"value": "dismiss", "label": "Togli dalla lista", "label_en": "Remove from the list"}


class AlertError(ValueError):
    pass


def _text(v: Any, n: int) -> str:
    return " ".join(str(v).split())[:n] if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""


class AlertBoard:
    def __init__(self, path: Path | str, clock: Callable[[], float] = time.time) -> None:
        self.path, self.clock = Path(path), clock
        self._lock = threading.Lock()

    def _load(self) -> List[Dict[str, Any]]:
        try:
            rows = json.loads(self.path.read_text(encoding="utf-8")).get("alerts", [])
        except (OSError, ValueError, AttributeError):
            return []
        return [r for r in rows if isinstance(r, dict) and r.get("id")]

    def _save(self, rows: List[Dict[str, Any]]) -> None:
        now = self.clock()
        rows = [r for r in rows if now - r["created"] < KEEP_S][-MAX:]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".alerts-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"alerts": rows}, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    def add(self, title: Any, text: Any = "", kind: Any = "info", options: Any = None) -> Dict[str, Any]:
        title, kind = _text(title, 200), kind if kind in KINDS else "info"
        if not title:
            raise AlertError("give a title")
        opts: List[Dict[str, str]] = []
        if kind == "confirm":
            for o in options if isinstance(options, list) else []:
                if isinstance(o, dict) and _text(o.get("value"), 40):
                    opts.append({"value": _text(o["value"], 40), "label": _text(o.get("label"), 60) or _text(o["value"], 40),
                                 "label_en": _text(o.get("label_en"), 60) or _text(o.get("label"), 60) or _text(o["value"], 40)})
            if len(opts) < 2:
                raise AlertError("a question needs at least two options")
        row = {"id": secrets.token_hex(5), "title": title, "text": _text(text, 1000), "kind": kind, "options": opts, "created": self.clock(), "answer": ""}
        with self._lock:
            rows = self._load()
            rows.append(row)
            self._save(rows)
        return row

    def get(self, alert_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return next((r for r in self._load() if r["id"] == alert_id), None)

    def open(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [r for r in self._load() if not r.get("answer")]

    def answer(self, alert_id: str, value: str) -> None:
        with self._lock:
            rows = self._load()
            row = next((r for r in rows if r["id"] == alert_id), None)
            if row is None or row.get("answer"):
                raise KeyError(alert_id)
            allowed = [o["value"] for o in row["options"]] if row["kind"] == "confirm" else [REMOVE["value"]]
            if value not in allowed:
                raise AlertError("That is not one of the answers: " + ", ".join(allowed))
            row["answer"], row["answered_at"] = value, self.clock()
            self._save(rows)

    def rows(self) -> List[Dict[str, Any]]:
        """The open entries as the list of what waits for the person shows them."""
        return [{"id": f"alert:{r['id']}", "source": "alert", "title": r["title"], "rest": r["text"], "context": "Smart Home", "text": r["text"],
                 "kind": "confirm", "options": r["options"] if r["kind"] == "confirm" else [REMOVE], "free": False, "free_hint": "", "free_prefix": "",
                 "created_at": float(r["created"]), "details": {"alert": r["kind"]}} for r in self.open()]
