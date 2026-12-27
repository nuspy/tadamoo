"""The record of one request's job: what the harness saw happen while it ran, and how it ended.

A request is a job from its first step to the turn's end. The record is filled from the agent's own events (the calls, the reply the
output limit cut, the final check and what it found, a long text and its length) and closed once, with one result and its reason:

* `verified`: the answer is final, the final check ran and found nothing, and no fact the harness measured is against it;
* `answered`: a plain answer, with no work to check;
* `unverified`: the work is done and no check says it is right: the check is off, did not run or could not say (the reason says which);
* `incomplete`: something asked for is known not to be met (the reason says what);
* `waiting` (a question to the person), `stopped` (by the person), `failed` (the model or the run), `interrupted` (the process ended).

A check that did not run never reads as passed: `verified` needs a check that ran and said yes. Nothing here calls a model."""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

VERIFIED, ANSWERED, UNVERIFIED, INCOMPLETE = "verified", "answered", "unverified", "incomplete"
WAITING, STOPPED, FAILED, INTERRUPTED = "waiting", "stopped", "failed", "interrupted"
RESULTS = (VERIFIED, ANSWERED, UNVERIFIED, INCOMPLETE, WAITING, STOPPED, FAILED, INTERRUPTED)
YES, FOUND, SKIPPED = "yes", "found", "skipped"         # what the final check said the last time it was asked
REQUEST_CHARS = 20_000
REASON_CHARS = 600
WRITES = frozenset(("write_file", "edit_file", "docx_edit", "docx_create", "xlsx_edit", "xlsx_create", "pptx_edit", "pptx_create", "pdf_edit",
                    "write_output_file", "publish_output_file", "write_long"))
SENT_BACK = {"completion_check": "the final check", "todo_open": "the checklist", "stop_denied": "a stop hook",
             "question_settled": "a question that did not need the person"}     # events that mean the agent was sent back to work
ENDED_BADLY = {"answer_empty": "the model produced no answer", "answer_degenerate": "the output fell into a repetition loop",
               "tool_call_cut": "a tool call was cut by the output limit"}


