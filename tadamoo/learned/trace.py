"""The trace of one request: every tool call with its whole arguments and its result, and what the task cost the model.

A TraceRecorder is fed the agent loop's events next to the Recorder of the lessons (tadamoo/lessons.py). That one keeps short excerpts to
write advice from; this one keeps what is needed to do the same calls again."""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from tadamoo import untrusted
from tadamoo.lessons import _NOTE_AT, scrub

from . import kinds, steps, witness

RESULT_CHARS = 8000
REQUEST_CHARS = 2000


def tool_signature(tool: Any) -> str:
    """What a recipe depends on in a tool: the schema of its arguments, its effect and whether it sends out of this PC."""
    if tool is None:
        return ""
    effect = getattr(getattr(tool, "effect", None), "value", "")
    body = json.dumps([getattr(tool, "parameters", {}), effect, bool(getattr(tool, "outward", False))], sort_keys=True, default=str)
    return hashlib.sha1(body.encode("utf-8")).hexdigest()[:16]


def _parsed(text: str) -> Any:
    """The JSON a result is, when it is whole JSON; None otherwise."""
    body = text.strip()
    if not body or body[0] not in "{[":
        return None
    try:
        return json.loads(body)
    except ValueError:
        return None


class TraceRecorder:
    """Fed the loop's events for one request. `mask` removes secrets from a text; `describe(name)` gives what is known of a tool
    (`effect`, `outward`, `signature`, `mcp`); `state()` gives the conversation's state now (`level`, `attended`, `untrusted`);
    `folder` is where a relative path of a file tool is looked for."""

    def __init__(self, request: str, *, mask: Optional[Callable[[str], str]] = None, describe: Optional[Callable[[str], Dict[str, Any]]] = None,
                 state: Optional[Callable[[], Dict[str, Any]]] = None, folder: "str | Path | None" = None, clock: Callable[[], float] = time.time) -> None:
        self.mask, self.describe, self.state, self.clock = mask, describe, state, clock
        self.folder = Path(folder) if folder else None
        self.id = "trc_" + uuid.uuid4().hex[:10]
        self.started = clock()
        self.request = scrub(str(request or ""), mask)[:REQUEST_CHARS]
        self.turns = self.reasoning = self.written = 0
        self.steps: List[Dict[str, Any]] = []
        self._open: Dict[str, Tuple[Dict[str, Any], float]] = {}
        self.at_start = self._state()

    def _state(self) -> Dict[str, Any]:
        try:
            return dict(self.state() or {}) if self.state else {}
        except Exception:
            return {}

    def _about(self, name: str) -> Dict[str, Any]:
        try:
            return dict(self.describe(name) or {}) if self.describe else {}
        except Exception:
            return {}

    def _clean(self, value: Any) -> Tuple[Any, bool]:
        """(the value with secrets masked, whether anything was masked)."""
        if isinstance(value, dict):
            pairs = {k: self._clean(v) for k, v in value.items()}
            return {k: p[0] for k, p in pairs.items()}, any(p[1] for p in pairs.values())
        if isinstance(value, list):
            items = [self._clean(v) for v in value]
            return [i[0] for i in items], any(i[1] for i in items)
        if isinstance(value, str):
            clean = scrub(value, self.mask)
            return clean, clean != value
        return value, False

    def observe(self, event: Dict[str, Any]) -> None:
        """One event of the loop. Never raises: a malformed event is ignored."""
        try:
            handler = getattr(self, "_on_" + str(event.get("type")), None)
            if handler:
                handler(event)
        except Exception:
            pass

    def _on_assistant(self, event: Dict[str, Any]) -> None:
        self.turns += 1
        self.reasoning += len(str(event.get("reasoning") or ""))
        self.written += len(str(event.get("content") or ""))

    def _on_tool_start(self, event: Dict[str, Any]) -> None:
        if not event.get("gate"):
            self._open[str(event.get("call_id"))] = (event, self.clock())

    def _seen_file(self, arguments: Dict[str, Any], since: float) -> Optional[Dict[str, Any]]:
        path = arguments.get("path")
        if not isinstance(path, str) or not path:
            return None
        full = Path(path) if os.path.isabs(path) or self.folder is None else self.folder / path
        try:
            stat = full.stat()
        except OSError:
            return {"exists": False}
        return {"exists": True, "size": stat.st_size, "fresh": stat.st_mtime >= since - 2.0}

    def _on_tool_end(self, event: Dict[str, Any]) -> None:
        start, since = self._open.pop(str(event.get("call_id")), ({}, self.clock()))
        if event.get("gate") or not start:
            return
        name = str(event.get("name") or start.get("name") or "")
        about = self._about(name)
        arguments, touched = self._clean(start.get("arguments") if isinstance(start.get("arguments"), dict) else {})
        body = untrusted.unfenced(_NOTE_AT.split(str(event.get("output") or ""), maxsplit=1)[0])
        text = scrub(body, self.mask)
        step: Dict[str, Any] = {
            "n": len(self.steps) + 1, "call_id": str(event.get("call_id") or ""), "name": name, "arguments": arguments,
            "result": text[:RESULT_CHARS], "status": str(event.get("status") or ""), "decision": str(event.get("decision") or ""),
            "effect": start.get("effect") or about.get("effect") or "", "outward": bool(about.get("outward")), "tool": str(about.get("signature") or ""),
            "turn": self.turns, "untrusted": bool(self._state().get("untrusted")), "seconds": round(self.clock() - since, 2)}
        if len(text) > RESULT_CHARS:
            step["cut"] = True
        else:
            data = _parsed(text)
            if data is not None:
                step["json"] = data
        if touched:
            step["masked"] = True
        if about.get("mcp"):
            step["mcp"] = True
        for key in ("script", "parent"):
            if start.get(key):
                step[key] = str(start[key])
        if name in witness.FILE_TOOLS and step["status"] == "completed":
            seen = self._seen_file(arguments, since)
            if seen is not None:
                step["file"] = seen
        self.steps.append(step)

    def trace(self, result: str, *, tokens: int = 0, seconds: Optional[float] = None) -> Dict[str, Any]:
        """The trace of the request, as it is kept: `result` is the outcome of the task (tadamoo/lessons.py `result_for`)."""
        now = self.clock()
        return {"id": self.id, "ts": round(self.started, 1), "request": self.request, "signature": kinds.signature(self.request), "result": result,
                "turns": self.turns, "tokens": int(tokens), "reasoning_chars": self.reasoning, "written_chars": self.written,
                "seconds": round(now - self.started if seconds is None else seconds, 1), "state": self.at_start, "steps": self.steps, "settled": False}


NOT_TAUGHT = {
    "not_done": "the task did not end well",
    "short_request": "the request is too short to tell it from others",
    "opaque": "part of the work was done in code that leaves no calls",
    "only_reading": "nothing was changed: reading is not an action",
    "no_proof": "no proof that the call that ended the work did what it was for",
    "secret": "a call on the way holds a secret",
}


def teaches(trace: Dict[str, Any]) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """(whether a recipe may be learned from this trace, the key in NOT_TAUGHT of why not, the proof that the task worked)."""
    if trace.get("result") != "done":
        return False, "not_done", None
    if not trace.get("signature"):
        return False, "short_request", None
    if steps.opaque(trace):
        return False, "opaque", None
    end = steps.closing(trace)
    if end is None:
        return False, "only_reading", None
    found = witness.proof(end)
    if found is None:
        return False, "no_proof", None
    if any(s.get("masked") for s in steps.useful(trace)):
        return False, "secret", found
    return True, "", found
