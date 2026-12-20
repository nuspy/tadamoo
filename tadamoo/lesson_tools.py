"""The lessons tools: the agent reads the lessons kept for this project and everywhere (tadamoo/lessons.py), and adds one when the person asks
it to keep something learned. The same file the Lessons view shows; an entry that reads like an order or holds a secret is refused by the store."""
from __future__ import annotations

from typing import Any, Dict

from tadamoo.lessons import LessonStore
from tadamoo.tools.registry import EffectClass

LISTED_MAX = 40


def register_lesson_tools(registry: Any, store: LessonStore) -> None:
    def lessons_list(scope: str = "") -> Dict[str, Any]:
        rows = store.list(scope if scope in ("project", "global") else None)
        return {"lessons": [{"id": l.id, "where": "this project" if l.scope == "project" else "everywhere", "situation": l.situation, "went_wrong": l.went_wrong, "fix": l.fix,
                             "confirmed": l.confirmed, "pinned": l.pinned} for l in rows[:LISTED_MAX]],
                "note": "" if rows else "No lesson is kept yet." if not scope else f"No lesson is kept for '{scope}'."}

    def lesson_add(situation: str, fix: str = "", went_wrong: str = "", everywhere: bool = False) -> Dict[str, Any]:
        done = store.add(situation, went_wrong, fix, scope="global" if everywhere else "project", evidence=("added at the person's request",))
        if not done.ok:
            return {"saved": False, "reason": done.reason}
        return {"saved": True, "id": done.id, "note": "Already kept: confirmed once more." if done.action == "confirmed" else
                "Kept in the lessons of this project." if not everywhere else "Kept in the lessons that hold everywhere."}

    obj = lambda props, req: {"type": "object", "properties": props, "required": req}      # noqa: E731
    registry.register("lessons_list", "Lists the lessons kept from earlier work: the ones of this project and the ones that hold everywhere (the Lessons view of TaDaMoo). "
                      "Use it when the user asks what you learned, or before work they say went wrong before.",
                      obj({"scope": {"type": "string", "enum": ["", "project", "global"], "description": "Empty for both"}}, []), EffectClass.PURE, lessons_list)
    registry.register("lesson_add", "Keeps a lesson for later work, when the user asks you to remember how something must be done here ('remember that in this project...', "
                      "'next time do it this way'). A lesson is a situation and what to do in it, not a fact about the user (that is `remember`).",
                      obj({"situation": {"type": "string", "description": "When it applies, in one sentence"},
                           "fix": {"type": "string", "description": "What to do in that situation"},
                           "went_wrong": {"type": "string", "description": "What went wrong, when the lesson comes from a mistake"},
                           "everywhere": {"type": "boolean", "description": "True to keep it for every project; default: this project only"}}, ["situation"]),
                      EffectClass.REVERSIBLE, lesson_add)
