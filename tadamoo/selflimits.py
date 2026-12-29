"""The limits of TaDaMoo itself that the model meets while it works: a tool that is missing, one that does not fit the job, one that could be better.

The model that works for the person only reports, before it works around the limit, with `self_report_limit`; it studies nothing and changes nothing of
TaDaMoo. The harness then puts the choice to the person in the conversation: develop it, or use the other way. Their choice is kept here, and while it is
kept the same limit is not put to them again: the other way stays on their list until they take it off. When they choose the development, its study is
started on the server (tadamoo/selfstudy.py: an author model writes the proposed change, a judge model checks it) and the proposal waits for them on the list,
to be read and accepted or refused; nothing of TaDaMoo is changed by any of it (docs/architecture/self-evolution/self-programming.md). The harness also asks
whether this request is done the other way in the meantime; a request they leave for the new tool is kept with the limit, to be tried again with it. Where
nobody can be asked the limit waits on the list for their choice.

The person's switch is a small file like `tadamoo/persistence.py`, off until they turn it on. The list is one file of lines that is only added to, so
several conversations and the server can write it at the same time. Nothing here calls a model."""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from tadamoo.persistence import Prefs

DIR = "self"                                    # the folder, inside the user data folder, of what TaDaMoo keeps about itself
SWITCH = "limits-switch.json"
LOG = "limits.jsonl"
DEFAULT = True                                  # on unless the person turns it off; their choice is the file and holds across restarts and conversations
IDEA = "idea"                                   # not a limit met in a task: a capability the model proposes by itself
KINDS = ("missing", "unfit", "better", IDEA)
REASONS = ("follows", "general")                # why an idea is proposed: it follows from what TaDaMoo already does; it is useful in general
STATES = ("open", "other", "study", "proposed", "accepted", "dismissed")      # not chosen yet; the other way; its development asked for; its proposal is ready; the person accepted it; taken off the list
DEVELOPING = ("study", "proposed", "accepted")  # the development is asked for and the tool is not there yet
DEVELOP, OTHER = "develop", "other"             # the two answers of the question
YES, NO = "confirm", "cancel"                   # the answers of "the other way in the meantime?"
ASK_KIND = "self_limit"
TEXT_MAX = 600
KEY_WORDS = 8

_source: Optional[Callable[[], bool]] = None
_lock = threading.Lock()


def prefs(folder: "str | Path") -> Prefs:
    return Prefs(Path(folder) / SWITCH, DEFAULT)


def configure(folder: "str | Path | None") -> None:
    """Sets where this process learns the person's choice: the folder of the switch, or None for off."""
    global _source
    _source = prefs(folder).read if folder else None


def enabled() -> bool:
    return bool(_source()) if _source is not None else False


def _clip(text: Any) -> str:
    return " ".join(str(text or "").split())[:TEXT_MAX]


def key_of(kind: str, tool: str, what: str) -> str:
    """What makes two reports the same limit: the kind and the tool named (without what follows in brackets), or the first words of the sentence when no tool is named."""
    name = re.sub(r"[^a-z0-9_]+", "-", tool.lower().split("(")[0]).strip("-")
    if not name:
        name = "-".join(re.findall(r"[a-z0-9]+", what.lower())[:KEY_WORDS])
    return f"{kind}.{name[:80] or 'unnamed'}"


