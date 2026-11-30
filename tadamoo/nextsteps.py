"""The next steps after a task: rows the facts of the work point to, shown under the answer as ready prompts. Made by code from what the work left behind,
shown to a person who is there after a final answer, never as a question and never in the list of what waits for the person:
- the checks that failed, the items still open on the checklist, the tool calls that failed along the way, the checks the folder seems to have (once per
  project: `tadamoo/project_profile.py`), and the files changed, which a second look at the changes may check for doubts;
- each row is a prompt that fills the message box when it is picked, and does nothing until the person sends it.
The person's switch is a small file like `tadamoo/persistence.py`. Nothing here calls a model."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from tadamoo.persistence import Prefs

FILE = "next-steps.json"
MIN_STEPS = 6                       # steps a task needs before the rows are worth showing, unless items are open
MAX_ITEMS = 3                       # open items, failed tools or changed files named in one row
MAX_ROWS = 4
WRITE_TOOLS = frozenset(("write_file", "edit_file", "docx_edit", "docx_create", "xlsx_edit", "xlsx_create", "pptx_edit", "pptx_create", "pdf_edit", "write_output_file"))
CHECK_KINDS = ("test", "lint", "typecheck", "build")

DEFAULT = True
_source: Optional[Callable[[], bool]] = None


def prefs(path: "str | Path") -> Prefs:
    return Prefs(path, DEFAULT)


def configure(source: "Callable[[], bool] | str | Path | None") -> None:
    """Sets where this process learns the person's choice: a function, a file, or None for off."""
    global _source
    _source = source if source is None or callable(source) else prefs(source).read


def enabled() -> bool:
    return bool(_source()) if _source is not None else False


STRINGS: Dict[str, Dict[str, str]] = {
    "en": {
        "p_fix": "Fix the failing checks of the project and run them again.",
        "p_items": "Finish the items still open on the checklist: {items}.",
        "p_errors": "Go back over what failed along the way ({tools}) and tell me whether anything is still wrong.",
        "p_checks": "Run the checks this folder seems to have ({commands}) and tell me what they show.",
        "p_verify": "Run the project's tests or its build and tell me what they show.",
        "p_review": "Go over the changes you made ({files}) and point out anything doubtful.",
    },
    "it": {
        "p_fix": "Correggi i controlli del progetto che falliscono e rilanciali.",
        "p_items": "Finisci le voci ancora aperte nella lista: {items}.",
        "p_errors": "Ripassa quello che è andato storto lungo il lavoro ({tools}) e dimmi se c'è ancora qualcosa che non va.",
        "p_checks": "Lancia i controlli che questa cartella sembra avere ({commands}) e dimmi cosa mostrano.",
        "p_verify": "Lancia i test o la build del progetto e dimmi cosa mostrano.",
        "p_review": "Ripassa le modifiche che hai fatto ({files}) e segnalami quello che ti sembra dubbio.",
    },
}


@dataclass
class Facts:
    steps: int = 0
    request: str = ""
    open_items: List[str] = field(default_factory=list)
    check: str = ""                                       # "failed" (the gate gave up), "missing" (files changed and no check is set), or ""
    changed: List[str] = field(default_factory=list)      # files written or edited in this request
    errors: List[str] = field(default_factory=list)       # the tools whose calls failed in this request
    checks: List[Dict[str, str]] = field(default_factory=list)        # detected checks to offer once: {kind, command, source}


def written_paths(turns: Sequence[Any]) -> List[str]:
    """The files the request's calls wrote or edited, in order, without repeats."""
    out: List[str] = []
    for t in turns:
        for c in getattr(t, "tool_calls", ()) or ():
            path = (c.arguments or {}).get("path") if isinstance(c.arguments, dict) else None
            if c.tool_name in WRITE_TOOLS and not c.is_error and isinstance(path, str) and path not in out:
                out.append(path)
    return out


def failed_tools(turns: Sequence[Any]) -> List[str]:
    """The tools whose calls ended in an error, in order, without repeats."""
    out: List[str] = []
    for t in turns:
        for c in getattr(t, "tool_calls", ()) or ():
            if c.is_error and c.tool_name not in out:
                out.append(c.tool_name)
    return out


def offerable(checks: Sequence[Any]) -> List[Dict[str, str]]:
    """The detected checks that have a command, the useful kinds first."""
    usable = [c for c in checks if getattr(c, "command", "")]
    ordered = sorted(usable, key=lambda c: CHECK_KINDS.index(c.kind) if c.kind in CHECK_KINDS else len(CHECK_KINDS))
    return [{"kind": c.kind, "command": c.command, "source": c.source} for c in ordered[:MAX_ITEMS]]


def facts_from(agent: Any, since: int = 0, checks: Sequence[Any] = ()) -> Facts:
    """What the request left behind, read from the agent loop: `since` is the index of its first turn."""
    turns = list(agent.turns)[since:]
    todo = getattr(agent.tools, "todo", None)
    gate = getattr(agent, "gate", None)
    changed = written_paths(turns)
    check = "failed" if agent.stop_reason == "verify_failed" else "missing" if changed and gate is None else ""
    return Facts(steps=len(turns), request=" ".join(str(getattr(agent, "last_user_text", "")).split())[:100],
                 open_items=[str(i.get("content") or "")[:60] for i in todo.open_items()] if todo is not None else [],
                 check=check, changed=changed, errors=failed_tools(turns), checks=offerable(checks))


def wanted(facts: Facts) -> bool:
    """Whether rows are worth showing: a task of some size or with open items, and something the facts point to."""
    return (facts.steps >= MIN_STEPS or bool(facts.open_items)) and bool(facts.open_items or facts.check or facts.errors or facts.changed)


def offers(facts: Facts, lang: str = "en") -> List[Dict[str, str]]:
    """The next steps the facts point to, as ready prompts the person may use or ignore: what is still to do, the likely step after it, and what may
    be wrong or doubtful in what was done. None when nothing real is left. Every row says `kind: next`, so that the screens draw them as plain lines."""
    t = STRINGS.get(lang) or STRINGS["en"]
    if not wanted(facts):
        return []
    rows: List[str] = []
    if facts.check == "failed":
        rows.append(t["p_fix"])
    if facts.open_items:
        rows.append(t["p_items"].format(items="; ".join(facts.open_items[:MAX_ITEMS])))
    if facts.errors:
        rows.append(t["p_errors"].format(tools=", ".join(facts.errors[:MAX_ITEMS])))
    if facts.checks:
        rows.append(t["p_checks"].format(commands="; ".join(c["command"] for c in facts.checks[:MAX_ITEMS])))
    elif facts.check == "missing":
        rows.append(t["p_verify"])
    if facts.changed:
        rows.append(t["p_review"].format(files=", ".join(Path(p).name for p in facts.changed[:MAX_ITEMS])))
    return [{"prompt": r, "kind": "next"} for r in rows[:MAX_ROWS]]


def offers_checks(facts: Facts, rows: Sequence[Dict[str, str]]) -> bool:
    """Whether the rows name the checks the folder seems to have (they always do when there are any): those are offered once per project."""
    return bool(facts.checks) and bool(rows)
