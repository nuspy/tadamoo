"""The capabilities TaDaMoo developed for itself, as the harness knows them: a capability that is in the code and is not listed is not used.

The register is a module of the sources (selfmade_register.py, beside this one), so it travels with the code it describes and is installed
wherever that code is: every change proposed by a study (tadamoo/selfstudy.py) carries its entry, written by the program from what the
author declares. One entry says what TaDaMoo can do
now, when to use it and which tools of the agent give it. The harness reads the register when a conversation starts:

- a line of the block "what you are" names the capabilities whose tools are registered in that conversation (never one that is not there);
- each capability is an entry of the capability index (tadamoo/capabilities.py), so `find_capability` gives its description and its tools at
  the moment the model looks for a way to do something;
- `self_status` lists them.

Nothing here calls a model."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any, Collection, Dict, List, Optional

REGISTER = Path(__file__).with_name("selfmade_register.py")
REL = "tadamoo/selfmade_register.py"                # the register, from the root of the sources
HEAD = ('"""The capabilities TaDaMoo developed for itself, one entry each (tadamoo/selfmade.py reads this file and says what an entry holds).\n'
        'A program writes it: every change a study proposes carries its entry."""\n')
MARK = "CAPABILITIES = "
PREFIX = "selfmade:"                                # the id of a capability in the capability index
ID_CHARS, TEXT_CHARS, TOOLS_MAX = 60, 400, 12
LINE_MAX = 12                                       # the capabilities the prompt line names; the others are found by find_capability

_NAME = re.compile(r"[a-z][a-z0-9_]*")


def entry(capability: Any, limit: str = "") -> Dict[str, Any]:
    """One entry of the register from what a proposal declares. ValueError says what is missing, in words its author can act on."""
    if not isinstance(capability, dict):
        raise ValueError("capability: an object with name, what, when and tools")
    name = str(capability.get("name") or "").strip().lower()
    what, when = " ".join(str(capability.get("what") or "").split()), " ".join(str(capability.get("when") or "").split())
    tools = capability.get("tools")
    if not _NAME.fullmatch(name) or len(name) > ID_CHARS:
        raise ValueError("capability.name: a short name in lower case with underscores, for example contacts_add")
    if not what or len(what) > TEXT_CHARS:
        raise ValueError(f"capability.what: one or two sentences that say what TaDaMoo can do now, at most {TEXT_CHARS} characters")
    if not when or len(when) > TEXT_CHARS:
        raise ValueError(f"capability.when: the kind of request it is used for, at most {TEXT_CHARS} characters")
    if not isinstance(tools, list) or not tools or len(tools) > TOOLS_MAX or not all(isinstance(t, str) and _NAME.fullmatch(t.strip()) for t in tools):
        raise ValueError("capability.tools: the names of the agent's tools that give the capability, at least one")
    return {"id": name, "what": what, "when": when, "tools": [t.strip() for t in tools], "limit": str(limit or "")}


def _valid(row: Any) -> bool:
    return (isinstance(row, dict) and isinstance(row.get("id"), str) and bool(_NAME.fullmatch(row["id"])) and isinstance(row.get("what"), str) and bool(row["what"].strip())
            and isinstance(row.get("when"), str) and isinstance(row.get("tools"), list) and bool(row["tools"]) and all(isinstance(t, str) and t for t in row["tools"]))


def read(text: str) -> List[Dict[str, Any]]:
    """The entries of a register given as text; one that cannot be read, or an entry that is not whole, counts as not there."""
    at = text.find("\n" + MARK)
    try:
        rows = ast.literal_eval(text[at + 1 + len(MARK):].strip()) if at >= 0 else None      # a list of plain values: read, never run
    except (ValueError, SyntaxError):
        return []
    return [{"id": r["id"], "what": r["what"].strip(), "when": r["when"].strip(), "tools": list(r["tools"]), "limit": str(r.get("limit") or "")}
            for r in rows if _valid(r)] if isinstance(rows, list) else []


def load(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    try:
        return read((path or REGISTER).read_text(encoding="utf-8"))
    except OSError:
        return []


def with_entry(text: str, new: Dict[str, Any]) -> str:
    """The register's text with an entry added; one with the same name is replaced (a capability that was made better says what it does now)."""
    rows = [r for r in read(text) if r["id"] != new["id"]] + [new]
    return HEAD + MARK + json.dumps(rows, ensure_ascii=False, indent=1) + "\n"      # strings and lists only: the same text is JSON and Python


def usable(names: Collection[str], entries: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """The capabilities whose tools are all registered in this conversation."""
    have = set(names)
    return [e for e in (load() if entries is None else entries) if all(t in have for t in e["tools"])]


def prompt_line(names: Collection[str], entries: Optional[List[Dict[str, Any]]] = None) -> str:
    """The line of the block "what you are"; "" when TaDaMoo developed nothing that this conversation can use."""
    rows = usable(names, entries)
    if not rows:
        return ""
    shown = "; ".join(f"`{', '.join(e['tools'])}`: {e['what'].rstrip('.')}" for e in rows[:LINE_MAX])
    more = f"; and {len(rows) - LINE_MAX} more" if len(rows) > LINE_MAX else ""
    return ("- TaDaMoo developed these capabilities for itself; they are yours like any other tool, and `find_capability` says when each one is used: " + shown + more + ".")


def limits_done(names: Collection[str], entries: Optional[List[Dict[str, Any]]] = None) -> List[str]:
    """The limits (their keys in tadamoo/selflimits.py) that a capability usable here has removed."""
    return [e["limit"] for e in usable(names, entries) if e["limit"]]


def describe(e: Dict[str, Any]) -> str:
    return f"{e['what'].rstrip('.')}. Use it when: {e['when'].rstrip('.')}. Tools: {', '.join(e['tools'])}."


def index_entries(entries: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """The register as entries of the capability index: what `find_capability` finds when the model looks for a way to do something."""
    out = []
    for e in (load() if entries is None else entries):
        words = sorted({w for w in re.findall(r"[a-z]{3,}", (e["id"] + " " + " ".join(e["tools"])).replace("_", " "))})
        out.append({"id": PREFIX + e["id"], "name": e["id"].replace("_", " "), "kind": "builtin", "origin": "builtin", "path": "", "sha": "", "command": "",
                    "description": f"Your own tool{'s' if len(e['tools']) > 1 else ''} `{', '.join(e['tools'])}` (developed by TaDaMoo for itself): {e['what'].rstrip('.')}. "
                                   f"Use when: {e['when'].rstrip('.')}.", "tags": ["selfmade", *words], "forced_node": "other"})      # the tools first: a hit is shown cut
    return out


def body(entry_id: str, entries: Optional[List[Dict[str, Any]]] = None) -> Optional[str]:
    """What `load_capability` answers for a capability of the register; None when the id is not one."""
    if not entry_id.startswith(PREFIX):
        return None
    found = next((e for e in (load() if entries is None else entries) if e["id"] == entry_id[len(PREFIX):]), None)
    return None if found is None else describe(found) + " The tools are among your tool definitions: call them directly."
