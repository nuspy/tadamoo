"""What a finished task leaves in the library: its numbers, and its trace when the task is proven to have worked and its kind of
request is still worth learning."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from . import worth
from .store import Library
from .trace import TraceRecorder, teaches

KEPT_AFTER_NO = ("saves_little",)       # a `no` for this reason is looked at again with every task: the numbers may change


def file_trace(library: Library, trace: Dict[str, Any]) -> Dict[str, Any]:
    """Files one trace. Returns `{kept, reason, card}`: whether the trace itself was kept, why not, and the card of its kind of request.

    A task that is not proven to have worked leaves nothing but a count of the reason. One that is leaves its numbers; its trace is
    kept unless the card says `no`, and then the traces already kept for that kind of request go too."""
    ok, why, proof = teaches(trace)
    library.count("taught" if ok else why)
    if not ok:
        return {"kept": False, "reason": why, "card": None}
    signature, settings = trace["signature"], library.settings()
    numbers = {"ts": trace["ts"], "turns": trace["turns"], "tokens": trace["tokens"], "seconds": trace["seconds"], "trace": trace["id"]}
    out: Dict[str, Any] = {}

    def apply(found: Dict[str, Any]) -> None:
        before = found["card"] or {}
        found["request"] = str(trace.get("request") or "")[:200]
        found["seen"].append(numbers)
        closed = before.get("verdict") == "no" and not before.get("forced")
        if closed and before.get("reason") not in KEPT_AFTER_NO:
            out.update(kept=False, reason=before.get("reason", ""), card=before)
            return
        traces = library.traces(signature) + [{**trace, "proof": proof}]
        card = worth.card(traces, found["seen"], settings)
        if before.get("forced"):                         # the person chose the verdict: the measures go on, what code would say is kept beside it
            card = {**card, "verdict": before["verdict"], "forced": True, "computed": card["verdict"]}
        found["card"] = card
        out.update(kept=card["verdict"] != "no", reason=card["reason"] if card["verdict"] == "no" else "", card=card)

    library.change(signature, apply)
    if out["kept"]:
        library.keep_trace({**trace, "proof": proof})
    else:
        library.drop_traces(signature)
    return out


def unfile(library: Library, signature: str, trace_id: str) -> None:
    """Takes back a trace the person corrected: the trace, its numbers, and the card made with it."""
    library.drop_trace(trace_id)
    settings = library.settings()

    def apply(found: Dict[str, Any]) -> None:
        found["seen"] = [s for s in found["seen"] if s.get("trace") != trace_id]
        before = found["card"] or {}
        if found["seen"] and not before.get("forced"):
            found["card"] = worth.card(library.traces(signature), found["seen"], settings)

    left = library.change(signature, apply)
    if not left["seen"] and not (left["card"] or {}).get("forced"):
        library.forget(signature)                       # it was the only task of its kind: the kind is not known any more


def choose(library: Library, signature: str, verdict: str) -> Dict[str, Any]:
    """The person sets the verdict of one kind of request (`no`, `offer` or `direct`), or with "" gives it back to code. Returns the card."""
    if verdict not in ("", *worth.VERDICTS):
        raise ValueError(f"the verdict is one of {worth.VERDICTS}")
    settings = library.settings()

    def apply(found: Dict[str, Any]) -> None:
        computed = worth.card(library.traces(signature), found["seen"], settings)
        found["card"] = {**computed, "verdict": verdict, "forced": True, "computed": computed["verdict"]} if verdict else computed

    card = library.change(signature, apply)["card"]
    if card["verdict"] == "no":
        library.drop_traces(signature)
    return card


def for_agent(agent: Any, root: "str | Path", folder: "str | Path | None" = None) -> "Capture":
    """The Capture of one agent loop: it reads the loop's own tools, secrets and state."""
    from tadamoo.tools.registry import EXTERNAL
    from .trace import tool_signature

    def describe(name: str) -> Dict[str, Any]:
        tool = agent.tools.get(name)
        if tool is None:
            return {}
        return {"effect": tool.effect.value, "outward": tool.outward, "signature": tool_signature(tool), "mcp": tool.tier == EXTERNAL}

    def state() -> Dict[str, Any]:
        level = getattr(getattr(agent, "permissions", None), "level", None)
        return {"level": getattr(level, "value", ""), "untrusted": bool(agent.untrusted_since_user)}

    secrets = getattr(agent, "secrets", None)
    return Capture(Library(root), mask=secrets.mask_secrets if secrets is not None else None, describe=describe, state=state, folder=folder)


class Capture:
    """One for a conversation: makes the recorder of each request and files what it recorded. `mask`, `describe`, `state` and `folder`
    are those of TraceRecorder."""

    def __init__(self, library: Library, *, mask: Optional[Callable[[str], str]] = None, describe: Optional[Callable[[str], Dict[str, Any]]] = None,
                 state: Optional[Callable[[], Dict[str, Any]]] = None, folder: "str | Path | None" = None) -> None:
        self.library, self.mask, self.describe, self.state, self.folder = library, mask, describe, state, folder
        self.waiting: Optional[Tuple[str, str]] = None       # (signature, id) of the trace that waits for the person's next message

    def begin(self, request: str) -> Optional[TraceRecorder]:
        """A request of the person starts: the recorder for it, or None when the feature is off. The trace of the request before, if the
        person did not correct it, no longer waits."""
        if self.waiting is not None:
            self.library.settle(self.waiting[1])
            self.waiting = None
        if not self.library.enabled():
            return None
        return TraceRecorder(request, mask=self.mask, describe=self.describe, state=self.state, folder=self.folder)

    def end(self, recorder: TraceRecorder, result: str, *, tokens: int = 0, seconds: Optional[float] = None) -> Dict[str, Any]:
        """The request ended with `result` (tadamoo/lessons.py `result_for`)."""
        trace = recorder.trace(result, tokens=tokens, seconds=seconds)
        filed = file_trace(self.library, trace)
        if filed["kept"]:
            self.waiting = (trace["signature"], trace["id"])
        return filed

    def corrected(self) -> None:
        """The person's next message said the last answer was wrong: what that task left is taken back."""
        if self.waiting is not None:
            unfile(self.library, *self.waiting)
            self.waiting = None
