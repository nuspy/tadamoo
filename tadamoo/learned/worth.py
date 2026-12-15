"""Whether a kind of request is worth a recipe: measures taken by code from its traces, and a verdict from questions asked in a fixed
order (docs/architecture/learned-scripts/convenienza.md). No model is called and there are no weights: the first question that says no
decides, and its reason is kept for the person.

Verdicts: `no` (not learned), `offer` (learned, only ever offered to the model), `direct` (may come to run by itself), `wait` (the
traces cannot tell yet)."""
from __future__ import annotations

from collections import Counter
from statistics import median
from typing import Any, Dict, List, Tuple

from tadamoo.personal_skills.distill import leaves

from . import kinds, steps

WRITTEN_CHARS = 200            # a text this long that is neither the person's words nor a copy was written by the model
CHARS_PER_TOKEN = 4
DIRECT_TURNS, OFFER_TURNS = 1, 2       # what a recipe still costs the model: the closing turn, and the turn that chooses it when it is offered
TARGETS = ("path", "list")             # a value of these kinds says what a step acts on. A step is also aimed by free values when it takes no other kind from the sentence

VERDICTS = ("no", "offer", "direct")       # what the person may choose; `wait` is only ever code's own

REASONS = {
    "saves_little": "the model does it in nearly as few turns",
    "writes_text": "a text has to be written each time",
    "different_ways": "the same request was done in different ways",
    "one_trace": "one trace cannot tell a fixed value from a chosen one",
    "computed": "some values were worked out by the model: it is asked where they come from before anything is learned",
    "open_target": "a free value decides what an irreversible step acts on",
    "many_params": "too many values to recognise in a sentence",
    "offer_saves_nothing": "it may not run by itself, and offered to the model it saves nothing",
}


def turns_saved(turns: float) -> Tuple[float, float]:
    """(model turns saved when the recipe runs by itself, when it is offered to the model)."""
    return turns - DIRECT_TURNS, turns - OFFER_TURNS


def _positions(traces: List[Dict[str, Any]]) -> Dict[Tuple[int, str], List[Tuple[Any, str, Dict[str, Any]]]]:
    """For traces done the same way: each place a value sits in (useful step, path in its arguments) with, for every trace, the value,
    where it came from, and its step."""
    out: Dict[Tuple[int, str], List[Tuple[Any, str, Dict[str, Any]]]] = {}
    for trace in traces:
        way = steps.useful(trace)
        for i, step in enumerate(way):
            for path, value in leaves(step.get("arguments") or {}):
                out.setdefault((i, path), []).append((value, steps.origin(value, trace, way[:i]), step))
    return out


def measures(traces: List[Dict[str, Any]], seen: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The numbers of one kind of request. `traces`: the traces kept for it; `seen`: the numbers of every task of the kind, also of
    those that left no trace."""
    turns = [s["turns"] for s in seen if isinstance(s.get("turns"), (int, float))] or [t.get("turns") or 0 for t in traces]
    live = float(median(turns)) if turns else 0.0
    direct, offer = turns_saved(live)
    stamps = [s["ts"] for s in seen if isinstance(s.get("ts"), (int, float))]
    ways = Counter(steps.fingerprint(t) for t in traces)
    main = ways.most_common(1)[0][0] if ways else ()
    same = [t for t in traces if steps.fingerprint(t) == main]
    params: Dict[Tuple[Any, ...], str] = {}
    aimed: Dict[int, List[str]] = {}            # for each step that cannot be undone: the kinds of the values it takes from the person's words
    computed = unexplained = written = 0
    for (at, _), values in _positions(same).items():
        origins = {o for _, o, _ in values}
        value, _, step = values[0]
        if "words" in origins:
            kind = kinds.kind_of(value)
            params[tuple(str(v) for v, _, _ in values)] = kind
            if step.get("effect") == "irreversible" or step.get("outward"):
                aimed.setdefault(at, []).append(kind)
        elif not origins - {""}:
            varies = len({str(v) for v, _, _ in values}) > 1
            if isinstance(value, str) and len(value) > WRITTEN_CHARS and (varies or len(same) < 2):
                written += 1
            elif varies:
                computed += 1
            elif len(same) < 2:
                unexplained += 1
    open_target = any(set(found) & set(TARGETS) or all(k in kinds.OPEN for k in found) for found in aimed.values())
    return {
        "count": len(seen) or len(traces), "traces": len(traces), "days": round((max(stamps) - min(stamps)) / 86400, 1) if len(stamps) > 1 else 0.0,
        "turns": live, "saved_direct": direct, "saved_offer": offer, "steps": len(main), "tools": list(main),
        "dispersion": round(1 - ways[main] / len(traces), 2) if traces else 0.0,
        "params": len(params), "open_params": sum(k in kinds.OPEN for k in params.values()), "param_kinds": sorted(params.values()),
        "computed": computed, "unexplained": unexplained, "written": written, "open_target": open_target,
        "irreversible": any(s.get("effect") == "irreversible" or s.get("outward") for t in same[:1] for s in steps.useful(t)),
        "reasoning_tokens": int(median([(t.get("reasoning_chars") or 0) / CHARS_PER_TOKEN for t in traces])) if traces else 0,
    }


def verdict(m: Dict[str, Any], settings: Dict[str, Any]) -> Tuple[str, str]:
    """(verdict, the key in REASONS of what decided it; "" for `direct`)."""
    if m["saved_direct"] < settings["min_saved_turns"]:
        return "no", "saves_little"
    if m["written"]:
        return "no", "writes_text"
    if m["traces"] >= 2 and m["dispersion"] > settings["max_dispersion"]:
        return "no", "different_ways"
    if m["unexplained"]:
        return "wait", "one_trace"
    if m["computed"]:
        return "wait", "computed"
    capped = "open_target" if m["open_target"] else "many_params" if m["params"] > settings["max_params"] or m["open_params"] > settings["max_open_params"] else ""
    if capped:
        return ("offer", capped) if m["saved_offer"] >= 1 else ("no", "offer_saves_nothing")
    return "direct", ""


def card(traces: List[Dict[str, Any]], seen: List[Dict[str, Any]], settings: Dict[str, Any]) -> Dict[str, Any]:
    """The card of one kind of request: its measures, the verdict, and why."""
    m = measures(traces, seen)
    decided, why = verdict(m, settings)
    return {"measures": m, "verdict": decided, "reason": why, "why": REASONS.get(why, "")}
