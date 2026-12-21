"""The review of a learned skill from the chat: the model lists the recordings, asks the person what is still undecided (one question at a time, with its answers as the choices) and
publishes. The same operations as the review page; the answers are the person's (the model asks them, it does not make them up)."""
from __future__ import annotations

from typing import Any, Dict, List

from tadamoo.learn import draft as drafts, events, manager


def _short(item: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": item["id"], "text": item["text"], "choices": [a["label"] for a in item["answers"]], "free_text": bool(item["free"])}


def register_learn_tools(registry: Any) -> None:
    from tadamoo.tools.registry import EffectClass

    def learn_review(id: str = "") -> Any:
        if not id:
            return {"recordings": [{"id": r["id"], "name": r.get("name", ""), "state": r.get("state"), "events": r.get("events", 0)} for r in manager.MANAGER.info()["recordings"][:10]]}
        try:
            view = manager.draft({"id": id})
        except manager.LearnError as e:
            return {"error": str(e)}
        return {"name": view["draft"]["name"], "steps": [s["text"] for s in view["draft"]["steps"]], "undecided": len(view["blockers"]), "questions": [_short(q) for q in view["questions"][:5]],
                "published": view["published"]}

    def learn_answer(id: str, question: str, choice: int = -1, text: str = "") -> Any:
        try:
            view = manager.draft_answer({"id": id, "question": question, "choice": choice if choice >= 0 else None, "text": text})
        except manager.LearnError as e:
            return {"error": str(e)}
        return {"undecided": len(view["blockers"]), "next": [_short(q) for q in view["questions"][:3]]}

    def learn_publish(id: str) -> Any:
        try:
            return manager.publish({"id": id})
        except manager.LearnError as e:
            return {"error": str(e)}

    registry.register(
        name="learn_review",
        description=("Skills the person taught by showing the work (Connectors > Learn a skill): with no id, the recent recordings; with an id, the steps of the draft and the questions still "
                     "undecided, each with its choices. Ask the person each question in their words, and only then call learn_answer with what they chose or wrote."),
        parameters={"type": "object", "properties": {"id": {"type": "string", "description": "the id of a recording"}}}, effect=EffectClass.PURE, handler=learn_review)
    registry.register(
        name="learn_answer",
        description="Records the person's answer to a question of learn_review: `choice` is the number of one of its choices (from 0), or `text` is what they wrote. Never answer for them.",
        parameters={"type": "object", "properties": {"id": {"type": "string"}, "question": {"type": "string", "description": "the id of the question"},
                                                     "choice": {"type": "integer", "description": "the number of the chosen answer, from 0"}, "text": {"type": "string"}},
                    "required": ["id", "question"]}, effect=EffectClass.REVERSIBLE, handler=learn_answer)
    registry.register(
        name="learn_publish",
        description="Makes the personal skill from a reviewed recording once nothing is undecided; say so to the person and tell them its name.",
        parameters={"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}, effect=EffectClass.REVERSIBLE, handler=learn_publish)
