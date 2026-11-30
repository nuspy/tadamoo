"""Which conversation and which request of the person a record belongs to, for the audit and the usage log of this process.

A conversation runs in a process of its own: the session comes from TADAMOO_SESSION_ID, the request is set when a turn starts. The server
reads both from the headers of a model call (`HEADER_SESSION`, `HEADER_REQUEST`) and passes them on explicitly."""
from __future__ import annotations

import os
import threading
from typing import Dict

HEADER_REQUEST = "X-Tadamoo-Request"

_lock = threading.Lock()
_tag: Dict[str, str] = {"session": os.environ.get("TADAMOO_SESSION_ID", ""), "request": ""}


def set_request(request: str, session: str = "") -> None:
    """The request now being answered (the turn), and the session when the process did not get it from its environment."""
    with _lock:
        _tag["request"] = str(request or "")[:40]
        if session:
            _tag["session"] = str(session)[:40]


def current() -> Dict[str, str]:
    """{"session", "request"}, empty strings when not known."""
    with _lock:
        return dict(_tag)


def fields() -> Dict[str, str]:
    """Only the known ones, for a record."""
    return {k: v for k, v in current().items() if v}
