"""Reading a trace: which of its calls were the way to the result and which were tries, and where each value of a call came from."""
from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Tuple

from tadamoo.personal_skills.distill import _in_text, leaves

SKIPPED = frozenset(("find_capability", "load_capability", "read_capability", "tool_help", "ask_user"))    # looking for a way is not the way
CONTAINERS = frozenset(("run_script",))                 # its own calls are steps; the call that holds them is not
OPAQUE = frozenset(("run_code",))                       # work that leaves no calls to repeat
COPY_CHARS = 4
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def done(step: Dict[str, Any]) -> bool:
    return step.get("status") == "completed" and step.get("decision") == "executed"


def changes(step: Dict[str, Any]) -> bool:
    return step.get("effect") not in (None, "", "pure")


def _candidates(trace: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [s for s in trace.get("steps") or [] if done(s) and s.get("name") not in SKIPPED and s.get("name") not in CONTAINERS]


def closing(trace: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The call that ended the work: the last one that changed something and worked."""
    return next((s for s in reversed(_candidates(trace)) if changes(s)), None)


def copied(value: Any, text: str) -> bool:
    """Whether a value of a call is written in an earlier result."""
    if isinstance(value, bool) or value is None or not text:
        return False
    v = str(value).strip()
    if len(v) < COPY_CHARS:
        return False
    if isinstance(value, (int, float)):
        return re.search(r"(?<![\w.])" + re.escape(v) + r"(?![\w])", text) is not None
    return v in text


def in_words(value: Any, request: str) -> bool:
    """Whether a value of a call comes from the person's words (a path counts when they named its last part)."""
    if isinstance(value, bool) or value is None:
        return False
    v = str(value)
    if _in_text(v, request):
        return True
    base = re.split(r"[\\/]", v.rstrip("/\\"))[-1] if re.search(r"[\\/]", v) else ""
    return bool(base) and _in_text(base, request)


def _feeds(earlier: Dict[str, Any], later: Dict[str, Any], request: str) -> bool:
    text = str(earlier.get("result") or "")
    return any(copied(v, text) and not in_words(v, request) for _, v in leaves(later.get("arguments") or {}))


def useful(trace: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The calls that were the way: the one that ended the work, every other one that changed something and worked, and the ones whose
    result a useful later call used. Failed and refused calls and readings nobody used are tries."""
    steps = _candidates(trace)
    keep = {s["n"] for s in steps if changes(s)}
    request = str(trace.get("request") or "")
    for i in range(len(steps) - 1, -1, -1):
        if steps[i]["n"] not in keep and any(later["n"] in keep and _feeds(steps[i], later, request) for later in steps[i + 1:]):
            keep.add(steps[i]["n"])
    return [s for s in steps if s["n"] in keep]


def fingerprint(trace: Dict[str, Any]) -> Tuple[str, ...]:
    """The tools of the useful calls, in order."""
    return tuple(str(s.get("name") or "") for s in useful(trace))


def origin(value: Any, trace: Dict[str, Any], before: List[Dict[str, Any]]) -> str:
    """Where a value of a call came from, as far as code can tell: "words" (the person's request), "copy" (an earlier result), "date"
    (the day of the request), or "" when it is neither."""
    if in_words(value, str(trace.get("request") or "")):
        return "words"
    if any(copied(value, str(s.get("result") or "")) for s in before):
        return "copy"
    if isinstance(value, str) and _DAY.fullmatch(value.strip()) and value.strip() == time.strftime("%Y-%m-%d", time.localtime(float(trace.get("ts") or 0))):
        return "date"
    return ""


def opaque(trace: Dict[str, Any]) -> bool:
    """Whether part of the work was done where no call shows it."""
    return any(done(s) and s.get("name") in OPAQUE for s in trace.get("steps") or [])