@dataclass
class Job:
    turn: str
    origin: str = "person"
    request: str = ""
    started: float = field(default_factory=time.time)
    ended: float = 0.0
    result: str = ""                    # empty while the job runs
    reason: str = ""
    calls: int = 0                      # tool calls that ran
    failed: int = 0                     # ... and those that failed
    writes: int = 0                     # ... and those that wrote or edited a file
    passes: int = 0                     # times the harness sent the agent back to work
    sent_back: List[str] = field(default_factory=list)      # by what, in order
    check: str = ""                     # the final check, the last time it was asked: yes, found, skipped, or empty when it never was
    check_note: str = ""                # what it found, or why it did not run
    problems: List[str] = field(default_factory=list)       # facts the harness measured that are against a finished job
    measured: List[str] = field(default_factory=list)       # ... and those it measured and found right

    def __post_init__(self) -> None:
        self.request = (self.request or "")[:REQUEST_CHARS]

    # while it runs ------------------------------------------------------------------------------------------------

    def see(self, event: Dict[str, Any]) -> None:
        """One event of the agent, read for what it says about the job."""
        kind = event.get("type")
        if kind == "tool_end":
            self.calls += 1
            done = event.get("status") == "completed"
            self.failed += 0 if done else 1
            self.writes += 1 if done and event.get("name") in WRITES else 0
        elif kind in SENT_BACK and not event.get("final") and event.get("first", True):
            self._back(SENT_BACK[kind])
        elif kind == "gate" and event.get("decision") == "retry":
            self._back("the project's checks")
        elif kind == "gate" and event.get("decision") == "stop":
            self._problem("the project's checks still fail")
        elif kind in ENDED_BADLY and event.get("final", True):
            self._problem(ENDED_BADLY[kind])
        elif kind == "answer_truncated" and event.get("final"):
            self._problem("the answer was cut by the output limit")
        elif kind == "long_answer" and event.get("event") == "done":
            self._long_text(event)

    def checked(self, outcome: Any) -> None:
        """What the final check gave back when the agent said it was done: nothing found, what it found, or why it could not look (a
        value with a `reason`, as tadamoo.completion.NotChecked is: an empty finding that is not a yes)."""
        if hasattr(outcome, "reason") or not isinstance(outcome, str):
            self.check, self.check_note = SKIPPED, str(getattr(outcome, "reason", "") or "it could not be made")[:REASON_CHARS]
        else:
            self.check, self.check_note = (FOUND, outcome[:REASON_CHARS]) if outcome.strip() else (YES, "")

    def _back(self, by: str) -> None:
        self.passes += 1
        self.sent_back.append(by)

    def _problem(self, said: str) -> None:
        if said and said not in self.problems:
            self.problems.append(said[:REASON_CHARS])

    def _long_text(self, done: Dict[str, Any]) -> None:
        """A long text the harness wrote: one that stopped before its end or is outside the length asked is against a finished job; the
        same text written again and right takes that back."""
        measured = done.get("length") or {}
        self.problems = [p for p in self.problems if not p.startswith(("Length not respected", "a long text stopped"))]
        self.measured = [m for m in self.measured if not m.startswith("Length respected")]
        if measured and not measured.get("respected"):
            self._problem(str(measured.get("said") or "Length not respected"))
        elif done.get("stopped") and done.get("stopped") != "length":
            self._problem(f"a long text stopped before its end ({done['stopped']})")
        elif measured:
            self.measured.append(str(measured.get("said") or "Length respected")[:REASON_CHARS])

    # how it ends ---------------------------------------------------------------------------------------------------

    def close(self, stop_reason: str, error: str = "", switch_on: bool = True, check_says_when_it_did_not_run: bool = True) -> "Job":
        """Ends the job with its one result. `switch_on`: the person's choice for "work until done". A final check that cannot tell a
        yes from a check it did not make (`check_says_when_it_did_not_run` false) never gives `verified`."""
        self.ended = time.time()
        self.result, reason = self._result(stop_reason or "", error or "", switch_on, check_says_when_it_did_not_run)
        self.reason = reason[:REASON_CHARS]
        return self

    def _result(self, stop: str, error: str, on: bool, precise: bool) -> "tuple[str, str]":
        if stop == "cancelled":
            return STOPPED, "stopped by the person"
        if stop == "asked":
            return WAITING, "a question waits for the person"
        if stop == "error":
            return FAILED, error or "the model call failed"
        if stop != "final":
            return INCOMPLETE, error or f"the run ended as {stop or 'unknown'}"
        against = list(self.problems) + ([f"the final check still found: {self.check_note}"] if self.check == FOUND else [])
        if against:
            return INCOMPLETE, "; ".join(against)
        right = " ".join(self.measured)                     # what was measured and is right is said, whatever was not checked
        if on and self.check == YES and precise:
            return VERIFIED, (right + " " if right else "") + "the final check found nothing missing"
        if not self.calls and not self.passes and not right and self.check in ("", YES):
            return ANSWERED, ""
        if not on:
            why = "the final check is off"
        elif self.check == SKIPPED:
            why = f"the final check did not run: {self.check_note}"
        elif self.check == YES:
            why = "the final check does not say whether it ran"
        else:
            why = "no final check was made"
        return UNVERIFIED, (right + " Beyond that, " if right else "") + why

    def interrupt(self) -> "Job":
        """The process ended while the job ran: it is not done, whatever the conversation holds."""
        self.ended, self.result, self.reason = time.time(), INTERRUPTED, "the process ended while it ran"
        return self

    # as data --------------------------------------------------------------------------------------------------------

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def shown(self) -> Dict[str, Any]:
        """What a page needs of it: the result and why, and the counts."""
        return {"result": self.result, "reason": self.reason, "origin": self.origin, "calls": self.calls, "failed": self.failed, "writes": self.writes,
                "passes": self.passes, "sent_back": list(self.sent_back), "check": self.check, "seconds": round(max(0.0, (self.ended or time.time()) - self.started), 1)}

    @classmethod
    def from_dict(cls, data: Any) -> Optional["Job"]:
        if not isinstance(data, dict) or not data.get("turn"):
            return None
        known = {k: data[k] for k in cls.__dataclass_fields__ if k in data}
        try:
            return cls(**known)
        except (TypeError, ValueError):
            return None
