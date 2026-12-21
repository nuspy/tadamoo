"""`use_skill`: the model starts one of the person's own skills when they ask for it in words ("use the skill Fogli di consegna with this photo").

The skill runs in this conversation as the Skills button runs it (session.run_skill): the work in progress is not interrupted, the run is queued and starts when this answer ends. The values
come from the person's words or attachments; what is missing is said to the model, which asks the person, it does not make a value up."""
from __future__ import annotations

import secrets
from datetime import datetime
from typing import Any, Callable, Dict, List

from .store import PersonalSkills, SkillError
from .values import resolve


def _display(skill: Dict[str, Any], values: Dict[str, Any]) -> str:
    parts: List[str] = []
    for spec in skill.get("params") or []:
        item = values.get(spec["name"]) or {}
        if item.get("value") not in (None, ""):
            v = item["value"]
            parts.append(f"{spec.get('label') or spec['name']} = " + (", ".join(str(x) for x in v) if isinstance(v, list) else str(v)))
    return f"Skill “{skill['name']}”" + (": " + "; ".join(parts) if parts else "")


def register_use_skill_tool(registry: Any, store: PersonalSkills, start: Callable[[str, Dict[str, Any]], Any]) -> None:
    """`start(turn_id, skill)` is the session's run_skill."""
    from tadamoo.tools.registry import EffectClass

    def pick(name: str) -> Dict[str, Any] | None:
        wanted = " ".join(name.lower().split())
        rows = store.list()
        for r in rows:
            if wanted in (str(r.get("slug") or "").lower(), " ".join(str(r.get("name") or "").lower().split())):
                return r
        close = [r for r in rows if wanted and wanted in " ".join(str(r.get("name") or "").lower().split())]
        return close[0] if len(close) == 1 else None

    def use_skill(name: str, values: Dict[str, Any] | None = None) -> Any:
        row = pick(str(name))
        if row is None:
            names = [r.get("name") for r in store.list()]
            return {"error": f"there is no skill of the person called “{name}”. Their skills: " + (", ".join(str(n) for n in names) or "none")}
        slug = row.get("slug") or row.get("id")
        try:
            skill = store.get(slug)
        except SkillError as e:
            return {"error": str(e)}
        asked = {k: v for k, v in (values or {}).items()} if isinstance(values, dict) else {}
        typed, errors = resolve(skill.get("params") or [], asked, datetime.now(), store.last_values(slug))
        if errors:
            return {"error": "values missing or not right: " + "; ".join(f"{k}: {v}" for k, v in errors.items()) + ". Ask the person for them, in their words."}
        missing = [str(spec.get("label") or spec["name"]) for spec in skill.get("params") or [] if (typed.get(spec["name"]) or {}).get("missing")]
        if missing:
            return {"error": "no value for: " + ", ".join(missing) + ". Ask the person for them, in their words."}
        start(secrets.token_hex(3), {"name": skill["name"], "display": _display(skill, typed), "script": skill["script"], "values": typed, "timeout": skill.get("timeout", 1800),
                                     "cache_dir": str(store.dir / slug / ".cache"), "inference": None})
        store.note_run(slug, typed)
        return f"The skill “{skill['name']}” is queued: it starts as soon as this answer ends and tells the person how it goes. Say so in one sentence and end your turn."

    registry.register(
        name="use_skill",
        description=("Starts one of the person's own skills (the ones in Connectors > Skills: made by hand, by you, or learned by watching them work) when they ask to use it by name. "
                     "`values` are the skill's parameters by name (a path for a photo or a file, a text). A value you do not have is asked of the person, never invented."),
        parameters={"type": "object", "properties": {"name": {"type": "string", "description": "the name of the skill"},
                                                     "values": {"type": "object", "description": "the parameters of the skill, by name"}}, "required": ["name"]},
        effect=EffectClass.IRREVERSIBLE, handler=use_skill)
