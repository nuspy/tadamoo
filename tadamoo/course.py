"""Watching the course of a request, to act before it fails or is dropped.

Deterministic signals read from what the loop already reports: the same tool failing the same way, the project's checks failing again, the loop guards
striking, a checklist that does not move while the budget is going, a context about to be folded. A signal first becomes a note to the agent with the
facts and the lessons that match, so it can change course by itself. If the signal comes back after the note, it becomes a card of options for the
person (the same card as `ask_user`), built here from templates. Nothing here calls a model."""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Callable, Dict, List, Optional

COOLDOWN_STEPS = 2                  # steps between two actions of the watcher
STREAK = 3                         # failed calls in a row, with no file written or edited between, whatever they were: a note; this many again: a card
REPEAT_ERRORS = 2                   # the same failure this many times: a note; this many again after it: a card
GATE_RETRIES = 2
VARIANTS = 6                        # commands of nearly the same shape among the last ones, whatever their result: a note (no card: it is a way of working, not a failure)
VARIANT_WINDOW = 14
SIMILAR = 0.6                       # the share of words two commands must have in common to be variants of one another
MIN_WORDS = 6                       # a shorter command (a listing, a read) is not an analysis that can be varied
SCRIPT_TOOLS = frozenset(("shell_command", "run_code"))
VARIANT_ADVICE = ("Change the question, not the parameters: write down in one sentence what you believe the data or the situation is (units, scale, origin, "
                  "values to expect), test that belief with a different kind of check, or ask the person.")
STANDSTILL_CALLS = 60               # calls without the checklist (or a file) moving: the agent is shown what was asked and what is open, and again every so many
STANDSTILL_ADVICE = ("Bring the checklist up to date now: mark what is done, write what blocks. Then say in one sentence which part of the request the next call serves; if the last "
                     "calls went round the same place, take another way to it (another tool, the address of the page, the file itself) instead of one more try.")
FOLD_NEAR = 0.9                     # the share of the masking threshold at which the agent is told a fold is near
HALF, THREE_QUARTERS = 0.5, 0.75    # the share of the steps used with the checklist not moving
WRITES = frozenset(("write_file", "edit_file", "docx_edit", "docx_create", "xlsx_edit", "xlsx_create", "pptx_edit", "pptx_create", "pdf_edit", "write_output_file"))     # a successful one of these is progress: it ends a run of failures
_DIGITS = re.compile(r"\d+")
_WORDS = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_EXIT = re.compile(r'^\{"exit_code":\s*(-?\d+)')
_STDERR = re.compile(r'"stderr":\s*"((?:[^"\\]|\\.){0,120})')


def failure_of(event: Dict[str, Any]) -> Optional[str]:
    """The kind of failure a finished tool call shows, or None when it worked: a failed call, or a command that ended with a code other than 0. Digits are
    folded so that the same failure with other numbers is the same failure."""
    out = str(event.get("output") or "").strip()
    if event.get("status") == "failed":
        return _DIGITS.sub("#", out.splitlines()[0][:80]) if out else ""
    code = _EXIT.match(out)
    if code and code.group(1) != "0":
        err = _STDERR.search(out)
        return _DIGITS.sub("#", (err.group(1) if err else "exit code")[:80])
    return None


class Action:
    """What the watcher wants done: a note for the agent, or a card for the person."""

    def __init__(self, kind: str, stage: str, note: str = "", problem: str = "", fix: str = "") -> None:
        self.kind, self.stage, self.note, self.problem, self.fix = kind, stage, note, problem, fix

    def card(self) -> Dict[str, Any]:
        """The questions of the card, as `ask_user` takes them: what happened, and three ways to go on, the first recommended."""
        first = {"label": "Try the lesson" if self.fix else "Try another way", "recommended": True,
                 "description": (self.fix[:160] if self.fix else "I look for a different route to the goal.")}
        return {"intro": f"I keep running into the same problem: {self.problem[:200]}. How do you want to go on?",
                "questions": [{"text": "How should I go on?", "kind": "single", "options": [
                    first,
                    {"label": "Do what works, report the rest", "description": "I finish the part that can be done and say exactly what is left."},
                    {"label": "Stop and report", "description": "I stop here with a summary of what was done and what blocks."}]}]}


