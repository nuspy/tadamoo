"""The numbers the library holds, in one object: how many tasks taught something and why the others did not, the card of each kind of
request, and the runs of calls shared by different kinds."""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict

from . import pieces
from .store import Library


def report(library: Library) -> Dict[str, Any]:
    kinds, by_kind = [], {}
    for signature in library.signatures():
        found, traces = library.worth(signature), library.traces(signature)
        card = found["card"] or {}
        m = card.get("measures") or {}
        by_kind[signature] = traces
        kinds.append({"signature": signature, "request": found["request"], "count": len(found["seen"]), "traces": len(traces),
                      "verdict": card.get("verdict", ""), "reason": card.get("reason", ""), "turns": m.get("turns"), "saved_direct": m.get("saved_direct"),
                      "params": m.get("params"), "tools": m.get("tools") or []})
    return {"enabled": library.enabled(), "tally": library.tally(), "verdicts": dict(Counter(k["verdict"] or "none" for k in kinds)),
            "kinds": sorted(kinds, key=lambda k: (-k["count"], k["signature"])), "pieces": pieces.recurring(by_kind)}
