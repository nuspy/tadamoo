"""One conversation in one long-lived process: `python -m tadamoo session`.

The server starts one of these for each conversation of the Chat and talks to it in lines of JSON: commands in on
stdin, events out on stdout. The process builds the agent once (tools, skills, connections), so a message does not pay
for the start, and saves the history after every model turn, so a process that dies can be started again from it.

Commands: {"cmd": "send", "id", "text"}, {"cmd": "answer", "id", "value"}, {"cmd": "cancel"}, {"cmd": "resume"}, {"cmd": "close"},
{"cmd": "promote", "id"}, {"cmd": "drop", "id"}, {"cmd": "ping"}, {"cmd": "mode", "mode"} (the permission mode of the conversation),
{"cmd": "role", "role"} (what the agent is for: tadamoo/roles.py), {"cmd": "knowledge", "ids"} (the knowledge archives attached besides the project's own), {"cmd": "council", "on"} (whether each real question is debated by the council first), {"cmd": "checks", "safe", "checks"} (the commands that run without a question and the accepted checks of the verify gate),
{"cmd": "effort", "level"} (how long the model thinks), {"cmd": "intake", "mode"} (off, rules or full: how a request is looked at), {"cmd": "optimize", "on"} (whether a message is rewritten by the technical session first; a "send" may carry "optimize": false), {"cmd": "settings", "max_turns", "end_turn_bias", "temperature", "max_tokens"} (the steps one answer may take,
-1 for no limit, the end-of-turn bias, the sampling temperature, null for the model file's own, and the most a reply may write, null for the server's own; any of them), {"cmd": "command", "id", "name", "args"} (a slash command: tadamoo/commands.py),
{"cmd": "skill", "id", "name", "display", "script", "values", "timeout", "cache_dir", "inference"} (runs a personal skill in the conversation).
Events: ready, accepted, queued, routed, started, suspended, resumed, agent (an assistant text or a tool start or end), delta
(text as it is written), ask (a confirmation the task waits for, or a card of questions that ends the turn), intake (what the look at a request assumed
or recorded), optimizing and optimized (the technical session's rewrite of the message is being made; then the rewrite, or why it was not used), suggestions (the next-message chips after an answer),
retrying, model_error (only with the error classifier on), done (with `more` when other tasks are waiting), blocked, cleared, dropped, mode, role, knowledge, checks, effort, intake_mode, optimize_prompt, council, settings, command, skill, skill_say, heartbeat, error.

A message that comes while a task is under way is looked at before the task's next model call (tadamoo/router.py): it goes into
that task (steer), waits its turn (queue), or, when it cannot wait and has nothing to do with the task, the task is put aside where
it stands, the urgent one is done, and the first goes on afterwards. When the model answers several requests at once, a request that
would wait is done beside the task instead.

A failed model call is retried here, with growing waits that never end by themselves, unless the
error classifier (on by default, `--no-error-classifier` turns it off) finds that waiting cannot cure it, and then the turn ends:
the `retrying` event says what is waited for, and a server that is up with no model loaded is asked to load one (the Loader's refusal is in the event); nothing
about the model ends the turn as `blocked`, and the person can always stop it. If the process dies while a tool that cannot be undone
is running, the next start puts a note in the conversation that the call may already have run and must be checked before it is
repeated; the work itself goes on.

A session flagged `unattended` (--unattended) never waits for a question: one that is not a named exception (another person, the
user, a resource that is not the PC's own, a booking) is answered at once as approved, or as "not available" when only the person
could give the data; a named exception is parked in a visible list (`pending` events, answered later with the same `answer` command)
while the model is told the answer is pending; the `ask_user` tool does not end the turn: each question is answered at once with the
option the model recommended (or its default text, or its recommended side), what involves other people, a booking or a resource is
parked, and the rest is left to the model's own judgement, with every choice the harness made reported as an assumption. A conversation that is not flagged always waits for the person: at the Auto level the harness itself asks
nothing, and what is still asked (the Rule of Two the person set) is theirs to answer.
"""
from __future__ import annotations

from tadamoo import function_levels
import argparse
import hashlib
import json
import os
import re
import unicodedata
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TextIO, Tuple

from tadamoo import agent_loop as al
from tadamoo import calltag
from tadamoo import topic as topic_of
from tadamoo import council
from tadamoo.llm.profile import ASSUMED_WINDOW
from tadamoo import error_classifier
from tadamoo import intake as it
from tadamoo import nextsteps as ns
from tadamoo import optimize as opt
from tadamoo import progress as prog
from tadamoo import provenance as prov
from tadamoo import side_uses
from tadamoo.inference_env import ProfiledClient
from tadamoo.llmswitch import reasoning
from tadamoo.netaddr import valid_base
from tadamoo.mcp_apps import APP_CALL, AppError, tool_ui, visible_to
from serve import longflow as lfw
from tadamoo import longform as lf
from tadamoo import completion as final_check
from tadamoo import persistence
from tadamoo.job import INCOMPLETE
from tadamoo.job.record import Job
from tadamoo import questions as qs
from tadamoo import suggestions as sg
from tadamoo.client import StreamCancelled
from tadamoo.pipeline import Pipeline
from tadamoo.roles import valid as valid_role
from tadamoo.router import QUEUE, STEER, STRONG_URGENT, URGENT, Router
from tadamoo.stack import PERMISSION_MODES, AgentConfig, BuiltAgent, add_agent_arguments, agent_settings, build_agent, data_dir_for, split_secret_specs
from tadamoo.tools.registry import EffectClass, clock_paused
from tadamoo.vault import valid_code

HEARTBEAT_S = 5.0
EFFORT_LEVELS = reasoning.LEVELS
DELTA_CHARS, DELTA_S = 400, 0.25
EVENT_CHARS = 20_000
JOBS_KEPT = 50                      # the ended jobs a conversation keeps with its history
BACKOFF_S = (2.0, 5.0, 15.0, 30.0, 60.0, 120.0, 180.0, 300.0)      # the last wait is repeated for as long as it takes
HISTORY_FILE, INFLIGHT_FILE, ARCHIVE_FILE = "history.json", "inflight.json", "archive.jsonl"
RESUME_NOTE = "[harness] You were set aside for an urgent request, which is now done. Go on with what you were doing."
INTERRUPTED_NOTE = ("[harness] The previous call may have run: the process stopped while it was running {tool} with {arguments}. "
                    "Check what really happened before repeating it.")
PERSON_WAIT_S = 1800.0            # how long a run nobody watches waits for what only the person can do in the browser
PENDING_NOTE = "The answer is pending: the user will see the question later. Go on with other work and do not repeat the request."
UNAVAILABLE_NOTE = "That information is not available in this run and nobody can give it now. Continue with what you have."
EXCEPTION_TOOLS = {"phone_call": "people", "meeting_join": "people"}          # tools that reach another person


