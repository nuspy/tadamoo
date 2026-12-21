"""From the events of a recording to a draft of the skill: the steps in plain words, what varies, the loops.

The draft is a JSON document the person reviews and corrects (draft.py edits it, publish.py turns it into a personal skill). Nothing here asks a model: the events say what was done,
and what the person said (narration) and marked says what changes. A loop is what the person called a loop, or the same steps done again and again with other values.

    steps      [{id, kind: window|goto|click|type|secret|key|wait|loop, text, t, ...}]; a loop holds its steps in `body`
    variables  [{name, label, example, examples, source, rule, step, loop}]; a source is what the person chooses (`unset` until then)
    inputs     what the skill is given when it runs, from the variables and the loops
    checks     what must be true at the end (the count of things done is the count of things read)
    notes      what the recorder could not see, said once"""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

SOURCES = ("unset", "ask", "photo", "file", "clipboard", "rule", "fixed")
TEXTS = {
    "it": {"window": "Passa al programma «{title}» ({app})", "goto": "Vai alla pagina {url}", "click": "Clicca «{name}»", "click_unnamed": "Clicca (elemento senza nome, {role})",
           "type": "Scrivi «{value}» nel campo «{field}»", "type_var": "Scrivi il valore «{var}» (esempio: {value}) nel campo «{field}»", "type_here": "Scrivi «{value}»",
           "type_var_here": "Scrivi il valore «{var}» (esempio: {value})", "secret": "Scrivi la password nel campo «{field}»", "key": "Premi {key}", "wait": "Aspetta che {what}",
           "loop": "Ripeti per ogni {items} ({n} volte nella registrazione)", "field": "campo", "items": "riga", "wait_any": "il programma ha finito"},
    "en": {"window": "Switch to the program “{title}” ({app})", "goto": "Go to the page {url}", "click": "Click “{name}”", "click_unnamed": "Click (an element with no name, {role})",
           "type": "Type “{value}” in the field “{field}”", "type_var": "Type the value “{var}” (example: {value}) in the field “{field}”", "type_here": "Type “{value}”",
           "type_var_here": "Type the value “{var}” (example: {value})", "secret": "Type the password in the field “{field}”", "key": "Press {key}", "wait": "Wait until {what}",
           "loop": "Repeat for each {items} ({n} times in the recording)", "field": "field", "items": "row", "wait_any": "the program has finished"},
}
LINK_S, MERGE_S, NARRATION_S = 3.0, 4.0, 8.0
WAIT_SECONDS = 3
WAIT_WORDS = re.compile(r"(?:aspetta(?: che| finche)?|attendi(?: che| finche)?|wait (?:until|for|till))\s+(.*)", re.I)
DATE_FORMS = ("%d/%m/%Y", "%Y-%m-%d", "%d.%m.%Y", "%d-%m-%Y")


def slug(text: str, fallback: str = "valore") -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = re.sub(r"[^a-z0-9]+", "_", "".join(c for c in text if not unicodedata.combining(c))).strip("_")
    return (text[:30] or fallback).strip("_") or fallback


