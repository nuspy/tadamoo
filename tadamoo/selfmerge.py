"""Joining the files that the person's master and TaDaMoo's own chain both changed (tadamoo/selfgit.py).

Git marks each place it could not join. A model reads every such place with the text before both changes and what the chain's change was for,
and writes the text that keeps both. It also says whether there was one reading only: two changes that make the same function, option or text
do different things have no join a program or a model may choose, so those places are put to the person, who keeps the join proposed,
TaDaMoo's version or their own. A file one side removed is always put to the person. Nothing here writes a file: `content` gives the text
that `Copy.resolve` puts in the copy."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from tadamoo.merge.assist import LANGUAGES

CONTEXT_LINES = 12                         # the lines around a place the model reads with it
JOIN_TOKENS, CALL_TIMEOUT_S = 16000, 600.0
CHOICES = ("joined", "chain", "master")

SYSTEM = (
    "You join two changes of one file of TaDaMoo, a program that also develops parts of itself. `chain` is the change TaDaMoo made for itself; `master` is what the person "
    "who owns the program committed since; `base` is the text before both. Git could not join the places you are given.\n"
    "For each place write `text`: the lines that replace the place and keep what both changes are for. Keep the indentation and the style of the file, write no conflict "
    "marks, and change nothing that neither side changed.\n"
    "Set `sure` to true only when there is one reading: the two changes touch different things, one contains the other, or they are the same change written twice. Set it to "
    "false when the two changes make the same function, option, value or text do different things and nothing in the file says which one is meant: then `text` is still your "
    "best join, and `question` says in one or two plain sentences what the person must decide. `why` says in one sentence what you kept from each side.\n"
    "Answer by calling `join` once, with every place.")

TOOL = {"type": "function", "function": {
    "name": "join", "description": "Gives the joined text of every place.",
    "parameters": {"type": "object", "properties": {"places": {"type": "array", "items": {"type": "object", "properties": {
        "n": {"type": "integer", "description": "The number of the place"}, "text": {"type": "string", "description": "The lines that replace the place"},
        "sure": {"type": "boolean"}, "why": {"type": "string"}, "question": {"type": "string", "description": "Only when sure is false"}},
        "required": ["n", "text", "sure", "why"]}}}, "required": ["places"]}}}


class Unanswered(ValueError):
    """A place the person must decide has no choice yet."""


def split(marked: str) -> List[Any]:
    """The file with git's marks, as the texts between the places (str) and the places ({chain, base, master})."""
    out: List[Any] = []
    plain: List[str] = []
    place: Optional[Dict[str, List[str]]] = None
    part = ""
    for line in marked.replace("\r\n", "\n").splitlines(keepends=True):
        if place is None:
            if line.startswith("<<<<<<< "):
                if plain:
                    out.append("".join(plain))
                plain, place, part = [], {"chain": [], "base": [], "master": []}, "chain"
            else:
                plain.append(line)
        elif part == "chain" and line.startswith("|||||||"):
            part = "base"
        elif part in ("chain", "base") and line.rstrip("\n") == "=======":
            part = "master"
        elif part == "master" and line.startswith(">>>>>>> "):
            out.append({k: "".join(v) for k, v in place.items()})
            place = None
        else:
            place[part].append(line)
    if place is not None:
        raise ValueError("a conflict mark is not closed")
    if plain:
        out.append("".join(plain))
    return out


def _around(parts: List[Any], at: int) -> Dict[str, str]:
    before = parts[at - 1] if at and isinstance(parts[at - 1], str) else ""
    after = parts[at + 1] if at + 1 < len(parts) and isinstance(parts[at + 1], str) else ""
    return {"before": "".join(before.splitlines(keepends=True)[-CONTEXT_LINES:]), "after": "".join(after.splitlines(keepends=True)[:CONTEXT_LINES])}


def _ended(text: str, like: Dict[str, str]) -> str:
    return text + "\n" if text and not text.endswith("\n") and (like["chain"].endswith("\n") or like["master"].endswith("\n")) else text