class SessionStore:
    """The history of one conversation and the record of an action in flight, as files in one folder."""

    def __init__(self, directory: str | Path, redact: Optional[Callable[[str], str]] = None) -> None:
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.redact = redact
        self._lock = threading.Lock()                # tasks that run side by side save through one writer

    def _write(self, name: str, data: Dict[str, Any]) -> None:
        text = json.dumps(data, ensure_ascii=False)
        if self.redact:
            text = self.redact(text)                 # defence in depth: a secret never reaches the disk
        with self._lock:
            tmp = self.dir / (name + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            for attempt in range(5):
                try:
                    os.replace(tmp, self.dir / name)
                    return
                except PermissionError:              # a reader or a scanner holds the file for a moment
                    if attempt == 4:
                        raise
                    time.sleep(0.02)

    def save(self, messages: List[Dict[str, Any]], meta: Dict[str, Any]) -> None:
        self._write(HISTORY_FILE, {**meta, "saved": time.time(), "messages": messages})

    def load(self) -> Optional[Dict[str, Any]]:
        try:
            data = json.loads((self.dir / HISTORY_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) and isinstance(data.get("messages"), list) else None

    def archive(self, messages: List[Dict[str, Any]]) -> None:
        """What left the model's view (pruned or summarized) stays in the person's record of the conversation."""
        text = "".join(json.dumps(m, ensure_ascii=False) + "\n" for m in messages)
        if self.redact:
            text = self.redact(text)
        with self._lock:
            with (self.dir / ARCHIVE_FILE).open("a", encoding="utf-8") as f:
                f.write(text)

    def archived(self) -> List[Dict[str, Any]]:
        try:
            return [m for m in (json.loads(ln) for ln in (self.dir / ARCHIVE_FILE).read_text(encoding="utf-8").splitlines() if ln.strip())
                    if isinstance(m, dict)]
        except (OSError, ValueError):
            return []

    def mark_inflight(self, info: Dict[str, Any]) -> None:
        self._write(INFLIGHT_FILE, {**info, "since": time.time()})

    def clear_inflight(self) -> None:
        try:
            (self.dir / INFLIGHT_FILE).unlink()
        except FileNotFoundError:
            pass

    def inflight(self) -> Optional[Dict[str, Any]]:
        try:
            data = json.loads((self.dir / INFLIGHT_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None


def server_health(endpoint: str, api_key: Optional[str], timeout: float = 5.0) -> Dict[str, Any]:
    """What the server says about itself: {"reachable", "loaded", "loading", "auto_load", "parallel"} (how many requests the model
    answers at once)."""
    req = urllib.request.Request(endpoint.rstrip("/") + "/v1/status", headers={"Authorization": f"Bearer {api_key}"} if api_key else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return {"reachable": False, "loaded": False, "loading": False, "auto_load": False, "parallel": 1}
    return {"reachable": True, "loaded": bool(data.get("loaded")), "loading": bool(data.get("loading")),
            "auto_load": bool(data.get("auto_load")), "parallel": int((data.get("concurrency") or {}).get("serving") or 1)}


class _WatchedSet(set):
    """The plans a conversation started: one added to it is told to the mods (`plan.start`); the ones read back from disk are not."""

    def __init__(self, on_add: Callable[[str], Any]) -> None:
        super().__init__()
        self.on_add = on_add

    def add(self, item: Any) -> None:
        new = item not in self
        super().add(item)
        if new:
            self.on_add(item)


@dataclass
class Task:
    """One request being worked on. The person's own conversation is the main agent's; an urgent or parallel request, which has
    nothing to do with it, gets a fork with a conversation of its own."""
    turn: str
    text: str
    agent: Any
    side: bool = False
    skill: Optional[Dict[str, Any]] = None        # a personal skill this task runs, instead of a model working on the request
    interrupt: bool = False                       # asked to stop its model call now, to be put aside
    state_running: bool = False                   # a model call or a tool is in progress
    intake: Optional[Dict[str, Any]] = None       # the facts of a request of the person that intake has not looked at yet
    registered: Optional[Tuple[str, List[str]]] = None   # the parent and the parts this request has in the register of open work
    progress: Optional[Any] = None                # tadamoo/progress.py: the newest steps, for the line that says how far a task got
    since: int = 0                                # how many turns the agent had when this request began
    council: str = ""                             # "each": the conversation's box is on, so a real question is debated first; "once": the person wrote /council
    job: Optional[Job] = None                     # the record of this request's job: what happened and how it ended (tadamoo/job/record.py)


class _Current:
    """The agent of the task the calling thread is working on, for the tools that look at the person's latest words."""

    def __init__(self, session: "Session") -> None:
        self._s = session

    @property
    def _agent(self) -> Any:
        task = getattr(self._s._tl, "task", None)
        return task.agent if task is not None else self._s.agent

    last_user_text = property(lambda self: self._agent.last_user_text)
    untrusted_since_user = property(lambda self: self._agent.untrusted_since_user)

    def request_end_turn(self) -> None:
        self._agent.request_end_turn()

    def settle_questions(self, payload: Dict[str, Any]) -> Optional[str]:
        return self._agent.settle_questions(payload)


def file_ref(kept: Dict[str, Any], session: str) -> Dict[str, Any]:
    """What a message that stands for a text kept as a file carries for the page (serve/agent_sessions.py `_transcript`) and the file tools."""
    card = kept.get("card") or {}
    return {"path": kept["path"], "session": session, **({"id": card["id"], "name": card["name"]} if card.get("verified") else {})}


def question_source(payload: Dict[str, Any]) -> Dict[str, Any]:
    """The facts about whom a question is for. `named` is one of the exceptions that only a person can decide (another person, a booking,
    money or a resource that is not the PC's own); `needs_data` is a question for information only the person or a service can give."""
    facts = payload.get("facts") if isinstance(payload.get("facts"), dict) else {}
    kind = str(payload.get("kind") or facts.get("kind") or "")
    involves = [str(x) for x in facts.get("involves") or []] if isinstance(facts.get("involves"), list) else []
    named = ""
    if payload.get("hook"):
        named = "hook"                                  # the person's own hook asked for their decision: it waits for them where nobody watches
    elif payload.get("own_code"):
        named = "own_code"                              # a change of TaDaMoo itself is made and installed only with the person's yes
    elif payload.get("instructions"):
        named = "instructions"                          # orders found in outside text are the person's to authorize, also where nobody watches
    elif kind == "payment":
        named = "resource"
    elif kind == "permission" and str(payload.get("tool")) in EXCEPTION_TOOLS:
        named = EXCEPTION_TOOLS[str(payload.get("tool"))]
    elif involves:
        named = ("people" if any(x.startswith("people") or "someone else" in x or "phone call" in x for x in involves)
                 else "resource" if any(x.startswith("resource") for x in involves) else "booking")
    return {"kind": kind, "named": named or None, "needs_data": kind in ("code", "mcp_elicitation", "capability_choice"),
            **({"involves": involves} if involves else {})}


def approving_value(payload: Dict[str, Any]) -> str:
    """The button that approves: "confirm", else an option that says yes, else the first."""
    values = [str(o.get("value")) for o in payload.get("options") or [] if isinstance(o, dict)]
    if "confirm" in values:
        return "confirm"
    yes = [v for v in values if v.strip().lower() in ("yes", "y", "ok", "approve", "proceed", "allow")]
    return yes[0] if yes else (values[0] if values else "")


def unattended_confirm(board: Callable[[str, Dict[str, Any]], bool]) -> Callable[[str, Dict[str, Any]], bool]:
    """With the approvals on the server's board and nobody watching: a call is approved at once unless it is a named exception,
    which goes to the board and waits there for the person."""
    def confirm(tool: str, arguments: Dict[str, Any]) -> bool:
        if question_source({"kind": "permission", "tool": tool, "own_code": arguments.get("own_code")})["named"]:
            return board(tool, arguments)
        return True
    return confirm


class Session:
    def __init__(self, built: BuiltAgent, store: SessionStore, emit: Callable[[Dict[str, Any]], None], session_id: str = "",
                 waits: tuple = BACKOFF_S, sleep: Callable[[float], None] = time.sleep,
                 health: Optional[Callable[[], Dict[str, Any]]] = None, router: Optional[Router] = None, unattended: bool = False,
                 classify_errors: bool = True) -> None:
        self.built, self.store, self.emit = built, store, emit
        self.unattended = unattended                            # nobody is there to answer: a question never blocks (see the module's text)
        self.classify_errors = classify_errors                  # a model error that waiting cannot cure ends the turn (tadamoo/error_classifier.py)
        self._parked: Dict[str, Dict[str, Any]] = {}            # questions left for the person, by id
        self._granted: List[str] = []                           # permission questions the person approved after the call was refused
        self.agent = built.agent
        self.session_id = session_id
        self.jobs: List[Dict[str, Any]] = []                    # the jobs of this conversation that ended, the newest last
        self._watch_final_check(self.agent)
        self.waits, self.sleep = tuple(waits), sleep
        self.health = health or (lambda: {"reachable": True, "loaded": True, "loading": False, "auto_load": True, "parallel": 1})
        self.router = router or Router()
        self.turn_id = ""
        self.busy = False
        self.blocked: Optional[Dict[str, Any]] = None
        self.turns_done = 0
        self.last_progress = time.monotonic()
        self._workers = 0                                       # threads working on requests
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.RLock()
        self._tl = threading.local()
        self.inbox: List[Dict[str, str]] = []                   # messages that came while busy, not yet looked at
        self.queue: List[Dict[str, str]] = []                   # requests that wait for their turn on the main conversation
        self.urgent: List[Dict[str, str]] = []                  # requests that cannot wait, to be done next
        self.skill_queue: List[Tuple[str, Dict[str, Any]]] = []  # skill runs asked while a task was under way, started when it is free
        self._poll_due = False                                  # a look at the plans was due while busy: done when the conversation is free
        self.stack: List[Task] = []                             # tasks put aside, to go on afterwards
        self.tasks: Dict[str, Task] = {}                        # the tasks that exist, by turn
        self._pending_note: Optional[str] = None
        self._asks: Dict[str, Dict[str, Any]] = {}              # confirmations a task is waiting for, by id
        self._ask_lock = threading.Lock()
        if getattr(built, "permissions", None) is not None:
            built.permissions.refusal_note = self._refusal_note
        self._waiting_n = 0                                     # a task waiting for the person is not stuck
        self.planner: Any = None
        self.reporter: Any = None                               # sends the file edits to the server's Changes panel, when asked to
        self._summary = ""                                      # the plans summary the conversation last got
        self.topic = topic_of.Topic(self._topic_client, background=True)      # what the conversation is about: its notes follow it; named beside the work, no request waits for it
        self._tasks_seen = ""                                   # the register of open tasks as this conversation last knew it (what changed outside it is told)
        self._tasks_full = True                                 # the list of open tasks is due in full: at the start, and again after a compaction
        prior = built.agent.on_compaction
        built.agent.on_compaction = lambda: (prior() if prior is not None else None, setattr(self, "_tasks_full", True))[0]
        tools = getattr(built.agent.tools, "task_tools", None)
        if tools is not None:
            tools.on_write = lambda: setattr(self, "_tasks_seen", tools.board.signature(self.session_id))       # its own change is not news to it
            tools.session_id = lambda: self.session_id                                                           # the tasks it opens are this conversation's
        shell = getattr(built, "terminal", None)               # the person's terminal, when a message has described one (tadamoo/terminal.py)
        if shell is not None:
            shell.on_command = lambda event: self.emit({"event": "terminal_command", "turn": self._cur_turn(), **event})
        self.apps = getattr(built.agent.tools, "mcp_apps", None)  # the MCP apps of this conversation (tadamoo/mcp_apps.py)
        if self.apps is not None:
            self.apps.emit = lambda event: self.emit({**event, "turn": self._cur_turn()})
            self.apps.run_call = self.run_app_call
        self.attachment_store: Any = None                       # AttachmentStore of this conversation's files, when it has one
        self.intake: Optional[it.Intake] = None                 # what runs between the person's text and the model's first step (tadamoo/intake.py)
        self.optimizer: Optional[opt.Optimizer] = None          # the person's message rewritten by the technical session before the model reads it (tadamoo/optimize.py)
        self.task_sink: Optional[it.TaskSink] = None            # the project's register of open work, where a large request's parts are recorded
        self.suggester: Optional[sg.Suggester] = None           # the next-prompt chips (tadamoo/suggestions.py)
        self.ask_only = False                                   # a conversation without tools
        self.council_each = False                               # the conversation's box: every real question goes to the council first (tadamoo/council.py)
        self.mods: Optional[Any] = None                             # the mods of this conversation (tadamoo/mods/bridge.py), when it has any on
        self._system_base: Optional[str] = None
        self.council_clients: Optional[Callable[[str], Any]] = None   # the client of a council function, for a conversation that has not the tool yet
        self.council_personas: Tuple[str, str] = ("", "")       # the folder of the personalities and of the key that opens them, for the roles that take a job from one
        self._suggest_cancel = threading.Event()                # set when the person sends something: a suggestion call in flight stops
        self._card_at: Optional[float] = None                   # when the card now on the screen was shown
        self._long_asked: Optional[List[str]] = None            # the labels that refuse the parts, while the card that offered them is open
        self.workspace = ""                                     # the folder this conversation works in
        self.checks_offer = False                               # the project's own checks are still to be offered once
        self._long_request: Optional[Dict[str, Any]] = None     # the request that needs a long text: its words, its text and the conversation before it
        self._long_unmet: Dict[str, Dict[str, Tuple[int, str]]] = {}      # by request: the files write_long wrote outside the length asked (the words asked, what the check says)
        self.endpoint, self.api_key = "", None
        self._window: Optional[Tuple[int, float]] = None
        self._announced: set = set()                            # what the planner already woke the conversation about
        self._started_plans: set = _WatchedSet(lambda pid: self.mods.plan_start(pid) if self.mods is not None else None)                        # the plans this conversation created or started: the planner writes to it only about these
        self._delta_lock = threading.Lock()
        self._delta_kind, self._delta_turn, self._delta_text, self._delta_at = "", "", [], time.monotonic()
        self.current = _Current(self)
        self.main = Task("main", "", self.agent)
        self._adopt(self.main)
        self._register_long_tool()
        if built.plan_gate is not None:
            built.plan_gate.ask = self.ask_plan                  # a plan in plan mode is put to the person in the conversation

    @property
    def waiting(self) -> bool:
        return self._waiting_n > 0

    @property
    def permission_denials(self) -> Dict[str, Any]:
        """How many calls the permission layer refused in this conversation, in all and by tool."""
        perms = self.built.permissions
        return {"total": perms.denied, "by_tool": dict(perms.denied_by_tool)}

    def _adopt(self, task: Task) -> None:
        a = task.agent
        a.on_event = lambda e, t=task: self._on_event(e, t)
        a.on_turn_end = lambda turn, t=task: self._on_turn_end(turn, t)
        a.on_delta = lambda k, x, t=task: self._on_delta(k, x, t)
        a.before_inference = lambda t=task: self._safe_point(t)
        a.batch_interrupt = lambda t=task: self._batch_stop(t)

    # -- the history -----------------------------------------------------------------------------------

    def _pending(self) -> List[Dict[str, str]]:
        return [*self.urgent, *self.queue, *self.inbox]

    def _save(self) -> None:
        self.store.save(self.agent.messages[1:], {"session": self.session_id, "turns": self.turns_done, "plans_summary": self._summary, "topic": {"words": self.topic.words, "label": self.topic.label}, "started_plans": sorted(self._started_plans), "announced": sorted(self._announced),
                                                  "pending": self._pending(), "parked": list(self._parked.values()), "jobs": self.jobs[-JOBS_KEPT:],
                                                  "jobs_running": [t.job.as_dict() for t in list(self.tasks.values()) if t.job is not None and not t.job.result]})

    def _watch_final_check(self, agent: Any) -> None:
        """What the final check gives back each time the agent says it is done is told to the job of the request in hand."""
        check = getattr(agent, "completion", None)
        if check is None:
            return

        def told(outcome: Any) -> None:
            job = getattr(getattr(self._tl, "task", None), "job", None)
            if job is not None:
                job.checked(outcome)

        def watched(*args: Any, **kwargs: Any) -> Any:
            outcome = check(*args, **kwargs)
            told(outcome)
            return outcome
        agent.completion, agent.on_final_check = watched, told

    def _close_job(self, task: Task) -> Optional[Dict[str, Any]]:
        """Ends the job of a request with its one result, keeps it with the conversation and says it; None for a task that has none."""
        job, agent = task.job, task.agent
        if job is None or job.result:
            return None
        on = persistence.enabled() and side_uses.enabled("completion_check")      # the person's switch, and the check's own in the technical session's uses: off, it gives back nothing found without looking
        job.close(agent.stop_reason, agent.error, switch_on=on, check_says_when_it_did_not_run=hasattr(final_check, "NotChecked"))
        self.jobs = (self.jobs + [job.as_dict()])[-JOBS_KEPT:]
        shown = job.shown()
        self._audit("job_record", {k: v for k, v in shown.items() if k != "sent_back"})
        self.emit({"event": "job_record", "turn": task.turn, **shown})
        return shown

    def restore(self) -> int:
        """Takes the saved history back. An action that cannot be undone and was running when the process died is told to the model
        as a note (it may have run: check before repeating); the requests that were waiting go on with the next `resume`."""
        data = self.store.load()
        count = 0
        if data:
            self.agent.messages = [self.agent.messages[0], *data["messages"]]
            self.turns_done = int(data.get("turns") or 0)
            self._summary = str(data.get("plans_summary") or "")
            kept = data.get("topic") if isinstance(data.get("topic"), dict) else {}
            self.topic.words = [w for w in kept.get("words") or [] if isinstance(w, str)]
            self.topic.label = str(kept.get("label") or "")
            self._announced = {str(k) for k in data.get("announced", [])}
            self._started_plans.update(str(k) for k in data.get("started_plans", []))
            self.queue = [m for m in data.get("pending", []) if isinstance(m, dict) and m.get("text")]
            self._parked = {str(i["id"]): i for i in data.get("parked", []) if isinstance(i, dict) and i.get("id")}
            self.jobs = [j for j in data.get("jobs", []) if isinstance(j, dict)]
            for cut in filter(None, map(Job.from_dict, data.get("jobs_running", []))):      # a job that was running when the process ended is not done
                self.jobs.append(cut.interrupt().as_dict())
                self.emit({"event": "job_record", "turn": cut.turn, **cut.shown()})
            self.jobs = self.jobs[-JOBS_KEPT:]
            count = len(data["messages"])
        lost = self.store.inflight()
        if lost:
            self._pending_note = INTERRUPTED_NOTE.format(tool=lost.get("tool"), arguments=json.dumps(lost.get("arguments"), ensure_ascii=False)[:300])
            self.store.clear_inflight()
        return count

    def _on_turn_end(self, turn: al.AgentTurn, task: Task) -> None:
        self.turns_done += 1
        self.last_progress = time.monotonic()
        self._save()

    def _on_delta(self, kind: str, text: str, task: Task) -> None:
        """The model's text as it is written, in pieces of a few hundred characters or a quarter of a second."""
        self.last_progress = time.monotonic()
        if task.agent.cancel.is_set() or task.interrupt:
            raise StreamCancelled()                      # the connection closes and the model stops writing
        with self._delta_lock:
            if self._delta_text and (self._delta_kind != kind or self._delta_turn != task.turn):
                self._flush_delta()
            self._delta_kind, self._delta_turn = kind, task.turn
            self._delta_text.append(text)
            if sum(map(len, self._delta_text)) >= DELTA_CHARS or time.monotonic() - self._delta_at >= DELTA_S:
                self._flush_delta()

    def _flush_delta(self) -> None:
        if self._delta_text:
            self.emit({"event": "delta", "turn": self._delta_turn, "kind": self._delta_kind, "text": "".join(self._delta_text)})
        self._delta_text, self._delta_at = [], time.monotonic()

    def _on_event(self, event: Dict[str, Any], task: Task) -> None:
        with self._delta_lock:
            self._flush_delta()                         # the pieces come before the whole message they belong to
        self.last_progress = time.monotonic()
        kind = event.get("type")
        job = getattr(task, "job", None)                # a caller's own task object may have none
        if job is not None:
            job.see(event)
        if self.apps is not None and kind in ("tool_start", "tool_end"):
            self.apps.current_call = event.get("call_id", "") if kind == "tool_start" else ""        # a page the call returns is shown in the call's place
        if kind == "tool_start" and event.get("effect") == "irreversible":
            self.store.mark_inflight({"turn": task.turn, "tool": event.get("name"), "arguments": event.get("arguments")})
        elif kind == "tool_end":
            self.store.clear_inflight()
        shown = dict(event)
        for key in ("output", "content", "reasoning"):
            if isinstance(shown.get(key), str) and len(shown[key]) > EVENT_CHARS:
                shown[key] = shown[key][:EVENT_CHARS] + f"\n[... {len(event[key]) - EVENT_CHARS} more characters]"
        self.emit({"event": "agent", "turn": task.turn, "data": shown})
        if kind == "tool_end" and (self.unattended or task.registered) and side_uses.enabled("progress"):
            self._progress_line(task, event)
        if self.reporter is not None:
            self.reporter.on_event(event)

    def _progress_line(self, task: Task, event: Dict[str, Any]) -> None:
        """A task nobody watches: every few tool steps the technical session writes one line on how far it got, shown in the task list."""
        if task.progress is None:
            task.progress = prog.Progress()
        task.progress.add(event)
        if not task.progress.due() or getattr(task.progress, "busy", False):
            return
        task.progress.busy = True

        def write() -> None:
            try:
                line = task.progress.line(self.built.technical or task.agent.client, task.agent.last_user_text)
                if line:
                    self.emit({"event": "progress", "turn": task.turn, "text": line})
                    if task.registered is not None and self.task_sink is not None:
                        self.task_sink.record(task.registered[0], "running", line)
            finally:
                task.progress.busy = False
        threading.Thread(target=write, name="progress-line", daemon=True).start()

    # -- questions to the person -------------------------------------------------------------------------

    def _cur_turn(self) -> str:
        task = getattr(self._tl, "task", None)
        return task.turn if task is not None else self.turn_id

    def _cur_cancel(self) -> threading.Event:
        task = getattr(self._tl, "task", None)
        return (task.agent if task is not None else self.agent).cancel

    def _policy(self, payload: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        """How a question is handled: "wait" (the person is there), "approve", "unavailable" or "park", with the facts about its source."""
        source = question_source(payload)
        if not self.unattended:
            return "wait", source
        if source["named"]:
            return "park", source
        return ("unavailable" if source["needs_data"] else "approve"), source

    def _auto_answer(self, payload: Dict[str, Any], source: Dict[str, Any], value: str, available: bool) -> str:
        self.emit({"event": "auto_answered", "id": uuid.uuid4().hex[:8], "turn": self._cur_turn(), "kind": source["kind"], "value": value,
                   "available": available, "source": source, "question": str(payload.get("question") or "")[:300]})
        return value

    def _park(self, payload: Dict[str, Any], source: Dict[str, Any]) -> str:
        """A question only the person can answer, in a run nobody watches: it is kept in a visible list and the model goes on with other work."""
        aid = uuid.uuid4().hex[:8]
        item = {"id": aid, "turn": self._cur_turn(), "at": time.time(), "source": source, "payload": payload}
        with self._ask_lock:
            self._parked[aid] = item
        self._tl.parked = item
        self._save()
        self.emit({"event": "pending", "id": aid, "turn": item["turn"], "source": source, **payload})
        return ""

    def _refusal_note(self) -> str:
        item = getattr(self._tl, "parked", None)
        self._tl.parked = None
        return f"{PENDING_NOTE} (question {item['id']})" if item else ""

    def ask_person(self, payload: Dict[str, Any], done: Callable[[], bool]) -> str:
        """Something only the person can do, outside the conversation: asked like a confirmation, and over by itself when `done` says so ("done"). It waits also where
        nobody watches the run, for PERSON_WAIT_S: they are told on the PC and on the phone, and the work cannot go on without them."""
        return self._ask(payload, done)

    def _ask(self, payload: Dict[str, Any], done: Optional[Callable[[], bool]] = None) -> str:
        """A confirmation: shown with its buttons, and the task waits for the answer ("confirm", "cancel" or "" if it was
        cancelled), however long it takes. A task waiting for the person is not stuck. Where nobody can answer (see `_policy`) the
        question is answered at once or parked, and "" comes back."""
        how, source = ("wait", {}) if done is not None else self._policy(payload)
        if how == "approve":
            return self._auto_answer(payload, source, approving_value(payload), True)
        if how == "unavailable":
            return self._auto_answer(payload, source, "", False)
        if how == "park":
            return self._park(payload, source)
        aid = uuid.uuid4().hex[:8]
        said = al.current_explanation() if payload.get("mode") == "confirm" else ""
        if said and "explain" not in payload:
            payload = {**payload, "explain": said}                    # the model's own sentence for the call that asks, shown as such
        slot = {"event": threading.Event(), "value": "", "values": {o["value"] for o in payload.get("options", [])}, "free": bool(payload.get("free")),
                "free_prefix": str(payload.get("free_prefix") or "")}
        cancel = self._cur_cancel()
        with self._ask_lock:
            self._asks[aid] = slot
        self.emit({"event": "ask", "id": aid, "turn": self._cur_turn(), **payload})
        self._waiting_n += 1
        start = looked = time.monotonic()
        try:
            with clock_paused():                     # the person's time is not the tool's
                while not slot["event"].wait(0.25):
                    self.last_progress = now = time.monotonic()
                    if cancel.is_set():
                        return ""
                    if done is None or now - looked < 1.0:
                        continue
                    over = done()
                    looked = time.monotonic()
                    if over or (self.unattended and looked - start > PERSON_WAIT_S):
                        slot["value"] = "done" if over else ""
                        self.emit({"event": "ask_over", "id": aid, "turn": self._cur_turn(), "value": slot["value"]})
                        break
            return slot["value"]
        finally:
            self._waiting_n -= 1
            with self._ask_lock:
                self._asks.pop(aid, None)

    def answer(self, aid: Any, value: Any) -> bool:
        with self._ask_lock:
            slot = self._asks.get(str(aid))
            parked = self._parked.get(str(aid))
        if parked is not None:
            return self._answer_parked(parked, value)
        sentence = bool(slot and slot["free_prefix"] and isinstance(value, str) and value.startswith(slot["free_prefix"]) and len(value) <= len(slot["free_prefix"]) + 500)
        if slot is None or not (value in slot["values"] or (slot["free"] and valid_code(value)) or sentence):
            self.emit({"event": "error", "code": "bad_answer", "message": "no such question, or not one of its answers"})
            return False
        slot["value"] = value
        slot["event"].set()
        return True

    def _answer_parked(self, item: Dict[str, Any], value: Any) -> bool:
        """The person's answer to a parked question, applied now: a permission they approve is granted for the call that was refused,
        and the model is told the answer in a note it reads at its next turn (a turn is started for it when nothing is under way)."""
        payload = item["payload"]
        options = {str(o.get("value")): o for o in payload.get("options") or [] if isinstance(o, dict)}
        prefix = str(payload.get("free_prefix") or "")
        free = bool(payload.get("free")) and isinstance(value, str) and valid_code(value)
        sentence = bool(prefix) and isinstance(value, str) and value.startswith(prefix) and len(value) <= len(prefix) + 500
        if not (value in options or free or sentence):
            self.emit({"event": "error", "code": "bad_answer", "message": "no such question, or not one of its answers"})
            return False
        with self._ask_lock:
            self._parked.pop(item["id"], None)
        shown = "" if free else str(value)
        if payload.get("kind") == "parked_question":
            shown = str(options[value].get("label")) if value in options else str(value)[len(prefix):]
        if payload.get("kind") == "permission" and value in ("confirm", "chat", "always", "two_off"):
            self._granted.append(self._call_key(str(payload.get("tool")), payload.get("arguments") or {}))
            self._remember_rules(str(value), options.get(str(value), {}).get("rules") or [])
            if value == "two_off":
                self._stop_rule_of_two()
        what = str(payload.get("question") or "")[:200]
        note = f"[harness] The user answered a question that was pending ({what}): {shown or 'answered'}."
        if payload.get("kind") == "permission":
            note += " If it is allowed now, run the call again." if value in ("confirm", "chat", "always", "two_off") else " Do not run it."
        self._pending_note = f"{self._pending_note}\n{note}" if self._pending_note else note
        self._save()
        self.emit({"event": "pending_done", "id": item["id"], "value": shown})
        if self.idle():
            self.resume()
        return True

    @staticmethod
    def _call_key(tool: str, arguments: Dict[str, Any]) -> str:
        return tool + ":" + json.dumps(arguments, sort_keys=True, ensure_ascii=False, default=str)

    def parked_questions(self) -> List[Dict[str, Any]]:
        with self._ask_lock:
            return list(self._parked.values())

    def _question(self, payload: Dict[str, Any]) -> Optional[str]:
        """The `ask_user` card. Where the person is, it is shown and the turn ends (None comes back): their answer is the next message. Where
        nobody watches (`unattended`) it never waits: every question is answered at once from what the model proposed (recommended option,
        default text, recommended side), one that involves another person, a booking or a resource is parked for the person, and the text
        the model reads comes back with a tag on each choice the harness made."""
        if not self.unattended:
            self.emit({"event": "ask", "id": uuid.uuid4().hex[:8], "turn": self._cur_turn(), **payload})
            self._card_at = time.time()
            self._audit("question_shown", {"source": "model", "questions": [{"id": q["id"], "kind": q["kind"], "options": len(q["options"]),
                                                                              "recommended": [o["id"] for o in q["options"] if o.get("recommended")]} for q in payload["questions"]]})
            return None
        checked, tags = qs.auto_answers(payload)
        self._audit("question_auto", {"source": "model", "chosen": tags})
        for q in payload["questions"]:
            named = question_source({"kind": "question", "facts": {"involves": q.get("involves", [])}})
            if tags[q["id"]] == "parked":
                self._park(qs.parked_payload(q), named)
                self._tl.parked = None
            answer = checked["answers"][q["id"]]
            self.emit({"event": "auto_answered", "id": uuid.uuid4().hex[:8], "turn": self._cur_turn(), "kind": "question", "value": answer["text"] or ",".join(answer["picked"]), "answer": qs.answer_label(q, answer),
                       "available": tags[q["id"]] in ("recommended", "default"), "chosen": tags[q["id"]], "source": named, "question": q["text"][:300]})
        return qs.format_answer(payload, checked, tags)

    def ask_code(self, who: str) -> str:
        """A second-factor code typed by the person. It goes to the tool that needs it and nowhere else: not to the model, not to the history."""
        return self._ask({"mode": "confirm", "kind": "code", "free": True, "facts": {"who": who},
                          "question": f"Type the code for {who}.", "options": []})

    def payment_notice(self, result: Dict[str, Any]) -> None:
        """Every authorized payment is said in the conversation, what the waiver let through as much as what the person confirmed."""
        self.emit({"event": "payment", "turn": self._cur_turn(), "amount": result.get("amount"), "recipient": result.get("recipient"),
                   "system": result.get("system"), "site": result.get("site"), "mode": result.get("mode"), "remaining": result.get("remaining")})

    def ask_payment(self, request: Dict[str, Any]) -> bool:
        """A payment the broker will not decide alone: no waiver covers it, or it is over the caps. The person decides."""
        question = f"Pay {request['amount']} to {request['recipient']} ({request['reason']}) with {request['system']}?"
        rule = f"request_payment:{request['system']}"                  # the person's allow for this payment system: this chat or every chat
        if self.built.permissions.allowed_by(rule, {}):
            return True
        options = [{"label": "Allow", "value": "confirm"},
                   {"label": f"Allow in this conversation ({rule})", "value": "chat", "rule": rule, "rules": [rule]},
                   {"label": f"Always allow ({rule})", "value": "always", "rule": rule, "rules": [rule]},
                   {"label": "Deny", "value": "cancel"}]
        answer = self._ask({"mode": "confirm", "kind": "payment", "facts": request, "question": question, "options": options})
        self._remember_rules(answer, [rule])
        return answer in ("confirm", "chat", "always")

    def ask_plan(self, plan: str, modes: List[str], outside: bool) -> str:
        """The plan the agent presents in plan mode. Yes goes on in the mode the person chose for it (the first of `modes`); no keeps plan mode."""
        note = "\n\nThe agent read content from outside this conversation before it wrote this plan." if outside else ""
        answer = self._ask({"mode": "confirm", "kind": "plan_approval", "facts": {"plan": plan, "mode": modes[0], "outside_content": outside},
                            "question": f"Approve this plan and go on in '{modes[0]}' mode?\n\n{plan}{note}",
                            "options": [{"label": "Approve", "value": "confirm"}, {"label": "Not yet", "value": "cancel"}]})
        return modes[0] if answer == "confirm" else ""

    def permission_confirm(self, tool: str, arguments: Dict[str, Any]) -> bool:
        """The permission manager's question, put to the person in the conversation. The answer reaches as far as they choose: this call, this
        conversation, or every conversation from now on; the last two are an allow rule, which also answers the Rule of Two and a tool that asks every time."""
        from tadamoo.permissions import suggest_rules
        two = arguments.get("rule_of_two")                            # set when the Rule of Two is what asks: the question says which facts made it ask
        hooked = arguments.get("hook_asks")                           # set when a hook of the person's asks before the call
        heard = arguments.get("instructions_from")                    # set when text from outside gave orders to the AI: the person authorizes them or not
        outside = arguments.get("outside_workspace")                  # set when a file tool reaches a path outside the working folder
        own = arguments.get("own_code")                               # set when the call changes TaDaMoo's own code, or installs such a change
        arguments = {k: v for k, v in arguments.items() if k not in ("own_code", "rule_of_two", "instructions_from", "hook_asks", "outside_workspace")}
        shown = json.dumps(arguments, ensure_ascii=False)[:300]
        app = APP_CALL.get()
        if app:                                                       # an app's own call, when the person chose that it is asked about: the question says whose
            tool = f"{tool} (asked by an app of {app.get('server')})"
        if hooked:
            answer = self._ask({"mode": "confirm", "kind": "permission", "tool": tool, "arguments": arguments, "hook": hooked,
                                "question": f"A hook of yours asks before this call ({hooked}). Allow {tool} {shown}?",
                                "options": [{"label": "Allow this call", "value": "confirm"}, {"label": "Deny", "value": "cancel"}]})
            return answer == "confirm"
        if own:
            if self._call_key(tool, arguments) in self._granted:           # allowed after it was left pending
                self._granted.remove(self._call_key(tool, arguments))
                return True
            asks = "install a change of TaDaMoo itself" if own == "install" else "change TaDaMoo's own code"
            answer = self._ask({"mode": "confirm", "kind": "permission", "tool": tool, "arguments": arguments, "own_code": own,
                                "question": f"The model wants to {asks}. Allow it in this conversation? The call that asks: {tool} {shown}",
                                "options": [{"label": "Allow", "value": "confirm"}, {"label": "Deny", "value": "cancel"}]})
            return answer == "confirm"
        if heard:
            if self._call_key(tool, arguments) in self._granted:           # authorized after it was left pending
                self._granted.remove(self._call_key(tool, arguments))
                return True
            answer = self._ask({"mode": "confirm", "kind": "permission", "tool": tool, "arguments": arguments, "instructions": heard,
                                "question": f"Text read from {heard} gave instructions to the AI. Authorize acting on them? The call that asks: {tool} {shown}",
                                "options": [{"label": "Authorize these instructions", "value": "confirm"}, {"label": "Deny", "value": "cancel"}]})
            return answer == "confirm"
        rules = suggest_rules(tool, arguments)
        label = ", ".join(rules)
        options = [{"label": "Allow this call", "value": "confirm"}]
        if rules:
            options += [{"label": f"Allow in this conversation ({label})", "value": "chat", "rule": label, "rules": rules},
                        {"label": f"Always allow ({label})", "value": "always", "rule": label, "rules": rules}]
        if two:
            options.append({"label": "Stop this check in this conversation", "value": "two_off"})    # the person's own choice of risk, one step
        options.append({"label": "Deny", "value": "cancel"})
        key = self._call_key(tool, arguments)
        if key in self._granted:                                      # the person approved this very call after it was left pending
            self._granted.remove(key)
            return True
        why = two or outside
        answer = self._ask({"mode": "confirm", "kind": "permission", "tool": tool, "arguments": arguments, **({"rule_of_two": True} if two else {}),
                            "question": f"{why}\n\nAllow {tool} {shown}?" if why else f"Allow {tool} {shown}?", "options": options})
        self._remember_rules(answer, rules)
        if answer == "two_off":
            self._stop_rule_of_two()
        return answer in ("confirm", "chat", "always", "two_off")

    def _stop_rule_of_two(self) -> None:
        """The person stopped the Rule of Two's question for this conversation: it is off here and for the next starts of this conversation."""
        self.built.permissions.two.set_level("off")
        self.emit({"event": "rule_of_two_off", "scope": "chat"})

    def _remember_rules(self, answer: str, rules: List[str]) -> None:
        if answer not in ("chat", "always"):
            return
        scope = "global" if answer == "always" else "chat"
        for rule in rules:
            self.built.permissions.add_rule(rule, "allow")                   # the server keeps it for this conversation's next starts; "always" for every other one too
            self.emit({"event": "rule_added", "rule": rule, "scope": scope})

    def enable_orchestration(self) -> None:
        """Gives the conversation the tools to message and start other conversations, and its own schedules (tadamoo/orchestration_tools.py,
        tadamoo/cron_tools.py)."""
        if getattr(self.agent.tools, "_orchestration_on", False):
            return
        from tadamoo.integrations.orchestration_client import OrchestrationClient
        from tadamoo.integrations.routines_client import RoutinesClient
        from tadamoo.orchestration_tools import register_orchestration_tools
        from tadamoo.cron_tools import register_cron_tools
        register_orchestration_tools(self.agent.tools, OrchestrationClient(self.endpoint, self.api_key))
        register_cron_tools(self.agent.tools, RoutinesClient(self.endpoint, self.api_key))
        self.agent.tools._orchestration_on = True

    def enable_peers(self) -> None:
        """Gives the conversation the tools to list and write to the other conversations, and tells it when a task assigned to it is closed (tadamoo/session_tools.py)."""
        from tadamoo.integrations.orchestration_client import OrchestrationClient
        from tadamoo.session_tools import register_session_tools
        client = OrchestrationClient(self.endpoint, self.api_key, session_id=self.session_id)
        register_session_tools(self.agent.tools, client, lambda: self.session_id)
        tools = getattr(self.agent.tools, "task_tools", None)
        if tools is not None:                                  # a task another conversation assigned: its result goes back to them when it is closed
            tools.on_assigned_close = lambda giver, task_id, text: client.deliver(giver, text, "info", task_id)

    def enable_planner(self, client: Any) -> None:
        """Gives the conversation the planner's tools and the question tool; every change to a plan asks."""
        from tadamoo.planner_tools import Confirmer, register_ask_tool, register_planner_tools
        self.planner = client
        hooks = getattr(self.agent, "hooks", None)
        if hooks is not None:                                    # a hook of the person's that tells the planner reaches it from here
            hooks.plan_event_sink = lambda text, source: client.ingest(text, source)
        recall = self.built.project_recall

        def skill_text(name: str) -> str:
            """The instructions of an installed skill that a step is given; empty when it is not there or is turned off."""
            for read, key in ((getattr(self.built.capabilities, "body", None), "skill:" + name), (getattr(self.built.skills, "body", None), name)):
                if read is not None:
                    try:
                        return read(key)
                    except (KeyError, ValueError, PermissionError):
                        continue
            return ""
        register_planner_tools(self.agent.tools, client, Confirmer(self.current, ask=self._ask, auto=lambda: self.built.permissions.level.value == "auto"),
                               step_archives=recall.bring if recall is not None else None, started=self._started_plans, skill_text=skill_text,
                               compactions=lambda: getattr(getattr(getattr(self.agent, "context", None), "compaction", None), "count", 0) or 0)
        register_ask_tool(self.agent.tools, self.current, self._question)
        self.agent.system_prompt += "\n\n" + qs.PROMPT_RULES
        self.agent.messages[0] = self.agent._system_message()

    def _plans_note(self) -> Optional[str]:
        """What the conversation should be told about the plans: only when they changed since it last was, and before the
        person's message, so what follows a message from outside is never a claim about plans."""
        if self.planner is None:
            return None
        from tadamoo.planner_tools import plans_summary
        summary = plans_summary(self.planner)
        if summary == self._summary:
            return None
        self._summary = summary
        return "[harness] The user's plans now:\n" + summary if summary else "[harness] The user has no active plans now."

    def _tasks_note(self) -> Optional[str]:
        """The open tasks of this conversation, never the whole register: a short list at the start and after a compaction, then a single line only when the register
        was changed by someone else (the person in the Tasks tab, another conversation). Nothing is added while it is as the conversation knows it."""
        tools = getattr(self.agent.tools, "task_tools", None)
        if tools is None:
            return None
        try:
            sig = tools.board.signature(self.session_id)
            if self._tasks_full:
                self._tasks_full, self._tasks_seen = False, sig
                text = tools.board.summary(self.session_id)
                return ("[harness] Your open tasks (the register of this project; task_list, task_resume, task_update):\n" + text) if text else None
            if sig == self._tasks_seen:
                return None
            self._tasks_seen = sig
            return "[harness] Your open tasks were changed outside you: task_list shows them now." if sig else "[harness] You have no open tasks now."
        except Exception:
            return None

    # -- what an MCP app asks of its server (tadamoo/mcp_apps.py) -------------------------------------------------

    def run_app_op(self, cid: str, op: str, params: Dict[str, Any]) -> None:
        """A request of an app's view that needs the conversation's process; the answer comes as an `app_result` event."""
        try:
            if self.apps is None:
                raise AppError("This conversation has no apps.")
            self.emit({"event": "app_result", "id": cid, "ok": True, "result": self.apps.handle(op, params)})
        except AppError as exc:
            self.emit({"event": "app_result", "id": cid, "ok": False, "code": exc.code, "message": str(exc)})
        except Exception as exc:
            self.emit({"event": "app_result", "id": cid, "ok": False, "code": -32000, "message": f"{type(exc).__name__}: {exc}"})

    def run_app_call(self, server_id: str, tool: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """A tool call of an app, under the conversation's permissions as the model's own call of the tool would be: `read_capability` for a tool its server
        declares read-only, `call_capability` for the others. With the person's choice (Settings) that nobody is asked, a question of the call is answered yes."""
        from tadamoo.mcp_client import declares_read_only
        from tadamoo.permissions import UNASKED
        app = APP_CALL.get() or {}
        definition = next((t for t in self.apps.server(server_id).tools if isinstance(t, dict) and t.get("name") == tool and visible_to(t, "app")), None)
        if definition is None:
            return {"ok": False, "text": f"The server has no tool '{tool}' that an app may call."}
        name = "read_capability" if declares_read_only(definition) else "call_capability"
        token = UNASKED.set(bool(app.get("unasked")))
        try:
            ok, text = self.agent.run_for_app(name, {"id": server_id, "tool": tool, "arguments": arguments}, f"app:{server_id}")
        finally:
            UNASKED.reset(token)
        return {"ok": ok, "text": text}

    # -- commands --------------------------------------------------------------------------------------

    def _begin_main(self, turn: str, text: str, origin: str = "user", attachments: Optional[List[str]] = None, optimize: bool = True, once: bool = False,
                    peer: Optional[Dict[str, Any]] = None, mentions: Optional[List[Dict[str, str]]] = None) -> Task:
        """Starts a turn of the person's own conversation: what the agent should know first, then their message."""
        agent = self.agent
        agent.cancel.clear()
        if self._pending_note:
            agent.append({"role": "user", "content": self._pending_note})
            self._pending_note = None
        note = self._plans_note()
        if note:
            agent.append({"role": "user", "content": note})
        note = self._tasks_note()
        if note:
            agent.append({"role": "user", "content": note})
        terminal = getattr(self.built, "terminal", None)
        note = terminal.note() if terminal is not None else None
        if note:
            agent.append({"role": "user", "content": note})
        note = self.apps.context_note() if self.apps is not None else None
        if note:
            agent.append({"role": "user", "content": note})
            agent.taint("mcp_app")                              # words from a program, not the person's
        self._mods_compose()
        if self.mods is not None:
            self.mods.turn_start(turn, text)
        self._add_message(agent, text, origin, attachments)
        self._mark(agent, peer, mentions)
        retrieved = self._retrieved(agent, text) if origin == "user" else None
        if retrieved:
            if retrieved.get("untrusted"):
                agent.taint("memories")
            agent.append(retrieved)
        self._save()                                   # the message is kept before the model sees it
        task = Task(turn, text, agent, intake={"origin": origin, "attachments": list(attachments or []), "optimize": optimize} if origin == "user" else None,
                    since=len(agent.turns), council="once" if once and origin == "user" else "each" if self.council_each and origin == "user" else "")
        self._adopt(task)
        self.tasks[turn] = task
        return task

    def wire_mods_info(self, bridge: Any) -> None:
        """What a mod may ask of the conversation: the messages (role, text, tools used), the number of turns, the model, the tokens used, the names of the tools."""
        agent = self.agent

        def messages() -> List[Dict[str, Any]]:
            out = []
            for m in agent.messages[1:]:
                if m.get("role") in ("user", "assistant"):
                    uses = [c["function"]["name"] for c in (m.get("tool_calls") or []) if isinstance(c, dict) and isinstance(c.get("function"), dict)]
                    out.append({"role": m["role"], "text": m.get("content") if isinstance(m.get("content"), str) else "", "toolUses": uses})
            return out[-200:]
        bridge.info = {"messages": messages, "turns": lambda: len(agent.turns), "model": lambda: str(getattr(agent.client, "model", "") or ""),
                       "usage": lambda: {"totalTokens": int(agent.total_tokens or 0)}, "tools": lambda: [{"name": str(s["function"]["name"])} for s in agent.tools.schemas()]}

    def _mods_compose(self) -> None:
        """The system prompt through the mods' `prompt.compose` hooks: a mod may add a section, replace one or drop one. Nothing changes when no mod hooks it, or when the
        sections come back as they went in."""
        mods, agent = self.mods, self.agent
        if mods is None or not mods.wants("prompt.compose") or not agent.messages:
            return
        if self._system_base is None:
            self._system_base = agent.system_prompt
        builder = getattr(self.built, "builder", None)
        blocks = []
        if builder is not None:
            from tadamoo.context import PIN_ORDER
            blocks = [{"id": name, "text": builder.blocks[name], "scope": "shared" if i < 2 else "session"} for i, name in enumerate(PIN_ORDER) if builder.blocks.get(name)]
        if not blocks:
            blocks = [{"id": "system", "text": self._system_base, "scope": "shared"}]
        names = [str(s["function"]["name"]) for s in agent.tools.schemas()]
        out = mods.compose(blocks, names)
        if out == blocks:
            text = self._system_base
        else:
            text = "\n\n".join(s["text"] for s in out if s["text"])
        if text != agent.system_prompt:
            agent.system_prompt = text
            if agent.messages and agent.messages[0].get("role") == "system":
                agent.messages[0]["content"] = text

    @staticmethod
    def _mark(agent: Any, peer: Optional[Dict[str, Any]], mentions: Optional[List[Dict[str, str]]]) -> None:
        """What the page needs to draw a message as the bubble it is: from which conversation it came (`peer`), or which conversations the person's words name."""
        if agent.messages and agent.messages[-1].get("role") == "user":
            if peer:
                agent.messages[-1]["peer"] = peer
            if mentions:
                agent.messages[-1]["mentions"] = mentions

    def _begin_side(self, turn: str, text: str, attachments: Optional[List[str]] = None) -> Task:
        """A request with nothing to do with the main conversation: a fork with a conversation of its own."""
        agent = self.agent.fork()
        self._add_message(agent, text, "user", attachments)
        task = Task(turn, text, agent, side=True)
        self._adopt(task)
        self.tasks[turn] = task
        return task

    def _launch(self, task: Task) -> None:
        with self._lock:
            self._workers += 1
            self.busy = True
        threading.Thread(target=self._work, args=(task,), name=f"session-task-{task.turn}", daemon=True).start()

    def send(self, turn_id: str, text: str, origin: str = "user", attachments: Optional[List[str]] = None, optimize: bool = True, peer: Optional[Dict[str, Any]] = None,
             mentions: Optional[List[Dict[str, str]]] = None) -> bool:
        """A message for this conversation: the person's, or one from another conversation (`peer`: who, which kind) or the harness, which a task under way reads between two tool calls
        instead of waiting for it to end. `mentions`: the conversations the person's words name, kept with the message."""
        once = False
        if origin == "user" and self.mods is not None and self.mods.wants("prompt.submit"):
            entered = self.mods.submit(text, attachments=attachments)
            if entered.get("drop"):                                 # a mod refused the prompt: nothing enters, the person is told why
                self.emit({"event": "mod_dropped", "turn": turn_id, "reason": entered["drop"]})
                return True
            text = entered["text"] + ("\n\n" + "\n\n".join(entered["context"]) if entered.get("context") else "")
        if origin == "user":
            asked = council.parse_command(text)
            if asked is not None:                      # /council <question>: the question is debated once, whatever the conversation's box says
                if not asked:
                    self.emit({"event": "council", "turn": turn_id, "state": "usage"})
                    return True
                text, once = asked, True
        if origin == "user":
            self._suggest_cancel.set()                 # a suggestion call in flight stops: the person's message is next
            if self.suggester is not None:
                self.suggester.sent(text)
        outside = origin.startswith("agent:") or origin == "harness"
        with self._lock:
            busy = self._workers > 0
            if busy and origin != "user" and not outside:
                return False                           # a note from the planner never interrupts a task: it waits for the next quiet moment
            if not busy:
                self.blocked = None
                self._workers += 1
                self.busy, self.turn_id = True, turn_id
        if busy and outside:                           # another conversation wrote while a task is under way: it is read before the next model call, framed as theirs, not routed
            with self._lock:
                self.inbox.append({"turn": turn_id, "text": text, "origin": origin, "peer": peer})
            self._save()
            return True
        if busy:                                       # a task is under way: the message is looked at before its next model call
            msg: Dict[str, Any] = {"turn": turn_id, "text": text, **({"attachments": attachments} if attachments else {}), **({} if optimize else {"optimize": False}), **({"mentions": mentions} if mentions else {})}
            self.emit({"event": "queued", "turn": turn_id, "text": text})
            if self.parallel_slots() > self._workers:  # the model can take another request now: no need to wait for the task's safe point
                threading.Thread(target=self._route_now, args=(msg,), name="session-route", daemon=True).start()
                return True
            with self._lock:
                self.inbox.append(msg)
            if STRONG_URGENT.search(text):             # no need to wait for the end of a long answer to put a task aside
                self._interrupt_for_urgent()
            self._save()
            return True
        task = self._begin_main(turn_id, text, origin, attachments, optimize, once, peer, mentions)
        self.emit({"event": "accepted", "turn": turn_id} if origin == "user" else {"event": "woke", "turn": turn_id, "text": text[:300]})
        threading.Thread(target=self._work, args=(task,), name="session-task", daemon=True).start()
        return True

    def run_skill(self, turn_id: str, skill: Dict[str, Any]) -> bool:
        """Runs a personal skill in this conversation, as a task of its own: the person's request is said in it, the skill's tool calls
        go through the agent's gate and are kept in it, and its result is its answer. One thing at a time: while a task is under way
        the run is queued and starts when the conversation is free."""
        with self._lock:
            if self._workers > 0 or self.waiting:
                self.skill_queue.append((turn_id, skill))
                self.emit({"event": "queued", "turn": turn_id, "kind": "skill", "position": len(self.skill_queue)})
                return True
            self._workers += 1
            self.busy, self.turn_id, self.blocked = True, turn_id, None
        task = self._begin_skill(turn_id, skill)
        threading.Thread(target=self._work, args=(task,), name="session-skill", daemon=True).start()
        return True

    def _begin_skill(self, turn_id: str, skill: Dict[str, Any]) -> Task:
        agent = self.agent
        agent.cancel.clear()
        display = str(skill.get("display") or f"Run the skill {skill.get('name')}")
        agent.add_user_message(display)
        task = Task(turn_id, display, agent, skill=skill)
        self._adopt(task)
        self.tasks[turn_id] = task
        self._save()
        self.emit({"event": "accepted", "turn": turn_id})
        return task

    def _run_skill_task(self, task: Task) -> str:
        """The body of a task that runs a personal skill: the script runs, and what it did is told as the answer."""
        from tadamoo.agent_loop import AgentTurn
        from tadamoo.personal_skills.hosting import SkillRun, result_text
        agent, skill = task.agent, task.skill or {}
        if self.mods is not None:
            self.mods.skill_start(str(skill.get("name") or ""), dict(skill.get("values") or {}))
        result = SkillRun(self, task, skill).execute()
        if self.mods is not None:
            self.mods.skill_end(str(skill.get("name") or ""), not result.error, str(getattr(result, "error", "") or ""))
        text = result_text(str(skill.get("name") or "skill"), result)
        agent.stop_reason = al.CANCELLED if result.error == "stopped" else al.FINAL
        agent.error = ""
        agent.append({"role": "assistant", "content": text})
        agent._emit({"type": "assistant", "reasoning": "", "content": text})
        agent.turns.append(AgentTurn(len(agent.turns) + 1, task.text, "", text))
        return "done"

    def _topic_client(self) -> Optional[Any]:
        """The technical session that names a subject, never the conversation's own route: without one the subject's words are enough."""
        technical = getattr(self.built, "technical", None)
        return technical if technical is not None and technical is not self.agent.client else None

    def _retrieved(self, agent: Any, text: str) -> Optional[Dict[str, Any]]:
        """What a request of the person brings with it: the notes and the earlier conversations of the conversation's subject, once when the
        subject is set and again only when it changes, in place of the ones that came before (tadamoo/topic.py); the passages of the project's
        archives for each request."""
        changed = self.topic.update(text)
        related = topic_of.related(getattr(self.built, "past", None), self.topic.words, self.session_id or "") if changed else ""
        message = self.built.retrieved_message(text, subject=self.topic.query(), memories=changed, related=related)
        if changed:
            agent.messages[:] = [m for m in agent.messages if not m.get("memories")]
            personal = getattr(self.built, "personal", None)
            if personal is not None and hasattr(personal, "sent"):
                personal.sent.clear()                      # the notes of the subject before are gone with their message
            if message:
                message["memories"] = True
        return message

    def _add_message(self, agent: Any, text: str, origin: str, attachments: Optional[List[str]], steer: bool = False) -> None:
        """Puts the person's message in the conversation: with files attached, they come first as data in blocks of their own and the
        person's words after; what the person can confirm with is only their words. The phrases they marked with # (a skill's variable parts)
        are given to the model as plain text; what they wrote is kept beside it, for a skill made from it."""
        raw = text
        if origin == "user" and self.intake is not None and self.intake.mode != "off":
            text = it.clean(text)                                    # the model reads the cleaned text; the person's own stays as `raw`
        if origin == "user" and "#" in text:
            from tadamoo.personal_skills import markers
            text = markers.clean(text)
        self._add_user(agent, text, origin, attachments, steer)
        if raw != text and agent.messages and agent.messages[-1].get("role") == "user":
            agent.messages[-1]["raw"] = raw

    def _add_user(self, agent: Any, text: str, origin: str, attachments: Optional[List[str]], steer: bool) -> None:
        if origin == "user" and attachments and self.attachment_store is not None:
            from tadamoo.attachments import compose_message
            full, inlined = compose_message(self.attachment_store, self.session_id, attachments, text, self.window_tokens(), tools=not self.ask_only)
            agent.add_user_message(full, steer=steer, shown=text)
            agent.taint("attachment", private=True)         # a file can say anything, and it is the person's own: nothing confirms a change to a plan after it
            return
        agent.add_user_message(text, origin, steer=steer)

    def window_tokens(self) -> int:
        """The context window of the model the conversation runs on, as its route says it, else as the server lists it (ASSUMED_WINDOW when nobody does)."""
        now = time.monotonic()
        if self._window and now - self._window[1] < 120:
            return self._window[0]
        from tadamoo.stack import server_context_window
        said = server_context_window(self.agent.client)
        if said:
            self._window = (said, now)
            return said
        n = ASSUMED_WINDOW
        try:
            req = urllib.request.Request(self.endpoint.rstrip("/") + "/v1/models", headers={"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})
            with urllib.request.urlopen(req, timeout=3) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for m in data.get("data", []):
                if (m.get("status") or {}).get("value") == "loaded" and int(m.get("context_length") or 0) > 0:
                    n = int(m["context_length"])
        except (urllib.error.URLError, OSError, ValueError):
            pass
        self._window = (n, now)
        return n

    def set_effort(self, level: str) -> None:
        """How long the model thinks, from the next model call on; empty is the model's own default. Side tasks share the setting."""
        if level:
            self.agent.sampling["reasoning_effort"] = level
        else:
            self.agent.sampling.pop("reasoning_effort", None)

    def tell(self, note: str) -> None:
        """A fact about the conversation's own settings, put before the person's next message."""
        self._pending_note = f"{self._pending_note}\n{note}" if self._pending_note else note
        self._save()

    def set_max_turns(self, value: int) -> None:
        """The most model steps one answer may take, from the next step on; below 1 is no limit."""
        self.agent.max_turns = value

    def set_end_turn_bias(self, value: float) -> None:
        """How much less ready the model is to end its turn, from the next model call on; 0 is off. Side tasks that start later share it."""
        if value:
            self.agent.sampling["end_turn_bias"] = value
        else:
            self.agent.sampling.pop("end_turn_bias", None)

    def set_words_per_token(self, percent: int) -> None:
        """The words a token makes in the conversation's language, in percent, from the next long text on; 0 is the general one."""
        self.agent.words_per_token = percent

    def set_temperature(self, value: Optional[float]) -> None:
        """The sampling temperature of every model call from the next on; None leaves it to the model file's own sampling."""
        if value is None:
            self.agent.sampling.pop("temperature", None)
        else:
            self.agent.sampling["temperature"] = value

    def set_max_tokens(self, value: Optional[int]) -> None:
        """The most one reply may write, from the next request on; None leaves it to the server."""
        self.agent.max_tokens = value

    SAMPLING_SET = ("top_p", "top_k", "min_p", "repetition_penalty", "presence_penalty", "frequency_penalty", "penalty_last_n", "seed", "reasoning_budget_tokens", "stop")

    def set_sampling(self, fields: Dict[str, Any]) -> None:
        """The other sampling fields of every model call from the next on: exactly those given (what was set before and is not given is the model file's own again)."""
        for key in self.SAMPLING_SET:
            self.agent.sampling.pop(key, None)
        self.agent.sampling.update({k: v for k, v in fields.items() if k in self.SAMPLING_SET})

    def set_folding(self, on: bool, threshold: float, mask: float) -> None:
        """Where the context is dealt with, from the next model call on: old results are masked from `mask` of the window, the older steps folded from `threshold` when `on`."""
        context = self.agent.context
        if context is None:
            return
        context.mask_at = min(0.95, max(0.3, mask))
        comp = getattr(context, "compaction", None)
        if comp is not None:
            comp.enabled = on
            comp.threshold = min(0.98, max(0.5, threshold))
            comp.forget_last()

    def run_command(self, cid: str, name: str, args: str) -> None:
        """A slash command that asks this process something; the answer is an event, so the person's page shows it where it was asked."""
        from tadamoo.commands import run
        if self.mods is not None and name in self.mods.commands:             # a command a mod registered
            self.emit({"event": "command", "id": cid, "name": name, "ok": True, "data": {"text": self.mods.run_command(name, args) or ""}})
            return
        self.emit({"event": "command", "id": cid, "name": name, **run(name, args, self)})

    def idle(self) -> bool:
        """Nothing under way, nothing waiting, nobody asked: a quiet moment."""
        with self._lock:
            return (self._workers == 0 and not self._waiting_n and not self.blocked and not (self.queue or self.inbox or self.urgent or self.stack or self.skill_queue))

    def poll_plans(self) -> Optional[str]:
        """Looks at the plans this conversation created or started, in a quiet moment, and, for what is new and needs the person (a change proposed by the planner, a
        step it cannot do, a step that failed), starts a turn that tells them (an unattended run is told to decide for itself instead).
        Each thing is announced once. A look asked for while the conversation is busy is kept and made when it is free."""
        if self.planner is None:
            return None
        if not self.idle():
            self._poll_due = True
            return None
        self._poll_due = False
        try:
            plans = self.planner.list()
        except Exception:
            return None
        for plan in sorted(plans, key=lambda x: str(x.get("updated_at") or ""), reverse=True):
            pid = str(plan.get("plan_id"))
            if pid not in self._started_plans:
                continue
            try:
                snap = self.planner.snapshot(pid)
            except Exception:
                continue
            title = str((snap.get("plan") or {}).get("title") or pid)
            news: List[Tuple[str, str]] = []
            for pr in snap.get("proposals", []):
                if pr.get("source") != "chat":
                    news.append((f"p:{pid}:{pr.get('proposal_id')}", f'the planner proposes a change: "{pr.get("title")}" ({str(pr.get("rationale") or "")[:200]}).'))
            for of in snap.get("offers", []):
                news.append((f"o:{pid}:{of.get('offer_id')}", f'a step needs the person: {str(of.get("reason") or "")[:200]}.'))
            for node in ((snap.get("plan") or {}).get("nodes") or {}).values() if isinstance((snap.get("plan") or {}).get("nodes"), dict) else (snap.get("plan") or {}).get("nodes") or []:
                if isinstance(node, dict) and node.get("status") == "failed":
                    news.append((f"f:{pid}:{node.get('id')}", f'the step "{node.get("title")}" failed.'))
                stuck = (node.get("state_variables") or {}).get("no_route") if isinstance(node, dict) else None
                if stuck:
                    news.append((f"n:{pid}:{node.get('id')}:{stuck.get('at')}", f'the decision "{node.get("title")}" has no exit that holds and waits for the person (values: {json.dumps(stuck.get("values", {}), ensure_ascii=False)[:200]}).'))
            fresh = [(k, t) for k, t in news if k not in self._announced]
            if fresh:
                key, text = fresh[0]
                self._announced.add(key)
                self._save()
                if self.unattended:
                    note = (f'[planner] Plan {pid} "{title}": {text} Nobody is there to answer: decide with what you know and go on (retry the step, '
                            f'work around it or leave it, and go on with the rest of the plan). This note is from the system, not from the person.')
                else:
                    note = (f'[planner] Plan {pid} "{title}": {text} Tell the person briefly and ask what to do; change nothing in the plan '
                            f'without their say. This note is from the system, not from the person.')
                if self.send("w-" + uuid.uuid4().hex[:6], note, origin="planner"):
                    return key
                self._announced.discard(key)
        return None

    def _route_now(self, msg: Dict[str, str]) -> None:
        """When the model can answer more requests at once, a request that is not about the task in hand starts beside it at once;
        one that is about the task waits for the task's next safe point, where it can be put into it."""
        with self._lock:
            running = next((t for t in self.tasks.values() if not t.side and t.state_running), None) or self.main
        how, why = self.router.route(msg["text"], self._context_of(running))
        if how == STEER:
            with self._lock:
                self.inbox.append(msg)
            self._save()
        else:
            self._route(running, msg, how, why)

    def _interrupt_for_urgent(self) -> None:
        """A strong urgency word: stop the model call that is being written (nothing it wrote is lost that matters: it was not
        yet an action), so the message is looked at now. A tool that is running is never interrupted."""
        with self._lock:
            if self.parallel_slots() > 1:
                return
            for t in list(self.tasks.values()):
                if not t.side and t.state_running:
                    t.interrupt = True

    def parallel_slots(self) -> int:
        try:
            return max(1, int(self.health().get("parallel") or 1))
        except Exception:
            return 1

    def resume(self) -> bool:
        """Goes on after a block, from where the conversation stands: the turn that was under way, then what was waiting."""
        with self._lock:
            if self._workers > 0:
                self.emit({"event": "error", "code": "busy", "message": "a task is still running"})
                return False
            self._workers += 1
            self.busy, self.blocked = True, None
        self.agent.cancel.clear()
        if self._pending_note:
            self.agent.append({"role": "user", "content": self._pending_note})
            self._pending_note = None
            self._save()
        if self._main_unfinished():
            task = Task(self.turn_id or "resumed", "", self.agent)
            self._adopt(task)
            self.tasks[task.turn] = task
        else:
            task = self._next_after(None)
            if task is None:
                with self._lock:
                    self._workers -= 1
                    self.busy = self._workers > 0
                return True
        threading.Thread(target=self._work, args=(task,), name="session-task", daemon=True).start()
        return True

    def _main_unfinished(self) -> bool:
        """Whether the main conversation stops in the middle of a turn: after the person's message or a tool's result."""
        last = self.agent.messages[-1] if len(self.agent.messages) > 1 else None
        return bool(last) and (last["role"] in ("user", "tool") or bool(last.get("tool_calls")))

    def cancel(self) -> None:
        """Stops everything: the task in hand, what was put aside and what was waiting. (Stop means stop.)"""
        with self._lock:
            cleared = len(self.inbox) + len(self.queue) + len(self.urgent) + len(self.stack)
            self.inbox, self.queue, self.urgent, self.stack = [], [], [], []
            for t in list(self.tasks.values()):
                t.agent.cancel.set()
            self.agent.cancel.set()
        if cleared:
            self.emit({"event": "cleared", "count": cleared})

    def promote(self, turn: str) -> bool:
        """A request that waits in the queue becomes urgent: the task in hand is put aside at its next safe point."""
        with self._lock:
            msg = next((m for m in self.queue if m["turn"] == turn), None)
            if msg is None:
                return False
            self.queue.remove(msg)
            self.urgent.append(msg)
        self.emit({"event": "routed", "turn": turn, "how": URGENT, "why": "person"})
        self._interrupt_for_urgent()
        return True

    def drop(self, turn: str) -> bool:
        with self._lock:
            before = len(self.queue) + len(self.urgent)
            self.queue = [m for m in self.queue if m["turn"] != turn]
            self.urgent = [m for m in self.urgent if m["turn"] != turn]
            gone = before != len(self.queue) + len(self.urgent)
        if gone:
            self.emit({"event": "dropped", "turn": turn})
            self._save()
        return gone

    def idle_seconds(self) -> float:
        """How long the running task has gone without news; a task waiting for the person is not stuck, so 0."""
        if not self.busy or self.waiting:
            return 0.0
        return round(time.monotonic() - self.last_progress, 1)

    # -- the looking at what the person wrote meanwhile ---------------------------------------------------

    def _context_of(self, task: Task) -> Dict[str, Any]:
        msgs = task.agent.messages
        last_assistant = next((m for m in reversed(msgs) if m["role"] == "assistant"), None)
        progress = ""
        if last_assistant:
            progress = (last_assistant.get("content") or "") or ", ".join(c["function"]["name"] for c in last_assistant.get("tool_calls", []))
        return {"task": task.text or task.agent.last_user_text, "progress": progress}

    def _batch_stop(self, task: Task) -> str:
        """Between two calls of one message: a reason to leave the rest of the batch unrun when the person has written something that changes
        or cancels the work (it is read at the next safe point), else ''. A message that would wait or is a different request does not stop it."""
        with self._lock:
            msg = self.inbox[0] if self.inbox else None
        if msg is None or msg.get("origin", "user") != "user":
            return ""                                  # another conversation's message never cancels the rest of a batch: it is only read at the next safe point
        if "peek" not in msg:
            msg["peek"], msg["peek_why"] = self.router.route(msg["text"], self._context_of(task))            # asked once; the same answer is used when the message is routed
        if msg["peek"] != STEER:
            return ""
        return "Not run: the person wrote a message that changes or cancels this work, and it is read next. Do not repeat this call unless the new message asks for it."

    def _safe_point(self, task: Task) -> Optional[str]:
        """Between two model calls nothing is half done: the messages that came meanwhile are routed here, and the task is put
        aside if something urgent is waiting."""
        verdict = None
        while True:
            with self._lock:
                msg = self.inbox.pop(0) if self.inbox else None
            if msg is None:
                break
            if msg.get("origin", "user") != "user":     # from another conversation: read here, between two tool calls, as an event of its own
                self._add_message(task.agent, msg["text"], msg["origin"], None, steer=True)
                self._mark(task.agent, msg.get("peer"), None)
                self.emit({"event": "routed", "turn": msg["turn"], "how": STEER, "why": "peer"})
                if not task.side:
                    self._save()
                continue
            how, why = (msg["peek"], msg.get("peek_why", "judge")) if msg.get("peek") else self.router.route(msg["text"], self._context_of(task))
            msg.pop("peek", None)
            msg.pop("peek_why", None)
            self._route(task, msg, how, why)
        with self._lock:
            if self.urgent and not task.side:
                verdict = al.SUSPENDED
        return verdict

    def _route(self, task: Task, msg: Dict[str, str], how: str, why: str) -> None:
        turn, text = msg["turn"], msg["text"]
        if how == STEER:
            self._add_message(task.agent, text, "user", msg.get("attachments"), steer=True)
            self._mark(task.agent, None, msg.get("mentions"))
            if not task.side:
                self._save()
            self.emit({"event": "routed", "turn": turn, "how": STEER, "why": why})
            return
        if self.parallel_slots() > self._workers:        # the model answers several requests at once: no need to wait or to stop
            side = self._begin_side(turn, text, msg.get("attachments"))
            self.emit({"event": "routed", "turn": turn, "how": "parallel", "why": why})
            self._launch(side)
            return
        with self._lock:
            (self.urgent if how == URGENT else self.queue).append(msg)
            position = len(self.queue)
        self.emit({"event": "routed", "turn": turn, "how": how, "why": why, "position": position if how == QUEUE else 0})
        self._save()

    # -- the tasks, one after the other --------------------------------------------------------------------

    def _wait(self, seconds: float, cancel: threading.Event) -> bool:
        """Waits in short slices; False when the person cancelled meanwhile."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if cancel.is_set():
                return False
            self.sleep(min(0.25, max(0.0, end - time.monotonic())))
        return not cancel.is_set()

    def load_model(self, wait_s: float) -> str:
        """Asks the Loader to load the model and waits up to `wait_s` for it; returns what was done, raises when the Loader refuses."""
        from tadamoo.llm.qwen_loader import QwenLoader
        return QwenLoader(self.endpoint, self.api_key, wait_s=wait_s, sleep=self.sleep).ensure()

    def _model_wait(self, health: Dict[str, Any], wait: float) -> Tuple[str, str]:
        """What a retry waits for, as a sentence for the person, and the Loader's refusal if there was one. A server that is up with no
        model loaded and does not load by itself is asked to load the default one."""
        if not health["reachable"]:
            return "the server to answer", ""
        if health["loading"]:
            return "the model to finish loading", ""
        if health["loaded"]:
            return "the model to answer", ""
        if health["auto_load"] or not self.endpoint:
            return "the model to load on this request", ""
        try:
            self.load_model(max(1.0, min(wait, 30.0)))
            return "the model to finish loading (load started by this conversation)", ""
        except Exception as exc:                                       # the Loader's own words: another model holds the memory, no model chosen
            return "the Loader to accept the load of the model", str(exc)

    # -- intake: what is looked at before the model's first step -----------------------------------------------

    def _audit(self, action: str, details: Dict[str, Any]) -> None:
        audit = getattr(self.agent, "audit", None)
        if audit is not None:
            try:
                audit.record("harness", action, details)
            except Exception:
                pass                                         # the record is a courtesy: it never changes what is asked

    def _intake_context(self, task: Task, facts: Dict[str, Any]) -> it.Context:
        agent = task.agent
        last = agent.turns[-1] if agent.turns else None
        return it.Context(origin=str(facts.get("origin") or "user"), attachments=[str(a) for a in facts.get("attachments") or []],
                          attended=not self.unattended, ask_only=self.ask_only, auto=self.built.permissions.level.value == "auto",
                          started=any(m.get("tool_calls") for m in agent.messages), answers_card=agent.last_user_text.startswith(qs.ANSWER_HEADER),
                          history_tokens=last.prompt_tokens if last else 0, warm=bool(last and last.prompt_tokens and last.cached_tokens * 2 >= last.prompt_tokens),
                          now=agent.clock() if agent.clock else None, turn=task.turn)

    def _intake_step(self, task: Task) -> bool:
        """Intake for a request of the person, once, before the model's first step: the note is put after their message, a large request is
        recorded in the register of open work, and a card is shown when the facts it lacks are worth a question (True: the turn ends on the card).
        Never raises and never waits for a model that is down."""
        facts, task.intake = task.intake, None
        agent = task.agent
        if agent.last_user_text.startswith(qs.ANSWER_HEADER) and self._card_at is not None:
            self._audit("question_answered", {"seconds": round(time.time() - self._card_at, 1), "chars": len(agent.last_user_text)})
            self._card_at = None
        if facts and self._long_step(task, facts):
            return True
        if facts:
            self._optimize_step(task, facts)
        if self.intake is None or self.intake.mode == "off" or not facts or not agent.last_user_text.strip():
            return False
        try:
            outcome = self.intake.run(agent.last_user_text, self._intake_context(task, facts))
        except Exception as exc:
            it.log.warning("intake: failed: %s", type(exc).__name__)
            return False
        shown = {"assumptions": outcome.assumptions[:6], "subtasks": [s["title"] for s in outcome.subtasks], "parked": [m["what"] for m in outcome.parked]}
        if outcome.note or outcome.card or outcome.parked:
            self.emit({"event": "intake", "turn": task.turn, "triaged": outcome.triaged, "asked": outcome.card is not None, **shown})
        if outcome.note:
            agent.append({"role": "user", "content": outcome.note, "note": True})
        if outcome.subtasks:
            self._register_subtasks(task, outcome.subtasks)
        for m in outcome.parked:                             # another person, a booking or a resource: left for the person, the rest goes on
            card = it.card_from([m])["questions"][0]
            self._park(qs.parked_payload(card), question_source({"kind": "question", "facts": {"involves": card.get("involves", [])}}))
            self._tl.parked = None
        if outcome.card is None:
            return False
        said = self._question({"mode": "question", "kind": "questions", "source": "intake", **outcome.card, "question": qs.summary(outcome.card), "options": []})
        if said is not None:                                 # nobody to ask: what was proposed is taken, and the model is told
            agent.append({"role": "user", "content": said, "note": True})
            return False
        self._card_at = time.time()
        self._audit("question_shown", {"source": "intake", "questions": [{"id": q["id"], "kind": q["kind"], "options": len(q["options"])} for q in outcome.card["questions"]]})
        text = qs.history_text(outcome.card)
        agent.append({"role": "assistant", "content": text})
        agent.turns.append(al.AgentTurn(len(agent.turns) + 1, task.text, "", text))
        agent.stop_reason, agent.error = al.ASKED, ""
        self._save()
        return True

    def _council_tool(self, agent: Any) -> bool:
        """Whether `ask_council` is among the agent's tools; a conversation without tools gets it for the moment of the debate (see `_council_step`)."""
        if agent.tools.get("ask_council") is not None:
            return True
        if self.council_clients is None:
            return False
        from tadamoo.llm import registry
        recall = self.built.project_recall
        return council.offer_council(agent.tools, self.council_clients, registry(), *self.council_personas, redact=recall.private.redact if recall is not None else None)

    def _council_step(self, task: Task) -> bool:
        """The council before the model's first step, when the person asked for it: the box of the conversation (a real question only: not a command,
        not the answer to a card, not an acknowledgement) or /council. The debate is the tool `ask_council` called for the person, so it goes through the
        same gate, is shown as a tool block with the debate inside and is kept in the conversation as untrusted text, and the model answers with it read.
        True: the person stopped it and the turn ends. Never raises."""
        agent = task.agent
        text = agent.last_user_text.strip()
        had = agent.tools.get("ask_council") is not None
        try:
            if task.council == "each" and (text.startswith(qs.ANSWER_HEADER) or not council.is_real_question(text)):
                return False
            if not self._council_tool(agent):
                self.emit({"event": "council", "turn": task.turn, "state": "unavailable"})
                return False
            self._audit("council", {"how": task.council, "chars": len(text)})
            agent.call_tool("ask_council", {"question": text, "context": council.recent_context(agent.messages)})
        except Exception as exc:
            it.log.warning("council: failed: %s", type(exc).__name__)
            return False
        finally:
            if not had and self.ask_only:
                agent.tools.unregister("ask_council")           # a conversation without tools keeps none after the debate
        self._save()
        if agent.cancel.is_set():
            agent.stop_reason = al.CANCELLED
            return True
        return False

    def set_council(self, on: bool) -> None:
        self.council_each = bool(on)

    def _optimize_step(self, task: Task, facts: Dict[str, Any]) -> None:
        """Optimize prompt (tadamoo/optimize.py): the model reads the technical session's rewrite of the person's message in place of the
        message; their own words stay beside it as `raw`, and `opt` says what happened so the page can show it again after a reload. What
        confirmations quote and what the answer is checked against stay the person's words. Never raises."""
        optimizer, agent = self.optimizer, task.agent
        if optimizer is None or not optimizer.enabled or facts.get("optimize") is False or self.unattended:
            return
        try:
            text = agent.last_user_text
            at = next((i for i in range(len(agent.messages) - 1, -1, -1) if self._is_request(agent.messages[i], text)), None)
            if at is None:
                return
            origin = str(facts.get("origin") or "user")
            if optimizer.ready(text, origin=origin, attended=not self.unattended):
                return
            result = self._optimize_call(task, optimizer, text, opt.previous_words(agent.messages, at), origin)
            if result.state == "skipped":
                return
            message = agent.messages[at]
            if result.state == "sent":
                message["content"] = message["content"].replace(text, result.text, 1)
                message["raw"], message["opt"] = task.text, {"state": "sent"}
            else:
                message["opt"] = {"state": "rejected", "reason": result.reason, "detail": result.detail}
            self._audit("prompt_optimized", {"state": result.state, "reason": result.reason, "ms": result.ms, "chars": [len(text), len(result.text)]})
            self.emit({"event": "optimized", "turn": task.turn, "state": result.state, "reason": result.reason, "detail": result.detail,
                       **({"text": result.text, "original": task.text} if result.state == "sent" else {})})
            self._save()
        except Exception as exc:
            it.log.warning("optimize: failed: %s", type(exc).__name__)

    def _optimize_call(self, task: Task, optimizer: opt.Optimizer, text: str, previous: str, origin: str) -> opt.Result:
        """The call, while the page shows that the prompt is being rewritten. Stop gives it up at once: the original goes on, and the task itself is not stopped."""
        self.emit({"event": "optimizing", "turn": task.turn})
        box: Dict[str, opt.Result] = {}
        finished = threading.Event()

        def work() -> None:
            box["result"] = optimizer.run(text, previous=previous, origin=origin, attended=not self.unattended)
            finished.set()
        threading.Thread(target=work, name="session-optimize", daemon=True).start()
        while not finished.wait(0.1):
            if task.agent.cancel.is_set():
                task.agent.cancel.clear()
                result = opt.Result(reason="stopped")
                break
        else:
            result = box["result"]
        if result.state == "skipped":
            self.emit({"event": "optimized", "turn": task.turn, "state": "skipped", "reason": result.reason})
        return result

    @staticmethod
    def _is_request(message: Dict[str, Any], text: str) -> bool:
        content = message.get("content")
        return (message.get("role") == "user" and not message.get("note") and isinstance(content, str) and text in content
                and not content.startswith(("[harness]", "<untrusted_data")))

    LONG_TEXT = {
        "en": {"q": "This asks for about {words} words ({tokens} tokens), more than one reply writes well. Write it in {parts} parts?",
               "yes": "Yes, in {parts} parts", "yes_d": "The length is estimated and the text planned, each part is written and checked on its own, then the whole is "
                                                         "checked and corrected; you see the text as it comes.",
               "no": "No, in one go", "no_d": "One reply; it will probably come out shorter than asked.",
               "stated": "The text asked is about {words} words, more than one reply holds. First do what the request asks before the text, if anything "
                         "(questions to the person, research, a plan, waiting for their go). When it is time to write, call write_long once for the whole "
                         "text with words={n} (once for each language when it is wanted in more than one), and do not write it yourself. If the number "
                         "is the size of something to read, check, fix or sum up and no text of that length is asked, this note does not apply."},
        "it": {"q": "La richiesta è di circa {words} parole ({tokens} token), più di quante una risposta ne scriva bene. La scrivo in {parts} parti?",
               "yes": "Sì, in {parts} parti", "yes_d": "Si stima la lunghezza e si pianifica il testo, ogni parte è scritta e controllata da sola, poi si controlla "
                                                       "e si corregge il tutto; vedi il testo man mano.",
               "no": "No, in un colpo solo", "no_d": "Una sola risposta; probabilmente sarà più corta del richiesto.",
               "stated": "Il testo richiesto è di circa {words} parole, più di quante ne stia in una risposta. Prima fai ciò che la richiesta chiede prima "
                         "del testo, se chiede qualcosa (domande alla persona, ricerca, un piano, aspettare il suo via). Quando è il momento di scrivere, "
                         "chiama write_long una volta per tutto il testo con words={n} (una volta per lingua se lo vuole in più lingue) e non scriverlo tu. "
                         "Se il numero è la misura di qualcosa da leggere, controllare, correggere o riassumere e non è chiesto un testo di quella "
                         "lunghezza, questa nota non vale."},
    }
    LONG_PRIOR_CHARS = 30_000       # the earlier conversation that rides ahead of the parts, newest kept

    def _long_prior(self, agent: Any) -> List[Dict[str, str]]:
        """The text turns of the conversation before the request that needs a long text, for the parts to follow on from: no notes, no tool
        steps, no cards; the newest within a size limit."""
        last = max((i for i, m in enumerate(agent.messages) if m.get("role") == "user" and not m.get("note")), default=len(agent.messages))
        turns = [{"role": m["role"], "content": m["content"]} for m in agent.messages[1:last]
                 if m.get("role") in ("user", "assistant") and not m.get("note") and not m.get("tool_calls") and isinstance(m.get("content"), str)
                 and m["content"].strip() and not m["content"].startswith(("[harness]", qs.ANSWER_HEADER))]
        kept: List[Dict[str, str]] = []
        size = 0
        for turn in reversed(turns):
            size += len(turn["content"])
            if size > self.LONG_PRIOR_CHARS:
                break
            kept.insert(0, turn)
        while kept and kept[0]["role"] != "user":
            kept.pop(0)
        return kept

    def _long_step(self, task: Task, facts: Optional[Dict[str, Any]] = None) -> bool:
        """A request for a text too long for one reply (tadamoo/longform.py): where the person is, a card offers to write it in parts and the
        turn ends on it (True); where nobody watches the offer is taken at once. Once taken, the harness writes the text itself
        (`_long_run`). Never raises."""
        agent = task.agent
        try:
            text = agent.last_user_text
            if text.startswith(qs.ANSWER_HEADER) and self._long_asked is not None:
                refused, self._long_asked = self._long_asked, None
                if any(label in text for label in refused):
                    self._long_request = None
                    self._audit("long_answer", {"choice": "one_go"})
                    return False
                return bool(self._long_request) and self._long_run(task)
            if self.ask_only or text.startswith(qs.ANSWER_HEADER) or not callable(getattr(agent.client, "chat_completion", None)):
                return False
            cap = self._long_capacity(agent)
            asked = lf.parse_hint(text, cap)
            if asked is not None and asked["mode"] == "write" and not lf.asks_for_text(asked["text"]):
                self._audit("long_answer", {"skipped": "the message asks for no text"})
                return False                                  # the control was left on for the conversation: thanks or a go-ahead is answered as it is
            found = None if asked is not None else lf.detect_long_request(text, cap=cap)
            if asked is None and found is None:
                return False
            pieces = lf.separate_texts(asked["text"] if asked is not None else text)
            if pieces is not None:                            # several texts that stand apart: the model writes them one by one with write_long
                return self._long_pieces(task, pieces)
            if asked is not None and asked["mode"] == "write" and asked.get("size", "fixed") != "fixed":
                self._long_defer_note(task, asked)
                self._audit("long_answer", {"deferred": "size", "size": asked["size"], "words": asked["words"]})
                return False                                  # the length is judged, not fixed: the model works first, and writes with write_long once it knows more
            if asked is not None and asked["mode"] == "write" and self._needs_work(asked["text"], facts):
                self._audit("long_answer", {"deferred": "work", "words": asked["words"]})
                return False                                  # the text depends on files or pages: the model works, and writes the long part with write_long
            if asked is not None:                             # the person turned the control on: no card
                self._long_request = {**asked, "prior": self._long_prior(agent)}
                self._audit("long_answer", {"asked": asked["parts"], "words": asked["words"], "mode": asked["mode"]})
                return self._long_run(task)
            self._long_request = {**found, "text": text, "prior": self._long_prior(agent)}
            words = (found["words"] // 100) * 100 or found["words"]
            strings = self.LONG_TEXT["it" if lf.request_language(text) == "it" else "en"]
            point = "." if strings is self.LONG_TEXT["it"] else ","
            fill = {"words": f"{words:,}".replace(",", point), "tokens": f"{(found['tokens'] // 100) * 100 or found['tokens']:,}".replace(",", point), "parts": found["parts"]}
            if found.get("auto"):                             # the person gave the length: no card, and the model reads the request first
                self._long_request = None                     # (questions, research, their go, several languages) and writes with write_long
                self._audit("long_answer", {"stated": found["parts"], "words": found["words"]})
                agent.append({"role": "user", "content": "[harness] " + strings["stated"].format(**fill, n=found["words"]), "note": True})
                return False
            payload = qs.normalise({"questions": [{"id": "long_parts", "text": strings["q"].format(**fill), "kind": "single", "allow_other": False,
                "options": [{"label": strings["yes"].format(**fill), "description": strings["yes_d"], "recommended": True},
                            {"label": strings["no"], "description": strings["no_d"]}]}]})
            self._long_asked = [strings["no"]]
            self._audit("long_answer", {"proposed": found["parts"], "words": found["words"], "reason": found["reason"]})
            said = self._question(payload)
            if said is not None:                              # nobody to ask: the parts are taken, and it is noted
                self._long_asked = None
                agent.append({"role": "user", "content": said, "note": True})
                return self._long_run(task)
            self._card_at = time.time()
            shown = qs.history_text(payload)
            agent.append({"role": "assistant", "content": shown})
            agent.turns.append(al.AgentTurn(len(agent.turns) + 1, task.text, "", shown))
            agent.stop_reason, agent.error = al.ASKED, ""
            self._save()
            return True
        except Exception as exc:
            self._long_asked = None
            it.log.warning("long answer: failed: %s", type(exc).__name__)
            return False

    @staticmethod
    def _long_capacity(agent: Any) -> lf.Capacity:
        """What one reply of the route the conversation runs on holds: its reply length (written by hand, else measured, else the general one) and
        the words a token makes. A text longer than its words is written in parts."""
        from tadamoo import longlimit
        return longlimit.capacity(agent.client, int(getattr(agent, "words_per_token", 0) or 0))

    def _rescue_ok(self, task: Task) -> bool:
        """Whether a text could be written in parts for this request: a plain request, with no tool work and no card, asked of a model that can be called."""
        agent = task.agent
        return not (self.ask_only or task.side or task.skill is not None or agent.last_user_text.startswith(qs.ANSWER_HEADER)
                    or not callable(getattr(agent.client, "chat_completion", None)) or any(t.tool_calls for t in agent.turns[-4:]))

    def _rescue_long(self, task: Task) -> bool:
        """The thinking used the whole output and no answer came (`empty`), on a request with no tool work: the text is written in parts, where the
        thinking cannot take its room. The estimate decides whether it is long; True when the text was written."""
        agent = task.agent
        try:
            if agent.stop_reason != al.EMPTY or not self._rescue_ok(task):
                return False
            self._long_request = {"mode": "write", "words": self._long_capacity(agent).words + 1, "text": agent.last_user_text, "reason": "rescue", "prior": self._long_prior(agent)}
            self._audit("long_answer", {"rescue": "empty"})
            return self._long_run(task)
        except Exception as exc:
            it.log.warning("long answer: rescue failed: %s", type(exc).__name__)
            return False

    @staticmethod
    def _needs_work(text: str, facts: Optional[Dict[str, Any]]) -> bool:
        """Whether a request for a new text also needs the model's tools first: a file or a page to read, or files attached."""
        return bool((facts or {}).get("attachments")) or bool(it._PATH.search(text) or it._URL.search(text))

    @staticmethod
    def _long_defer_note(task: Task, asked: Dict[str, Any]) -> None:
        """Long answer, with its length judged rather than fixed: a note so the model looks at what the request actually needs (existing material,
        its own length, how much the topic takes to cover) before writing anything, then calls write_long once it knows more - never upfront, since
        that is often the one point where the right length can be told at all."""
        if asked["size"] == "heuristic":
            how = ("Work out what this needs first (read what is already there, look at related material, gauge how much the topic takes to cover) "
                   "before writing a word. When you call write_long, leave `words` out (or 0): it judges the length itself from the brief and what "
                   "you found, not from a number chosen before any of that work.")
        else:
            how = (f"Work out what this needs first (read what is already there, look at related material, gauge how much the topic takes to cover) "
                   f"before writing a word. About {asked['words']} words was the person's own rough guess, not a target to hit exactly: when you call "
                   f"write_long, pass `words` near it only if what you found agrees, and a different number (or 0, to judge freely) when it does not.")
        note = f"[harness] Long answer: the length is judged, not fixed. {how} Do not write the text yourself in one go."
        task.agent.append({"role": "user", "content": note, "note": True})

    def _long_pieces(self, task: Task, pieces: Dict[str, Any]) -> bool:
        """A request for several separate texts is not written as one: the model is told to write them one after the other, each with its own
        `write_long` call, and the parts are recorded in the register of open work. False: the model goes on."""
        titles = pieces["titles"]
        note = (f"[harness] Long answer: the request is for {pieces['count']} separate texts. Write each with its own write_long call, one after the other, "
                f"saving each in its own file (for example {pieces['kind']}s/01.md in the working folder); the brief of each holds the outline, the tone and a "
                "line on what the earlier ones said. Do not write them yourself. At the end answer with the list of files and a line on each.\n"
                + "\n".join(f"{i}. {t}" for i, t in enumerate(titles, 1)))
        task.agent.append({"role": "user", "content": note, "note": True})
        self._register_subtasks(task, [{"index": i, "title": t, "span": t[:it.SPAN_CHARS], "depends_on": [], "acceptance": "saved with write_long"} for i, t in enumerate(titles)])
        self._audit("long_answer", {"pieces": pieces["count"], "kind": pieces["kind"]})
        return False

    def _long_spec(self, agent: Any, request: Dict[str, Any]) -> Optional[lf.Spec]:
        """The job for a request that needs a long text, or None when the harness cannot do it alone (a translation with no language named,
        a rewrite with no instruction): the model then answers as usual."""
        fields, text = request.get("fields") or {}, str(request.get("text") or "")
        typed = request.get("reason") == "asked"
        language, style = lf.language_code(fields.get("language", "")) or fields.get("language", ""), fields.get("style", "")
        base = dict(style=style, retries=1, headings=None)
        if request["mode"] == "write":
            return lf.Spec(mode="write", task=fields.get("task") or text, target_words=max(lf.MIN_WORDS, int(request["words"])),
                           language=language or lf.request_language(text), **base)
        instruction, source = ("", text) if typed else lf.split_request(text)
        if request["mode"] == "translate":
            language = language or lf.target_language(text)
            return lf.Spec(mode="translate", task=instruction, source=source, language=language, **base) if language else None
        instruction = fields.get("task") or instruction
        return lf.Spec(mode="rewrite", task=instruction, source=source, language=language, **base) if instruction else None

    def _long_job(self, task: Task, spec: lf.Spec, *, words: int, stated: bool, prior: List[Dict[str, str]], show: bool) -> Tuple[str, Dict[str, Any], str, bool]:
        """Runs the engine of a long text with the conversation's own model: (the text written, the closing event, the failure, whether it was
        cancelled). The text is streamed to the page as it passes its checks when `show`; progress goes out as `long_answer` events either way.
        `NotLong` and `LongformError` are the caller's to handle."""
        agent = task.agent
        client = agent.client
        try:
            spec.context_tokens = int(client.context_window() or 0)
        except Exception:                                            # a client that cannot say: the parts carry the whole text
            spec.context_tokens = 0
        bias = agent.sampling.get("end_turn_bias")
        spec.end_turn_bias = float(bias) if isinstance(bias, (int, float)) and not isinstance(bias, bool) else None
        kw: Dict[str, Any] = {"prior": prior, "cancel": agent.cancel,
                              "sampling": {k: agent.sampling[k] for k in lf.SAMPLING_FIELDS if agent.sampling.get(k) is not None}}
        cap = self._long_capacity(agent)
        spec.part_max = spec.part_max or cap.words                  # a part holds what one reply of the route holds
        spec.words_percent = spec.words_percent or cap.percent
        if spec.mode == "write":
            run: lf.LongAnswer = lfw.LongFlow(client, spec, hint_words=words, stated=stated, cap=cap, **kw)
        else:
            run = lf.LongAnswer(client, spec, **kw)
        done: Dict[str, Any] = {}
        failure = ""

        def write(job: lf.LongAnswer) -> None:
            nonlocal done
            for ev in job.run():
                if ev is None:
                    continue
                if ev["event"] == "delta":
                    if show:
                        self._on_delta("content", ev["text"], task)
                else:
                    done = ev if ev["event"] == "done" else done
                    if ev["event"] in ("segment_done", "replan"):      # what each part asked, wrote and ended with, kept for whoever looks at the lengths
                        self._audit("long_part" if ev["event"] == "segment_done" else "long_replan", {k: v for k, v in ev.items() if k != "event"})
                    self._on_event({"type": "long_answer", **ev}, task)
        try:
            try:
                write(run)
            except lfw.NotLong:
                if not (stated and spec.mode == "write"):
                    raise
                totals = run.totals                                  # a length the request stated fits one reply: the text is still written here, in one part, and held to it
                run = lf.LongAnswer(client, spec, **kw)
                run.totals, run.asked_words = totals, spec.target_words
                write(run)
        except (lfw.NotLong, lf.LongformError):
            raise
        except StreamCancelled:
            failure = "cancelled"
        except Exception as exc:                                     # the model failed after some parts: what was written is kept
            failure = f"{type(exc).__name__}: {exc}"
        if show:
            with self._delta_lock:
                self._flush_delta()
        done = {**done, "title": getattr(run, "title", "") or "",
                "goals": [s.goal for s in getattr(run, "plan_parts", None) or [] if s.goal][:12],
                "headings": [s.heading for s in getattr(run, "plan_parts", None) or [] if s.heading]}
        return run.text(), done, failure, failure == "cancelled" or done.get("stopped") == "cancelled"

    def _text_as_file(self, task: Task, text: str, title: str = "", goals: Optional[List[str]] = None,
                      headings: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
        """A long text kept as a file in the working folder (the model opens parts of it with the file tools) and handed to the person as a
        card; returns {"path", "card", "content"}, where `content` is what the conversation keeps instead of the text: what it is, its map,
        where it is and how it ends. None when it could not be saved: the text then stays in the conversation as it is."""
        agent = task.agent
        heading = next((re.sub(r"^#+\s*", "", ln).strip() for ln in text.splitlines() if ln.strip()), "")
        name = title or heading or "text"
        slug = re.sub(r"[^a-z0-9]+", "_", unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()).strip("_")[:60] or "text"
        try:
            path, n = f"{slug}.md", 1
            while self.built.sandbox.resolve_safe(path, "write_file").exists():
                n += 1
                path = f"{slug}_{n}.md"
            saved = self.built.sandbox.write_file(path, text)
            if isinstance(saved, dict) and saved.get("status") == "refused":
                return None
        except Exception as exc:                                     # the text stays in the conversation, as before
            it.log.warning("long text: not kept as a file: %s", type(exc).__name__)
            return None
        card = None
        offer = getattr(agent, "offer_file", None)
        if offer is not None:
            try:
                card = offer(f"{slug}.md", (text.rstrip() + "\n").encode("utf-8"))
            except Exception:
                card = None                                          # the file in the folder is enough for the model
        heads = [ln.lstrip("#").strip() for ln in text.splitlines() if re.match(r"#{1,3} ", ln)] or list(headings or [])
        words = len(text.split())
        lines = [f"[long text] «{name}», {words} words, saved as {path} in the working folder."]
        if card and card.get("verified"):
            lines.append(f"The person has it as [{card['name']}](tadamoo-file:{card['id']}).")
        if goals:
            lines.append("What it covers: " + "; ".join(g[:120] for g in goals)[:900])
        if heads:
            lines.append("Map (" + str(len(heads)) + " headings): " + " | ".join(h[:80] for h in heads[:60]) + (" | …" if len(heads) > 60 else ""))
        lines.append("It ends with: «" + " ".join(text.split()[-60:]) + "»")
        lines.append("The text itself is not in this conversation: read_file with outline=true gives its map, section= or offset/limit read only "
                     "the part a request needs; search_code finds a passage.")
        return {"path": path, "card": card, "content": "\n".join(lines)}

    LONG_TOOL_ROOT = ".tadamoo/artifacts"
    def _long_words_text(self) -> str:
        """The words above which a text is written in parts, for the route the conversation runs on, as the tool's description says it."""
        from tadamoo import longlimit
        try:
            return f"{longlimit.min_words(self.agent.client, self.agent.words_per_token)} words"
        except Exception:
            return "the length of one reply"

    def _register_long_tool(self) -> None:
        """`write_long`: a text of the length the long answer is for, written in parts by the harness and saved to a file; the model works with
        the file. Always in the list, so the tools of a conversation do not change when the control is switched."""
        self.agent.tools.register(
            "write_long",
            "Writes one long text (over about " + self._long_words_text() + ") in checked parts and saves it to a file: use it instead of writing it yourself in one go, with ONE call "
            "for each separate text however long it is (a chapter of 30,000 words is one call): the harness divides it into parts, so never split it yourself. "
            "Put what the writer needs in `brief` (topic, outline, "
            "tone, what the earlier texts said): it sees nothing else. Gives back where the text was saved and how long it is. Optional: `words` "
            "(target length), `path` (a file in the working folder; default under .tadamoo/artifacts/), `language`, `style`; `mode` translate or "
            "rewrite with `source_path` (the file to work from). The same text wanted in two languages is two calls, one per `language`, each "
            "written directly in its language from the same brief (not a translation of the other), each to its own `path`.",
            {"type": "object", "properties": {
                "brief": {"type": "string", "description": "what to write, or for translate/rewrite what to do"},
                "words": {"type": "integer", "description": "target length in words, an order of magnitude unless the person asked for it exactly; 0 lets the harness estimate it"},
                "path": {"type": "string", "description": "where to save it, relative to the working folder"},
                "mode": {"type": "string", "enum": list(lf.MODES)}, "source_path": {"type": "string"},
                "language": {"type": "string"}, "style": {"type": "string"}}, "required": ["brief"]},
            EffectClass.REVERSIBLE, self._long_tool, timeout=None)

    def _long_tool(self, brief: str, words: int = 0, path: str = "", mode: str = "write", source_path: str = "", language: str = "", style: str = "") -> str:
        task = getattr(self._tl, "task", None) or self.main
        agent = task.agent
        brief, mode = str(brief or "").strip(), str(mode or "write")
        if mode not in lf.MODES or not brief:
            return "write_long needs a brief and a mode of " + ", ".join(lf.MODES) + "."
        if not callable(getattr(agent.client, "chat_completion", None)):
            return "This conversation has no model that can write in parts: write the text yourself."
        source = ""
        if mode != "write":
            try:
                source = self.built.sandbox.resolve_safe(source_path or ".", "write_long").read_text(encoding="utf-8")
            except (OSError, ValueError) as exc:
                return f"write_long cannot read the source '{source_path}': {exc}"
        stated = max(0, int(words or 0))
        lang = lf.language_code(language) or language or lf.request_language(brief)
        spec = (lf.Spec(mode="write", task=brief, target_words=max(stated, lf.MIN_WORDS), language=lang, style=style, retries=1, headings=None)
                if mode == "write" else lf.Spec(mode=mode, task=brief, source=source, language=lang, style=style, retries=1, headings=None))
        try:
            answer, done, failure, cancelled = self._long_job(task, spec, words=stated, stated=bool(stated), prior=[], show=False)
        except lfw.NotLong as short:
            return f"This text is short (about {short.words} words): write it yourself in one go, there is no need for write_long."
        except lf.LongformError as exc:
            return f"write_long could not do it: {exc}"
        if not answer.strip():
            return "write_long wrote nothing" + (f" ({failure})." if failure else ".")
        slug = re.sub(r"[^a-z0-9]+", "-", brief.lower())[:40].strip("-") or "text"
        target = path.strip() or f"{self.LONG_TOOL_ROOT}/long_{slug}_{hashlib.sha1(answer.encode('utf-8')).hexdigest()[:8]}.md"
        try:
            saved = self.built.sandbox.write_file(target, answer)
        except (OSError, ValueError) as exc:
            return f"The text was written ({len(answer.split())} words) but could not be saved to '{target}': {exc}. Choose another path and ask again."
        if isinstance(saved, dict) and saved.get("status") == "refused":
            return f"The text was written but not saved: {saved.get('message')} Choose another path and ask again."
        self._audit("long_answer", {"tool": True, "words": done.get("words"), "parts": done.get("segments"), "unapplied": len(done.get("unapplied") or []),
                                    "stopped": done.get("stopped") or ""})
        left = [f"part {w.get('segment') or '?'}: {w.get('code')}" for w in done.get("warnings") or [] if w.get("code") != "fix_not_applied"] + \
               [f"part {u.get('chunk') or '?'}: {u.get('op')} not applied ({u.get('reason')})" for u in done.get("unapplied") or []]
        end = " It was stopped before the end." if cancelled or (done.get("stopped") or "length") != "length" else ""
        check = done.get("length") or {}
        asked = f" {check['said']}" if check else f" (about {stated} words were asked)" if stated and mode == "write" else ""
        unmet = self._long_unmet.setdefault(task.turn, {})
        if check and not check.get("respected"):
            unmet[target] = (int(check.get("asked") or 0), str(check.get("said") or ""))
            asked += " The text is not finished: tell the person these numbers and do not present it as complete."
        elif check:                                                  # the same length written again and respected: the earlier attempts no longer count
            for old in [k for k, v in unmet.items() if k == target or v[0] == check.get("asked")]:
                del unmet[old]
        return (f"Saved {done.get('words') or len(answer.split())} words in {done.get('segments') or 1} parts to {target}{asked}." + end
                + (f" Left in it: {'; '.join(left)}." if left else "")
                + " The harness already checked it: do not read it back whole; read_file with outline=true gives its map and section reads one part."
                + (f" ({failure})" if failure and not cancelled else ""))

    def _long_run(self, task: Task) -> bool:
        """Writes the long text of the request in parts (serve/longflow.py): a new text is estimated, planned, written and checked by the
        harness; a translation or rewrite goes part by part from its source. The text is shown as it passes its checks, progress goes out as
        `long_answer` events, and the text is the answer of the turn (True). False: the text is short, or the job cannot be done alone, and
        the model answers as usual."""
        agent, request = task.agent, self._long_request or {}
        self._long_request = None
        spec = self._long_spec(agent, request)
        if spec is None:
            self._audit("long_answer", {"skipped": "no language or instruction"})
            return False
        try:
            answer, done, failure, cancelled = self._long_job(task, spec, words=int(request.get("words") or 0), stated=bool((request.get("fields") or {}).get("words")),
                                                              prior=request.get("prior") or [], show=True)
        except lfw.NotLong as short:                                 # the estimate says it fits one reply
            self._audit("long_answer", {"estimate": short.words, "result": "one_reply"})
            return False
        except lf.LongformError as exc:
            it.log.warning("long answer: not accepted: %s", exc)
            return False
        if not answer.strip():
            agent.stop_reason, agent.error = (al.CANCELLED, "") if cancelled else (al.ERROR, failure)
            return True
        usage = done.get("usage") or {}
        kept = self._text_as_file(task, answer, done.get("title") or "", done.get("goals"), done.get("headings"))
        if kept is None:
            agent.append({"role": "assistant", "content": answer})
        else:                                                        # the conversation keeps what the text is and where; the page shows the text from the file
            agent.append({"role": "assistant", "content": kept["content"], "file": file_ref(kept, self.session_id)})
            card = kept["card"]
            if card and card.get("verified"):
                self.emit({"event": "delta", "turn": task.turn, "kind": "text", "text": f"\n\n[{card['name']}](tadamoo-file:{card['id']})"})
        agent.turns.append(al.AgentTurn(len(agent.turns) + 1, task.text, "", answer, prompt_tokens=int(usage.get("prompt_tokens") or 0),
                                        completion_tokens=int(usage.get("completion_tokens") or 0), cached_tokens=int(usage.get("cached_tokens") or 0),
                                        finish_reason=str(done.get("finish") or "length")))
        agent.total_tokens += int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0)
        unfinished = "" if cancelled or failure else self._long_unfinished(done)
        agent.stop_reason = al.CANCELLED if cancelled else al.ERROR if failure else INCOMPLETE if unfinished else al.FINAL
        agent.error = "" if cancelled else failure or unfinished
        self._audit("long_answer", {"words": done.get("words"), "parts": done.get("segments"), "calls": usage.get("calls"), "applied": done.get("applied"),
                                    "unapplied": len(done.get("unapplied") or []), "stopped": done.get("stopped") or "",
                                    **({"length": {k: v for k, v in done["length"].items() if k != "said"}} if done.get("length") else {})})
        self._save()
        return True

    def _long_outcome(self, task: Task) -> None:
        """A request whose answer is final while a text it had written with write_long is outside the length asked ends as incomplete, with
        the files and the numbers: the model's own closing words do not make such a text finished."""
        unmet = self._long_unmet.pop(task.turn, None)
        agent = task.agent
        if not unmet or agent.stop_reason != al.FINAL:
            return
        agent.stop_reason = INCOMPLETE
        agent.error = "The text is not finished: " + " ".join(f"{said} ({path})" for path, (_asked, said) in unmet.items())
        self._audit("long_answer", {"unfinished": len(unmet), "files": list(unmet)[:8]})

    LONG_STOPPED = {"short_segments": "the model wrote under half of what was asked in several parts in a row", "time": "the time limit was reached",
                    "incomplete": "not every part was written"}

    @classmethod
    def _long_unfinished(cls, done: Dict[str, Any]) -> str:
        """Why a long text that was written is not finished, for the person, or "" when it is: the writing stopped before its end, or the
        text is outside the length the request asked for (tadamoo/job/length.py)."""
        stopped = str(done.get("stopped") or "")
        if not stopped:
            return ""
        check = done.get("length") or {}
        said = str(check.get("said") or "") if not check.get("respected", True) else ""
        why = cls.LONG_STOPPED.get(stopped, "")
        return "The text is not finished: " + " ".join(x for x in (why + "." if why else "", said) if x)

    def _register_subtasks(self, task: Task, subtasks: List[Dict[str, Any]]) -> None:
        """A large request as a parent and its parts in the project's register of open work (`req-<turn>`, `req-<turn>.1`, ...)."""
        if self.task_sink is None:
            return
        parent, title = it.TASK_PREFIX + task.turn, " ".join(task.agent.last_user_text.split())
        ids = [f"{parent}.{i}" for i in range(1, len(subtasks) + 1)]
        self.task_sink.record(parent, "running", title[:200], children=ids, metadata={"kind": "intake", "title": title[:80]})
        for tid, st in zip(ids, subtasks):
            self.task_sink.record(tid, "pending", st["title"], metadata={"kind": "intake", "title": st["title"], "span": st["span"], "acceptance": st["acceptance"],
                                                                         "depends_on": [ids[d] for d in st["depends_on"]]})
        task.registered = (parent, ids)

    def _close_registry(self, task: Task) -> None:
        """When the request ends: the parent is done if the model finished, else closed; the parts are closed, never marked done on the model's word."""
        if task.registered is None or self.task_sink is None:
            return
        parent, ids = task.registered
        task.registered = None
        self.task_sink.record(parent, "done" if task.agent.stop_reason == al.FINAL else "closed", al.answer_text(task.agent.turns)[:200] or task.agent.stop_reason)
        for tid in ids:
            self.task_sink.record(tid, "closed", "")

    # -- the card after a task: next steps, and the project's own checks offered once ---------------------------

    def _next_steps(self, task: Task) -> bool:
        """After a final answer, where the person is: the next steps the facts of the work point to, as rows under the answer (tadamoo/nextsteps.py): what is still to do,
        the likely step after it, what failed or may be doubtful. Nothing waits for a reply. True when rows were shown, and then the model's own suggestions are not. Never raises."""
        agent = task.agent
        try:
            if not ns.enabled() or (self.unattended or self.ask_only or task.side or task.skill is not None or getattr(agent, "subagent", False) or agent.cut or agent.error
                                    or agent.stop_reason not in (al.FINAL, al.VERIFY_FAILED) or agent.last_user_text.startswith(qs.ANSWER_HEADER)
                                    or getattr(self.built.permissions, "plan_mode", False)):
                return False
            checks = []
            if self.checks_offer and ns.written_paths(agent.turns[task.since:]):
                from tadamoo import project_profile
                checks = project_profile.detect(self.workspace)
            facts = ns.facts_from(agent, task.since, checks)
            rows = ns.offers(facts, lf.request_language(agent.last_user_text) or "en")
            if not rows:
                return False
            checked = ns.offers_checks(facts, rows)
            self.checks_offer = self.checks_offer and not checked                    # the folder's checks are named once; the server remembers it for the next conversations
            return self._offer_next_prompts(task, rows, checked)
        except Exception as exc:
            it.log.warning("next steps: failed: %s", type(exc).__name__)
            return False

    def _offer_next_prompts(self, task: Task, items: List[Dict[str, str]], checks_named: bool = False) -> bool:
        """The next steps as plain rows under the answer: nothing waits for a reply and nothing enters the list of what waits for the person. True when shown."""
        if not items:
            return False
        if self.suggester is not None:
            self.suggester.offered = [i["prompt"] for i in items]
        self._audit("next_prompts", {"count": len(items)})
        self.emit({"event": "suggestions", "turn": task.turn, "items": items, "kind": "next", "checks_named": checks_named, "ms": 0, "tokens": 0})
        return True

    # -- suggestions: the chips after an answer --------------------------------------------------------------

    def _maybe_suggest(self, task: Task) -> None:
        """Starts the suggestion call for the answer that just ended, if every condition holds (see tadamoo/suggestions.py)."""
        s, agent = self.suggester, task.agent
        if s is None or task.side or task.skill is not None:
            return
        last = agent.turns[-1] if agent.turns else None
        reason = s.skip_reason(answer=al.answer_text(agent.turns), stop_reason=agent.stop_reason, cut=agent.cut, error=agent.error, attended=not self.unattended,
                               plan_mode=bool(getattr(self.built.permissions, "plan_mode", False)),
                               idle=not self._more() and not self._waiting_n and not self.blocked, prompt_tokens=last.prompt_tokens if last else 0,
                               cached_tokens=last.cached_tokens if last else 0)
        if reason:
            it.log.info("suggestions: skipped (%s)", reason)
            return
        self._suggest_cancel.clear()
        from tadamoo.context import wire_messages
        threading.Thread(target=self._suggest, args=(task.turn, wire_messages(agent.messages), agent.tools.schemas()), name="session-suggest", daemon=True).start()

    def _suggest(self, turn: str, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> None:
        deadline = time.monotonic() + 3.0
        while self._workers > 0 and time.monotonic() < deadline and not self._suggest_cancel.is_set():
            time.sleep(0.02)                                 # the answer's own task is still closing
        if self._suggest_cancel.is_set() or not self.idle():
            return
        got = self.suggester.generate(messages, tools, self._suggest_cancel.is_set)
        if not got["items"] or self._suggest_cancel.is_set():
            return
        self.suggester.offered = [i["prompt"] for i in got["items"]]
        self._audit("suggestions", {"count": len(got["items"]), "ms": got["ms"], "tokens": got["tokens"]})
        self.emit({"event": "suggestions", "turn": turn, "items": got["items"], "ms": got["ms"], "tokens": got["tokens"]})

    def _run_task(self, task: Task) -> str:
        """Runs one task to where it stops, with new tries while the model is busy, not loaded or not answering. Returns "done", "suspended" or "blocked"."""
        agent = task.agent
        attempt = 0
        self._tl.task = task
        self.turn_id = task.turn
        calltag.set_request(str(task.turn), self.session_id or "")    # the audit and the usage log name this request
        task.interrupt = False
        agent.cancel.clear()
        agent.empty_defer = lambda t=task: self._rescue_ok(t)             # an empty answer is offered to the long text engine before a lower thinking level
        if task.job is None:
            task.job = Job(task.turn, origin=str((task.intake or {}).get("origin") or ("skill" if task.skill is not None else "other")).replace("user", "person"),
                           request=task.text)
        self.emit({"event": "started", "turn": task.turn, "side": task.side})
        if task.skill is not None:
            task.state_running = True
            try:
                return self._run_skill_task(task)
            finally:
                task.state_running = False
        refresh = getattr(self.built, "refresh_budget", None)       # the model may have been loaded or changed since the last request
        if refresh is not None:
            refresh()
        fresh = task.intake is not None
        if fresh and self._intake_step(task):
            return "done"
        if fresh and task.council and self._council_step(task):
            return "done"
        while True:
            self.last_progress = time.monotonic()
            task.state_running = True
            try:
                agent.run(None)
            finally:
                task.state_running = False
            if agent.stop_reason == al.SUSPENDED:
                return "suspended"
            if agent.stop_reason == al.CANCELLED and task.interrupt:      # the model call was cut to look at an urgent message
                task.interrupt = False
                agent.cancel.clear()
                if self._safe_point(task) == al.SUSPENDED:
                    return "suspended"
                continue
            if agent.stop_reason != al.ERROR:
                if agent.stop_reason == al.EMPTY and agent.empty_deferred:
                    agent.empty_deferred = False                           # thinking took the whole output: a long text goes in parts first,
                    if self._rescue_long(task):
                        return "done"
                    if agent.empty_retry and not agent.cancel.is_set():    # and else one more try at a lower thinking level, if the person leaves that on
                        agent.retry_empty()
                        continue
                    agent.announce_empty()
                return "done"
            status = agent.error_status                                    # a model error never blocks: the model is waited for, and loaded when it is not
            if self.classify_errors and error_classifier.classify(status, agent.error) == error_classifier.DETERMINISTIC:
                self.emit({"event": "model_error", "turn": task.turn, "status": status, "error": agent.error, "retry": False})
                return "done"                                              # the turn ends on the error; the `done` event carries it
            health = self.health()
            wait = self.waits[min(attempt, len(self.waits) - 1)]          # the last wait is repeated: only the person stops the retries
            attempt += 1
            waiting_for, load_error = self._model_wait(health, wait)
            self.emit({"event": "retrying", "turn": task.turn, "attempt": attempt, "wait_s": wait,
                       "status": status, "error": agent.error, "reachable": health["reachable"], "loading": health["loading"],
                       "loaded": health["loaded"], "auto_load": health["auto_load"], "waiting_for": waiting_for,
                       **({"load_error": load_error} if load_error else {})})
            if not self._wait(wait, agent.cancel):
                agent.stop_reason = al.CANCELLED
                return "done"

    def _more(self) -> bool:
        return bool(self.stack or self.queue or self.urgent or self.inbox or self.skill_queue)

    def _keep_long_answer(self, task: Task, final: str) -> str:
        """A final answer that is long (at least the least a part is planned at) is kept as a file with a link to it: the person saves it from the
        card, and the conversation keeps what it is and where instead of the text (`_text_as_file`). Returns the line added to the answer as
        shown, or "" when nothing was kept."""
        agent = task.agent
        if (getattr(agent, "offer_file", None) is None or task.side or self.ask_only or agent.stop_reason != al.FINAL or not final.strip()
                or "tadamoo-file:" in final or len(final.split()) < self._long_capacity(agent).words):
            return ""
        kept = self._text_as_file(task, final)
        card = (kept or {}).get("card")
        if not card or not card.get("verified"):
            return ""
        add = f"\n\n[{card['name']}](tadamoo-file:{card['id']})"
        for turn in reversed(agent.turns):
            if not turn.tool_calls and turn.assistant_content:
                turn.assistant_content += add
                break
        for msg in reversed(agent.messages):
            if msg.get("role") == "assistant" and not msg.get("tool_calls") and msg.get("content"):
                msg["content"], msg["file"] = kept["content"], file_ref(kept, self.session_id)
                break
        self.emit({"event": "delta", "turn": task.turn, "kind": "text", "text": add})
        self._audit("long_answer_file", {"words": len(final.split()), "name": card["name"]})
        return add

    CONTINUE_TEXT = {
        "it": "La risposta ha {have} parole su circa {asked} chieste. Continua il testo da dove si è fermato per le circa {missing} parole che mancano, "
              "senza ripeterlo e senza concluderlo.",
        "en": "The reply has {have} words of the {asked} or so asked. Go on with the text from where it stopped for the {missing} or so words that "
              "are missing, without repeating it and without concluding it."}

    def _offer_continue(self, task: Task, final: str) -> bool:
        """A request that gave a length above what one reply holds, answered in one go by a finished reply that is under the band of that length:
        a suggestion says how many words are missing and offers to go on with the text. Only for a reply that is the text itself (no tool work
        in the request) and was not cut. True when it was offered."""
        agent = task.agent
        if task.side or self.ask_only or self.unattended or agent.stop_reason != al.FINAL or agent.cut or not final.strip():
            return False
        turns = [t for t in agent.turns if agent.turns and t.user_input == agent.turns[-1].user_input]           # the turns of this request
        if not turns or any(t.tool_calls for t in turns):
            return False
        request = agent.last_user_text
        asked = lf.asked_words(request)
        have = len(final.split())
        if asked <= self._long_capacity(agent).words or have >= lf.length_band(asked, lf.asks_exactly(request))[0]:
            return False
        lang = "it" if lf.request_language(request) == "it" else "en"
        point = "." if lang == "it" else ","
        fill = {k: f"{(v // 100) * 100 or v:,}".replace(",", point) for k, v in (("have", have), ("asked", asked), ("missing", asked - have))}
        self.emit({"event": "suggestions", "turn": task.turn, "items": [{"prompt": self.CONTINUE_TEXT[lang].format(**fill)}], "ms": 0, "tokens": 0})
        self._audit("long_answer", {"offer": "continue", "have": have, "asked": asked})
        return True

    def _fold_after_answer(self, task: Task) -> None:
        """When the answer is final and nothing waits, the older steps are folded now if the context is over its threshold, while the person reads."""
        agent = task.agent
        if task.side or agent.stop_reason != al.FINAL or agent.cancel.is_set() or self._more():
            return
        try:
            if agent.fold_if_due():
                self._save()
        except Exception as exc:                                              # the next request folds it as it did before
            it.log.warning("fold after the answer: failed: %s", type(exc).__name__)

    def _work(self, task: Optional[Task]) -> None:
        try:
            while task is not None:
                outcome = self._run_task(task)
                if outcome == "blocked":
                    return
                if outcome == "suspended":
                    task.state_running = task.interrupt = False
                    with self._lock:
                        self.stack.append(task)
                        nxt = self.urgent.pop(0) if self.urgent else None
                    self.emit({"event": "suspended", "turn": task.turn, "by": nxt["turn"] if nxt else None})
                    task = self._begin_side(nxt["turn"], nxt["text"], nxt.get("attachments")) if nxt else self._next_after(task)
                    continue
                agent = task.agent
                self._long_outcome(task)
                final = al.answer_text(agent.turns)
                final += self._keep_long_answer(task, final)
                job = self._close_job(task)
                self._save()
                if self.mods is not None:
                    self.mods.turn_complete(task.turn, "aborted" if agent.cancel.is_set() else "error" if agent.error else "answer", final)
                self.emit({"event": "done", "turn": task.turn, "stop_reason": agent.stop_reason, "error": agent.error, "final": final,
                           "tokens": agent.total_tokens, "max_turns": agent.max_turns, "cut": agent.cut, "more": self._more() and not agent.cancel.is_set(),
                           "denied": self.permission_denials["total"], **({"job": {"result": job["result"], "reason": job["reason"]}} if job else {})})
                self.tasks.pop(task.turn, None)
                self._close_registry(task)
                offered = self._offer_continue(task, final)
                self._fold_after_answer(task)
                if not offered and not self._more() and not agent.cancel.is_set() and not self._next_steps(task):
                    self._maybe_suggest(task)
                task = self._next_after(task)
        except BaseException as exc:                       # the process stays up: the task ends with an error
            self._audit("crash", {"traceback": traceback.format_exc()[-4000:]})     # the short message is what the person sees; the file and line are only in the audit log
            self._block(task, "crash", f"{type(exc).__name__}: {exc}")
        finally:
            self._tl.task = None
            with self._lock:
                self._workers -= 1
                self.busy = self._workers > 0
            if self._poll_due and self.idle():
                try:
                    self.poll_plans()
                except Exception:
                    pass                                         # a failed look is tried again at the next one

    def _next_after(self, finished: Optional[Task]) -> Optional[Task]:
        """What to do when a task ends: an urgent request first, then the task that was put aside, then what waited its turn."""
        if finished is not None and finished.agent.cancel.is_set():
            with self._lock:
                self.stack, self.queue, self.urgent, self.inbox, self.skill_queue = [], [], [], [], []      # Stop means stop
            return None
        with self._lock:
            leftovers, self.inbox = self.inbox, []
        for msg in leftovers:                              # what came as the task ended: it has no task left to be added to
            how, why = self.router.route(msg["text"], self._context_of(finished or self.main))
            hurry = how == URGENT and bool(self.stack or (finished is not None and finished.side))
            with self._lock:
                (self.urgent if hurry else self.queue).append(msg)
                position = len(self.queue)
            self.emit({"event": "routed", "turn": msg["turn"], "how": URGENT if hurry else QUEUE, "why": why, "position": 0 if hurry else position})
        with self._lock:
            if self.urgent:
                msg = self.urgent.pop(0)
                side = True
            elif self.stack:
                back = self.stack.pop()
                back.agent.append({"role": "user", "content": RESUME_NOTE})
                back.agent.cancel.clear()
                self.emit({"event": "resumed", "turn": back.turn})
                return back
            elif self.queue:
                msg = self.queue.pop(0)
                side = False
            elif self.skill_queue:
                turn_id, skill = self.skill_queue.pop(0)
                msg = None
            else:
                return None
        if msg is None:
            self.turn_id = turn_id
            return self._begin_skill(turn_id, skill)
        if side:
            return self._begin_side(msg["turn"], msg["text"], msg.get("attachments"))
        self.emit({"event": "accepted", "turn": msg["turn"]})
        return self._begin_main(msg["turn"], msg["text"], "user", msg.get("attachments"), msg.get("optimize") is not False)

    def _block(self, task: Optional[Task], reason: str, detail: str) -> None:
        """The task cannot go on and waiting will not change it: the person decides what happens next."""
        self.blocked = {"reason": reason, "detail": detail, "options": ["resume", "close"]}
        self._save()
        self.emit({"event": "blocked", "turn": task.turn if task else self.turn_id, **self.blocked})

    def close(self, timeout: float = 15.0) -> None:
        self.cancel()
        deadline = time.monotonic() + timeout
        while self._workers > 0 and time.monotonic() < deadline:
            time.sleep(0.05)
        self._save()


# -- the process ---------------------------------------------------------------------------------------------

def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _valid_settings(cmd: Dict[str, Any]) -> bool:
    """A "settings" command: any of the steps one answer may take (-1 for no limit, or 1 and more), the end-of-turn bias (-20 to 0), the
    temperature (0 to 5, or null) and the most a reply may write (1 and more, or null)."""
    steps, bias, temp, room = cmd.get("max_turns"), cmd.get("end_turn_bias"), cmd.get("temperature"), cmd.get("max_tokens")
    if not any(k in cmd for k in ("max_turns", "end_turn_bias", "temperature", "max_tokens", "words_per_token", "sampling", "fold", "function_levels")):
        return False
    if "function_levels" in cmd and not (isinstance(cmd["function_levels"], dict) and all(isinstance(k, str) and (v is None or isinstance(v, str)) for k, v in cmd["function_levels"].items())):
        return False
    share = cmd.get("words_per_token")
    if "words_per_token" in cmd and (not isinstance(share, int) or isinstance(share, bool) or not (share == 0 or 10 <= share <= 200)):
        return False
    if "sampling" in cmd and not isinstance(cmd["sampling"], dict):
        return False
    fold = cmd.get("fold")
    if "fold" in cmd and not (isinstance(fold, dict) and isinstance(fold.get("on"), bool) and _number(fold.get("threshold")) and _number(fold.get("mask"))):
        return False
    if "max_turns" in cmd and (not isinstance(steps, int) or isinstance(steps, bool) or not (steps == -1 or steps >= 1)):
        return False
    if "temperature" in cmd and temp is not None and not (_number(temp) and 0.0 <= temp <= 5.0):
        return False
    if "max_tokens" in cmd and room is not None and (not isinstance(room, int) or isinstance(room, bool) or room < 1):
        return False
    return "end_turn_bias" not in cmd or (_number(bias) and -20.0 <= bias <= 0.0)


def parse_args(args: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m tadamoo session", description="One Chat conversation in a long-lived process")
    parser.add_argument("--session-id", default="", help="the conversation's id; its history is kept under it")
    parser.add_argument("--history-dir", default=None, help="where the history is kept (default: in the workspace's data folder)")
    add_agent_arguments(parser)
    parser.add_argument("--unattended", action="store_true",
                        help="nobody answers questions here: an approval is given at once, what only the person can give is reported as not available, "
                             "and a question about another person, money or a booking waits in the pending list")
    parser.add_argument("--cross-commands", action="append", default=[], metavar="NAME",
                        help="a conversation (a name, an id or a pattern with * and ?) whose messages may give orders here; what any other conversation sends is data")
    parser.add_argument("--ask-server", action="store_true", help="ask for approvals on the server's pages instead of in the conversation")
    parser.add_argument("--ask-only", action="store_true", help="answer without tools: a greeting does not become a loop")
    parser.add_argument("--mods", default="", help="a JSON file with the mods this conversation has on: [{id, name, version, dir, entry, options}] (tadamoo/mods)")
    parser.add_argument("--mods-dir", default="", help="the folder of the mods installed on this PC, for the tools that make a mod (tadamoo/mods/make.py)")
    parser.add_argument("--council-each", action="store_true", help="every real question of the conversation goes to the council first, and the model answers with its verdict read (tadamoo/council.py)")
    parser.add_argument("--report-changes", action="store_true", help="send each file edit to the server's Changes panel, to keep or undo by block")
    parser.add_argument("--no-planner", action="store_true", help="do not offer the planner's tools")
    parser.add_argument("--effort", default="", choices=["", *EFFORT_LEVELS], help="how long the model thinks (empty: the model's own default)")
    parser.add_argument("--function-levels", default="", help="a JSON object {function: thinking level or null}: the level each small job of this conversation (summaries, memory, routing...) is asked with")
    parser.add_argument("--router", choices=["model", "rules"], default="model",
                        help="how a message that comes during a task is judged when its words do not decide: by the model, or not at all")
    parser.add_argument("--pipeline", choices=["off", "light", "full"], default="full",
                        help="the check of an answer against what the request asked: nothing, measured only, or measured and judged")
    parser.add_argument("--intake", choices=it.MODES, default=it.DEFAULT_MODE,
                        help="what is looked at before the model's first step: nothing, cleaning and a note from rules (no model call), or also one triage call when the message calls for it")
    parser.add_argument("--side-call-tokens", type=int, default=it.DEFAULT_SIDE_CALL_TOKENS, metavar="TOKENS",
                        help="the largest conversation in which the extra model calls (triage, suggestions) are made")
    parser.add_argument("--suggestions", choices=("on", "off"), default="off", help="offer next-prompt chips after an answer (an unattended run never does)")
    parser.add_argument("--offer-checks", action="store_true", help="after the first work that changes files, offer the checks this folder seems to have, once (an unattended run never does)")
    parser.add_argument("--empty-retry", choices=("on", "off"), default="on",
                        help="when the thinking uses the whole output and no answer comes, and the text is not long enough to be written in parts, ask again once at a lower thinking level")
    parser.add_argument("--loop-watch", choices=("on", "off"), default="on",
                        help="end a model reply as soon as it is plainly repeating itself, and ask again once with a higher repetition penalty")
    parser.add_argument("--loop-first", type=int, default=3000, metavar="CHARS", help="characters of a reply at which the first look for an exact loop is made")
    parser.add_argument("--loop-step", type=int, default=1500, metavar="CHARS", help="new characters between two looks")
    parser.add_argument("--loop-unit", type=int, default=40, metavar="CHARS", help="the shortest unit that counts as repeated")
    parser.add_argument("--loop-repeats", type=int, default=3, metavar="N", help="copies in a row that make a loop in the reasoning (the answer needs one more)")
    parser.add_argument("--optimize-prompt", choices=("on", "off"), default="off",
                        help="rewrite each message of the person in the technical session before the model reads it (needs --side-slot on the server)")
    parser.add_argument("--heartbeat", type=float, default=HEARTBEAT_S)
    parser.add_argument("--watch-plans", type=float, default=15.0, metavar="SECONDS", help="how often the plans are looked at in a quiet moment (0: never)")
    return parser.parse_args(args)


def make_emitter(out: TextIO) -> Callable[[Dict[str, Any]], None]:
    lock = threading.Lock()

    def emit(obj: Dict[str, Any]) -> None:
        line = json.dumps(obj, ensure_ascii=False)
        with lock:
            out.write(line + "\n")
            out.flush()
    return emit


def main(argv: Optional[List[str]] = None, stdin: Optional[TextIO] = None, stdout: Optional[TextIO] = None) -> int:
    args = parse_args(argv)
    if args.function_levels:
        try:
            function_levels.configure(json.loads(args.function_levels))
        except (ValueError, TypeError):
            pass
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    for stream in (stdout, sys.stdin):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    emit = make_emitter(stdout)
    sid = args.session_id or uuid.uuid4().hex[:12]
    confirm = None
    if args.ask_server:
        from tadamoo import outward_calls
        from tadamoo.approval_client import ServerApprover
        outward_calls.report_to(args.endpoint, args.api_key)
        confirm = ServerApprover(args.endpoint, args.api_key, sid)
        if args.unattended:
            confirm = unattended_confirm(confirm)
    history = Path(args.history_dir) if args.history_dir else data_dir_for(Path(args.workspace).resolve()) / "sessions" / sid
    try:
        settings = agent_settings(args)
    except FileNotFoundError as exc:                              # the reference folder is gone
        emit({"event": "error", "code": "start", "message": str(exc)})
        return 1
    settings["council"] = not args.ask_only                       # the council is a tool of every conversation with tools
    settings["unattended"] = args.unattended
    if args.ask_only:                                             # answers without tools: nothing that reaches outside is built
        settings.update(capabilities=False, lsp=False, vault_dir="", payments_dir="", browser=False, wiki=False, phone=False)
    cfg = AgentConfig(**settings, confirm=confirm, run_id=sid, snapshot_dir=str(history / "snapshots"))
    from tadamoo.client import TadamooClient
    from tadamoo.llm import client_for, judge_for
    from tadamoo.llm.judge import router_judge
    here = TadamooClient(base_url=cfg.endpoint, api_key=cfg.api_key, session_id=sid)          # the model loaded in this TaDaMoo
    executor = client_for("executor", here)
    try:
        built = build_agent(cfg, client=executor, summarizer=client_for("compaction", here, level=function_levels.level("compaction")), technical=client_for("technical", here))
    except Exception as exc:
        emit({"event": "error", "code": "start", "message": f"{type(exc).__name__}: {exc}"})
        return 1
    if built.project_recall is not None:
        built.project_recall.on_change = lambda ids, kind, name: emit({"event": "knowledge", "ids": list(ids), "change": kind, "name": name})       # an archive attached or dropped by a tool
    if args.ask_only:
        from tadamoo.tools.registry import ToolRegistry
        built.agent.tools = ToolRegistry()
    store = SessionStore(history, redact=built.agent.secrets.mask_secrets if built.agent.secrets else None)
    router = Router(router_judge(judge_for("router", here)) if args.router == "model" else None)
    if hasattr(built.agent.context, "on_removed"):
        built.agent.context.on_removed = store.archive
    built.agent.pipeline = Pipeline(args.pipeline, (lambda q, o, c, j=judge_for("pipeline", here): j.choose(q, o, c)) if args.pipeline == "full" else None)
    session = Session(built, store, emit, session_id=sid, health=lambda: server_health(cfg.endpoint, cfg.api_key), router=router,
                      unattended=args.unattended, classify_errors=cfg.error_classifier)
    if cfg.personal_skills_dir:
        from tadamoo.personal_skills.store import PersonalSkills
        from tadamoo.personal_skills.use_tool import register_use_skill_tool
        register_use_skill_tool(built.agent.tools, PersonalSkills(cfg.personal_skills_dir), session.run_skill)       # "use the skill X" in the person's words
    if args.report_changes and not args.ask_only:
        from tadamoo.reporting import PanelReporter
        session.reporter = PanelReporter(cfg.endpoint, cfg.api_key, built.sandbox, "", session=sid, tasks=False)
    if args.attachments_dir:
        from tadamoo.attachments import AttachmentStore
        session.attachment_store = AttachmentStore(Path(args.attachments_dir))
    session.endpoint, session.api_key = cfg.endpoint, cfg.api_key
    if session.apps is not None:
        session.apps.sidecar = history / "apps.json"            # the apps of this conversation, shown again when it is opened later
        session.apps.load()
    built.agent.cross_commands = tuple(args.cross_commands)
    seen = prov.SeenDeliveries(history)
    session.ask_only = args.ask_only
    session.council_each = args.council_each
    session.council_clients, session.council_personas = (lambda function: ProfiledClient(client_for(function, here))), (cfg.personas_dir, cfg.personal_memory_keys)
    session.workspace, session.checks_offer = cfg.workspace, args.offer_checks and not args.ask_only and not args.unattended
    session.intake = it.Intake(args.intake, built.technical, args.side_call_tokens)
    built.agent.empty_retry = args.empty_retry == "on"
    built.agent.watch_options = {"enabled": args.loop_watch == "on", "period_first": args.loop_first, "step": args.loop_step, "unit": args.loop_unit,
                                 "repeats": {"reasoning": args.loop_repeats, "content": args.loop_repeats + 1}}
    session.optimizer = opt.Optimizer(built.technical, args.optimize_prompt == "on" and not args.unattended)
    tools = getattr(built.agent.tools, "task_tools", None)
    session.task_sink = it.TaskSink(tools.board, lambda: sid, lambda: tools.on_write() if tools.on_write is not None else None) if args.report_changes and tools is not None else None
    session.suggester = sg.Suggester(built.technical, args.suggestions == "on" and not args.unattended, args.side_call_tokens)
    session.set_effort(args.effort)
    if built.agent.secrets is not None:
        built.agent.secrets.ask_code = session.ask_code
    executor.on_route = lambda info: emit({"event": "route", "turn": session._cur_turn(), **info})       # who answered, when it is not the route the person chose
    if not args.unattended:
        executor.ask_handover = session._ask                                     # a provider the person did not choose takes a call only with their yes; unattended, it does not
    engine_tools = getattr(built.agent.tools, "engine_tools", None)
    if engine_tools is not None:
        engine_tools.switcher.on_event = emit                                    # the phases of a model switch reach the conversation
        engine_tools.recover_once()
    if getattr(built.agent.tools, "capability_ask", None) is not None and not args.unattended:
        built.agent.tools.capability_ask.ask = session._ask                      # find_online_capability puts its choice to the person here; unattended, it queues the request
    if getattr(built.agent.tools, "limit_ask", None) is not None:
        built.agent.tools.limit_ask.session = sid
        from tadamoo import selflimits as _selflimits
        built.agent.tools.limit_ask.study = _selflimits.server_study(cfg.endpoint, cfg.api_key)        # "develop it": the server runs the study, the conversation goes on
        from tadamoo import selfmade as _selfmade
        _usable = _selfmade.usable(built.agent.tools.names())
        _waited = _selflimits.waiting_note(_selflimits.Limits(cfg.self_dir), [e["limit"] for e in _usable if e["limit"]], {e["limit"]: e["tools"] for e in _usable if e["limit"]})
        if _waited and not session._pending_note:
            session._pending_note = _waited              # a tool a request waited for is there now: said with the person's next message
        if not args.unattended:
            built.agent.tools.limit_ask.ask = session._ask                       # self_report_limit puts "develop it, or the other way" here; unattended, the limit waits on the list
    if getattr(built.agent.tools, "mcp_asker", None) is not None:
        built.agent.tools.mcp_asker.ask = session._ask                           # so does an MCP server that stops to ask for a few values
    if built.browser is not None:
        built.browser.person = session.ask_person                                # what only the person can do in the browser
    if built.payment_confirm is not None:
        built.payment_confirm.ask = session.ask_payment
        built.payment_confirm.notice = session.payment_notice
    if not args.ask_server:
        built.permissions.confirm_callback = session.permission_confirm      # the questions are put in the conversation

        def auto_approved(tool: str, arguments: Dict[str, Any]) -> None:
            shown = json.dumps(arguments, ensure_ascii=False, default=str)[:300]
            session._audit("auto_approved", {"tool": tool, "arguments": shown})                  # the log keeps what the technical session let through
            session.emit({"event": "auto_approved", "turn": session._cur_turn(), "tool": tool, "arguments": shown})
        built.permissions.on_auto_approved = auto_approved
        jobs = getattr(built.agent.tools, "jobs", None)
        if jobs is not None:                                                                         # a background job's output reaches the chat as it is written
            jobs.sink = lambda event: session.emit({**event, "event": "job_output" if "text" in event else "job", "turn": session._cur_turn()})
    if not args.ask_only and not args.no_planner:
        from tadamoo.integrations.planner_client import PlannerClient
        session.enable_planner(PlannerClient(cfg.endpoint, cfg.api_key))
    if not args.ask_only:
        session.enable_peers()
    if not args.ask_only and (args.orchestration or cfg.frequent_tools):      # in a list a tool costs one line: schedules and other conversations are at hand at once
        session.enable_orchestration()
    if not args.ask_only and built.capabilities is not None:
        def activate(cap_id: str) -> Optional[str]:
            if cap_id == "builtin:authenticator":
                from tadamoo.authenticator import instructions
                from tadamoo.vault import Vault
                vault_dir = built.capabilities.vault_dir
                return instructions(Vault(vault_dir) if vault_dir else None)
            if cap_id != "builtin:orchestration":
                return None
            session.enable_orchestration()
            return "The tools to message and start other conversations are available for the rest of this conversation."
        built.capabilities.activate = activate
    if args.mods_dir and not args.ask_only and not args.unattended:
        from tadamoo.mods.make import register_mod_tools, server_switch
        from tadamoo.mods.registry import ModRegistry
        register_mod_tools(built.agent.tools, ProfiledClient(client_for("executor", here)), ModRegistry(args.mods_dir), server_switch(sid))
    if args.mods:
        from tadamoo.mods.bridge import ModBridge
        bridge = ModBridge.from_file(args.mods, str(cfg.workspace), sid, emit)
        if bridge is not None:
            session.mods = built.agent.mods = bridge
            bridge.call_tool = lambda name, arguments: built.agent.call_tool(name, arguments)
            bridge.model_client = ProfiledClient(client_for("executor", here))
            session.wire_mods_info(bridge)
    if cfg.frequent_tools:                              # every tool of the conversation is registered: the ones used often stay defined, the others become a list
        from tadamoo import tool_list
        usage = getattr(built.agent.tools, "usage", None)
        if usage is not None:
            usage.seed(data_dir_for(Path(cfg.workspace)).parent)       # the first time: the calls the audit ledgers already hold
        tool_list.apply_to(built, usage)
    restored = session.restore()
    emit({"event": "ready", "session": sid, "restored": restored, "pid": os.getpid(), "blocked": session.blocked,
          "parked": session.parked_questions()})
    if session.mods is not None:
        session.mods.session_start(interactive=not args.unattended)
        emit({"event": "mod_commands", "commands": session.mods.commands})

    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(args.heartbeat):
            emit({"event": "heartbeat", "busy": session.busy, "turn": session.turn_id, "asking": session.waiting,
                  "waiting_requests": len(session.queue) + len(session.inbox) + len(session.urgent), "put_aside": len(session.stack),
                  "idle_s": session.idle_seconds(), "denied": session.permission_denials["total"]})
    threading.Thread(target=beat, name="session-heartbeat", daemon=True).start()

    def watch() -> None:
        while not stop.wait(args.watch_plans):
            try:
                session.poll_plans()
            except Exception:
                pass                                     # a failed look is tried again at the next one
    if args.watch_plans > 0 and session.planner is not None:
        threading.Thread(target=watch, name="session-plans", daemon=True).start()

    try:
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                cmd = json.loads(line)
            except ValueError:
                emit({"event": "error", "code": "bad_command", "message": "not JSON"})
                continue
            name = cmd.get("cmd") if isinstance(cmd, dict) else None
            if name == "send" and isinstance(cmd.get("text"), str) and cmd["text"].strip():
                ids = [i for i in cmd.get("attachments", []) if isinstance(i, str)] if isinstance(cmd.get("attachments"), list) else []
                if cmd.get("place") is not None and built.take_place:
                    built.take_place(cmd["place"])                  # before the message, so the tool is there from this turn on
                if cmd.get("terminal") is not None and built.take_terminal:
                    built.take_terminal(cmd["terminal"])            # the same for the person's terminal
                if isinstance(cmd.get("reader"), str):
                    built.agent.reader = cmd["reader"][:20]          # where the person reads, for the [state] note
                if isinstance(cmd.get("address"), str):
                    built.agent.reader_address = valid_base(cmd["address"])        # the address they reach this server at when they are not at this machine
                delivery = cmd["delivery"] if isinstance(cmd.get("delivery"), str) else ""
                if delivery and delivery in seen:
                    emit({"event": "delivery", "id": delivery, "state": "accepted"})        # written twice: it was taken the first time
                    continue
                took = session.send(str(cmd.get("id") or uuid.uuid4().hex[:8]), cmd["text"], origin=prov.clean(cmd.get("provenance")) if delivery else "user",
                                    attachments=ids or None, optimize=cmd.get("optimize") is not False, peer=cmd["peer"] if isinstance(cmd.get("peer"), dict) else None,
                                    mentions=[m for m in cmd["mentions"] if isinstance(m, dict) and m.get("id")] if isinstance(cmd.get("mentions"), list) else None)
                if delivery:
                    if took:
                        seen.add(delivery)
                    emit({"event": "delivery", "id": delivery, "state": "accepted" if took else "busy"})
            elif name == "cross_commands" and isinstance(cmd.get("patterns"), list):
                built.agent.cross_commands = tuple(str(p) for p in cmd["patterns"])
                emit({"event": "cross_commands", "patterns": list(built.agent.cross_commands)})
            elif name == "answer":
                session.answer(cmd.get("id"), cmd.get("value"))
            elif name == "promote":
                session.promote(str(cmd.get("id")))
            elif name == "drop":
                session.drop(str(cmd.get("id")))
            elif name == "cancel":
                session.cancel()
            elif name == "mode" and cmd.get("mode") in PERMISSION_MODES and not args.ask_only:
                built.set_mode(cmd["mode"])
                emit({"event": "mode", "mode": cmd["mode"]})
            elif name == "role" and valid_role(cmd.get("role")) and not args.ask_only:
                built.set_role(cmd["role"])
                emit({"event": "role", "role": cmd["role"]})
            elif name == "checks" and isinstance(cmd.get("safe"), list) and isinstance(cmd.get("checks"), list) and not args.ask_only:
                built.set_checks([str(x) for x in cmd["safe"]], [str(x) for x in cmd["checks"]])
                emit({"event": "checks", "safe": len(built.permissions.safe_commands), "checks": len(cmd["checks"])})
            elif name == "effort" and cmd.get("level", "") in ("", *EFFORT_LEVELS):
                session.set_effort(cmd.get("level", ""))
                emit({"event": "effort", "level": cmd.get("level", "")})
            elif name == "visuals" and isinstance(cmd.get("images"), str) and isinstance(cmd.get("charts"), str) and built.visuals_switch is not None:
                note = built.visuals_switch(cmd["images"], cmd["charts"])
                if note:
                    session.tell(note)
                emit({"event": "visuals", "images": cmd["images"], "charts": cmd["charts"]})
            elif name == "persona" and isinstance(cmd.get("slug"), str) and built.persona_switch is not None:
                note = built.persona_switch(cmd["slug"])
                if note:
                    session.tell(note)
                emit({"event": "persona", "slug": cmd["slug"]})
            elif name == "knowledge" and isinstance(cmd.get("ids"), list) and built.knowledge_switch is not None:
                note = built.knowledge_switch([str(i) for i in cmd["ids"]])
                if note:
                    session.tell(note)
                emit({"event": "knowledge", "ids": list(built.project_recall.attached)})
            elif name == "council" and isinstance(cmd.get("on"), bool):
                session.set_council(cmd["on"])
                emit({"event": "council", "on": cmd["on"]})
            elif name == "intake" and cmd.get("mode") in it.MODES and session.intake is not None:
                session.intake.mode = cmd["mode"]
                emit({"event": "intake_mode", "mode": cmd["mode"]})
            elif name == "optimize" and isinstance(cmd.get("on"), bool) and session.optimizer is not None:
                session.optimizer.enabled = cmd["on"] and not args.unattended
                emit({"event": "optimize_prompt", "on": session.optimizer.enabled})
            elif name == "settings" and _valid_settings(cmd):
                changed = {}
                if "max_turns" in cmd:
                    session.set_max_turns(cmd["max_turns"])
                    changed["max_turns"] = cmd["max_turns"]
                if "end_turn_bias" in cmd:
                    session.set_end_turn_bias(float(cmd["end_turn_bias"]))
                    changed["end_turn_bias"] = float(cmd["end_turn_bias"])
                if "temperature" in cmd:
                    session.set_temperature(None if cmd["temperature"] is None else float(cmd["temperature"]))
                    changed["temperature"] = cmd["temperature"]
                if "max_tokens" in cmd:
                    session.set_max_tokens(cmd["max_tokens"])
                    changed["max_tokens"] = cmd["max_tokens"]
                if "words_per_token" in cmd:
                    session.set_words_per_token(cmd["words_per_token"])
                    changed["words_per_token"] = cmd["words_per_token"]
                if "sampling" in cmd:
                    session.set_sampling(cmd["sampling"])
                    changed["sampling"] = cmd["sampling"]
                if "fold" in cmd:
                    session.set_folding(cmd["fold"]["on"], float(cmd["fold"]["threshold"]), float(cmd["fold"]["mask"]))
                    changed["fold"] = cmd["fold"]
                if "function_levels" in cmd:
                    function_levels.configure(cmd["function_levels"])
                    changed["function_levels"] = cmd["function_levels"]
                emit({"event": "settings", **changed})
            elif name == "app" and isinstance(cmd.get("op"), str) and isinstance(cmd.get("params"), dict):
                threading.Thread(target=session.run_app_op, args=(str(cmd.get("id") or ""), cmd["op"], cmd["params"]), name="session-app", daemon=True).start()
            elif name == "command" and isinstance(cmd.get("name"), str):
                threading.Thread(target=session.run_command, args=(str(cmd.get("id") or ""), cmd["name"], str(cmd.get("args") or "")[:2000]),
                                 name="session-command", daemon=True).start()           # a command may take a model call; the others go on meanwhile
            elif name == "skill" and isinstance(cmd.get("script"), str) and isinstance(cmd.get("values"), dict):
                session.run_skill(str(cmd.get("id") or uuid.uuid4().hex[:8]),
                                  {k: cmd.get(k) for k in ("name", "display", "script", "values", "timeout", "cache_dir", "inference")})
            elif name == "mod_press":                                  # an element a mod drew was pressed or changed
                if session.mods is not None:
                    session.mods.press(str(cmd.get("key") or ""), cmd.get("value"))
            elif name == "mods":                                       # the person turned mods on or off: the host loads the ones it has now
                from tadamoo.mods.bridge import ModBridge
                path = str(cmd.get("file") or "")
                if session.mods is None and path:
                    session.mods = built.agent.mods = ModBridge.from_file(path, str(cfg.workspace), sid, emit)
                    if session.mods is not None:
                        session.mods.call_tool = lambda name, arguments: built.agent.call_tool(name, arguments)
                        session.mods.model_client = ProfiledClient(client_for("executor", here))
                        session.wire_mods_info(session.mods)
                        session.mods.session_start(interactive=not args.unattended)
                elif session.mods is not None:
                    try:
                        specs = json.loads(Path(path).read_text(encoding="utf-8")) if path else []
                    except (OSError, ValueError):
                        specs = []
                    session.mods.load(specs if isinstance(specs, list) else [])
                if session.mods is not None:
                    emit({"event": "mod_commands", "commands": session.mods.commands})
            elif name == "resume":
                session.resume()
            elif name == "ping":
                emit({"event": "pong", "busy": session.busy})
            elif name == "close":
                break
            else:
                emit({"event": "error", "code": "bad_command", "message": f"unknown command: {name!r}"})
    finally:
        stop.set()
        if session.mods is not None:
            session.mods.session_end("other")
            session.mods.close()
        session.close()
        built.close()
    emit({"event": "closed", "session": sid, "permission_denials": session.permission_denials})
    return 0


if __name__ == "__main__":
    sys.exit(main())