def _target(el: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """What a replay needs to find an element again: the program, the window, the role and name (by the label for a field), the id, and the chain of names above it."""
    el = el or {}
    web = el.get("web") or {}
    role = web.get("role") or str(el.get("r") or "").lower()
    name = web.get("name") or el.get("label") or el.get("n") or ""                  # a field has a label, and its own name is what is typed in it
    out: Dict[str, Any] = {"app": el.get("app") or "", "win": el.get("win") or "", "role": role, "name": name}
    if el.get("label"):
        out["label"] = el["label"]
    if web.get("dom_id") or el.get("id"):
        out["id"] = web.get("dom_id") or el.get("id")
    if web:
        out["web"] = True
    if el.get("cls"):
        out["cls"] = el["cls"]
    path = [p.get("n") for p in (el.get("path") or []) if p.get("n")]
    if path:
        out["path"] = path[-4:]
    if el.get("rect"):
        out["rect"] = el["rect"]
    return out


def _same_field(a: Optional[Dict[str, Any]], b: Optional[Dict[str, Any]]) -> bool:
    if not a or not b:
        return False
    if a.get("id") and a.get("id") == b.get("id") and a.get("cls") == b.get("cls"):
        return True
    return bool(a.get("label") or a.get("n")) and (a.get("label"), a.get("cls")) == (b.get("label"), b.get("cls"))


def _signature(step: Dict[str, Any]) -> Tuple:
    t = step.get("target") or {}
    return (step["kind"], t.get("app"), t.get("role"), t.get("name") if step["kind"] != "click" or t.get("web") or t.get("role") != "text" else "", t.get("id"), step.get("key"))


def build(events: List[Dict[str, Any]], meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    meta = meta or {}
    lang = meta.get("lang") if meta.get("lang") in TEXTS else "it"
    events = sorted(events, key=lambda e: e.get("t", 0))
    steps: List[Dict[str, Any]] = []
    elements: Dict[str, Dict[str, Any]] = {}             # step id -> the raw element, for matching a click with the text that follows
    notes: List[str] = []
    marks: List[Dict[str, Any]] = []
    narrations: List[Dict[str, Any]] = []
    window: Optional[Dict[str, Any]] = None
    emitted = None
    last_url = ""
    secrets_seen = 0

    def window_key(w: Dict[str, Any]) -> Tuple:
        return (w.get("app"), None if w.get("browser") else w.get("title"))

    def add(step: Dict[str, Any]) -> Dict[str, Any]:
        step["id"] = f"s{len(steps) + 1}"
        steps.append(step)
        return step

    def before_interaction(t: float) -> None:
        nonlocal emitted
        if window and window_key(window) != emitted:
            emitted = window_key(window)
            add({"kind": "window", "t": window.get("t", t), "app": window.get("app"), "title": window.get("title"), "path": window.get("path"), "browser": bool(window.get("browser")),
                 "elevated": bool(window.get("elevated"))})

    for e in events:
        kind = e.get("kind")
        if kind == "window":
            window = e
            if e.get("blind"):
                notes.append(f"blind:{e.get('app')}")
        elif kind == "page":
            url = e.get("url") or ""
            prev = steps[-1] if steps else None
            if prev and prev["kind"] in ("click", "key") and e["t"] - prev["t"] <= LINK_S and url != last_url:
                prev.setdefault("expect", {})["page"] = url
            elif url != last_url:
                before_interaction(e["t"])
                add({"kind": "goto", "t": e["t"], "url": url, "title": e.get("title", "")})
            last_url = url
        elif kind == "click":
            before_interaction(e["t"])
            el = e.get("element") or {}
            step = add({"kind": "click", "t": e["t"], "target": _target(el), "button": e.get("button", "left"), "count": e.get("count", 1), **({"frame": e["frame"]} if e.get("frame") else {})})
            elements[step["id"]] = el
            if not (step["target"]["name"] or step["target"].get("id")):
                step["warn"] = "unnamed"
        elif kind == "text":
            before_interaction(e["t"])
            field = e.get("field") or {}
            prev = steps[-1] if steps else None
            merged = bool(prev and prev["kind"] == "click" and _same_field(elements.get(prev["id"]), field) and e["t"] - prev["t"] <= MERGE_S)
            step = {"kind": "secret" if e.get("secret") else "type", "t": prev["t"] if merged else e["t"], "target": _target(field), "focus": "click" if merged else "keyboard"}
            if e.get("secret"):
                secrets_seen += 1
                step["secret"] = {"vault": None}
            else:
                step["value"] = e.get("value", "")
            if merged:
                if prev.get("frame"):
                    step["frame"] = prev["frame"]
                step["id"] = prev["id"]
                steps[-1] = step
                elements[step["id"]] = field
            else:
                add(step)
                elements[step["id"]] = field
        elif kind == "key":
            before_interaction(e["t"])
            add({"kind": "key", "t": e["t"], "key": e.get("key")})
        elif kind == "mark":
            marks.append(e)
        elif kind == "narration":
            narrations.append(e)
    for s in steps:
        if s["kind"] == "click" and s["id"] in elements:
            nxt = next((x for x in events if x.get("kind") == "window" and 0 < x["t"] - s["t"] <= LINK_S and x.get("title") != (s["target"].get("win"))), None)
            if nxt and not nxt.get("browser"):
                s.setdefault("expect", {})["window"] = nxt.get("title")
    if secrets_seen:
        notes.append(f"secrets:{secrets_seen}")

    variables: List[Dict[str, Any]] = []
    used: set = set()

    def make_var(step: Dict[str, Any], reason: str) -> None:
        if step.get("var") or step["kind"] != "type":
            return
        t = step["target"]
        name, n = slug(t.get("label") or t.get("name") or "", "valore"), 2
        base = name
        while name in used:
            name, n = f"{base}_{n}", n + 1
        used.add(name)
        step["var"] = name
        variables.append({"name": name, "label": t.get("label") or t.get("name") or name, "example": step["value"], "examples": [step["value"]], "source": "unset", "rule": "", "step": step["id"], "reason": reason})

    by_time = [s for s in steps if s["kind"] == "type"]

    def nearest_type(t0: float, t1: float) -> Optional[Dict[str, Any]]:
        before = [s for s in by_time if s["t"] <= t1 + 0.5 and t0 - s["t"] <= NARRATION_S]
        return before[-1] if before else next((s for s in by_time if s["t"] > t1 and s["t"] - t1 <= NARRATION_S), None)

    for m in marks:
        if m.get("name") == "variable":
            s = next((x for x in reversed(by_time) if x["t"] <= m["t"] + 0.5), None)
            if s:
                make_var(s, "marked")
    for nar in narrations:
        end = nar.get("end") or nar["t"]
        tags = nar.get("keywords") or []
        s = steps_near(steps, nar["t"], end)
        if s is not None:
            s.setdefault("said", []).append(nar.get("text", ""))
        if "variable" in tags:
            target = nearest_type(nar["t"], end)
            if target:
                make_var(target, "said")
        if "if_empty" in tags:
            target = nearest_type(nar["t"], end)
            if target:
                make_var(target, "said")
                next(v for v in variables if v["name"] == target["var"])["skip_if_empty"] = True
        if "wait" in tags:
            said = WAIT_WORDS.search(_plain_text(nar.get("text", "")))
            steps.append({"kind": "wait", "t": nar["t"], "seconds": WAIT_SECONDS, "what": (said.group(1).strip(" .,!") if said else "") or TEXTS[lang]["wait_any"]})
        for tag, what in (("secret", "secret"), ("ask", "ask"), ("photo", "photo"), ("clipboard", "clipboard")):
            if tag in tags:
                target = nearest_type(nar["t"], end)
                if target and what != "secret":
                    make_var(target, "said")
                    for v in variables:
                        if v["name"] == target.get("var"):
                            v["source"] = what

    steps.sort(key=lambda s: s["t"])
    loops = _explicit_loops(steps, marks, narrations) or _implicit_loops(steps)
    steps = _fold_loops(steps, loops, make_var, variables, lang, used)
    _number(steps)
    today = date.today()
    for s in _walk(steps):
        if s["kind"] == "type" and not s.get("var"):
            for form in DATE_FORMS:
                if s["value"] == today.strftime(form):
                    make_var(s, "date")
                    for v in variables:
                        if v["name"] == s["var"]:
                            v["source"] = "rule"
                            v["rule"] = "oggi" if lang == "it" else "today"
    for s in _walk(steps):
        s["text"] = _describe(s, lang, variables)
    inputs, checks = _inputs(steps, variables)
    return {"version": 1, "name": meta.get("name") or "", "description": "", "lang": lang, "steps": steps, "variables": variables, "inputs": inputs, "checks": checks, "notes": notes,
            "source": {"recording": meta.get("id", ""), "events": len(events)}}


def _plain_text(text: str) -> str:
    """The sentence without the dots and commas at its ends, as the wait is read from it."""
    return " ".join(str(text).split())


def _walk(steps: List[Dict[str, Any]]):
    for s in steps:
        yield s
        yield from _walk(s.get("body") or [])


def _number(steps: List[Dict[str, Any]]) -> None:
    n = 0
    for s in _walk(steps):
        if s["kind"] != "loop":
            n += 1
            s["id"] = f"s{n}"


def steps_near(steps: List[Dict[str, Any]], t0: float, t1: float) -> Optional[Dict[str, Any]]:
    """The step a sentence belongs to: the one done while it was said or, failing that, the closest one within a few seconds."""
    best, gap = None, NARRATION_S
    for s in steps:
        d = 0.0 if t0 - 1.0 <= s["t"] <= t1 + 1.0 else min(abs(s["t"] - t0), abs(s["t"] - t1))
        if d < gap:
            best, gap = s, d
    return best


def _explicit_loops(steps: List[Dict[str, Any]], marks: List[Dict[str, Any]], narrations: List[Dict[str, Any]]) -> List[Tuple[int, int]]:
    """(first, last) indexes of the steps between 'begin a loop' and 'end of the loop', said or marked."""
    points = [(m["t"], m["t"], m.get("name")) for m in marks if m.get("name") in ("loop_start", "loop_end")]
    for n in narrations:
        points += [(n["t"], n.get("end") or n["t"], tag) for tag in (n.get("keywords") or []) if tag in ("loop_start", "loop_end")]
    points.sort()
    out, start = [], None
    for t0, t1, tag in points:
        if tag == "loop_start":
            first = next((i for i, s in enumerate(steps) if s["t"] > t1 - 0.2), None)
            start = first if start is None else start
        elif tag == "loop_end" and start is not None:
            last = max((i for i, s in enumerate(steps) if s["t"] <= t1 + 0.2), default=None)
            if last is not None and last >= start:
                out.append((start, last))
            start = None
    return out


def _implicit_loops(steps: List[Dict[str, Any]]) -> List[Tuple[int, int]]:
    """Runs of the same block of steps done at least twice in a row with other values (the block is two or more steps)."""
    sigs = [_signature(s) for s in steps]
    n, found, i = len(steps), [], 0
    while i < n:
        best = None
        for p in range(2, (n - i) // 2 + 1):
            block, reps = sigs[i:i + p], 1
            if not any(s["kind"] == "type" for s in steps[i:i + p]):
                continue                                                 # something done again with other values has a value to change
            while sigs[i + reps * p:i + (reps + 1) * p] == block:
                reps += 1
            if reps >= 2 and (best is None or p * reps > best[0] * best[1]):
                best = (p, reps)
        if best:
            found.append((i, i + best[0] * best[1] - 1, best[0]))
            i += best[0] * best[1]
        else:
            i += 1
    return [(a, b) for a, b, _ in found]


def _fold_loops(steps: List[Dict[str, Any]], loops: List[Tuple[int, int]], make_var, variables: List[Dict[str, Any]], lang: str, used: set) -> List[Dict[str, Any]]:
    if not loops:
        return steps
    out: List[Dict[str, Any]] = []
    cursor, number = 0, 0
    for first, last in loops:
        out += steps[cursor:first]
        run = steps[first:last + 1]
        period = _period(run)
        body, rest = run[:period], [run[i:i + period] for i in range(period, len(run), period)]
        number += 1
        for k, s in enumerate(body):
            if s["kind"] == "type":
                make_var(s, "loop")
                v = next((x for x in variables if x["name"] == s.get("var")), None)
                if v:
                    v["loop"] = f"L{number}"
                    v["examples"] = [s["value"]] + [it[k]["value"] for it in rest if len(it) > k and it[k]["kind"] == "type"]
                    v["example"] = v["examples"][0]
                    if len(set(v["examples"])) == 1 and rest:
                        v["source"] = "fixed"
        out.append({"kind": "loop", "id": f"L{number}", "t": run[0]["t"], "seen": 1 + len(rest), "over": f"L{number}", "body": body})
        cursor = last + 1
    return out + steps[cursor:]


def _period(run: List[Dict[str, Any]]) -> int:
    """How many steps one turn of a loop has: the shortest block that repeats to make the run (the whole run, for a loop said by the person)."""
    sigs = [_signature(s) for s in run]
    for p in range(1, len(run) // 2 + 1):
        if len(run) % p == 0 and all(sigs[i] == sigs[i % p] for i in range(len(run))):
            return p
    return len(run)


def _describe(step: Dict[str, Any], lang: str, variables: List[Dict[str, Any]]) -> str:
    t = TEXTS[lang]
    target = step.get("target") or {}
    field = target.get("label") or target.get("name") or t["field"]
    kind = step["kind"]
    if kind == "window":
        return t["window"].format(title=step.get("title") or "", app=step.get("app") or "")
    if kind == "goto":
        return t["goto"].format(url=step.get("url"))
    if kind == "click":
        return t["click"].format(name=target["name"]) if target.get("name") else t["click_unnamed"].format(role=target.get("role") or "?")
    if kind == "type":
        here = not (target.get("label") or target.get("name"))
        if step.get("var"):
            label = next((v["label"] for v in variables if v["name"] == step["var"]), step["var"])
            return (t["type_var_here"] if here else t["type_var"]).format(var=label, value=step["value"], field=field)
        return (t["type_here"] if here else t["type"]).format(value=step["value"], field=field)
    if kind == "secret":
        return t["secret"].format(field=field)
    if kind == "key":
        return t["key"].format(key=step.get("key"))
    if kind == "wait":
        return t["wait"].format(what=step.get("what") or "")
    if kind == "loop":
        return t["loop"].format(items=t["items"], n=step.get("seen", 1))
    return kind


def _inputs(steps: List[Dict[str, Any]], variables: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """What the skill is given: one value for each variable outside a loop, one list for each loop (a row is made of the loop's variables)."""
    inputs: List[Dict[str, Any]] = []
    checks: List[Dict[str, Any]] = []
    for s in steps:
        if s["kind"] == "loop":
            columns = [v["name"] for v in variables if v.get("loop") == s["id"] and v["source"] != "fixed"]
            inputs.append({"name": s["id"], "type": "list", "columns": columns, "loop": s["id"]})
            checks.append({"kind": "count", "loop": s["id"]})
    for v in variables:
        if not v.get("loop"):
            inputs.append({"name": v["name"], "type": "text", "variable": v["name"]})
    return inputs, checks