def join_file(conflict: Dict[str, Any], client: Any, language: str = "") -> Dict[str, Any]:
    """What a model makes of one file in conflict: {"path", "whole", "places": [{n, chain, base, master, text, sure, why, question}]}.
    `whole`: one side removed the file (or it has no marks to read), so there is one place, with no join, for the person."""
    path = conflict["path"]
    parts = split(conflict.get("marked") or "")
    found = [(i, p) for i, p in enumerate(parts) if isinstance(p, dict)]
    if not found or conflict.get("chain") is None or conflict.get("master") is None:
        gone = "chain" if conflict.get("chain") is None else "master" if conflict.get("master") is None else ""
        return {"path": path, "whole": True, "places": [{"n": 1, "chain": conflict.get("chain"), "base": conflict.get("base"), "master": conflict.get("master"), "text": None,
                                                         "sure": False, "why": "", "question": "", "gone": gone}]}
    asked = [{"n": n, **_around(parts, i), "base": p["base"], "chain": p["chain"], "master": p["master"]} for n, (i, p) in enumerate(found, 1)]
    said: Dict[int, Dict[str, Any]] = {}
    reply = client.chat_completion(messages=[
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"File: {path}\nWhat TaDaMoo's change of this file was for:\n{conflict.get('purpose') or '(not recorded)'}\n\nThe places:\n"
                                    + json.dumps(asked, ensure_ascii=False, indent=1)
                                    + (f"\n\nThe person reads {LANGUAGES.get(language, language)}: write every `why` and `question` in {LANGUAGES.get(language, language)}." if language else "")}],
        tools=[TOOL], max_tokens=JOIN_TOKENS, timeout=CALL_TIMEOUT_S)
    for call in (((reply.get("choices") or [{}])[0].get("message") or {}).get("tool_calls") or []):
        try:
            args = json.loads((call.get("function") or {}).get("arguments") or "{}")
        except ValueError:
            continue
        for row in (args.get("places") if isinstance(args, dict) else None) or []:
            if isinstance(row, dict) and isinstance(row.get("n"), int) and isinstance(row.get("text"), str):
                said[row["n"]] = row
    places = []
    for n, (i, p) in enumerate(found, 1):
        row = said.get(n)
        places.append({"n": n, "chain": p["chain"], "base": p["base"], "master": p["master"], "text": _ended(row["text"], p) if row else None,
                       "sure": bool(row and row.get("sure") is True), "why": str((row or {}).get("why") or "")[:600], "question": str((row or {}).get("question") or "")[:600]})
    out = {"path": path, "whole": False, "places": places}
    if path.endswith(".py") and all(pl["sure"] for pl in places):
        try:
            compile(content(conflict, out, {}) or "", path, "exec")
        except (SyntaxError, ValueError) as exc:           # a join that is not a program any more is not one reading: the person sees it
            for pl in places:
                pl["sure"], pl["question"] = False, f"The joined file does not compile ({type(exc).__name__}: {str(exc)[:200]})."
    return out


def still(conflict: Dict[str, Any], joined: Dict[str, Any]) -> bool:
    """Whether the file in conflict is still the one that was joined: master or the chain may have moved since the places were read."""
    if joined.get("whole"):
        return (conflict.get("chain"), conflict.get("master")) == (joined["places"][0]["chain"], joined["places"][0]["master"])
    found = [p for p in split(conflict.get("marked") or "") if isinstance(p, dict)]
    return [(p["chain"], p["master"]) for p in found] == [(pl["chain"], pl["master"]) for pl in joined["places"]]


def open_places(joined: Dict[str, Any]) -> List[int]:
    """The places of a file the person must decide."""
    return [pl["n"] for pl in joined["places"] if not pl["sure"]]


def content(conflict: Dict[str, Any], joined: Dict[str, Any], choices: Dict[Any, str]) -> Optional[str]:
    """The text the file gets: every place the model was sure of takes its join, the others what the person chose (`choices`: place -> joined, chain
    or master). None: the file goes. Unanswered: a place the person must decide has no choice."""
    picked = {int(k): v for k, v in (choices or {}).items() if str(k).isdigit() and v in CHOICES}
    if joined.get("whole"):
        side = picked.get(1)
        if side not in ("chain", "master"):
            raise Unanswered(f"{joined['path']}: keep TaDaMoo's file or the person's")
        return conflict.get(side)
    by_n = {pl["n"]: pl for pl in joined["places"]}
    out, n = [], 0
    for part in split(conflict.get("marked") or ""):
        if isinstance(part, str):
            out.append(part)
            continue
        n += 1
        pl = by_n[n]
        side = picked.get(n) or ("joined" if pl["sure"] else "")
        if side == "joined" and pl["text"] is None or not side:
            raise Unanswered(f"{joined['path']}: place {n}")
        out.append(pl["text"] if side == "joined" else part[side])
    return "".join(out)