class Watcher:
    def __init__(self, lessons_for: Optional[Callable[[str], str]] = None) -> None:
        self.lessons_for = lessons_for
        self.diagnose: Optional[Callable[[Any, str], str]] = None      # an explicit look at a failure that came back (tadamoo/job/unblock.py): a note with another way, or ""
        self.restart()

    def restart(self) -> None:
        """A request of the person starts the watch again."""
        self.errors: Counter = Counter()
        self.gate_retries = 0
        self.streak = 0
        self.noted: Dict[str, int] = {}                 # signal -> its count when the agent was last told
        self.carded: set = set()
        self.diagnosed: set = set()                     # the failures that already had their explicit look
        self.fold_told = False
        self.recent: List[frozenset] = []              # the words of the last commands that can be varied
        self.variants = 0                              # the most commands of one shape seen among the last ones
        self.last_step = -10
        self.still = 0                                 # calls since the checklist or a file last changed
        self.still_told = 0

    def observe(self, event: Dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "tool_end" and not event.get("gate"):
            if event.get("name") == "todo_write" or (event.get("name") in WRITES and event.get("status") == "completed"):
                self.still = self.still_told = 0
            else:
                self.still += 1
            what = failure_of(event)
            if what is not None:
                self.errors[(str(event.get("name")), what)] += 1
                self.streak += 1
            elif event.get("name") in WRITES and event.get("status") == "completed":
                self.streak = 0
        elif kind == "gate" and event.get("decision") == "retry":
            self.gate_retries += 1
        elif kind == "tool_start" and not event.get("gate") and event.get("name") in SCRIPT_TOOLS:
            args = event.get("arguments") or {}
            words = frozenset(_WORDS.findall(str(args.get("command") or args.get("code") or "")))
            if len(words) >= MIN_WORDS:
                like = 1 + sum(1 for w in self.recent if len(w & words) / len(w | words) >= SIMILAR)
                self.variants = max(self.variants, like)
                self.recent = (self.recent + [words])[-VARIANT_WINDOW:]

    def _stage(self, key: str, count: int, note_at: int, card_at: int) -> str:
        """"note" the first time a signal reaches `note_at`, "card" once it has grown by `card_at` after that, else ""."""
        if count < note_at:
            return ""
        if key not in self.noted:
            self.noted[key] = count
            return "note"
        if count >= self.noted[key] + card_at and key not in self.carded:
            self.carded.add(key)
            return "card"
        return ""

    def check(self, agent: Any, step: int) -> Optional[Action]:
        """Called before each model call of a request: the one thing worth doing now, or None."""
        if step - self.last_step < COOLDOWN_STEPS:
            return None
        found = self._look(agent)
        if found is not None:
            self.last_step = step
        return found

    def _look(self, agent: Any) -> Optional[Action]:
        worst = max(self.errors.items(), key=lambda kv: kv[1], default=None)
        if worst is not None:
            (tool, what), count = worst
            stage = self._stage(f"error:{tool}:{what}", count, REPEAT_ERRORS, REPEAT_ERRORS)
            if stage:
                problem = f"{tool} failed {count} times the same way ({what or 'no message'})"
                return self._failing(agent, f"error:{tool}:{what}", count, "repeat_error", stage, problem, f"{tool} {what}")
        stage = "" if any(k.startswith("error:") for k in self.noted) else self._stage("streak", self.streak, STREAK, STREAK)       # the same failure was already told
        if stage:
            return self._failing(agent, "streak", self.streak, "streak", stage, f"{self.streak} calls in a row failed and nothing was written or fixed in between", "repeated failures")
        stage = self._stage("variants", self.variants, VARIANTS, 1 << 30)
        if stage:
            return self._action("variants", stage, f"{self.variants} of my last commands are variations of the same one", "same road repeated", VARIANT_ADVICE)
        stage = self._stage("gate", self.gate_retries, GATE_RETRIES, 1)
        if stage:
            return self._action("gate", stage, f"the project's checks failed {self.gate_retries} times", "checks failed")
        stage = self._stage("loop", getattr(agent, "_loop_strikes", 0), 1, 1)
        if stage:
            return self._action("loop", stage, "I am repeating the same steps without getting anywhere", "repeated calls loop")
        if self.still >= self.still_told + STANDSTILL_CALLS:
            self.still_told = self.still
            card = getattr(agent, "_mission_note", None)
            return Action("standstill", "note", f"[harness] Course check: {self.still} calls since your checklist or a file last changed. {STANDSTILL_ADVICE}"
                          + (chr(10) + card() if callable(card) else ""), problem=f"{self.still} calls without the checklist moving")
        todo = getattr(getattr(agent, "tools", None), "todo", None)
        limit = getattr(agent, "max_turns", 0) or 0
        if todo is not None and limit > 0 and todo.open_items():
            used = len(agent.turns) / limit
            done = len(todo.items) - len(todo.open_items()) if hasattr(todo, "items") else 0
            if done == 0:
                stage = self._stage("stalled", int(used * 100), int(HALF * 100), int((THREE_QUARTERS - HALF) * 100))
                if stage:
                    return self._action("stalled", stage, f"{int(used * 100)}% of my steps are used and no item of my checklist is done", "no progress checklist")
        # The model is not told how full its context is (the note below is switched off; remove the leading `# ` of these lines to bring it back).
        # context = getattr(agent, "context", None)
        # if context is not None and not self.fold_told:
        #     used = context.estimate_tokens(agent.messages) / max(1, context.budget_tokens)
        #     if used >= context.mask_at * FOLD_NEAR:
        #         self.fold_told = True
        #         comp = getattr(context, "compaction", None)
        #         at = int(max(getattr(comp, "threshold", 0) or 0, context.mask_at) * 100)
        #         folds = comp is not None and getattr(comp, "enabled", False)
        #         where = (f"the context is at {int(used * 100)}% of the window; old tool results are replaced by a marker from {int(context.mask_at * 100)}%, "
        #                  + (f"and the older steps are folded into a record from {at}%" if folds else "and the older steps are not folded (compaction is off)"))
        #         return Action("fold", "note", f"[harness] {where[0].upper() + where[1:]}. Put what must survive (decisions, file names, what is done and what is left) "
        #                                       "in your plan or notes, and keep working: this is automatic and the room that is left is not something to mention to the person "
        #                                       "or to stop for. The originals stay on disk.", problem=f"{int(used * 100)}%")
        return None

    def _failing(self, agent: Any, key: str, count: int, kind: str, stage: str, problem: str, query: str) -> Action:
        """A failure that came back after the agent was told goes to the person as a card, but first, once, it gets an explicit look from
        outside the conversation: its note takes the card's place, and the card comes if the failure returns after that too."""
        if stage == "card" and self.diagnose is not None and key not in self.diagnosed:
            self.diagnosed.add(key)
            try:
                said = self.diagnose(agent, problem)
            except Exception:
                said = ""
            if said:
                self.carded.discard(key)
                self.noted[key] = count
                return Action("diagnosis", "note", said, problem)
        return self._action(kind, stage, problem, query)

    def _action(self, kind: str, stage: str, problem: str, query: str, advice: str = "") -> Action:
        lesson = ""
        if self.lessons_for is not None:
            try:
                lesson = self.lessons_for(query)
            except Exception:
                lesson = ""
        fix = ""
        for line in lesson.splitlines():
            at = line.lower().find("fix")
            if line.startswith("- ") and at >= 0:
                fix = line[at + 3:].lstrip(": ").strip()[:200]
                break
        advice = advice or "Change what you are doing: a different tool, other arguments, a smaller step, or ask the person if the decision is theirs."
        text = f"[harness] Course check: {problem}. {advice}" + (f"\n{lesson}" if lesson else "")
        return Action(kind, stage, text, problem, fix)
