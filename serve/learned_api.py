"""The side of Settings > Memories > Learned capabilities: the switch of the whole feature, its options, and for each kind of request
the harness has seen what it cost, whether a recipe for it would be worth having and why.

Only the server's own page reaches it: what is shown here are the person's own requests. Every action has a name, and an error is a
sentence for the person.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from tadamoo.learned import capture, pieces
from tadamoo.learned.store import RANGES, Library
from tadamoo.learned.trace import NOT_TAUGHT
from tadamoo.learned.worth import VERDICTS

OPTIONS = ("enabled", "traces_needed", "min_saved_turns", "max_params", "max_open_params", "max_dispersion")
ACTIONS = ("settings", "verdict", "forget", "clear")
SHOWN = ("turns", "saved_direct", "saved_offer", "steps", "tools", "params", "open_params", "computed", "written", "dispersion", "open_target", "irreversible")
PIECES_SHOWN = 10


class LearnedError(ValueError):
    pass


class LearnedApi:
    """`root`: the `learned` folder of the user data, the one the conversations write to (tadamoo/stack.py)."""

    def __init__(self, root: "str | Path") -> None:
        self.library = Library(root)

    def _kind(self, signature: str) -> Dict[str, Any]:
        found, traces = self.library.worth(signature), self.library.traces(signature)
        card = found["card"] or {}
        measures = card.get("measures") or {}
        stamps = [s["ts"] for s in found["seen"] if isinstance(s.get("ts"), (int, float))]
        return {"signature": signature, "request": found["request"], "count": len(found["seen"]), "traces": len(traces), "last": max(stamps, default=0),
                "verdict": str(card.get("verdict") or ""), "reason": str(card.get("reason") or ""), "forced": bool(card.get("forced")),
                "computed": str(card.get("computed") or ""), "measures": {k: measures.get(k) for k in SHOWN}}

    def overview(self) -> Dict[str, Any]:
        library = self.library
        tally, signatures = library.tally(), library.signatures()
        kinds: List[Dict[str, Any]] = sorted((self._kind(s) for s in signatures), key=lambda k: (-k["last"], k["signature"]))
        return {"settings": {k: v for k, v in library.settings().items() if k in OPTIONS}, "ranges": {k: list(RANGES[k]) for k in OPTIONS if k in RANGES},
                "taught": tally.get("taught", 0), "not_taught": {k: n for k, n in tally.items() if k in NOT_TAUGHT}, "kinds": kinds,
                "pieces": pieces.recurring({s: library.traces(s) for s in signatures})[:PIECES_SHOWN]}

    def _known(self, given: Any) -> str:
        if not isinstance(given, str) or given not in self.library.signatures():
            raise LearnedError("that kind of request is not there any more")
        return given

    def post(self, action: str, req: Dict[str, Any]) -> Dict[str, Any]:
        if action not in ACTIONS:
            raise LearnedError("unknown action")
        if action == "settings":
            changes = {k: req[k] for k in OPTIONS if k in req}
            if not changes:
                raise LearnedError("send at least one setting")
            try:
                self.library.set(**changes)
            except ValueError as e:
                raise LearnedError(str(e)) from None
        elif action == "verdict":
            verdict = req.get("verdict")
            if verdict not in ("", *VERDICTS):
                raise LearnedError("the verdict is no, offer, direct, or empty to let the harness decide")
            capture.choose(self.library, self._known(req.get("signature")), verdict)
        elif action == "forget":
            self.library.forget(self._known(req.get("signature")))
        elif action == "clear":
            if req.get("confirm") is not True:
                raise LearnedError("clearing everything needs the confirmation")
            self.library.clear_traces()
        return self.overview()
