"""From a reviewed draft to a personal skill: the definition with its parameters, and a small script that hands the plan to the player (runtime/tadamoo_learn.py).

The plan is the draft without what only the review needed; the player runs it through the same tools, permissions and audit as everything the agent does."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

from tadamoo.learn import draft as drafts, reconstruct

KEEP = ("id", "kind", "text", "target", "value", "var", "focus", "key", "url", "expect", "secret", "confirm", "enabled", "body", "over", "app", "title", "path", "browser", "button", "count", "warn")
PARAM_TEXT = {
    "it": {"rows_ask": "Elenco da inserire (una riga per volta; più colonne separate da «;»)", "rows_photo": "Foto o scansione del foglio", "rows_file": "File con l'elenco (CSV)",
           "value_photo": "Foto o scansione da cui leggere «{label}»", "value_file": "File da cui leggere «{label}»", "value_ask": "{label}", "example": "esempio: {example}"},
    "en": {"rows_ask": "List to enter (one row at a time; several columns separated by “;”)", "rows_photo": "Photo or scan of the sheet", "rows_file": "File with the list (CSV)",
           "value_photo": "Photo or scan to read “{label}” from", "value_file": "File to read “{label}” from", "value_ask": "{label}", "example": "example: {example}"},
}
SCRIPT = '''"""{name}: learned by watching the work being done; the steps are in PLAN and are run by the player (tadamoo_learn)."""
import json

from tadamoo_learn import play

PLAN = json.loads({plan!r})


def main(params):
    return play(PLAN, params)
'''


def _trim(steps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for s in steps:
        if s.get("enabled") is False:
            continue
        item = {k: s[k] for k in KEEP if k in s and k != "body"}
        if s.get("body"):
            item["body"] = _trim(s["body"])
        out.append(item)
    return out


def build(draft: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    """(spec, script) of the skill; DraftError while something is still undecided."""
    pending = drafts.blockers(draft)
    if pending:
        raise drafts.DraftError("still undecided: " + ", ".join(f"{b['code']} {b['ref']}".strip() for b in pending))
    lang = draft.get("lang") if draft.get("lang") in PARAM_TEXT else "it"
    texts = PARAM_TEXT[lang]
    params: List[Dict[str, Any]] = []
    variables = {v["name"]: v for v in draft["variables"]}
    inputs = []
    for item in draft["inputs"]:
        if item["type"] == "list":
            cols = [variables[c] for c in item["columns"] if c in variables]
            source = cols[0]["source"] if cols else "ask"
            name = f"rows_{item['name'].lower()}"
            params.append({"name": name, "label": texts["rows_" + source], "type": "text" if source == "ask" else "path", "required": True,
                           "explanation": texts["example"].format(example="; ".join(c["example"] for c in cols))})
            inputs.append({**item, "param": name, "source": source, "rule": cols[0].get("rule", "") if cols else ""})
        else:
            v = variables[item["name"]]
            if v["source"] in ("ask", "photo", "file"):
                params.append({"name": v["name"], "label": texts["value_" + v["source"]].format(label=v["label"]), "type": "text" if v["source"] == "ask" else "path", "required": True,
                               "explanation": texts["example"].format(example=v["example"])})
            inputs.append({**item, "param": v["name"], "source": v["source"], "rule": v.get("rule", "")})
    plan = {"version": 1, "lang": lang, "name": draft["name"], "steps": _trim(draft["steps"]),
            "variables": {n: {k: v.get(k) for k in ("label", "source", "rule", "example", "examples", "loop")} for n, v in variables.items()}, "inputs": inputs, "checks": draft["checks"]}
    spec = {"name": draft["name"], "description": draft["description"], "params": params, "source": {"learned": draft.get("source", {}).get("recording", "")}}
    return spec, SCRIPT.format(name=draft["name"].replace('"', "'"), plan=json.dumps(plan, ensure_ascii=True))
