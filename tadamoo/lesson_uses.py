"""Whether the lessons help, counted from what happens after each is shown.

A lesson is put before the model when a request starts or when a tool has just failed. The next call of the tool it is about, in the same request, says whether it worked: the call
went well, or it failed again. A failure for which no lesson was shown is counted beside it (`tools`), so that the page can say how often the next call goes well with a lesson and without one.
The counts are kept next to the lessons they are about (`lesson-uses.json`)."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from tadamoo.course import failure_of

FILE = "lesson-uses.json"
_LOCK = threading.RLock()                                 # the conversations of one process share the global file


def _read(path: Optional[Path]) -> Dict[str, Dict[str, Dict[str, Any]]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path is not None else {}
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    return {k: {str(n): v for n, v in (data.get(k) if isinstance(data.get(k), dict) else {}).items() if isinstance(v, dict)} for k in ("lessons", "tools")}


def tool_of(lesson: Any) -> str:
    """The tool a lesson's signature names, or ""."""
    parts = str(lesson.signature).split("|")
    return parts[1].strip().lower() if len(parts) > 2 else ""


class LessonUses:
    """`store`: the LessonStore whose lessons are counted."""

    def __init__(self, store: Any, clock: Callable[[], float] = time.time) -> None:
        self.store, self.clock = store, clock
        self._waiting: Dict[str, List[Any]] = {}          # tool -> the lessons whose next call is awaited ([]: it failed and no lesson was shown)
        self._shown_now: Dict[str, List[Any]] = {}        # lessons shown for the failure whose result is being written

    def _path(self, scope: str) -> Optional[Path]:
        lessons = self.store.path(scope)
        return lessons.with_name(FILE) if lessons is not None else None

    def _count(self, lessons: Iterable[Any], what: str) -> None:
        by_scope: Dict[str, List[Any]] = {}
        for lesson in lessons:
            by_scope.setdefault(lesson.scope, []).append(lesson)
        for scope, found in by_scope.items():
            self._add(self._path(scope), "lessons", [l.id for l in found], what)

    def _add(self, path: Optional[Path], group: str, names: List[str], what: str) -> None:
        if path is None or not names:
            return
        from tadamoo.lessons import write_atomic
        with _LOCK:
            data = _read(path)
            for name in names:
                row = data[group].setdefault(name, {})
                row[what] = int(row.get(what) or 0) + 1
                row["last"] = round(self.clock())
            try:
                write_atomic(path, json.dumps(data, ensure_ascii=False, indent=1))
            except OSError:
                pass                                      # counting never gets in the way of the work

    # -- fed by the conversation ---------------------------------------------------------------------------

    def begin(self) -> None:
        """A new request: a call of the one before says nothing about the lessons shown now."""
        self._waiting, self._shown_now = {}, {}

    def at_start(self, lessons: List[Any]) -> None:
        self._count(lessons, "shown")
        for lesson in lessons:
            if tool_of(lesson):
                self._waiting.setdefault(tool_of(lesson), []).append(lesson)

    def after_failure(self, tool: str, lessons: List[Any]) -> None:
        self._count(lessons, "shown")
        self._shown_now[tool.lower()] = list(lessons)

    def observe(self, event: Dict[str, Any]) -> None:
        """The end of a tool call, as the agent loop tells it."""
        if event.get("type") != "tool_end" or event.get("gate") or event.get("parent") or event.get("decision") in ("denied", "loop", "skipped"):
            return                                        # a call that did not run says nothing
        tool = str(event.get("name") or "").lower()
        failed = failure_of(event) is not None
        if tool in self._waiting:
            lessons = self._waiting.pop(tool)
            if lessons:
                self._count(lessons, "failed" if failed else "worked")
            else:
                self._add(self._path("global") or self._path("project"), "tools", [tool], "failed" if failed else "worked")
        shown = self._shown_now.pop(tool, [])
        if failed:
            self._waiting[tool] = shown

    # -- read by the page ----------------------------------------------------------------------------------

    def of(self, scope: str) -> Dict[str, Dict[str, Any]]:
        return _read(self._path(scope))["lessons"]

    def summary(self) -> Dict[str, Any]:
        """How often the next call of a tool that failed went well, with a lesson shown and with none."""
        kept = [i for scope in ("project", "global") for i in self.of(scope).values()]
        without = _read(self._path("global") or self._path("project"))["tools"].values()
        total = lambda rows, k: sum(int(r.get(k) or 0) for r in rows)            # noqa: E731
        return {"shown": total(kept, "shown"), "with": [total(kept, "worked"), total(kept, "worked") + total(kept, "failed")],
                "without": [total(without, "worked"), total(without, "worked") + total(without, "failed")]}