class Limits:
    """The list in a folder: `report` adds a line, `decide` adds the person's choice, `rows` folds the lines into one row for each limit."""

    def __init__(self, folder: "str | Path", clock: Callable[[], float] = time.time) -> None:
        self.path, self.clock = Path(folder) / LOG, clock

    def _add(self, line: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")

    def report(self, kind: str, what: str, tool: str = "", alternative: str = "", session: str = "", why: str = "", reason: str = "", source: str = "") -> Dict[str, Any]:
        if kind not in KINDS:
            raise ValueError(f"kind: one of {', '.join(KINDS)}")
        what, tool = _clip(what), _clip(tool)[:80]
        if not what:
            raise ValueError("what: one sentence that says what you needed and could not do with a tool")
        key = key_of(kind, tool, what)
        self._add({"at": self.clock(), "type": "report", "key": key, "kind": kind, "tool": tool, "what": what, "alternative": _clip(alternative), "session": str(session or "")[:80],
                   **({"source": source} if source else {}),
                   **({"why": _clip(why), "reason": reason if reason in REASONS else REASONS[1]} if kind == IDEA else {})})
        return next(r for r in self.rows() if r["key"] == key)

    def decide(self, key: str, state: str) -> Dict[str, Any]:
        """The person's choice for a limit: `other` keeps the other way, `study` asks for its development, `dismissed` takes it off the list, `open` leaves it to be chosen."""
        if state not in STATES:
            raise ValueError(f"state: one of {', '.join(STATES)}")
        if not any(r["key"] == key for r in self.rows()):
            raise KeyError(key)
        self._add({"at": self.clock(), "type": "state", "key": key, "state": state})
        return next(r for r in self.rows() if r["key"] == key)

    def wait(self, key: str, session: str, request: str) -> None:
        """A request the person left for the new tool: kept with the limit, to be tried again when the tool is there."""
        self._add({"at": self.clock(), "type": "wait", "key": key, "session": str(session or "")[:80], "request": _clip(request)})

    def served(self, key: str) -> None:
        """The requests that waited for this limit's tool were brought back to the person: they wait no longer."""
        self._add({"at": self.clock(), "type": "served", "key": key})

    def asked_again(self, key: str) -> None:
        """The limit was put to the person once more after they had chosen the other way: the count starts again from here."""
        self._add({"at": self.clock(), "type": "again", "key": key})

    def rows(self) -> List[Dict[str, Any]]:
        """One row for each limit, the most reported first: what, the other way said the last time, how many times, since when, its state and the requests
        that wait for the new tool."""
        out: Dict[str, Dict[str, Any]] = {}
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        for raw in lines:
            try:
                d = json.loads(raw)
            except ValueError:
                continue                                    # a line cut short by a stop: the others still count
            if not isinstance(d, dict) or not isinstance(d.get("key"), str):
                continue
            row = out.get(d["key"])
            if d.get("type") == "report":
                if row is None:
                    row = out[d["key"]] = {"key": d["key"], "kind": d.get("kind"), "times": 0, "since_choice": 0, "first_at": d.get("at"), "state": "open", "sessions": [], "waiting": []}
                if d.get("source") and not row.get("source"):
                    row["source"] = d["source"]                     # who found it: "harness" is a trouble the program itself saw, not a report of the model
                row.update(tool=d.get("tool") or row.get("tool") or "", what=d.get("what") or "", alternative=d.get("alternative") or row.get("alternative") or "", last_at=d.get("at"))
                if d.get("kind") == IDEA:
                    row.update(why=d.get("why") or row.get("why") or "", reason=d.get("reason") or row.get("reason") or "")
                row["times"] += 1
                row["since_choice"] += 1
                if d.get("session") and d["session"] not in row["sessions"]:
                    row["sessions"].append(d["session"])
            elif d.get("type") == "state" and row is not None and d.get("state") in STATES:
                row["state"], row["since_choice"] = d["state"], 0
            elif d.get("type") == "served" and row is not None:
                row["waiting"] = []
            elif d.get("type") == "again" and row is not None:
                row["since_choice"] = 0
            elif d.get("type") == "wait" and row is not None:
                row["waiting"].append({"session": d.get("session") or "", "request": d.get("request") or "", "at": d.get("at")})
        return sorted(out.values(), key=lambda r: (-r["times"], r["key"]))

    def listed(self) -> List[Dict[str, Any]]:
        """What the person's list shows: every limit they did not take off it."""
        return [r for r in self.rows() if r["state"] != "dismissed"]


class PersonAsk:
    """How the choice is put to the person; the conversation sets `ask` once it exists, and its own id. With no `ask`, nobody is asked and the limit waits on the list."""
    ask: Optional[Callable[[Dict[str, Any]], str]] = None
    session: str = ""
    study: Optional[Callable[[str], None]] = None      # starts the study of a limit whose development the person asked for (the server runs it); None: it waits to be started from the list
    left_waiting: bool = False                          # the person left the request under way for the new tool: it stays undone by their choice (the agent loop clears it at each request)


IDEA_LINE = ("- Propose by yourself, with `self_propose_capability`, a capability TaDaMoo does not have when it follows directly from what it already does (it can add a thing "
             "and cannot change it; it reads a list and cannot search it) or when it would be useful in general, beyond the request in front of you. Do it after the person's "
             "request is done, one proposal at most in an answer, and only when no connector gives it. The harness asks the person whether to have it studied: nothing is "
             "studied or changed without their yes.")
PROMPT_LINE = ("- When a tool you need is missing, does not fit the job or could clearly be better, and no connector gives it (look first: a connector is preferred to a change of "
               "TaDaMoo's code), call `self_report_limit` before you work around it: the harness asks the "
               "person whether to develop it or to use the other way, and tells you what they chose. Do not change TaDaMoo's own code or tools yourself.")

def prompt_lines(limits: Optional[Limits] = None, done: Any = ()) -> str:
    """The line of the block "what you are" and, under it, the limits the person already decided, with the name each one was reported under: a model that reads
    them does not put them to the person again. `done`: the limits a capability of this conversation has removed (tadamoo/selfmade.py): they are no longer limits."""
    rows = [r for r in (limits.rows() if limits is not None else []) if r["key"] not in set(done)]
    out = [PROMPT_LINE, IDEA_LINE]
    ideas = [r for r in rows if r["kind"] == IDEA and r["state"] in ("other", *DEVELOPING)]
    if ideas:
        out.append("- These were already proposed and the person answered (no, or its study is asked for). Do not propose them again.")
        out += [f"  - {r['tool'] or r['kind']}: {r['what'].rstrip('.')}." for r in ideas]
    rows = [r for r in rows if r["kind"] != IDEA]
    for states, head in ((("other",), "- For these limits the person already chose the other way. Do not report them again: use the other way."),
                         (DEVELOPING, "- The development of these is asked for and is not there yet. Report them with the same name when you meet them: the harness asks the "
                                      "person whether to use the other way in the meantime.")):
        chosen = [r for r in rows if r["state"] in states]
        if chosen:
            out.append(head)
        for r in chosen:
            other = f" The other way: {r['alternative'].rstrip('.')}." if r["alternative"] else ""
            out.append(f"  - {r['tool'] or r['kind']}: {r['what'].rstrip('.')}.{other}")
    return "\n".join(out)


AGAIN_AFTER = 3                 # a limit met more than this many times since the person chose the other way is put to them once more


def waiting_note(limits: Limits, done: Any, tools: Dict[str, List[str]]) -> str:
    """What a conversation is told, once, when the tool a request waited for is there: the request, and to ask the person before doing it. `done`:
    the limits a capability of this conversation removed; `tools`: limit -> the tools that removed it. The requests then wait no longer."""
    lines = []
    for row in limits.rows():
        if row["key"] in set(done) and row["waiting"]:
            names = ", ".join(f"`{t}`" for t in tools.get(row["key"]) or [row["tool"]] if t)
            for w in row["waiting"]:
                if w.get("request"):
                    lines.append(f"- {names}: the person had asked: «{w['request']}»")
            limits.served(row["key"])
    if not lines:
        return ""
    return ("[harness] TaDaMoo now has tools it did not have when the person left these requests to wait for them:\n" + "\n".join(lines) +
            "\nIn your next answer tell the person the tool is there now and ask whether to do that request with it; do it only when they say yes.")


_OPENING = {"missing": "TaDaMoo has no tool for this: {what}", "unfit": "A tool of TaDaMoo does not fit this: {what}", "better": "A tool of TaDaMoo could do this better: {what}"}
_GO_ON = "Do the person's request the other way now."
_NOT_HERE = "Nothing of TaDaMoo changes in this conversation and the tool is not there yet."


def question(row: Dict[str, Any], step: str = "choice") -> Dict[str, Any]:
    """A question as the conversation shows it. `choice`: the limit, the other way, and the two answers. `meanwhile`: its development is asked for, and whether
    this request is done the other way until the tool is there."""
    what, other = row["what"].rstrip(".") + (f" (tool: {row['tool']})" if row["tool"] else ""), row["alternative"].rstrip(".")
    facts = {"limit": row["kind"], "what": row["what"], "tool": row["tool"], "alternative": row["alternative"], "times": row["times"], "step": step}
    if step == IDEA:
        why = (row.get("why") or "").rstrip(".")
        return {"mode": "confirm", "kind": ASK_KIND, "facts": {**facts, "why": row.get("why") or "", "reason": row.get("reason") or ""},
                "question": f"TaDaMoo could learn this: {what}." + (f" Why: {why}." if why else "") + " Have it studied? Nothing changes until you read the proposal and accept it.",
                "options": [{"label": "Yes, study it", "value": DEVELOP}, {"label": "Not now", "value": OTHER}]}
    if step == "meanwhile":
        return {"mode": "confirm", "kind": ASK_KIND, "facts": facts,
                "question": f"The development of this is asked for and is not there yet: {what}. Do this request the other way in the meantime? The other way: {other}.",
                "options": [{"label": "Yes, the other way for now", "value": YES}, {"label": "No, wait for the tool", "value": NO}]}
    text = _OPENING[row["kind"]].format(what=what) + "." + (f" The other way: {other}." if other else "")
    return {"mode": "confirm", "kind": ASK_KIND, "question": text + " Develop it, or use the other way?", "facts": facts,
            "options": [{"label": "Develop it", "value": DEVELOP}, {"label": "Use the other way", "value": OTHER}]}


def server_study(endpoint: str, api_key: Optional[str]) -> Callable[[str], None]:
    """What a conversation calls to have the server start the study of a limit (POST /api/self-limits/study)."""
    def start(key: str) -> None:
        import urllib.request
        from tadamoo import control_secret
        base = endpoint.rstrip("/")
        headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {api_key}"} if api_key else {}), **control_secret.header_for(base)}
        req = urllib.request.Request(base + "/api/self-limits/study", data=json.dumps({"key": key}).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    return start


def register(registry: Any, limits: Limits, asker: Optional[PersonAsk] = None, request: Callable[[], str] = lambda: "") -> PersonAsk:
    """Adds `self_report_limit`. The conversation points the returned object's `ask` at its own questions; `request` gives the person's latest message."""
    from tadamoo.tools.registry import EffectClass
    asker = asker or PersonAsk()

    def meanwhile(row: Dict[str, Any], said: Dict[str, Any], opening: str) -> Dict[str, Any]:
        """The development is asked for: the person says whether this request is done the other way until the tool is there. A request they leave for the tool is kept."""
        said = {**said, "person": DEVELOP}
        answer = asker.ask(question(row, "meanwhile")) if row["alternative"] else NO
        if answer == YES:
            return {**said, "meanwhile": True, "next": opening + " " + _NOT_HERE + " The person wants this request done the other way in the meantime: do it the other way now."}
        if answer == NO:
            limits.wait(row["key"], asker.session, request())
            asker.left_waiting = True
            return {**said, "meanwhile": False, "next": opening + " " + _NOT_HERE + " Do not do this request another way: it is kept and tried again with the new tool. "
                    "Tell the person so in one sentence."}
        return {**said, "next": opening + " " + _NOT_HERE + " The person did not say whether to use the other way in the meantime: do not do it, and tell them so."}

    def develop(row: Dict[str, Any], said: Dict[str, Any]) -> Dict[str, Any]:
        """The person asked for the development: its study is started on the server, and they say what to do with this request in the meantime."""
        limits.decide(row["key"], "study")
        started = False
        if asker.study is not None:
            try:
                asker.study(row["key"])
                started = True
            except Exception:                                   # the server did not take it: the study is started from the person's list
                started = False
        return meanwhile(row, said, "The person chose to have it developed. " + (
            "Its study has started: another model writes the proposed change and a third checks it; the person will find the proposal, with the analysis and the changed "
            "code, in Settings > Memories > Lessons, and decides there." if started else "The request is recorded; its study is started from Settings > Memories > Lessons."))

    def self_report_limit(kind: str, what: str, tool: str = "", alternative: str = "") -> Dict[str, Any]:
        row = limits.report(kind, what, tool, alternative, asker.session)
        said = {"times_reported": row["times"], "asked": False}
        if row["state"] == "other":
            if asker.ask is not None and row["since_choice"] > AGAIN_AFTER:              # it keeps coming back: the choice is put to them once more
                limits.asked_again(row["key"])
                again = question(row)
                again["question"] = f"This came up {row['since_choice']} more times since you chose the other way. " + again["question"]
                again["facts"] = {**again["facts"], "step": "again", "since_choice": row["since_choice"]}
                if asker.ask(again) == DEVELOP:
                    return develop(row, {**said, "asked": True})
            return {**said, "person": OTHER, "next": "The person already chose the other way for this limit. " + _GO_ON}
        if asker.ask is None:
            return {**said, "person": DEVELOP if row["state"] in DEVELOPING else "",
                    "next": "Nobody can be asked here: the limit waits on the person's list for their choice. Do the request the other way if you can."}
        said["asked"] = True
        if row["state"] in DEVELOPING:
            return meanwhile(row, said, "The person already asked for this to be developed; the proposed change is being studied or waits for them to read it.")
        answer = asker.ask(question(row))
        if answer == DEVELOP:
            return develop(row, said)
        if answer == OTHER:
            limits.decide(row["key"], "other")
            return {**said, "person": OTHER, "next": "The person chose the other way; the limit is on their list and is not put to them again while it is there. " + _GO_ON}
        return {**said, "person": "", "next": "The person did not choose. The limit waits on their list."}

    def self_propose_capability(what: str, why: str, reason: str = "general", tool: str = "") -> Dict[str, Any]:
        if reason not in REASONS:
            raise ValueError(f"reason: one of {', '.join(REASONS)}")
        if not _clip(why):
            raise ValueError("why: one sentence the person can judge")
        row = limits.report(IDEA, what, tool, "", asker.session, why=why, reason=reason)
        said = {"times_proposed": row["times"], "asked": False}
        if row["state"] == "other":
            return {**said, "person": OTHER, "next": "The person already said no to this proposal. Do not propose it again."}
        if row["state"] in DEVELOPING:
            return {**said, "person": DEVELOP, "next": "The person already asked for this to be studied; they read the proposal in Settings > Memories > Lessons."}
        if asker.ask is None:
            return {**said, "person": "", "next": "Nobody can be asked here: the proposal waits on the person's list in Settings > Memories > Lessons."}
        answer = asker.ask(question(row, IDEA))
        said["asked"] = True
        if answer == DEVELOP:
            limits.decide(row["key"], "study")
            started = False
            if asker.study is not None:
                try:
                    asker.study(row["key"])
                    started = True
                except Exception:                               # the server did not take it: the study is started from the person's list
                    started = False
            return {**said, "person": DEVELOP, "study_started": started, "next": "The person said yes. " + (
                "Its study has started: another model writes the proposed change and a third checks it. " if started else "The study is started from the list. ") +
                "Tell them in one sentence that they will read the proposal in Settings > Memories > Lessons and decide there; nothing of TaDaMoo has changed."}
        if answer == OTHER:
            limits.decide(row["key"], "other")
            return {**said, "person": OTHER, "next": "The person said not now. Do not propose it again."}
        return {**said, "person": "", "next": "The person did not answer. The proposal waits on their list."}

    registry.register(
        name="self_propose_capability",
        description=("Proposes to the person a capability TaDaMoo does not have, that you did not need for this request: one that follows directly from what TaDaMoo already "
                     "does, or one that would be useful in general. Call it after the person's request is done, once at most in an answer, and only when no connector gives "
                     "it. The harness asks the person whether to have it studied and answers with what they said. It changes nothing of TaDaMoo. For a limit that stops the "
                     "request in front of you use self_report_limit."),
        parameters={
            "type": "object",
            "properties": {
                "what": {"type": "string", "description": "One sentence: what TaDaMoo would be able to do"},
                "why": {"type": "string", "description": "One sentence the person can judge: what it follows from, or when it would be useful"},
                "reason": {"type": "string", "enum": list(REASONS), "description": "follows: it follows directly from a capability TaDaMoo already has; general: it is useful in general"},
                "tool": {"type": "string", "description": "The short name the new tool would have (for example contacts_merge)"},
            },
            "required": ["what", "why", "reason"],
        },
        effect=EffectClass.PURE,
        handler=self_propose_capability,
        timeout=None,
    )
    registry.register(
        name="self_report_limit",
        description=("Tells the harness that TaDaMoo itself has a limit you met while working: a tool that is missing, a tool that does not fit the job, or one that could clearly "
                     "be better. Call it before you work around the limit, with the other way you would use. The harness asks the person whether to develop the tool or to use "
                     "the other way, once for a limit (their earlier choice comes back without a question), and answers with what to do next. It changes nothing of TaDaMoo. "
                     "Not for a problem of the person's files, of a web site or of a service outside TaDaMoo."),
        parameters={
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": list(KINDS), "description": "missing: no tool does this; unfit: a tool exists and does not fit this job; better: a tool works and could be better"},
                "what": {"type": "string", "description": "One sentence: what you need to do"},
                "tool": {"type": "string", "description": "A short name for the tool concerned, or the name the missing tool would have (for example contacts_add); the same name when you meet the same limit again"},
                "alternative": {"type": "string", "description": "The other way you can do it now, in one sentence the person can judge (empty when there is none)"},
            },
            "required": ["kind", "what"],
        },
        effect=EffectClass.PURE,
        handler=self_report_limit,
        timeout=None,
    )
    return asker
