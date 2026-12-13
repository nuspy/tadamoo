"""Standing instructions for calls: what the person told the assistant, in chat, in a plan or from a scheduled job, about how to handle calls (to everybody, or to the
calls of one number). The agent writes them (tadamoo/integrations/telephony_tools.py `phone_instructions`) into a file of the app's data folder, and the voice
service reads that file when a call starts and tells the call's brain the ones that apply. A line can end on a date, after which it is not told any more.

This module only reads and writes the file; the file is a list of {"id", "text", "number", "created", "expires"} objects."""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time

MAX_ENTRIES = 50
TEXT_MAX = 1000
_lock = threading.Lock()


def digits(number) -> str:
    return re.sub(r"[^\d+]", "", str(number or "").strip())


def load(path: str) -> list[dict]:
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and r.get("id") and isinstance(r.get("text"), str)] if isinstance(rows, list) else []


def _save(path: str, rows: list[dict]) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def add(path: str, text: str, number: str = "", expires: float = 0.0, now=time.time) -> dict:
    text = " ".join(str(text or "").split())
    if not text or len(text) > TEXT_MAX:
        raise ValueError(f"an instruction is 1 to {TEXT_MAX} characters")
    number = digits(number)
    with _lock:
        rows = [r for r in load(path) if not r.get("expires") or r["expires"] > now()]
        if len(rows) >= MAX_ENTRIES:
            raise ValueError(f"there are already {MAX_ENTRIES} instructions: remove one first")
        entry = {"id": secrets.token_hex(4), "text": text, "number": number, "created": round(now(), 1), "expires": float(expires or 0)}
        rows.append(entry)
        _save(path, rows)
    return entry


def remove(path: str, entry_id: str) -> bool:
    with _lock:
        rows = load(path)
        kept = [r for r in rows if r["id"] != entry_id]
        if len(kept) == len(rows):
            return False
        _save(path, kept)
        return True


def listing(path: str, now=time.time) -> list[dict]:
    """The instructions still in force, oldest first."""
    return [r for r in load(path) if not r.get("expires") or r["expires"] > now()]


def active(path: str, number: str, now=time.time) -> list[str]:
    """The texts that apply to a call with `number`: the ones for everybody and the ones for this number."""
    want = digits(number)
    return [r["text"] for r in listing(path, now) if not r.get("number") or (want and digits(r["number"]) == want)]
