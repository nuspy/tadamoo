"""The draft of a skill, kept with its recording (`draft.json`), what the person can change in it, what still has to be decided, and the questions that ask for it.

The review page and the chat use the same operations: `edit(draft, op)` changes the draft, `blockers(draft)` says what is still undecided (a skill is published only when nothing is),
`questions(draft)` turns each undecided thing into a question with its answers, and every answer is one operation."""
from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from tadamoo.learn import events, reconstruct

SOURCES = ("ask", "photo", "file", "clipboard", "rule", "fixed")
LOOP_SOURCES = ("ask", "photo", "file")
NAME = re.compile(r"^[a-z_][a-z0-9_]{0,39}$")
FILE = "draft.json"


class DraftError(ValueError):
    """What cannot be done to the draft; the message is for the person."""


def load(rec: Path, rebuild: bool = False) -> Dict[str, Any]:
    path = rec / FILE
    if not rebuild:
        draft = events.read_json(path)
        if draft:
            return draft
    meta = events.read_json(rec / "meta.json")
    draft = reconstruct.build(events.read(rec / "events.jsonl"), {**meta, "id": rec.name})
    save(rec, draft)
    return draft


def save(rec: Path, draft: Dict[str, Any]) -> None:
    events.write_json(rec / FILE, draft)


def _find(steps: List[Dict[str, Any]], step_id: str):
    """(the list holding the step, its index) or (None, -1)."""
    for i, s in enumerate(steps):
        if s["id"] == step_id:
            return steps, i
        found = _find(s.get("body") or [], step_id)
        if found[0] is not None:
            return found
    return None, -1


def step(draft: Dict[str, Any], step_id: str) -> Dict[str, Any]:
    holder, i = _find(draft["steps"], step_id)
    if holder is None:
        raise DraftError(f"there is no step {step_id}")
    return holder[i]


def var(draft: Dict[str, Any], name: str) -> Dict[str, Any]:
    for v in draft["variables"]:
        if v["name"] == name:
            return v
    raise DraftError(f"there is no variable {name}")


def _refresh(draft: Dict[str, Any]) -> None:
    lang = draft.get("lang") or "it"
    for s in reconstruct._walk(draft["steps"]):
        if not s.get("edited_text"):
            s["text"] = reconstruct._describe(s, lang, draft["variables"])
    draft["inputs"], draft["checks"] = reconstruct._inputs(draft["steps"], draft["variables"])


