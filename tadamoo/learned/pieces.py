"""Runs of calls that come back in tasks of different kinds: what a reusable block could be made of
(docs/architecture/learned-scripts/blocchi.md). This only counts them."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from . import steps

MIN_STEPS, MAX_STEPS = 2, 6


def _runs(names: Tuple[str, ...]) -> set:
    return {names[i:i + n] for n in range(MIN_STEPS, MAX_STEPS + 1) for i in range(len(names) - n + 1)}


def _inside(short: Tuple[str, ...], long: Tuple[str, ...]) -> bool:
    return len(short) < len(long) and any(long[i:i + len(short)] == short for i in range(len(long) - len(short) + 1))


def recurring(by_kind: Dict[str, List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """`by_kind`: the traces of each kind of request. Returns the runs of at least two useful calls seen in at least two kinds of
    request, `{tools, kinds, times}`, the most shared first. A run that only ever comes inside a longer one is left out."""
    seen: Dict[Tuple[str, ...], Dict[str, int]] = {}
    for kind, traces in by_kind.items():
        for trace in traces:
            for run in _runs(steps.fingerprint(trace)):
                seen.setdefault(run, {})[kind] = seen.get(run, {}).get(kind, 0) + 1
    shared = {run: by for run, by in seen.items() if len(by) >= 2}
    whole = [run for run, by in shared.items() if not any(_inside(run, other) and shared[other] == by for other in shared)]
    out = [{"tools": list(run), "kinds": len(shared[run]), "times": sum(shared[run].values())} for run in whole]
    return sorted(out, key=lambda p: (-p["kinds"], -len(p["tools"]), -p["times"], p["tools"]))