def edit(draft: Dict[str, Any], op: Dict[str, Any]) -> Dict[str, Any]:
    """Applies one operation and returns the draft; nothing is changed when the operation is refused."""
    work = copy.deepcopy(draft)
    kind = op.get("op")
    if kind == "set_meta":
        for key in ("name", "description"):
            if key in op:
                work[key] = str(op[key]).strip()[:600 if key == "description" else 60]
    elif kind == "set_var":
        v = var(work, str(op.get("name") or ""))
        if "source" in op:
            if op["source"] not in SOURCES:
                raise DraftError(f"a source is one of {', '.join(SOURCES)}")
            v["source"] = op["source"]
        for key in ("label", "rule"):
            if key in op:
                v[key] = str(op[key]).strip()[:300]
        if "skip_if_empty" in op:
            v["skip_if_empty"] = bool(op["skip_if_empty"])
        if op.get("new_name"):
            new = str(op["new_name"]).strip()
            if not NAME.match(new) or any(x["name"] == new for x in work["variables"]):
                raise DraftError("a name is lower-case letters, digits and _, from a letter, and not used by another value")
            for s in reconstruct._walk(work["steps"]):
                if s.get("var") == v["name"]:
                    s["var"] = new
            v["name"] = new
    elif kind == "set_step":
        s = step(work, str(op.get("id") or ""))
        if "text" in op:
            s["text"], s["edited_text"] = str(op["text"]).strip()[:300], True
        for key in ("enabled", "confirm"):
            if key in op:
                s[key] = bool(op[key])
    elif kind == "delete_step":
        holder, i = _find(work["steps"], str(op.get("id") or ""))
        if holder is None:
            raise DraftError(f"there is no step {op.get('id')}")
        gone = holder.pop(i)
        for s in reconstruct._walk([gone]):
            if s.get("var"):
                work["variables"] = [v for v in work["variables"] if v["name"] != s["var"]]
    elif kind == "make_variable":
        s = step(work, str(op.get("id") or ""))
        if s["kind"] != "type":
            raise DraftError("only something typed can be a value that changes")
        if not s.get("var"):
            used = {v["name"] for v in work["variables"]}
            _make_var(work, s, used)["reason"] = "chosen"
    elif kind == "make_fixed":
        s = step(work, str(op.get("id") or ""))
        if s.get("var"):
            work["variables"] = [v for v in work["variables"] if v["name"] != s["var"]]
            s.pop("var")
    elif kind == "set_secret":
        s = step(work, str(op.get("id") or ""))
        if s["kind"] != "secret":
            raise DraftError("this step does not type a password")
        vault = op.get("vault")
        # the vault fills {{vault:ENTRY.FIELD}}: an entry is letters, digits, - and _ (40 at most), a field lowercase; a name alone is the entry's password
        if vault != "ask" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}(\.[a-z][a-z0-9_]{0,31})?", str(vault or "")):
            raise DraftError("the vault entry is its name (letters, digits, - and _), or its name and field separated by a dot; or ask every time")
        if vault != "ask" and "." not in vault:
            vault += ".password"
        s["secret"] = {"vault": vault}
    else:
        raise DraftError("unknown operation")
    _refresh(work)
    return work


def _make_var(draft: Dict[str, Any], s: Dict[str, Any], used: set) -> Dict[str, Any]:
    t = s["target"]
    base = name = reconstruct.slug(t.get("label") or t.get("name") or "", "valore")
    n = 2
    while name in used:
        name, n = f"{base}_{n}", n + 1
    s["var"] = name
    v = {"name": name, "label": t.get("label") or t.get("name") or name, "example": s["value"], "examples": [s["value"]], "source": "unset", "rule": "", "step": s["id"]}
    draft["variables"].append(v)
    return v


def blockers(draft: Dict[str, Any]) -> List[Dict[str, str]]:
    """What is still undecided: [{code, ref}]."""
    out: List[Dict[str, str]] = []
    if not str(draft.get("name") or "").strip():
        out.append({"code": "name", "ref": ""})
    if not str(draft.get("description") or "").strip():
        out.append({"code": "description", "ref": ""})
    for v in draft["variables"]:
        if v["source"] == "unset":
            out.append({"code": "source", "ref": v["name"]})
        elif v["source"] == "rule" and not v.get("rule"):
            out.append({"code": "rule", "ref": v["name"]})
        elif v.get("loop") and v["source"] not in LOOP_SOURCES + ("fixed",):
            out.append({"code": "loop_source", "ref": v["name"]})
    for loop in (s for s in draft["steps"] if s["kind"] == "loop"):
        sources = {v["source"] for v in draft["variables"] if v.get("loop") == loop["id"] and v["source"] not in ("fixed", "unset")}
        if len(sources) > 1:
            out.append({"code": "mixed_sources", "ref": loop["id"]})
    for s in reconstruct._walk(draft["steps"]):
        if s["kind"] == "secret" and not (s.get("secret") or {}).get("vault"):
            out.append({"code": "secret", "ref": s["id"]})
    return out


QUESTIONS = {
    "it": {"name": "Come si chiama questa skill?", "description": "A che serve, e come la chiederai? (per esempio «quando ho un foglio di consegna da caricare»)",
           "source": "Hai scritto «{example}» nel campo «{label}». Da dove prendo questo valore ogni volta?", "rule": "Qual è la regola per «{label}»? Spiegala a parole.",
           "secret": "Per la password nel campo «{field}»: dove la tengo?", "mixed_sources": "Le colonne di questo ciclo hanno fonti diverse: da dove prendo tutte le righe?",
           "loop_source": "Per «{label}», che si ripete: da dove prendo l'elenco?",
           "answers": {"ask": "Chiedimelo ogni volta", "photo": "Da una foto o scansione", "file": "Da un file (CSV o Excel)", "clipboard": "Dagli appunti", "rule": "Con una regola che ti spiego",
                       "fixed": "È sempre lo stesso", "vault_ask": "Chiedimela ogni volta"}},
    "en": {"name": "What is this skill called?", "description": "What is it for, and how will you ask for it? (for example “when I have a delivery sheet to enter”)",
           "source": "You typed “{example}” in the field “{label}”. Where do I get this value each time?", "rule": "What is the rule for “{label}”? Say it in words.",
           "secret": "For the password in the field “{field}”: where do I keep it?", "mixed_sources": "The columns of this loop have different sources: where do I get all the rows?",
           "loop_source": "For “{label}”, which repeats: where do I get the list?",
           "answers": {"ask": "Ask me every time", "photo": "From a photo or scan", "file": "From a file (CSV or Excel)", "clipboard": "From the clipboard", "rule": "With a rule I explain",
                       "fixed": "It is always the same", "vault_ask": "Ask me every time"}},
}


def questions(draft: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One question for each undecided thing: {id, code, ref, text, answers: [{label, op}], free: op template or None} (a free answer is text the person writes)."""
    lang = draft.get("lang") if draft.get("lang") in QUESTIONS else "it"
    q = QUESTIONS[lang]
    out: List[Dict[str, Any]] = []
    for b in blockers(draft):
        code, ref = b["code"], b["ref"]
        item: Dict[str, Any] = {"id": f"{code}:{ref}", "code": code, "ref": ref, "answers": [], "free": None}
        if code in ("name", "description"):
            item["text"], item["free"] = q[code], {"op": "set_meta", "field": code}
        elif code in ("source", "loop_source", "mixed_sources", "rule"):
            v = next((x for x in draft["variables"] if x["name"] == ref), None) if code != "mixed_sources" else next((x for x in draft["variables"] if x.get("loop") == ref), None)
            v = v or {"name": ref, "label": ref, "example": ""}
            item["text"] = q[code if code != "mixed_sources" else "mixed_sources"].format(example=v.get("example", ""), label=v.get("label", ref))
            if code == "rule":
                item["free"] = {"op": "set_var", "name": ref, "field": "rule"}
            else:
                choices = LOOP_SOURCES if v.get("loop") else SOURCES
                item["answers"] = [{"label": q["answers"][s], "op": {"op": "set_var", "name": v["name"], "source": s}} for s in choices]
        elif code == "secret":
            s = step(draft, ref)
            item["text"] = q["secret"].format(field=(s.get("target") or {}).get("label") or (s.get("target") or {}).get("name") or "")
            item["answers"] = [{"label": q["answers"]["vault_ask"], "op": {"op": "set_secret", "id": ref, "vault": "ask"}}]
            item["free"] = {"op": "set_secret", "id": ref, "field": "vault"}
        out.append(item)
    return out


def answer(draft: Dict[str, Any], qid: str, choice: Optional[int] = None, text: str = "") -> Dict[str, Any]:
    """Applies the answer to a question: the number of one of its answers, or free text."""
    item = next((x for x in questions(draft) if x["id"] == qid), None)
    if item is None:
        raise DraftError("that question is already answered")
    if choice is not None:
        if not 0 <= choice < len(item["answers"]):
            raise DraftError("there is no such answer")
        return edit(draft, item["answers"][choice]["op"])
    if item["free"] and text.strip():
        free = dict(item["free"])
        field = free.pop("field")
        return edit(draft, {**free, field: text.strip()})
    raise DraftError("answer with one of the choices or with text")
