"""ReAct agent loop: model call, tool-call parsing, guarded execution, loop detection and budgets.

Every tool call goes through the same gate: argument validation, pre-tool hooks, the permission
manager, an optional checkpoint, execution, secret masking, untrusted-content fencing, post-tool
hooks and an audit record. Any piece left out of the constructor is simply not applied.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from tadamoo.audit import AuditLedger
from tadamoo.local_time import local_now, local_time_line  # noqa: F401 - also imported from here
from tadamoo.checkpoints import CheckpointManager, call_paths
from tadamoo.job import evidence
from tadamoo.completion import NOTHING_ASKED, call_lines, note as final_check_note
from tadamoo.job import answer as own_answer
from tadamoo.questions import answer_label
from tadamoo.target import is_loop_message
from tadamoo.tool_list import USE as USE_TOOL, unwrap as unwrap_use_tool
from tadamoo.step_log import StepLog
from tadamoo.client import TadamooClient, TadamooError, StreamCancelled, extract_reasoning_and_content
from tadamoo.context import ContextManager, fence_untrusted, wire_messages
from tadamoo.continuation import cut_point, join_continuation
from tadamoo.gate import VerifyGate, event_data, read_result
from tadamoo.loop_guard import OutcomeGuard, Verdict
from tadamoo.repeat_guard import RepeatGuard
from tadamoo.rule_of_two import CONTENT_TOOLS, leak_question
from tadamoo import inject_screen, outward_calls, provenance, shell_egress
from tadamoo.hooks import AskPerson, HookManager
from tadamoo.output_guard import RepetitionAbort, RepetitionWatch, raised_penalty, repetition_dominated
from tadamoo.permissions import PermissionLevel, PermissionManager
from tadamoo.pipeline import Card, Pipeline, feedback
from tadamoo.sandbox import cancel_scope
from tadamoo.secrets_broker import SecretsBroker
from tadamoo.tools.registry import EffectClass, ToolArgumentError, ToolRegistry
from tadamoo.tools.repair import repair_json

TOOL_CALL_REGEX = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.DOTALL)
FUNCTION_REGEX = re.compile(r"<function=([^>\s]+)>(.*?)</function>", re.DOTALL)
PARAMETER_REGEX = re.compile(r"<parameter=([^>\s]+)>\n?(.*?)\n?</parameter>", re.DOTALL)
FINAL, MAX_TURNS, CANCELLED, BUDGET, LOOP, ERROR = "final", "max_turns", "cancelled", "budget", "loop", "error"
LENGTH = "length"          # a tool call was cut by the output limit again and again; nothing was run
EMPTY = "empty"            # the model's thinking used the whole output and no answer came, also after a second try
DEGENERATE = "degenerate"  # the model's output fell into a repetition loop, also after a second try
SUSPENDED = "suspended"   # put aside at a safe point for something more urgent; it can go on from where it stands
ASKED = "asked"       # the turn ended on a question for the person; their answer is the next message
LEAKED_PLACEHOLDER = re.compile(r"\$\{[A-Za-z_]\w*\.[\w.]+[^}\n]{0,100}\}\$")        # `${Name.member ...}$`: a template variable that was never filled
LEAKED_PLACEHOLDER_CODE = re.compile(r"(?s)```.*?```|`[^`\n]*`")                          # code in an answer may hold such text on purpose
MAX_QUESTION_LOOKS = 3     # looks, for one request, at whether a question of the agent needs the person at all (tadamoo/job/answer.py)
GAVE_UP = "gave_up"   # the failed attempts reached the limit the person set: the request ends as failed and the person is told
GAVE_UP_NOTICE = "Stopped after {attempts} failed attempts (the limit is {limit}). What was done so far is kept; look at it before trying again."
VERIFY_FAILED = "verify_failed"   # the project's checks still failed after the fixes allowed, or could not be run
MAX_CALLS_PER_MESSAGE = 16     # tool calls run from one model message; the rest are answered "not run"
# the first words of a message that tells the agent its last answer was wrong (Italian and English)
CORRECTION = re.compile(r"^\W*(no\b|non è (?:così|quello|giusto|corretto)|non \w+ (?:quello|giusto)|sbagliat|errat|hai sbagliato|non funziona|that'?s (?:not|wrong)|wrong\b|incorrect|not what i)", re.IGNORECASE)
MAX_COMPLETION_ROUNDS = 1      # times the final check may send the model back with no new work between; after new work it may again, and what it still finds at the end is told to the person
MAX_SAME_FINDING = 2           # times in a row the final check may find the same thing after new work before the person is told instead
OBJECTIVE_MAX = 10             # outcomes kept for a request, with those of what the person added while the agent worked
OBJECTIVE_WAIT_S = 15.0        # how long the end of a request waits for its objective when that is still being written
ASKED_CHARS, ASKED_KEPT = 600, 6   # the person's messages the mission card carries: how much of each, and how many
WINDOW_ASK_S = 30.0            # how often the context budget is asked for again while a request runs (the route of a call may change)
MAX_STOP_DENIALS = 2           # times a stop hook may send the model back to work, per request
BUDGET_WARN_AT = 0.9           # the share of a budget used at which the model is told it is nearly spent
BUDGET_WARNING = ("[harness] The budget for this answer is nearly used up. Save now the result that was asked for, even if it is not complete, finish "
                  "what matters most, and let your last message say what is done and what is not.")
TOOL_TIME_NOTE_S = 10.0        # a call that took at least this long says so in its result, because the model has no sense of time
CODE_MASKED_NOTE = ("[harness] The code kept whole in this session passed its share of the room, so the oldest code results were replaced by a note with the "
                    "path of the saved full text ({paths}). Read them again with read_file when you need their lines.")
GRACE_NOTE = ("[harness] The budget for this answer is used up. Do not call any tool. Write your final report now: what is done, what is "
              "not done, and what the next step is.")
TODO_NOTE = ("[harness] Your checklist still has items not marked as done:\n{items}\nDo not do again what is done: mark it with todo_write. Drop the items that no "
             "longer apply. If you stopped to ask the person something, or an item cannot be done, leave it open and say so in your answer. Finish only what is "
             "really left; then answer again.")
UNREACHABLE_WAIT_FIRST = 2.0   # seconds before the first new try when the server cannot be reached; it doubles up to the cap
UNREACHABLE_WAIT_MAX = 60.0
ENGINE_FAULT = re.compile(r"layer \d+ never rang|illegal memory access|engine (?:stopped|reported)", re.IGNORECASE)
ENGINE_FAULT_TRIES = 3         # times a request is asked again after the engine failed under it; the server starts the engine again meanwhile
ENGINE_FAULT_WAIT_FIRST = 15.0 # seconds before the first new try; it doubles up to UNREACHABLE_WAIT_MAX
MAX_CONTINUATIONS = 2          # times a reply cut by the output limit is asked to go on, per request
CONTINUE_NOTE = ("[harness] Your reply was cut by the output limit. Continue exactly where you stopped: do not repeat what is already "
                 "written, and do not start over.")
SHORT_ANSWER_NOTE = ("[harness] Your last reply had no answer: the thinking used up the whole output. Think very briefly now and write "
                     "the answer itself, in a few sentences.")
EMPTY_NOTICE = ("The model produced no answer: its thinking used up the whole output, also on a second try with less thinking. "
                "Ask again, more narrowly, or lower the thinking level.")
DEGENERATE_NOTICE = "The model's output fell into a repetition loop, also on a second try with a higher repetition penalty; it was stopped."
LENGTH_NOTICE = ("A tool call was cut by the output limit, also without a limit of ours, so it was not run. "
                 "Ask for smaller steps, or declare the provider's maximum output in its form.")
LOWER_EFFORT = {"max": "low", "xhigh": "low", "high": "low", "medium": "low", "low": "none", "minimal": "none", "none": "none", "": "low"}      # thinking level for the second try, by the session's level
_call_note = threading.local()    # the person's sentence for the call this thread is running


def current_explanation() -> str:
    """The sentence the model gave the person for the tool call now running in this thread (empty if none): for the questions that call asks."""
    return getattr(_call_note, "text", "")


@dataclass
class ToolExecutionResult:
    tool_name: str
    arguments: Dict[str, Any]
    output: Any
    is_error: bool = False
    call_id: str = ""
    decision: str = ""      # "executed", "denied", "blocked", "invalid", "loop" or "skipped"
    description: str = ""   # the model's own sentence for the person; display text only
    repaired: bool = False  # the call's name, JSON or value types were mended before it ran (tadamoo/tools/repair.py)
    written: Any = None     # the arguments as the model wrote them, before the value types were mended
    feedback: str = ""      # what the post-tool hooks said about the call, for the model


@dataclass
class AgentTurn:
    turn_index: int
    user_input: str
    reasoning: str
    assistant_content: str
    tool_calls: List[ToolExecutionResult] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    seconds: float = 0.0
    finish_reason: str = ""
    cut: bool = False         # the output limit ended this reply (it was asked to go on, or delivered as it is)
    continues: bool = False   # this reply goes on from the end of the one before it
    raw_content: str = ""     # the text as written, for joining a reply that went on


@dataclass
class ParsedCall:
    call_id: str
    name: str
    arguments: Any
    error: str = ""         # set when the call could not be read at all
    repaired: bool = False  # its name or its JSON was mended (tadamoo/tools/repair.py)


def answer_text(turns: List[AgentTurn]) -> str:
    """The text of the last answer: the last turn that has text and no tool call, with the turns it goes on from put before it."""
    for i in range(len(turns) - 1, -1, -1):
        if not turns[i].tool_calls and turns[i].assistant_content:
            pieces = [turns[i]]
            while pieces[0].continues and i > 0 and not turns[i - 1].tool_calls:
                i -= 1
                pieces.insert(0, turns[i])
            if len(pieces) == 1:
                return pieces[0].assistant_content
            text = pieces[0].raw_content or pieces[0].assistant_content
            for piece in pieces[1:]:
                text = join_continuation(text, piece.raw_content or piece.assistant_content)
            return text.strip()
    return ""


class LoopDetector:
    """Detects cycles and infinite loops in tool execution: the same call again and again, and the same error from the same tool."""

    def __init__(self, max_consecutive_repeats: int = 2) -> None:
        self.max_repeats = max_consecutive_repeats
        self.history: List[str] = []
        self._last_error: Optional[str] = None
        self.error_repeats = 0                    # how many calls in a row ended with this same error

    def progress(self) -> None:
        """Something in the workspace changed: the same call again is no longer the same situation, and the failures counted so far are history."""
        self.history.clear()
        self._last_error, self.error_repeats = None, 0

    def check_and_record(self, tool_name: str, args: Any) -> bool:
        """Returns True if a forbidden loop is detected."""
        canonical = json.dumps({"tool": tool_name, "args": args}, sort_keys=True, default=str)
        self.history.append(hashlib.sha256(canonical.encode("utf-8")).hexdigest())
        if len(self.history) > self.max_repeats:
            return len(set(self.history[-self.max_repeats - 1:])) == 1
        return False

    def record_result(self, tool_name: str, is_error: bool, message: str) -> int:
        """Notes how a call ended; returns how many calls in a row have failed with this tool and this message (0 if it did not fail)."""
        if not is_error:
            self._last_error, self.error_repeats = None, 0
            return 0
        key = hashlib.sha256(f"{tool_name}\x00{message}".encode("utf-8", "replace")).hexdigest()
        self.error_repeats = self.error_repeats + 1 if key == self._last_error else 1
        self._last_error = key
        return self.error_repeats


def _fence_untrusted(name: str, text: str) -> str:
    return fence_untrusted(name, text)


@dataclass
class _Completion:
    """What one call for the model's reply came to, with the usage of every attempt it took."""
    message: Dict[str, Any] = field(default_factory=dict)
    finish: str = ""
    ceiling: Optional[int] = None       # the most the reply could write, when it was set
    degenerate: bool = False            # the output was a repetition loop, also on the second try
    cut_call: bool = False              # the output limit ended a tool call inside its arguments, also after the retries
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0

    def add_usage(self, usage: Dict[str, Any]) -> None:
        self.prompt_tokens += int(usage.get("prompt_tokens") or 0)
        self.completion_tokens += int(usage.get("completion_tokens") or 0)
        self.cached_tokens += int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)


class AgentLoop:
    def __init__(
        self,
        client: TadamooClient,
        tool_registry: ToolRegistry,
        max_turns: int = 15,
        system_prompt: str = "You are a helpful coding assistant equipped with tools.",
        on_turn_end: Optional[Callable[[AgentTurn], None]] = None,
        permissions: Optional[PermissionManager] = None,
        hooks: Optional[HookManager] = None,
        audit: Optional[AuditLedger] = None,
        checkpoints: Optional[CheckpointManager] = None,
        secrets: Optional[SecretsBroker] = None,
        output_filter: Optional[Callable[[str, str], str]] = None,
        max_total_tokens: Optional[int] = None,
        max_seconds: Optional[float] = None,
        cancel: Optional[threading.Event] = None,
        max_loop_strikes: int = 2,
        max_failed_attempts: int = 0,
        context: Optional[ContextManager] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
        sampling: Optional[Dict[str, Any]] = None,
        words_per_token: int = 0,
        on_delta: Optional[Callable[[str, str], None]] = None,
        before_inference: Optional[Callable[[], Optional[str]]] = None,
        batch_interrupt: Optional[Callable[[], str]] = None,
        pipeline: Optional[Pipeline] = None,
        clock: Optional[Callable[[], datetime]] = None,
        max_tokens: Optional[int] = None,
        gate: Optional[VerifyGate] = None,
        changes: Optional[Callable[[], int]] = None,
        budget_grace: bool = True,
        subagent: bool = False,
        role: Optional[Any] = None,
    ) -> None:
        self.client = client
        self.tools = tool_registry
        self.max_turns = max_turns
        self.system_prompt = system_prompt
        self.on_turn_end = on_turn_end
        self.permissions = permissions
        self.hooks = hooks
        self.mods = None                          # the mods of the conversation (tadamoo/mods/bridge.py), set by the session that has any
        self.audit = audit
        self.checkpoints = checkpoints
        self.secrets = secrets
        self.output_filter = output_filter
        self.max_total_tokens = max_total_tokens
        self.max_seconds = max_seconds
        self.cancel = cancel or threading.Event()
        self.max_loop_strikes = max_loop_strikes
        self.max_failed_attempts = max_failed_attempts       # failed calls and failed checks one request may use up; 0 is no limit
        self._failed_attempts = 0
        self._run_started = time.monotonic()
        self._reached = False                               # the server has answered at least once: a lost connection after that is waited out
        self.context = context
        self._step_log = StepLog.from_environment()              # experiment: a record of every model call (tadamoo/step_log.py), off unless the environment names a folder
        self.on_event = on_event
        self.on_delta = on_delta                  # the model's text as it is written ("content" or "reasoning"), when set
        self.before_inference = before_inference  # looked at before every model call; it may add messages or ask to be put aside
        self.watch_options: Dict[str, Any] = {}   # RepetitionWatch's own numbers (the person's settings); empty: its defaults
        self.empty_retry = True                   # an answer left empty by the thinking is asked for again once, at a lower thinking level (the person's switch)
        self.empty_defer: Optional[Callable[[], bool]] = None     # asked first: True when the session will write the text in parts, which comes before a lower level
        self.empty_deferred = False               # the latest run ended empty and left the second try to the session
        self.completion: Optional[Callable[..., str]] = None      # "work until done": what the final check found (a part missing, a named thing replaced), or "" (tadamoo/completion.py)
        self.on_final_check: Optional[Callable[[str], None]] = None      # told what the plain look at the sources added to the final check
        self.work_on: Optional[Callable[[], bool]] = None         # whether "work until done" is on now
        self.objective: Optional[Callable[[str], List[str]]] = None      # "work until done": the outcomes a request asks for, written when it starts and read again at its end
        self.answerer: Optional[Callable[..., Dict[str, Dict[str, Any]]]] = None      # "work until done": which of the agent's questions need not go to the person (tadamoo/job/answer.py)
        self._own_card = False                    # the question being put is the harness's own card, never the agent's
        self._objective_writer: Optional[threading.Thread] = None
        self.refresh_window: Optional[Callable[[], None]] = None      # asks the server for the context again and sets the budget by it (tadamoo/stack.py)
        self._window_asked = 0.0
        self.lessons_for: Optional[Callable[[str], str]] = None               # the lessons of earlier work that bear on a request, as a note, or "" (tadamoo/lessons.py)
        self.lessons_for_tool: Optional[Callable[[str, str], str]] = None      # the lessons about one tool that has just failed, as a note, or "" (tadamoo/lessons.py)
        self.learn: Optional[Callable[[Dict[str, Any], List[Dict[str, Any]]], None]] = None   # told how a request went and what it taught, when its run ends
        self._recorder: Any = None
        self.lesson_uses: Any = None              # counts whether the lessons that were shown helped (tadamoo/lesson_uses.py)
        self.capture: Any = None                  # keeps the calls of each request for the learned capabilities (tadamoo/learned/capture.py)
        self._tracer: Any = None
        self._answered = False                   # the last run ended on an answer: a message that follows may correct it
        self.course: Any = None                   # the watch on the course of a request (tadamoo/course.py): notes to the agent, then a card to the person
        self.mission: Dict[str, Any] = {}         # the request in hand and what the harness knows of it, for self_status
        self.asked: List[str] = []                # the person's messages of this conversation, in their words: what the mission card is made of
        self._order = ""                          # the words of the schedule or the plan whose order is the request in hand; "" when it is the person's
        self._request_said: List[str] = []        # the person's request in hand and what they added to it while the agent worked, in their words
        self._not_checked: set = set()            # the lasting reasons for no final check already told in this conversation
        self._earlier_request = ""                # the request before the one in hand: a short follow-up ("write the answer") is read with it
        self.read_hint: Optional[Callable[[str, Dict[str, Any]], str]] = None   # (tool, arguments) -> a note for the result of a file read, e.g. that the file is in a knowledge archive (tadamoo/rag/nudge.py)
        self.state_note: Optional[Callable[[], str]] = None      # the note about settings that changed, put before a request (tadamoo/capstate.py)
        self.incoming = ""                                        # the person's latest message as it came, with the control lines the page added to it
        self.batch_interrupt = batch_interrupt    # looked at before each call of a message's batch: a reason to leave the rest of the batch unrun, or ""
        self.pipeline = pipeline                  # checks the final answer against the request's card (tadamoo/pipeline.py)
        self.clock = clock                        # when set: each request is preceded by the local time, and each message carries its time (`ts`)
        self._card: Optional[Card] = None
        self._retried = False
        self.sampling = dict(sampling or {})      # temperature, seed, top_p...; what is not set is the model file's own
        # keeps a file for the person: (name, bytes) -> the card of the saved file, or None where files are not kept (set by the stack)
        self.offer_file: Optional[Callable[[str, bytes], Optional[Dict[str, Any]]]] = None
        self.words_per_token = int(words_per_token or 0)    # the words a token makes in the conversation's language, in percent; 0: the general one
        self.max_tokens = max_tokens              # the most one reply may write; None: the server's own limit
        self.gate = gate                          # the project's own checks, run before a turn ends after edits (tadamoo/gate.py)
        self.changes = changes                    # how many file changes have been recorded: a change is progress, and what the gate looks at
        self.budget_grace = budget_grace          # a budget that runs out first warns, then allows one last report with no tools
        self.role = role                          # what the conversation is for (tadamoo/roles.py): refuses the calls outside it, adds its note to each request
        self.subagent = subagent                  # a subagent has no gate, stop hook or last report of its own: its parent's turn has them
        self._edits_seen = changes() if changes else 0
        self.loop_detector = LoopDetector()
        self.outcome_guard = OutcomeGuard()       # loops seen in what calls bring back, not only in what they ask (tadamoo/loop_guard.py)
        self.repeat_guard = RepeatGuard()         # a web read made twice in one request is not made again (tadamoo/repeat_guard.py)
        self.messages: List[Dict[str, Any]] = [self._system_message()]
        self.turns: List[AgentTurn] = []
        self.stop_reason = ""
        self.error = ""
        self.error_status: Optional[int] = None       # the HTTP status of a failed model call (0: unreachable)
        self.total_tokens = 0
        self._started = False
        self._loop_strikes = 0
        self.last_user_text = ""                      # the words of the person's latest message
        self.untrusted_since_user = False             # content from outside came in after that message
        self.cross_commands: Tuple[str, ...] = ()     # the conversations whose messages may give orders here (tadamoo/provenance.py)
        self.screen: Optional[Callable[[str, str], Optional[str]]] = None      # a second reader of untrusted text (tadamoo/inject_screen.py): a notice or None
        self.outgoing: Optional[Callable[[List[Dict[str, Any]]], List[Dict[str, Any]]]] = None   # what is sent, made from what is kept (archive passages withdrawn on a route outside this PC)
        self.on_compaction: Optional[Callable[[], None]] = None             # told when the conversation was compacted
        self._end_turn = False
        self.length_stops = 0                         # replies the output limit ended, in the latest run
        self.cut = False                              # the answer delivered by the latest run was ended by the output limit
        self._restart_request()

    def _restart_request(self) -> None:
        """What a person's request is allowed once is allowed again."""
        self._continuations = 0
        self._empty_retried = False
        self.empty_deferred = False
        self._loop_retried = False
        self._ceiling = self.max_tokens               # raised for the rest of a request by a tool call that was cut
        self._effort_once = ""                        # thinking level for the next model call only
        self._continuing = False                      # the next reply goes on from a cut one
        self._invalid_strike = False
        self._stop_denials = 0                        # times a stop hook sent the model back to work
        self._todo_left: Optional[int] = None
        self._completion_closed = False           # the final check has had its last look at this request
        self._request_tools = 0                   # tool calls this request has made
        self._request_first_turn = len(getattr(self, "turns", []))      # the turns of this request start here
        self._completion_rounds = 0
        self._check_calls, self._check_changes = 0, 0     # the calls that had run and the file changes recorded when the final check last sent the agent back
        self._last_finding, self._same_finding = "", 0    # what it found then, and how many times in a row it found the same after new work
        self._loop_step = False                   # the request in hand is a message of the Target Loop, whose own judge checks it
        self._question_looks = 0                  # looks at the agent's questions made for this request
        self._leak_sent_back = False              # an answer that held a placeholder was sent back once in this request
        self._settled: set = set()                # the questions settled without the person in this request: asked again, they go to the person
        self._hinted: set = set()                 # failures a lesson was already shown for in this request
        asker = getattr(getattr(self, "tools", None), "limit_ask", None)
        if asker is not None:
            asker.left_waiting = False            # a request left for a tool that is being developed (tadamoo/selflimits.py): said per request
        if self.gate is not None:
            self.gate.restart()

    def fork(self) -> "AgentLoop":
        """Another conversation with the same tools, permissions, audit and model but its own messages: for a request that has
        nothing to do with this one."""
        return AgentLoop(
            client=self.client, tool_registry=self.tools, max_turns=self.max_turns, system_prompt=self.system_prompt,
            on_turn_end=self.on_turn_end, permissions=self.permissions, hooks=self.hooks, audit=self.audit, checkpoints=self.checkpoints,
            secrets=self.secrets, output_filter=self.output_filter, max_total_tokens=self.max_total_tokens, max_seconds=self.max_seconds,
            cancel=threading.Event(), max_loop_strikes=self.max_loop_strikes, max_failed_attempts=self.max_failed_attempts, context=self.context, on_event=self.on_event,
            sampling=self.sampling, on_delta=self.on_delta, pipeline=self.pipeline, clock=self.clock, max_tokens=self.max_tokens,
            gate=self.gate.clone() if self.gate is not None else None, changes=self.changes, budget_grace=self.budget_grace,
            role=self.role)._with_senders(self.cross_commands)

    def _with_senders(self, senders: Tuple[str, ...]) -> "AgentLoop":
        self.cross_commands = senders
        return self

    def append(self, message: Dict[str, Any]) -> None:
        """Puts a message at the end of the conversation; with a clock it carries the time it was made, which never goes to the server."""
        if self.clock is not None and "ts" not in message:
            message["ts"] = self.clock().timestamp()
        self.messages.append(message)

    def add_user_message(self, text: str, origin: str = "user", steer: bool = False, shown: Optional[str] = None) -> None:
        """Puts a message at the end of the conversation. From the person it is also what their next confirmation may quote and
        the request the answer is checked against (a steering message adds to the constraints already found); a note from the
        planner is neither: nothing in it can stand for the person's words. With a clock, the local time goes in first, as a note of
        the harness's: it is the one thing in the conversation that changes with every request, so it comes after everything that is kept."""
        if self.clock is not None:
            self.append({"role": "user", "content": local_time_line(self.clock()), "note": True})
        if origin == "user":
            self.incoming = text
        state = self.state_note() if self.state_note is not None else ""
        if state:
            self.append({"role": "user", "content": state, "note": True})
        if origin != "user":
            self._add_outside_message(text, origin)
            if not steer and provenance.family(origin) in provenance.ORDERS:
                self._begin_order(text)
            return
        self.loop_detector = LoopDetector()                              # a request of the person starts the count again: asking for the same thing twice is not a loop
        self.outcome_guard.restart()
        self._restart_request()
        self._loop_step = not steer and is_loop_message(text)
        self.repeat_guard.restart(len(self.turns))
        rewrite = getattr(self.context, "rewrite", None)
        words = shown if shown is not None else text                     # `shown`: the person's own words, when `text` also holds their files
        self.append({"role": "user", "content": rewrite(text) if rewrite and not steer and shown is None else text})
        if not steer and (self.learn is not None or self.capture is not None) and self._answered and self.last_user_text and CORRECTION.search(words[:140]):
            self._note_correction(words)
        self.last_user_text, self.untrusted_since_user = words, False
        self._order = ""
        self._request_said = self._request_said + [words] if steer and self._request_said else [words]
        self.asked = (self.asked + [words[:ASKED_CHARS]])[-ASKED_KEPT:]
        if not steer:
            self._earlier_request = str((self.mission or {}).get("request") or "")
            self.mission = {"request": words[:300], "completion_rounds": 0}
            self._begin_learning(words)
            if self.course is not None:
                self.course.restart()
        self._write_objective(words, steer)
        if self.pipeline:
            card = self.pipeline.card(words)
            if steer and self._card is not None:
                have = {(c.kind, str(c.value)) for c in self._card.constraints}
                card.constraints = self._card.constraints + [c for c in card.constraints if (c.kind, str(c.value)) not in have]
            self._card, self._retried = card, False

    def _begin_order(self, text: str) -> None:
        """What a schedule or a plan of the person's orders is a request of its own: it starts with nothing used up, and its end is checked against
        its own words. They are kept apart from the person's (`last_user_text` stays empty): they authorise nothing."""
        self.loop_detector = LoopDetector()
        self.outcome_guard.restart()
        self._restart_request()
        self.repeat_guard.restart(len(self.turns))
        self._order, self._earlier_request, self._card, self._request_said = text, "", None, []
        self.mission = {"request": text[:300], "completion_rounds": 0}
        if self.course is not None:
            self.course.restart()
        self._write_objective(text, False)

    def _write_objective(self, words: str, steer: bool) -> None:
        """Has the outcomes the request asks for written down beside the work, so the model does not wait for them; what the person adds while
        the agent works adds its outcomes to those already there. They are kept with the mission and read when the agent says it is done."""
        if self.objective is None or self.subagent or self._loop_step:        # a message of the Target Loop has the loop's own criteria
            return
        mission, write, earlier = self.mission, self.objective, self._objective_writer
        asked_nothing = steer and bool(mission.pop("nothing_asked", False))      # "thanks", then a request: there is something to check now
        if steer:
            mission["added"] = True
        before = self._asked_before(words) if not self._order else []
        asked = (f"{words}" + (f"\n(the person's messages before this one, oldest first: {' | '.join(' '.join(t.split())[:300] for t in before)})" if before else "")) if not steer else f"{words}\n(added while the agent works on this earlier request, shown only so that the message above can be understood: {str(mission.get('request') or '')[:300]})"

        def work() -> None:
            try:
                found = write(asked)
            except Exception:
                found = []
            if steer and earlier is not None:
                earlier.join(OBJECTIVE_WAIT_S)                    # the outcomes of the request come before those of what was added to it
            if found is NOTHING_ASKED and (asked_nothing if steer else not mission.get("added")) and self.mission is mission:
                mission["nothing_asked"] = True                   # thanks, a greeting: the answer is not checked against a request that asks for nothing
            if found and self.mission is mission:
                kept = list(mission.get("objective") or []) if steer else []
                mission["objective"] = (kept + [o for o in found if o not in kept])[:OBJECTIVE_MAX]
                self._emit({"type": "objective", "outcomes": list(mission["objective"])})
        self._objective_writer = threading.Thread(target=work, name="objective", daemon=True)
        self._objective_writer.start()

    def _objective(self) -> List[str]:
        """The outcomes written for the request in hand; waits a little for the writer when the work ended before it did."""
        writer = self._objective_writer
        if writer is not None and writer.is_alive():
            writer.join(OBJECTIVE_WAIT_S)
        return list((self.mission or {}).get("objective") or [])

    def _lesson_for_failure(self, name: str, text: str, is_error: bool) -> str:
        """When a call failed, the lessons of earlier work about the same failure, once per failure and request: they come with the result that needs them."""
        if self.lessons_for is None or self.subagent or self.cancel.is_set():
            return ""
        from tadamoo.course import failure_of
        what = failure_of({"name": name, "status": "failed" if is_error else "completed", "output": text})
        if what is None or (name, what) in self._hinted:
            return ""
        try:
            block = (self.lessons_for_tool(name, f"{what} {text[:300]}") if self.lessons_for_tool is not None else self.lessons_for(f"{name} {what} {text[:160]}"))
        except Exception:
            return ""
        if block:
            self._hinted.add((name, what))
            return chr(10) + block
        return ""

    def _course_step(self, step: int) -> bool:
        """Before a model call: what the watch of the course wants done. A note goes to the agent; a card goes to the person, and True comes back when the
        turn must end there to wait for their answer."""
        try:
            action = self.course.check(self, step)
        except Exception:
            self._audit("course_error", {"traceback": traceback.format_exc()[-4000:]})
            return False
        if action is None:
            return False
        self._audit("course_check", {"kind": action.kind, "stage": action.stage, "problem": action.problem[:200]})
        auto = self.permissions is not None and self.permissions.level == PermissionLevel.AUTO
        if action.stage == "card" and auto:                   # at the Auto level the person is not asked: the agent changes course by itself
            first = action.card()["questions"][0]["options"][0]
            self._emit({"type": "course_check", "kind": action.kind, "stage": "note", "problem": action.problem[:200]})
            self.append({"role": "user", "content": f"[harness] Course check: {action.problem[:200]}. {first['description']}", "note": True})
            return False
        if action.stage == "card":
            ask = self.tools.get("ask_user")
            if ask is not None:
                self._emit({"type": "course_check", "kind": action.kind, "stage": "card", "problem": action.problem[:200]})
                self._own_card = True
                try:
                    said = ask.handler(**action.card())
                finally:
                    self._own_card = False
                if self._end_turn:
                    self._end_turn, self.stop_reason = False, ASKED
                    return True
                self.append({"role": "user", "content": "[harness] Course check: " + str(said), "note": True})
                return False
        self._emit({"type": "course_check", "kind": action.kind, "stage": "note", "problem": action.problem[:200]})
        self.append({"role": "user", "content": action.note, "note": True})
        return False

    def _note_correction(self, words: str) -> None:
        """The person's message tells the last answer was wrong: that is kept as an outcome of its own, with their words (masked) for the lessons view."""
        mask = self.secrets.mask_secrets if self.secrets is not None else (lambda t: t)
        if self.capture is not None:
            try:
                self.capture.corrected()
            except Exception:
                pass
        if self.learn is None:
            return
        try:
            self.learn({"result": "corrected", "corrected_by_person": True, "request": mask(self.last_user_text)[:200], "correction": mask(words)[:200], "steps": 0}, [])
        except Exception:
            pass

    def _asked_before(self, now: str) -> List[str]:
        """The person's messages before the one in hand, as far back as the card reaches; after a restart, those still in the conversation."""
        from tadamoo.compaction import real_user
        kept = [str(m.get("content") or "")[:ASKED_CHARS] for m in self.messages if real_user(m) and str(m.get("content") or "").strip()] if len(self.asked) < ASKED_KEPT else []
        every = [t for t in kept if t not in self.asked] + self.asked
        return [t for t in every if t.strip() and t != now[:ASKED_CHARS]][-(ASKED_KEPT - 1):]

    def _mission_note(self) -> str:
        """What must survive a fold, written by code: the request, the checklist items still open, the files written or edited so far."""
        todo = getattr(self.tools, "todo", None)
        open_items = todo.render(open_only=True) if todo is not None and todo.open_items() else ""
        paths: List[str] = []
        for t in self.turns:
            for c in t.tool_calls:
                path = (c.arguments or {}).get("path") if isinstance(c.arguments, dict) else None
                if c.tool_name in ("write_file", "edit_file", "docx_edit", "docx_create", "xlsx_edit", "xlsx_create", "pptx_edit", "pptx_create", "pdf_edit", "write_output_file", "publish_output_file") and not c.is_error and isinstance(path, str) and path not in paths:
                    paths.append(path)
        now = self.last_user_text or str(self.mission.get("request") or "")
        lines = ["[harness] Mission card, kept across folds. Request: " + now[:ASKED_CHARS]]
        before = self._asked_before(now)
        if before:
            lines.append("What the person asked before that, oldest first (the latest message says what to do now; these say what the work is, and what they ask that is not done yet is still to do):"
                         + chr(10) + chr(10).join(f"- {' '.join(t.split())}" for t in before))
        if self.mission.get("objective"):
            lines.append("What the request asks to be reached:" + chr(10) + chr(10).join(f"- {o}" for o in self.mission["objective"]))
        if open_items:
            lines.append("Open items:" + chr(10) + open_items)
        if paths:
            lines.append("Files written, edited or delivered so far: " + ", ".join(paths[-12:]))
        commands = [" ".join(str((c.arguments or {}).get("command") or "").split())[:100] for t in self.turns for c in t.tool_calls
                    if c.tool_name == "shell_command" and not c.is_error and isinstance(c.arguments, dict) and (c.arguments or {}).get("command")]
        if commands:
            lines.append("Commands run so far (the last " + str(min(6, len(commands))) + "; they may have made files or downloads): " + " | ".join(commands[-6:]))
        return chr(10).join(lines)

    def _begin_learning(self, request: str) -> None:
        """A request of the person starts: what earlier work taught about it is added after it, and what happens is recorded to teach the next one."""
        if self.subagent:
            return
        if self.capture is not None:
            try:
                self._tracer = self.capture.begin(request)
            except Exception:
                self._tracer = None
        if self.lessons_for is not None:
            if self.lesson_uses is not None:
                self.lesson_uses.begin()
            try:
                block = self.lessons_for(request)
            except Exception:
                block = ""
            if block:
                self.append({"role": "user", "content": block, "note": True})
                self.mission["lessons"] = block.count(chr(10))
        if self.learn is not None:
            from tadamoo.lessons import Recorder
            self._recorder = Recorder(mask=self.secrets.mask_secrets if self.secrets is not None else None)
            self._learn_from = request
            self._learn_started = time.monotonic()

    def _end_learning(self) -> None:
        from tadamoo.lessons import result_for
        tracer, self._tracer = self._tracer, None
        if tracer is not None:
            try:
                self.capture.end(tracer, result_for(self.stop_reason, cancelled_by_person=self.cancel.is_set()), tokens=self.total_tokens)
            except Exception:
                pass
        recorder, self._recorder = self._recorder, None
        if recorder is None or self.learn is None:
            return
        try:
            record, candidates = recorder.finish(result_for(self.stop_reason, cancelled_by_person=self.cancel.is_set()), self._learn_from, steps=len(self.turns),
                                                 tokens=self.total_tokens, seconds=round(time.monotonic() - self._learn_started, 1), loop_strikes=self._loop_strikes)
            self.learn({**record, "troubles": recorder.troubles()}, candidates)
        except Exception:
            pass                                              # learning never gets in the way of the answer

    def taint(self, source: str, private: bool = False) -> None:
        """Content from outside the person's control came into the conversation (`private`: it is also the person's own data): the Rule of Two
        counts it, and nothing the person said earlier stands for what follows."""
        self.untrusted_since_user = True
        if self.permissions:
            self.permissions.note_untrusted_input(source)
            if private:
                self.permissions.note_private_data(source)

    def _add_outside_message(self, text: str, origin: str) -> None:
        """A message that is not the person's: nothing in it stands for the person's words. An order of a schedule or a plan the person set
        up is put in as it is; the text of another conversation is data (fenced, and an instruction found in it makes the permission manager
        ask) unless that conversation may give orders; a note of the harness's own is tainted, as text made from an event."""
        self.last_user_text = ""
        kind = provenance.family(origin)
        if kind in provenance.ORDERS:
            self.append({"role": "user", "content": f"[{origin}] {text}"})
            return
        if kind == "agent":
            self.taint(origin)                                                 # the Rule of Two counts it even when it may give orders
            if not provenance.may_command(origin, self.cross_commands):
                if self.permissions and inject_screen.detect(text, strict=True):
                    self.permissions.note_instructions(origin)
                text = _fence_untrusted(origin, text)
            self.append({"role": "user", "content": f"[message from another conversation: {origin}]\n{text}"})
            return
        self.append({"role": "user", "content": text})
        self.taint(f"{origin} note")                                           # text made from an event is no one's instruction

    def request_end_turn(self) -> None:
        """For a tool: end this run when the tools of the current model turn are done (a question was put to the person)."""
        self._end_turn = True

    def _count_attempt(self, event: Dict[str, Any]) -> None:
        """A failed tool call, a command that ended with an error code, or a failed check of the project is one failed attempt."""
        from tadamoo.course import failure_of
        if event.get("type") == "tool_end" and not event.get("gate"):
            self._request_tools += 1
            if failure_of(event) is not None:
                self._failed_attempts += 1
        elif event.get("type") == "gate" and event.get("decision") == "retry":
            self._failed_attempts += 1

    def _emit(self, event: Dict[str, Any]) -> None:
        """Tells an observer what is happening (assistant text, tool start and end); it can never affect the run."""
        if self._recorder is not None:
            self._recorder.observe(event)
        if self.lesson_uses is not None:
            self.lesson_uses.observe(event)
        if self._tracer is not None:
            self._tracer.observe(event)
        if self.course is not None:
            self.course.observe(event)
        self._count_attempt(event)
        if self.on_event:
            try:
                self.on_event(event)
            except Exception:
                pass

    def _system_message(self) -> Dict[str, Any]:
        return {"role": "system", "content": self.system_prompt, "pinned": True, "pin_category": "system_core"}

    # -- parsing ---------------------------------------------------------------------------------

    def _decode_parameters(self, name: str, body: str) -> Dict[str, Any]:
        tool = self.tools.get(name)
        props = (tool.parameters.get("properties") if tool else None) or {}
        args: Dict[str, Any] = {}
        for key, raw in PARAMETER_REGEX.findall(body):
            if (props.get(key) or {}).get("type") == "string":
                args[key] = raw
            else:
                try:
                    args[key] = json.loads(raw)
                except json.JSONDecodeError:
                    args[key] = raw
        return args

    def _read_arguments(self, name: str, raw: str, repair: bool) -> "tuple[Any, str, bool]":
        """(arguments, error, repaired) for arguments written as JSON text. Text that is not valid is mended when the mending is not in doubt
        (tadamoo/tools/repair.py); a string that holds the JSON of an object is read as that object."""
        try:
            value: Any = json.loads(raw or "{}")
            fixed = False
        except json.JSONDecodeError as exc:
            value = repair_json(raw) if repair else None
            if not isinstance(value, dict):
                return raw, (f"The arguments of '{name}' are not valid JSON ({exc.msg} at position {exc.pos}). "
                             "Call the tool again with a valid JSON object."), False
            fixed = True
        if isinstance(value, str):
            try:
                inner = json.loads(value)
            except ValueError:
                inner = None
            if isinstance(inner, dict):
                value, fixed = inner, True
        return value, "", fixed

    def _fix_name(self, name: str) -> "tuple[str, bool]":
        """The registered tool a written name stands for, when it is not in doubt; else the name as it was."""
        if not isinstance(name, str) or self.tools.get(name) is not None:
            return name, False
        found, _ = self.tools.resolve(name)
        return (found, True) if found else (name, False)

    def parse_calls(self, message: Dict[str, Any], content: str, repair: bool = True) -> List[ParsedCall]:
        """Tool calls of one assistant message, a `use_tool` call read as a call of the tool it names (tadamoo/tool_list.py): from here on it is
        that tool's call, with its own permission, record and result."""
        calls = self._parse_calls(message, content, repair)
        for call in calls:
            if call.name == USE_TOOL and not call.error:
                name, args, error = unwrap_use_tool(call.arguments)
                if not error and self.tools.get(name) is None:
                    found, near = self.tools.resolve(name) if repair else ("", [])
                    name, error = (found, "") if found else (name, f"There is no tool '{name}'." + (f" Did you mean {', '.join(near)}?" if near else "") + " The list of your tools names them.")
                if error:
                    call.error = error
                else:
                    call.name, call.arguments = name, args
        return calls

    def _parse_calls(self, message: Dict[str, Any], content: str, repair: bool = True) -> List[ParsedCall]:
        """Tool calls of one assistant message: the structured field if present, else tags in `content`.

        `content` is the visible text without reasoning, so a call quoted inside <think> never runs. A name or arguments that can be mended
        without a guess are (the call is marked `repaired`); with `repair` off nothing is."""
        calls: List[ParsedCall] = []
        for tc in message.get("tool_calls") or []:
            fn = tc.get("function") or {}
            name, renamed = self._fix_name(fn.get("name") or "") if repair else (fn.get("name") or "", False)
            raw_args = fn.get("arguments", "{}")
            call_id = tc.get("id") or f"call_{uuid.uuid4().hex[:12]}"
            if isinstance(raw_args, str):
                args, error, fixed = self._read_arguments(name, raw_args, repair)
                if error:
                    calls.append(ParsedCall(call_id, name, args, error))
                    continue
            else:
                args, fixed = raw_args, False
            calls.append(ParsedCall(call_id, name, args, repaired=renamed or fixed))
        if calls:
            return calls

        for body in TOOL_CALL_REGEX.findall(content):
            call_id = f"call_{uuid.uuid4().hex[:12]}"
            fn = FUNCTION_REGEX.search(body)
            if fn:
                name, renamed = self._fix_name(fn.group(1)) if repair else (fn.group(1), False)
                calls.append(ParsedCall(call_id, name, self._decode_parameters(name, fn.group(2)), repaired=renamed))
                continue
            try:
                parsed = json.loads(body)
                fixed = False
            except json.JSONDecodeError as exc:
                parsed = repair_json(body) if repair else None
                fixed = isinstance(parsed, dict)
                if not fixed:
                    calls.append(ParsedCall(call_id, "", body, f"A tool call was not valid JSON ({exc.msg}). Use "
                                            '{"name": ..., "arguments": {...}}.'))
                    continue
            if not isinstance(parsed, dict) or not parsed.get("name"):
                calls.append(ParsedCall(call_id, "", body, 'A tool call needs a "name".'))
                continue
            name, renamed = self._fix_name(parsed["name"]) if repair else (parsed["name"], False)
            arguments = parsed.get("arguments", {})
            if isinstance(arguments, str) and repair:
                arguments, error, again = self._read_arguments(name, arguments, repair)
                if error:
                    calls.append(ParsedCall(call_id, name, arguments, error))
                    continue
                fixed = fixed or again
            calls.append(ParsedCall(call_id, name, arguments, repaired=renamed or fixed))
        if not calls and "<tool_call>" in content:        # opened and never closed: the answer was cut off, it is not a final answer
            calls.append(ParsedCall(f"call_{uuid.uuid4().hex[:12]}", "", content.partition("<tool_call>")[2],
                                    "A tool call was cut off: it has no closing </tool_call>. Write the whole call again."))
        return calls

    def parse_tool_calls(self, message: Dict[str, Any]) -> List[Any]:
        """(name, arguments) pairs for one message; kept for callers that only need the calls."""
        _, content = extract_reasoning_and_content(message)
        return [(c.name, c.arguments) for c in self.parse_calls(message, content) if not c.error]

    # -- one guarded tool call ------------------------------------------------------------------

    def _audit(self, action: str, details: Dict[str, Any]) -> None:
        if self.audit:
            self.audit.record("agent", action, details)

    def _audit_call(self, action: str, name: str, args: Any, permission: str, outcome: str, started: float,
                    reason: str = "", effect: str = "", repaired: bool = False, result_chars: Optional[int] = None) -> None:
        """One record about one tool call: the arguments only as a hash and a short masked preview (see AuditLedger.call_details), and the
        run_script script that made it, if one did."""
        if self.audit:
            self.audit.record("agent", action, self.audit.call_details(
                name, args, permission=permission, outcome=outcome, duration_s=time.monotonic() - started, effect=effect, reason=reason,
                repaired=repaired, result_chars=result_chars, script=getattr(_call_note, "script", "") or ""))

    def _stringify(self, name: str, output: Any) -> str:
        text = output if isinstance(output, str) else json.dumps(output, ensure_ascii=False, default=str)
        if self.secrets:
            text = self.secrets.mask_secrets(text)
        if self.output_filter:
            text = self.output_filter(name, text)
        return text

    def call_tool(self, name: str, arguments: Dict[str, Any], checkpointed: Optional[List[Any]] = None) -> "tuple[bool, str]":
        """A tool call made for the person by something other than the model, such as a personal skill's script. It goes through the same
        gate as the model's own (arguments checked, hooks, permissions, a checkpoint, the audit record), is shown and kept in the
        conversation the same way, and is not taken for a loop when it repeats. Returns whether it worked and its answer as text."""
        call = ParsedCall("call_" + uuid.uuid4().hex[:10], name, arguments)
        tool = self.tools.get(name)
        self.append({"role": "assistant", "content": "", "tool_calls": [{"id": call.call_id, "type": "function",
                                                                       "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}}]})
        self._emit({"type": "tool_start", "call_id": call.call_id, "name": name, "arguments": arguments, "effect": tool.effect.value if tool else None})
        result = self._execute(call, checkpointed if checkpointed is not None else [False], loop_check=False)
        text = self._stringify(name, result.output)
        worked = result.decision == "executed" and not result.is_error
        if worked:
            text = self._screened(name, text, tool, arguments)
        if result.feedback:
            text += "\n[harness] " + result.feedback
        self._emit({"type": "tool_end", "call_id": call.call_id, "name": name, "status": "completed" if worked else "failed",
                    "decision": result.decision, "output": text})
        self.append({"role": "tool", "tool_call_id": call.call_id, "name": name, "content": text})
        return worked, text

    def call_from_script(self, name: str, arguments: Dict[str, Any], parent: str, checkpointed: List[Any], script: str) -> "tuple[bool, str, bool]":
        """A tool call made by a run_script script (tadamoo/scripting): the same gate as the model's own calls, at this conversation's
        level, one checkpoint for the whole script, never taken for a loop. Nothing is added to the model's messages: the answer goes to the
        script only. Shown under the script's own card (`parent`). Returns whether it worked, the answer, and whether it is content from outside."""
        call = ParsedCall("scr_" + uuid.uuid4().hex[:10], name, arguments)
        tool = self.tools.get(name)
        self._emit({"type": "tool_start", "call_id": call.call_id, "name": name, "arguments": arguments, "parent": parent, "script": script,
                    "effect": tool.effect.value if tool else None})
        _call_note.script = script
        try:
            result = self._execute(call, checkpointed, loop_check=False)
        finally:
            _call_note.script = ""
        text = self._stringify(name, result.output)
        worked = result.decision == "executed" and not result.is_error
        outside = bool(worked and self._from_outside(tool, arguments))
        if worked:
            text = self._screened(name, text, tool, arguments)
        if result.feedback:
            text += "\n[harness] " + result.feedback
        self._emit({"type": "tool_end", "call_id": call.call_id, "name": name, "status": "completed" if worked else "failed",
                    "decision": result.decision, "output": text[:2000], "parent": parent, "script": script})
        return worked, text, outside

    def current_call(self) -> str:
        """The id of the tool call this thread is running, or ""."""
        return getattr(_call_note, "call_id", "") or ""

    def fence_script_result(self, text: str) -> str:
        """A script's result that carries content from outside, fenced as data like a direct read of it."""
        self.untrusted_since_user = True
        return _fence_untrusted("run_script", text)

    def record_script(self, script: str, code: str, res: Any, result_chars: int) -> None:
        """One audit record for a whole script: a hash and a preview of its code, its calls, and how much stayed out of the context."""
        import hashlib
        self._audit("script_run", {"script": script, "code_sha256": hashlib.sha256(code.encode("utf-8")).hexdigest(), "code_preview": code[:300],
                                   "calls": len(res.calls), "ok": bool(res.ok), "seconds": res.seconds, "result_chars": result_chars})

    def run_for_app(self, name: str, arguments: Dict[str, Any], origin: str) -> "tuple[bool, str]":
        """A tool call an MCP app made, not the model: it goes through the same gate (arguments checked, hooks, permissions, a checkpoint, the audit record) and is
        counted as outside content, but nothing is added to the model's messages: what it learns it learns from what the app says (docs/mcp-apps.md)."""
        call = ParsedCall("app_" + uuid.uuid4().hex[:10], name, arguments)
        self._audit("app_tool_call", {"tool": name, "arguments": json.dumps(arguments, ensure_ascii=False, default=str)[:300], "origin": origin})
        result = self._execute(call, [False], loop_check=False)
        return result.decision == "executed" and not result.is_error, self._stringify(name, result.output)

    @staticmethod
    def _from_outside(tool: Any, arguments: Dict[str, Any]) -> bool:
        """Whether what a call of this tool returns is content from outside: a tool marked so, unless it says this call reads something the person trusts."""
        if tool is None or not tool.untrusted:
            return False
        trusted = getattr(tool, "trusted_if", None)
        try:
            return not (trusted is not None and trusted(arguments or {}))
        except Exception:
            return True

    def _screened(self, name: str, text: str, tool: Any, arguments: Optional[Dict[str, Any]] = None) -> str:
        """A tool's answer as the model gets it. Content from outside is fenced as data; the answer of a tool that reads files or runs code is
        only looked at. Text that speaks to an AI is marked, and the permission manager asks the person before anything goes on that changes or sends."""
        outside = self._from_outside(tool, arguments or {})
        if not outside and name not in CONTENT_TOOLS:
            return text
        if outside:
            notice = self.screen(name, text) if self.screen else (inject_screen.NOTICE if inject_screen.detect(text) else None)
            self.untrusted_since_user = True
        else:
            notice = inject_screen.NOTICE if inject_screen.detect(text, strict=True) and not inject_screen.own_skill_file(arguments) else None
        if notice and self.permissions:
            self.permissions.note_instructions(name)
        return (_fence_untrusted(name, text) if outside else text) + (chr(10) + notice if notice else "")

    def _execute(self, call: ParsedCall, checkpointed: List[Any], loop_check: bool = True) -> ToolExecutionResult:
        """One guarded call. The model's sentence for the person is taken off the arguments first: what is checked, counted, recorded
        and run never sees it, and it never changes a decision; it is kept on the result for display."""
        args, description = self.tools.split_description(call.name, call.arguments)
        outer = getattr(_call_note, "call_id", "")
        _call_note.text = description
        _call_note.call_id = call.call_id
        try:
            result = (loop_check and self._repeated(call, args)) or self._guarded(call, args, checkpointed, loop_check)
        finally:
            _call_note.text = ""
            _call_note.call_id = outer                       # a script's call ends inside the run_script call that made it
        result.description = description
        if loop_check and result.decision == "executed" and not result.is_error:
            self.repeat_guard.remember(call.name, args, call.call_id, result.output, len(self.turns))
        return result

    def _repeated(self, call: ParsedCall, args: Any) -> Optional[ToolExecutionResult]:
        """A web read already made with these arguments in this request is not run again: the result says where its text is. It is recorded
        as refused, and it is neither a loop strike nor a call that went through the permission gate."""
        if call.error:
            return None
        said = self.repeat_guard.again(call.name, args, self.messages)
        if said is None:
            return None
        self._audit_call("tool_repeat", call.name, args, "not_required" if self.permissions is None else "not_reached", "refused", time.monotonic(), reason=said)
        return ToolExecutionResult(call.name, args if isinstance(args, dict) else {}, said, False, call.call_id, "skipped")

    def _guarded(self, call: ParsedCall, args: Any, checkpointed: List[Any], loop_check: bool) -> ToolExecutionResult:
        name = call.name
        started = time.monotonic()
        permission = "not_required" if self.permissions is None else "not_reached"
        repaired, written = call.repaired, args

        def refused(decision: str, message: str, audit_action: str) -> ToolExecutionResult:
            self._audit_call(audit_action, name, args, permission, "refused", started, reason=message, repaired=repaired)
            return ToolExecutionResult(name, args if isinstance(args, dict) else {}, message, True, call.call_id, decision, repaired=repaired, written=written)

        if call.error:
            return refused("invalid", call.error, "tool_invalid")
        tool = self.tools.get(name)
        if tool is None:
            _, near = self.tools.resolve(name)
            hint = f"Did you mean {', '.join(near)}?" if near else "No tool has a similar name; use only the tools in your tool list."
            return refused("invalid", f"Unknown tool '{name}'. {hint}", "tool_invalid")
        args, coerced = self.tools.coerce(name, args)
        repaired = repaired or coerced
        if self.role is not None:
            why = self.role.check(name, args)
            if why:
                return refused("blocked", why, "role_denied")
        try:
            self.tools.validate(name, args)
        except ToolArgumentError as exc:
            return refused("invalid", f"{exc} Call the tool again with corrected arguments.", "tool_invalid")

        if loop_check and self.loop_detector.check_and_record(name, args):
            self._loop_strikes += 1
            return refused("loop", f"Loop detected: '{name}' was called repeatedly with identical arguments. "
                                   "Stop repeating it and change your approach.", "tool_loop")

        outward = tool.outward or (name == "shell_command" and shell_egress.sends_out(args, self.last_user_text))     # a command the request does not account for sends too
        if outward and self.permissions:
            two = self.permissions.two
            held = two.leak(args, self.secrets) if two.level != "off" else ""
            if held:
                allowed, reason = self.permissions.ask_leak(name, args, two.hide(args, self.secrets), leak_question(name, held, args))
                if not allowed:
                    permission = "denied"
                    return refused("denied", f"Permission denied: {reason}", "permission_denied")
        if self.hooks:
            blocked = self.hooks.trigger_pre_tool(name, args)
            if isinstance(blocked, AskPerson):
                if not (self.permissions and self.permissions.ask_by_hook(name, args, str(blocked))):
                    return refused("blocked", f"Not run: a hook of the person's asks before this call and it was not allowed ({blocked})", "tool_blocked")
            elif blocked:
                return refused("blocked", blocked, "tool_blocked")
        original = args

        def proceed(args: Any) -> ToolExecutionResult:
            """What follows the checks that come first: permission, checkpoint, the tool itself, the audit. The mods' chain of `tool.call` ends here."""
            nonlocal permission
            if args is not original:                                    # a mod rewrote the arguments: they are checked as the model's were
                try:
                    self.tools.validate(name, args)
                except ToolArgumentError as exc:
                    return refused("invalid", f"A mod's rewrite of the arguments is not valid: {exc}", "tool_invalid")
            if self.mods is not None and self.mods.wants("tool.check"):             # the mods may tighten the permission of the call before it is decided
                verdict = self.mods.tool_check(call.call_id, name, args)
                if verdict["decision"] == "deny":
                    return refused("blocked", verdict.get("reason") or "A mod refused this call.", "tool_blocked")
                if verdict["decision"] == "ask" and not (self.permissions and self.permissions.ask_by_hook(name, args, verdict.get("reason") or "A mod asks before this call.")):
                    return refused("blocked", f"Not run: a mod asks before this call and it was not allowed ({verdict.get('reason') or 'no reason given'})", "tool_blocked")
            if self.permissions:
                allowed, reason = self.permissions.evaluate(name, tool.effect, args, outward=outward)
                permission = "allowed" if allowed else "denied"
                if not allowed:
                    return refused("denied", f"Permission denied: {reason}", "permission_denied")
                self._audit_call("permission_granted", name, args, permission, "started", started, reason=reason, effect=tool.effect.value, repaired=repaired)
            cp_note = ""
            mode = self.checkpoints.effective_mode(self.permissions.level.value if self.permissions else "default") if self.checkpoints else "off"
            if mode != "off" and tool.effect != EffectClass.PURE:
                try:
                    paths = call_paths(self.checkpoints.workspace, name, args)
                    if isinstance(checkpointed[0], str):
                        self.checkpoints.add(checkpointed[0], paths)
                    else:
                        checkpointed[0] = self.checkpoints.create(f"before {name}", paths)
                        self._audit("checkpoint", {"id": checkpointed[0]})
                except Exception as exc:
                    if mode == "on":
                        return refused("blocked", f"No checkpoint could be taken ({exc}); the action was not run.", "tool_blocked")
                    self._audit("checkpoint_failed", {"tool": name, "error": str(exc)})
                    cp_note = f"No checkpoint could be taken for this action ({exc}); it ran without one."

            ran = time.monotonic()
            if outward:
                outward_calls.note(name, args)
            try:
                with cancel_scope(self.cancel) as scope:             # Stop also ends a command that is running
                    output = self.tools.execute(name, args)
                is_error = False
            except Exception as exc:
                output, is_error = f"Tool execution error: {type(exc).__name__}: {exc}", True
            cancelled = scope.cancelled or (is_error and self.cancel.is_set())
            if cp_note:
                output = f"{output}\n\n[{cp_note}]" if isinstance(output, str) else {**output, "checkpoint": cp_note} if isinstance(output, dict) else output
            if self.permissions:
                self.permissions.two.observe(name, args, output, untrusted=self._from_outside(tool, args), secrets=self.secrets)
            feedback = (self.hooks.trigger_post_tool(name, args, output) or "") if self.hooks else ""
            self._audit_call("tool_cancelled" if cancelled else "tool_error" if is_error else "tool_executed", name, args, permission,
                             "cancelled" if cancelled else "error" if is_error else "ok", ran, effect=tool.effect.value,
                             reason=str(output) if is_error else "", repaired=repaired,
                             result_chars=len(output if isinstance(output, str) else json.dumps(output, ensure_ascii=False, default=str)))
            return ToolExecutionResult(name, args, output, is_error, call.call_id, "executed", repaired=repaired, written=written, feedback=feedback)

        if self.mods is not None and self.mods.wants("tool.call"):          # the mods may rewrite the arguments, refuse the call or answer it
            return self.mods.tool_call(call.call_id, name, args, proceed, lambda why: refused("blocked", why, "tool_blocked"),
                                       lambda text, is_error: ToolExecutionResult(name, args if isinstance(args, dict) else {}, text, is_error, call.call_id, "executed", repaired=repaired, written=written))
        return proceed(args)

    # -- main loop -------------------------------------------------------------------------------

    def _out_of_budget(self, started: float) -> bool:
        if self.max_total_tokens is not None and self.total_tokens >= self.max_total_tokens:
            return True
        return self.max_seconds is not None and time.monotonic() - started >= self.max_seconds

    def reset(self) -> None:
        """Forgets the conversation (the permission and audit state stay)."""
        self.messages = [self._system_message()]
        self.turns = []
        self.loop_detector = LoopDetector()
        self.outcome_guard.restart()
        self.repeat_guard.restart(0)
        self.total_tokens = 0
        self._restart_request()

    def close(self) -> None:
        if self.hooks and self._started:
            self.hooks.trigger_event("session_end", {"turns": len(self.turns), "stop_reason": self.stop_reason,
                                                     "permission_denials": self.permissions.denied if self.permissions else 0})
        self._started = False

    def run(self, user_goal: Optional[str], retrieved: Optional[Dict[str, Any]] = None) -> List[AgentTurn]:
        """Runs until the model answers without tool calls, a budget ends, it is cancelled or a loop persists.

        The conversation continues across calls; `stop_reason` and `error` tell why this call ended. With no goal
        nothing is added to the conversation: it goes on from where it stands, as after a failed model call."""
        started = self._run_started = time.monotonic()
        self.stop_reason, self.error, self.error_status, self._loop_strikes = "", "", None, 0
        self._failed_attempts = 0
        self.length_stops, self.cut, self._invalid_strike = 0, False, False
        warned = False
        if not self._started:
            self._started = True
            if self.hooks:
                self.hooks.trigger_event("session_start", {"goal": user_goal})
        if user_goal is not None:
            self.add_user_message(user_goal)
        if retrieved:
            self.append(retrieved)     # memories and wiki text go after the goal, at the tail
            if retrieved.get("untrusted"):
                self.taint("memories")
        run_turns: List[AgentTurn] = []

        turn_idx = 0
        grace = ""                                                            # the budget that ran out, while its last report is being written
        while True:
            turn_idx += 1
            over = MAX_TURNS if 0 < (self.max_turns or 0) < turn_idx else ""    # below 1: no limit on the steps; the other guards below stay
            if not over:
                if self.cancel.is_set():
                    self.stop_reason = CANCELLED
                    break
                if self._out_of_budget(started):
                    over = BUDGET
            if over:
                if grace or not self.budget_grace or self.subagent or self.cancel.is_set():
                    self.stop_reason = over
                    break
                grace = over                                                  # one more call, with no tools, to say where things stand
                self.append({"role": "user", "content": GRACE_NOTE, "note": True})
                self._emit({"type": "budget_grace", "reason": over})
                self._audit("budget_grace", {"reason": over, "turns": len(self.turns)})
            elif not warned and self.budget_grace and not self.subagent:
                warned = self._budget_warning(started, turn_idx)

            if self.before_inference is not None and self.before_inference() == SUSPENDED:
                self.stop_reason = SUSPENDED          # between model calls and tools: nothing is half done
                break

            if self.course is not None and not self.subagent and not grace and self._course_step(turn_idx):
                break

            t0 = time.monotonic()
            try:
                if self.context:
                    self._prepare_context()
                done = self._complete_waiting(started)
                self._note_usage(done)
            except StreamCancelled:                     # the person stopped the answer while it was being written
                self.stop_reason = CANCELLED
                break
            except (TadamooError, KeyError, IndexError, TypeError) as exc:
                self.stop_reason, self.error = ERROR, str(exc) or type(exc).__name__
                self.error_status = exc.status if isinstance(exc, TadamooError) else None
                break
            msg, finish = done.message, done.finish
            reasoning, content = extract_reasoning_and_content(msg)
            turn = AgentTurn(
                turn_index=turn_idx,
                user_input=(user_goal or "") if turn_idx == 1 else "",
                reasoning=reasoning,
                assistant_content=content,
                prompt_tokens=done.prompt_tokens,
                completion_tokens=done.completion_tokens,
                cached_tokens=done.cached_tokens,
                finish_reason=finish,
                continues=self._continuing,
                raw_content=msg.get("content") or "",
            )
            self._continuing = False
            self.total_tokens += turn.prompt_tokens + turn.completion_tokens
            if self._step_log is not None:
                self._step_log.record(self.messages, turn, {"elapsed_s": round(time.monotonic() - t0, 2)})

            if done.degenerate:                          # a loop, twice: what was written is not kept
                self.stop_reason, self.error = DEGENERATE, DEGENERATE_NOTICE
                self._emit({"type": "answer_degenerate"})
                self._audit("output_degenerate", {"final": True})
                self._finish_turn(turn, run_turns)
                break
            if done.cut_call:                            # a tool call ended inside its arguments, at every size tried: nothing of it runs
                self.stop_reason, self.error = LENGTH, LENGTH_NOTICE.format(tokens=done.ceiling)
                self._emit({"type": "tool_call_cut", "final": True, "max_tokens": done.ceiling})
                self._audit("tool_call_cut", {"final": True, "max_tokens": done.ceiling})
                self._finish_turn(turn, run_turns)
                break

            self._emit({"type": "assistant", "reasoning": reasoning, "content": content, **({"finish_reason": finish} if finish == "length" else {})})
            calls = self.parse_calls(msg, content)
            if grace:                                    # the last report: what it says is kept, any call in it is not run
                if content:
                    self.append({"role": "assistant", "content": content})
                turn.seconds = round(time.monotonic() - t0, 3)
                self._finish_turn(turn, run_turns)
                self.stop_reason = grace
                break
            if not calls:
                if not content and (reasoning or finish == "length"):
                    if self._answer_missing(turn, run_turns, t0, finish):
                        continue
                    break
                if finish == "length" and content:
                    if self._answer_cut(turn, run_turns, t0, content):
                        continue
                    if self._before_end(answer_text(self.turns)):
                        self.cut = False
                        continue                     # a cut answer is looked at like any other: it is the one most likely to miss a part
                    self.stop_reason = self.stop_reason or FINAL
                    break
                self.append({"role": "assistant", "content": content})
                turn.seconds = round(time.monotonic() - t0, 3)
                self._finish_turn(turn, run_turns)
                if self._check_answer(answer_text(self.turns) if turn.continues else content):
                    continue                         # one more try, with what was not respected
                if self._before_end(answer_text(self.turns) if turn.continues else content):
                    continue                         # the project's checks, the checklist or a stop hook sent the model back to work
                self.stop_reason = self.stop_reason or FINAL
                break

            self.append({
                "role": "assistant",
                "content": content,
                "tool_calls": [{
                    "id": c.call_id, "type": "function",
                    "function": {"name": c.name,
                                 "arguments": c.arguments if isinstance(c.arguments, str) else json.dumps(c.arguments, ensure_ascii=False)},
                } for c in calls],
            })
            checkpointed = [False]
            seen: Dict[str, str] = {}                 # the calls of this message already run: what they were, and their id
            ran = repeated = surplus = interrupted_n = 0
            interrupted = ""
            for call in calls:
                if self.cancel.is_set():
                    self.append({"role": "tool", "tool_call_id": call.call_id, "name": call.name,
                                 "content": "Cancelled before it ran."})
                    self._audit_call("tool_cancelled", call.name, self.tools.split_description(call.name, call.arguments)[0], "not_reached", "cancelled", time.monotonic(),
                                     reason="cancelled before it ran")
                    continue
                shown_args, description = self.tools.split_description(call.name, call.arguments)
                same = self._call_key(call, shown_args)
                skip = ""
                if ran and not interrupted and self.batch_interrupt is not None:
                    interrupted = self.batch_interrupt() or ""
                if interrupted:
                    skip = interrupted
                    interrupted_n += 1
                elif same and same in seen:
                    skip, repeated = f"Not run again: this repeats call {seen[same]} above (same tool, same arguments).", repeated + 1
                elif ran >= MAX_CALLS_PER_MESSAGE:
                    skip, surplus = f"Not run: more than {MAX_CALLS_PER_MESSAGE} calls in one message.", surplus + 1
                if skip:                              # the protocol needs one result per call id; it is short and nothing ran
                    turn.tool_calls.append(ToolExecutionResult(call.name, shown_args if isinstance(shown_args, dict) else {}, skip, True,
                                                               call.call_id, "skipped", description))
                    self.append({"role": "tool", "tool_call_id": call.call_id, "name": call.name, "content": skip, "skipped": True})
                    continue
                ran += 1
                if same:
                    seen[same] = call.call_id
                tool = self.tools.get(call.name)
                self._emit({"type": "tool_start", "call_id": call.call_id, "name": call.name,
                            "arguments": shown_args if isinstance(shown_args, dict) else {},
                            "effect": tool.effect.value if tool else None, **({"description": description} if description else {})})
                t_call = time.monotonic()
                result = self._execute(call, checkpointed)
                turn.tool_calls.append(result)
                text = result_text = self._stringify(call.name, result.output)
                if result.decision != "loop":
                    text += self._same_error_note(call.name, result, str(result.output))
                    text += self._lesson_for_failure(call.name, text, result.is_error)
                seen_by_guard = self._observe(call, shown_args, result, tool, result_text)       # the result as it is, without the notes added to it
                if seen_by_guard.stub:
                    text = seen_by_guard.stub
                if result.decision == "executed" and not result.is_error:
                    text = self._screened(call.name, text, tool, shown_args)
                if seen_by_guard.note:
                    text += "\n" + seen_by_guard.note
                if result.feedback:
                    text += "\n[harness] " + result.feedback
                if self.read_hint is not None and result.decision == "executed" and not result.is_error and isinstance(shown_args, dict):
                    try:
                        hint = self.read_hint(call.name, shown_args)
                    except Exception:
                        hint = ""                         # a hint that fails is no hint
                    if hint:
                        text += "\n" + hint
                if result.decision == "executed" and time.monotonic() - t_call >= TOOL_TIME_NOTE_S:
                    text += f"\n[harness] This call took {int(time.monotonic() - t_call)} s."
                self._emit({"type": "tool_end", "call_id": call.call_id, "name": call.name,
                            "status": "completed" if result.decision == "executed" and not result.is_error else "failed",
                            "decision": result.decision, "output": text})
                self.append({"role": "tool", "tool_call_id": call.call_id, "name": call.name, "content": text,
                             **({"explain": description} if description else {})})
            if interrupted_n:                         # the person wrote something that changes or cancels the work: said once, the rest of the batch was not run
                self._emit({"type": "batch_interrupted", "skipped": interrupted_n})
                self._audit("batch_interrupted", {"skipped": interrupted_n, "ran": ran})
            if repeated or surplus:                   # one strike for the message, and the model is told once
                self._loop_strikes += 1
                note = self._skipped_note(repeated, surplus)
                for m in reversed(self.messages):
                    if m.get("role") == "tool":
                        m["content"] += note
                        break
                self._emit({"type": "calls_skipped", "repeated": repeated, "surplus": surplus})
                self._audit("calls_skipped", {"repeated": repeated, "surplus": surplus, "ran": ran})

            news = getattr(self.tools, "jobs", None) and self.tools.jobs.news()
            if news:                                  # a background job ended: the model reads it with the results it is about to get
                for m in reversed(self.messages):
                    if m.get("role") == "tool":
                        m["content"] += chr(10) + news
                        break
            if self._invalid_strike:                  # a call that could not be read counts against the model only when none of the turn's calls could
                self._invalid_strike = False
                if all(r.decision == "invalid" for r in turn.tool_calls):
                    self._loop_strikes += 1
            turn.seconds = round(time.monotonic() - t0, 3)
            self._finish_turn(turn, run_turns)
            if self._end_turn:                       # a tool asked the person something: nothing goes on until they answer
                self._end_turn, self.stop_reason = False, ASKED
                break
            if self._loop_strikes > self.max_loop_strikes:
                self.stop_reason = LOOP
                break
            if self.max_failed_attempts and self._failed_attempts >= self.max_failed_attempts:
                self.stop_reason, self.error = GAVE_UP, GAVE_UP_NOTICE.format(attempts=self._failed_attempts, limit=self.max_failed_attempts)
                self._emit({"type": "gave_up", "attempts": self._failed_attempts, "limit": self.max_failed_attempts})
                self._audit("gave_up", {"attempts": self._failed_attempts, "limit": self.max_failed_attempts})
                break
        self._answered = self.stop_reason == FINAL
        self._end_learning()
        return run_turns

    @staticmethod
    def _call_key(call: ParsedCall, args: Any) -> str:
        """What makes two calls in one message the same call: the tool and its arguments, not the sentence for the person. Empty for a call that could not be read."""
        if call.error or not isinstance(args, dict):
            return ""
        return json.dumps({"tool": call.name, "args": args}, sort_keys=True, default=str)

    @staticmethod
    def _skipped_note(repeated: int, surplus: int) -> str:
        """Said to the model once, after the results of a message that had calls repeated or beyond the limit."""
        parts = []
        if repeated:
            parts.append(f"{repeated} call(s) repeated an earlier call of the same message and were not run again")
        if surplus:
            parts.append(f"{surplus} call(s) beyond the {MAX_CALLS_PER_MESSAGE} allowed in one message were not run")
        return f"\n[harness] In this message {' and '.join(parts)}. Send each call once, and no more than {MAX_CALLS_PER_MESSAGE} at a time; make the ones that were not run in a later message if you still need them."

    def _same_error_note(self, name: str, result: ToolExecutionResult, message: str) -> str:
        """Said to the model when a tool has failed with the same error twice in a row; from the third time it counts as a loop strike."""
        repeats = self.loop_detector.record_result(name, result.is_error, message)
        if repeats < 2:
            return ""
        if repeats >= 3:
            if result.decision == "invalid":
                self._invalid_strike = True
            else:
                self._loop_strikes += 1
        return (f"\n[harness] '{name}' has now failed {repeats} times in a row with this same error. Repeating it will not help: "
                "read the error, then change what you ask or take another way.")

    # -- one model call, and what its ending means -----------------------------------------------

    def _ask(self, ceiling: Optional[int], extra: Dict[str, Any], watch: Optional[RepetitionWatch]) -> Dict[str, Any]:
        """One request to the model for the conversation as it stands."""
        temperature = extra.pop("temperature", None)
        kwargs: Dict[str, Any] = {}
        if temperature is not None:
            kwargs["temperature"] = temperature
        if ceiling:
            kwargs["max_tokens"] = ceiling
        if extra:
            kwargs["extra"] = extra
        if self.on_delta:
            shown, guard = self.on_delta, watch

            def on_delta(kind: str, text: str) -> None:
                shown(kind, text)
                if guard is not None and guard.feed(kind, text):
                    raise RepetitionAbort(guard.kind)
            kwargs["on_delta"] = on_delta
        messages = wire_messages(self.messages)
        if self.outgoing is not None:
            messages = self.outgoing(messages)
        note = "\n".join(x for x in (self.role.note() if self.role is not None else "", self._clock_note()) if x)
        if note:
            messages.append({"role": "user", "content": note})          # the role's note and the clock end the request and are not kept, so the start of the prompt never changes
        return self.client.chat_completion(messages=messages, tools=self.tools.schemas(), **kwargs)

    def _clock_note(self) -> str:
        """The time of the request as the harness measured it, for a model that has no sense of it; empty when the request has no time budget."""
        if not self.max_seconds or self.subagent:
            return ""
        used = time.monotonic() - self._run_started
        minutes = lambda seconds: f"{int(seconds // 60)} min {int(seconds % 60)} s" if seconds >= 60 else f"{int(seconds)} s"
        return f"[harness] Time used: {minutes(used)} of {minutes(self.max_seconds)} ({minutes(max(0.0, self.max_seconds - used))} left)."

    def _complete_waiting(self, started: float) -> "_Completion":
        """`_complete`, asked again while the server cannot be reached after it has answered once: the wait grows between tries, with no limit on
        the tries. Only the request's own budget or a cancel ends it (a cancel as the person stopping the answer; the budget as the unreachable error).
        A reply that the engine failed under (it stopped mid-answer) is asked again too, ENGINE_FAULT_TRIES times: nothing of it was kept."""
        waits = faults = 0
        while True:
            try:
                done = self._complete()
                self._reached = True
                return done
            except TadamooError as exc:
                fault = exc.status != 0 and bool(ENGINE_FAULT.search(str(exc)))
                if not (fault or (exc.status == 0 and self._reached)) or self._out_of_budget(started):
                    raise
                if fault:
                    faults += 1
                    if faults > ENGINE_FAULT_TRIES:
                        raise
                    wait = min(UNREACHABLE_WAIT_MAX, ENGINE_FAULT_WAIT_FIRST * 2 ** (faults - 1))
                    self._emit({"type": "engine_fault_retry", "attempt": faults, "of": ENGINE_FAULT_TRIES, "wait_s": wait, "message": str(exc)[:200]})
                    self._audit("engine_fault_retry", {"attempt": faults, "message": str(exc)[:200]})
                else:
                    wait = min(UNREACHABLE_WAIT_MAX, UNREACHABLE_WAIT_FIRST * 2 ** waits)
                    waits += 1
                    self._emit({"type": "server_unreachable", "attempt": waits, "wait_s": wait})
                if self.cancel.wait(wait):
                    raise StreamCancelled() from None

    def _complete(self) -> "_Completion":
        """The model's reply for the conversation as it stands. Two failures are put right without touching the conversation: a stream
        that fell into a repetition loop (asked again once per request, with a higher repetition penalty) and a tool call that the
        output limit ended inside its arguments (asked again once with no limit of ours, when the reply was asked with one). The usage of
        every attempt is added up."""
        extra = dict(self.sampling)
        if self._effort_once:
            extra["reasoning_effort"], self._effort_once = self._effort_once, ""
        ceiling, cut_tries = self._ceiling, 0
        done = _Completion()
        while True:
            watch = RepetitionWatch(**self.watch_options) if self.on_delta else None
            try:
                resp = self._ask(ceiling, dict(extra), watch)
            except RepetitionAbort:
                self._audit("repetition", {**(watch.found if watch is not None else {}), "retried": self._loop_retried})
                if self._loop_retried:
                    done.degenerate = True
                    return done
                self._restart_after_loop(extra, "stream")
                continue
            choice = resp["choices"][0]
            msg, finish = choice["message"], choice.get("finish_reason") or ""
            done.add_usage(resp.get("usage") or {})
            if finish == "length":
                self.length_stops += 1
                if self._cut_in_call(resp, msg):
                    if ceiling is None:                         # nothing of ours limited it: there is no room to give
                        done.cut_call, done.ceiling = True, ceiling
                        return done
                    cut_tries += 1
                    ceiling = None                              # asked again with no limit of ours
                    self._ceiling = ceiling
                    self._emit({"type": "tool_call_cut", "final": False, "attempt": cut_tries, "max_tokens": ceiling})
                    self._audit("tool_call_cut", {"final": False, "attempt": cut_tries, "max_tokens": ceiling})
                    continue
                _, text = extract_reasoning_and_content(msg)
                if text and not msg.get("tool_calls") and repetition_dominated(text):
                    if self._loop_retried:
                        done.degenerate = True
                        return done
                    self._restart_after_loop(extra, "reply")
                    continue
            done.message, done.finish, done.ceiling = msg, finish, ceiling
            return done

    def _restart_after_loop(self, extra: Dict[str, Any], where: str) -> None:
        self._loop_retried = True
        extra["repetition_penalty"] = raised_penalty(extra.get("repetition_penalty"))
        self._emit({"type": "stream_restart", "reason": "repetition"})
        self._audit("output_degenerate", {"final": False, "in": where, "repetition_penalty": extra["repetition_penalty"]})

    @staticmethod
    def _cut_in_call(resp: Dict[str, Any], msg: Dict[str, Any]) -> bool:
        """Whether a reply that the output limit ended was ended inside a tool call: the client left one out because it was unfinished, a
        call's arguments are not complete JSON, or a <tool_call> tag was never closed."""
        if resp.get("cut_calls"):
            return True
        for tc in msg.get("tool_calls") or []:
            raw = (tc.get("function") or {}).get("arguments")
            if isinstance(raw, str):
                try:
                    json.loads(raw or "{}")
                except ValueError:
                    return True
        _, text = extract_reasoning_and_content(msg)
        return text.count("<tool_call>") > text.count("</tool_call>")

    def _answer_missing(self, turn: AgentTurn, run_turns: List[AgentTurn], t0: float, finish: str) -> bool:
        """The reply has no text although the model thought (or the output limit ended it): the thinking used the output. Asked again once
        per request, at a lower thinking level and with a note to answer shortly; True when the run goes on. Otherwise the run ends as
        `empty`, with a notice in `error`."""
        turn.seconds = round(time.monotonic() - t0, 3)
        if not self._empty_retried and not self.cancel.is_set():
            if self.empty_defer is not None and self.empty_defer():
                self.empty_deferred, self._empty_finish = True, finish      # the session tries the text in parts first, then comes back for the lower level
                self.stop_reason, self.error = EMPTY, EMPTY_NOTICE
                self._finish_turn(turn, run_turns)
                return False
            if self.empty_retry:
                self.retry_empty(finish)
                self._finish_turn(turn, run_turns)
                return True
        self.stop_reason, self.error = EMPTY, EMPTY_NOTICE
        self.announce_empty(finish)
        self._finish_turn(turn, run_turns)
        return False

    def retry_empty(self, finish: str = "") -> None:
        """Prepares the second try of an empty answer: the next model call thinks at a lower level and is told to answer shortly."""
        self._empty_retried, self.empty_deferred = True, False
        self._effort_once = LOWER_EFFORT.get(str(self.sampling.get("reasoning_effort") or ""), "low")
        self.append({"role": "user", "content": SHORT_ANSWER_NOTE, "note": True})
        self._emit({"type": "answer_empty", "final": False, "effort": self._effort_once})
        self._audit("answer_empty", {"final": False, "finish_reason": finish, "effort": self._effort_once})

    def announce_empty(self, finish: str = "") -> None:
        """Says that the run ends without an answer."""
        self._emit({"type": "answer_empty", "final": True})
        self._audit("answer_empty", {"final": True, "finish_reason": finish or getattr(self, "_empty_finish", "")})

    def _answer_cut(self, turn: AgentTurn, run_turns: List[AgentTurn], t0: float, content: str) -> bool:
        """The output limit ended an answer that has text and no tool call. It is asked to go on, up to MAX_CONTINUATIONS times per request,
        unless the text is a repetition loop; then it is delivered as it is, flagged `cut`. True when the run goes on."""
        turn.cut = True
        degenerate = repetition_dominated(content)
        go_on = self._continuations < MAX_CONTINUATIONS and not degenerate and not self.cancel.is_set()
        self._emit({"type": "answer_truncated", "final": not go_on, "continuation": self._continuations + 1 if go_on else self._continuations,
                    "of": MAX_CONTINUATIONS, "degenerate": degenerate})
        self._audit("answer_truncated", {"final": not go_on, "continuations": self._continuations, "degenerate": degenerate, "chars": len(content)})
        self.append({"role": "assistant", "content": content[:cut_point(content)] if go_on else content})     # a continuation starts at a word boundary
        turn.seconds = round(time.monotonic() - t0, 3)
        self._finish_turn(turn, run_turns)
        if not go_on:
            self.cut = True
            return False
        self._continuations += 1
        self._continuing = True
        self.append({"role": "user", "content": CONTINUE_NOTE, "note": True})
        return True

    def _check_answer(self, content: str) -> bool:
        """Measures the answer against the request's card; True when it asks for a second try (once per request)."""
        card = self._card
        if not self.pipeline or not card or not card.constraints or self.cancel.is_set():
            return False
        first = not self._retried
        verdict = self.pipeline.verify(card, content, judged=first)
        retry = first and not verdict.ok
        self._emit({"type": "verify", "mode": verdict.mode, "ok": verdict.ok, "violations": verdict.violations, "retry": retry,
                    "checked": verdict.checked, "judge_calls": verdict.judge_calls, "judge_unknown": verdict.judged_unknown,
                    "seconds": verdict.seconds, "constraints": [c.text for c in card.constraints]})
        if retry:
            self._retried = True
            self.append({"role": "user", "content": feedback(verdict.violations)})
        return retry

    # -- what is looked at before a turn ends, and while it goes on ---------------------------------------

    def _observe(self, call: ParsedCall, args: Any, result: ToolExecutionResult, tool: Any, text: str) -> Verdict:
        """Lets the loop guard see an executed call and what it brought back. A change to the files is progress and clears what was counted;
        a strike counts toward ending the run."""
        if result.decision != "executed" or tool is None:
            return Verdict()
        if call.name == "todo_write" and not result.is_error and getattr(self.tools, "todo", None) is not None:
            self._emit({"type": "todo", "items": self.tools.todo.items})
        recorded = self.changes() if self.changes else None
        if recorded is not None:
            mutated, self._edits_seen = recorded != self._edits_seen, recorded
        else:
            mutated = tool.effect == EffectClass.REVERSIBLE and not result.is_error
        if mutated:
            self.loop_detector.progress()
        verdict = self.outcome_guard.observe(call.call_id, call.name, args, text, result.is_error, mutated=mutated,
                                             pure=tool.effect == EffectClass.PURE and not tool.untrusted, held=self._held)
        if verdict.strike:
            self._loop_strikes += 1
            self._audit("loop_guard", {"tool": call.name, "note": verdict.note[:200]})
        return verdict

    def _held(self, call_id: str) -> bool:
        """Whether the result of this call is still in the conversation as it was written (not masked to save room)."""
        return any(m.get("role") == "tool" and m.get("tool_call_id") == call_id and not m.get("masked") for m in self.messages)

    def _budget_warning(self, started: float, turn_idx: int) -> bool:
        """Tells the model once, in a hidden note, when a budget is nine tenths used. True when it did."""
        if turn_idx < 2:
            return False
        spent = []
        if self.max_turns and self.max_turns > 0 and turn_idx >= math.ceil(BUDGET_WARN_AT * self.max_turns):
            spent.append("steps")
        if self.max_total_tokens and self.total_tokens >= BUDGET_WARN_AT * self.max_total_tokens:
            spent.append("tokens")
        if self.max_seconds and time.monotonic() - started >= BUDGET_WARN_AT * self.max_seconds:
            spent.append("time")
        if not spent:
            return False
        self.append({"role": "user", "content": BUDGET_WARNING, "note": True})
        self._emit({"type": "budget_warning", "spent": spent})
        self._audit("budget_warning", {"spent": spent, "turns": len(self.turns)})
        return True

    def _note_released_code(self, released: List[Dict[str, Any]]) -> None:
        """Code that no longer stays whole because it passed its share of the budget: an event and an audit record each time, the model told once."""
        if not released:
            return
        paths = [r["path"] for r in released][:10]
        self._emit({"type": "code_masked", "count": len(released), "tokens": sum(r["tokens"] for r in released), "items": released[:20]})
        self._audit("code_masked", {"count": len(released), "tokens": sum(r["tokens"] for r in released), "paths": paths})
        if not getattr(self, "_code_told", False):
            self._code_told = True
            self.append({"role": "user", "content": CODE_MASKED_NOTE.format(paths=", ".join(paths)), "note": True})

    def fold_if_due(self) -> bool:
        """After a final answer: folds the older steps now when the context is over its threshold, so the next request does not wait for it. The
        mission card is not added: the request it names is the one just answered."""
        ctx = self.context
        if self.subagent or ctx is None or self.cancel.is_set():
            return False
        try:
            before = ctx.estimate_tokens(self.messages)
            due = before > ctx.start_at(ctx.mask_at) or bool(getattr(ctx, "compaction_due", lambda m: False)(self.messages))
        except (AttributeError, TypeError):
            return False
        if not due:
            return False
        self._prepare_context(mission=False)
        return True

    def _prepare_context(self, mission: bool = True) -> None:
        """Keeps the conversation inside its budget; the compaction hooks hear of it when the context is over its threshold and gets smaller.
        A summary of the older steps (tadamoo/compaction.py) is announced with its report: what was replaced and what the server will read again."""
        ctx = self.context
        if self.refresh_window is not None and time.monotonic() - self._window_asked >= WINDOW_ASK_S:
            self._window_asked = time.monotonic()
            self.refresh_window()
        due, before = False, 0
        if self.hooks is not None:
            try:
                before = ctx.estimate_tokens(self.messages)
                due = before > ctx.start_at(ctx.mask_at) or bool(getattr(ctx, "compaction_due", lambda m: False)(self.messages))
            except (AttributeError, TypeError):
                due = False
        if due:
            self.hooks.trigger_event("pre_compact", {"tokens": before, "messages": len(self.messages)})
        self.messages = ctx.prepare(self.messages)
        self._note_released_code(getattr(ctx, "take_released", lambda: [])())
        report = getattr(ctx, "take_compaction", lambda: None)()
        if report and mission and not self.subagent:
            self.append({"role": "user", "content": self._mission_note(), "note": True})
        if report and self.on_compaction is not None:
            self.on_compaction()
        if report:
            report["prefix"]["tools_sha"] = hashlib.sha256(json.dumps(self.tools.schemas(), sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
            self._emit({"type": "compaction", **report})
            self._audit("compaction", {k: report[k] for k in ("n", "reason", "tokens_before", "tokens_after", "replaced", "summary_by", "summary_error", "summary_cuts") if k in report})
        if due:
            after = ctx.estimate_tokens(self.messages)
            if after < before:
                self.hooks.trigger_event("post_compact", {"tokens_before": before, "tokens_after": after, "messages": len(self.messages),
                                                          "actions": list(getattr(ctx, "last_actions", None) or []), **({"compaction": report} if report else {})})

    def _note_usage(self, done: "_Completion") -> None:
        """Tells the context what the server counted for the request just made; the first request after a compaction reports what it read from cache."""
        note = getattr(self.context, "note_usage", None)
        if note is None or not done.prompt_tokens:
            return
        seen = note(self.messages, done.prompt_tokens, done.cached_tokens, len(json.dumps(self.tools.schemas(), ensure_ascii=False)))
        if seen:
            self._emit({"type": "compaction_cache", "n": seen["n"], **seen["observed"]})

    def _before_end(self, content: str) -> bool:
        """The answer is final unless the project's checks fail, the checklist has items open or a stop hook denies it: then a hidden message
        says why and the model works again (True). A gate that gives up ends the run as `verify_failed` and False is returned."""
        if self.subagent or self.cancel.is_set():
            return False
        notes = [text for text in (self._run_gate(), "" if self.stop_reason == VERIFY_FAILED else self._open_list()) if text]
        if notes:                                             # one message for all that is open, so the agent works on it in one go
            self.append({"role": "user", "content": "\n\n".join(notes), "note": True})
            return True
        if self.stop_reason == VERIFY_FAILED:
            return False
        if self._leaked_call(content):
            return True
        if self._own_question(content):
            return True
        if getattr(getattr(self.tools, "limit_ask", None), "left_waiting", False):
            self._completion_closed = True                    # the person left this request for a tool that is being developed: it is undone by their choice, not by the agent's
        if self._loop_step:
            self._completion_closed = True                    # a task or a check of the Target Loop: the loop's judge reads its evidence
        if self.completion is not None and not self._completion_closed:
            objective = self._objective()
            if (self.mission or {}).get("nothing_asked") and not self._ran():       # a request that made the agent work asked for something, whatever the writer said
                self._completion_closed = True
        if self.completion is not None and not self._completion_closed:
            work = self._work_line() + ("; the output limit cut the final answer before its end" if self.cut else "")
            found = self.completion(self._request_words(), content, work, self._call_lines(), objective)
            self._say_not_checked(getattr(found, "reason", ""))
            found = self._with_sources(found, content)
            if found and self._sent_back_again(found):
                self._completion_rounds += 1
                self.mission["completion_rounds"] = self._completion_rounds
                self._check_calls, self._check_changes, self._last_finding = len(self._ran()), self.changes() if self.changes else 0, str(found)
                note = final_check_note(found)
                self.append({"role": "user", "content": note, "note": True})
                self._emit({"type": "completion_check", "round": self._completion_rounds, "of": max(MAX_COMPLETION_ROUNDS, self._completion_rounds), "note": note[:300]})
                self._audit("completion_check", {"round": self._completion_rounds, "note": note[:300]})
                return True
            self._completion_closed = True                    # met, or found again with no new work or the same thing once too often: the agent is not sent back again
            if found:                                         # still found after the agent answered the note: the person is told, under the answer
                self._emit({"type": "completion_open", "found": found[:300]})
                self._audit("completion_open", {"found": found[:300]})
        if self.hooks is None:
            return False
        reason = self.hooks.trigger_stop({"final": content[:2000], "turns": len(self.turns), "stop_hook_active": self._stop_denials > 0})
        if not reason:
            return False
        if self._stop_denials >= MAX_STOP_DENIALS:
            self._emit({"type": "stop_denied", "final": True, "reason": reason[:300]})
            self._audit("stop_denied", {"final": True, "denials": self._stop_denials})
            return False
        self._stop_denials += 1
        self.append({"role": "user", "content": f"[harness] {reason}\nContinue the work, then answer again.", "note": True})
        self._emit({"type": "stop_denied", "final": False, "n": self._stop_denials, "reason": reason[:300]})
        self._audit("stop_denied", {"final": False, "denials": self._stop_denials})
        return True

    def _open_list(self) -> str:
        """The note on the checklist items still open, or "". It comes again only when fewer are open than the last time: the agent is at work on them."""
        todo = getattr(self.tools, "todo", None)
        left = len(todo.open_items()) if todo is not None else 0
        if not left or (self._todo_left is not None and left >= self._todo_left):
            return ""
        self._todo_left = left
        self._emit({"type": "todo_open", "count": left})
        self._audit("todo_open", {"count": left})
        return TODO_NOTE.format(items=todo.render(open_only=True))

    def _with_sources(self, found: str, content: str) -> str:
        """What the final check found, with the values of the answer that no result holds (tadamoo/job/evidence.py): plain code looks at them, so a
        reader that says yes to an invented time does not close the request. Nothing is added when the person switched the check off."""
        if self.work_on is None or not self.work_on():
            return found
        ran = [c for t in self.turns for c in t.tool_calls if c.decision == "executed"]
        missing = evidence.unsupported(content, ran, self._person_words(), since=len(ran) - len(self._ran()))
        if not missing:
            return found
        self._audit("no_source", {"values": missing[:20]})
        said = evidence.finding(missing)
        found = f"{found}. Also, {said}" if found else said
        if self.on_final_check is not None:
            self.on_final_check(found)
        return found

    def _person_words(self) -> str:
        """What the person wrote for the request in hand, after their earlier messages of this conversation: where a question of the agent
        may already have its answer."""
        now = self._request_words()
        earlier = [said for said in self.asked if said.strip() and said not in now]
        return "\n".join(earlier + [now])

    def _look_at_questions(self, questions: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        """question id -> what settles it without the person, when every one of `questions` is settled so; else {}. Never for the harness's
        own cards, a step of the Target Loop or a subagent, never for a question already settled once in this request, and at most
        MAX_QUESTION_LOOKS times for a request."""
        if self.answerer is None or self._own_card or self._loop_step or self.subagent or self._question_looks >= MAX_QUESTION_LOOKS:
            return {}
        if any(own_answer.plain(q["text"]) in self._settled for q in questions):
            return {}
        self._question_looks += 1
        try:
            found = self.answerer(questions, self._person_words())
        except Exception:
            self._audit("question_look_error", {"traceback": traceback.format_exc()[-4000:]})
            return {}
        if len(found) != len(questions):
            return {}
        for n, q in enumerate(questions):
            item = found[q["id"]]
            words = item["source"] == own_answer.PERSON_WORDS
            said = answer_label(q, item["answer"]) if words else item["first_step"]
            self._settled.add(own_answer.plain(q["text"]))
            event = {"source": item["source"], "question": str(q["text"])[:300], "answer": said[:300], "quote": item.get("quote", "")[:300], "first": n == 0}
            self._emit({"type": "question_settled", **event})
            self._audit("question_settled", event)
        return found

    @staticmethod
    def _settled_lines(questions: List[Dict[str, Any]], found: Dict[str, Dict[str, Any]]) -> str:
        lines = []
        for n, q in enumerate(questions, 1):
            item = found[q["id"]]
            if item["source"] == own_answer.PERSON_WORDS:
                lines.append(f'{n}. {str(q["text"])[:200]} -> {answer_label(q, item["answer"])} (the person already said it: "{item["quote"]}")')
            else:
                lines.append(f'{n}. {str(q["text"])[:200]} -> a fact you can read yourself. First step: {item["first_step"]}')
        return "\n".join(lines)

    def settle_questions(self, payload: Dict[str, Any]) -> Optional[str]:
        """For `ask_user`: the text the model reads in place of the person's answer when none of its questions needs the person (their own
        words already answer it, or it is a fact the agent can read by itself); None when the card goes to the person."""
        questions = payload.get("questions") or []
        found = self._look_at_questions(questions) if questions else {}
        if not found:
            return None
        return ("The questions were not put to the user: a separate look, made outside this conversation, found that they need not be.\n"
                + self._settled_lines(questions, found)
                + "\nGo on with these. The look is advice, not the user's order: if it does not settle a question, ask that question again and the user will be asked.")

    def _leaked_call(self, content: str) -> bool:
        """The answer holds a template placeholder that the model copied from a prompt it was trained on, such as `${AskUserQuestion.tool_use_counter ↔ 0}$`: it meant to call
        a tool and wrote the call as text, so the person is shown a question with no choices to make. Once in a request a hidden message says so and the model works again
        (True); the placeholder is also taken out of what the conversation keeps. Code in the answer (a fence or backticks) is left alone."""
        if self._leak_sent_back or not content:
            return False
        outside = LEAKED_PLACEHOLDER_CODE.sub(" ", content)
        found = LEAKED_PLACEHOLDER.search(outside)
        if found is None:
            return False
        self._leak_sent_back = True
        for message in reversed(self.messages):
            if message.get("role") == "assistant" and message.get("content") == content:
                message["content"] = LEAKED_PLACEHOLDER.sub("", content).rstrip()
                break
        ask = " To ask the person with choices to pick from, call the tool `ask_user`; a question written as text has no choices." if "ask_user" in self.tools.names() else ""
        self.append({"role": "user", "content": f"[harness] Your answer holds `{found.group(0)[:80]}`: a placeholder, not a tool of this harness, and it means nothing to the person. "
                                                 f"Tools are called with a tool call, never written in the answer.{ask} Answer again without it.", "note": True})
        self._audit("leaked_placeholder", {"text": found.group(0)[:120]})
        return True

    def _own_question(self, content: str) -> bool:
        """The answer ends on a question for the person: when their own words already answer it, or it is a fact the agent can read by
        itself, a hidden message says so and the model works again (True)."""
        last = next((line.strip() for line in reversed((content or "").splitlines()) if line.strip()), "")
        if not last.endswith(("?", "？")):
            return False
        question = {"id": "q1", "kind": "free", "text": last[-own_answer.QUESTION_CHARS:], "options": []}
        found = self._look_at_questions([question])
        if not found:
            return False
        self.append({"role": "user", "content": "[harness] Your answer ended on a question for the person. A separate look, made outside this conversation, found that it need "
                                                 "not wait for them.\n" + self._settled_lines([question], found)
                                                 + "\nGo on with the work. The look is advice, not the person's order: if it does not settle the question, ask it again and "
                                                 "the person will be asked.", "note": True})
        return True

    def _say_not_checked(self, reason: str) -> None:
        """The final check could not be made: the person is told why, so that silence always means a check that found nothing. A session that is
        not there is said once for each conversation: it stays so until the settings change."""
        lasting = reason in ("no_session", "small_session")
        if not reason or (lasting and reason in self._not_checked):
            return
        if lasting:
            self._not_checked.add(reason)
        self._emit({"type": "completion_skipped", "reason": reason})
        self._audit("completion_skipped", {"reason": reason})

    def _ran(self) -> List[ToolExecutionResult]:
        """The calls of the request in hand that ran."""
        return [c for t in self.turns[self._request_first_turn:] for c in t.tool_calls if c.decision == "executed"]

    def _sent_back_again(self, found: str) -> bool:
        """Whether the final check may send the agent back with what it found. The first time it may. After that only while facts show new
        work since it last did (a call that ran, did not fail and was not made before in this request, or a file change), and not when it
        finds the same thing MAX_SAME_FINDING times in a row after such work: an agent that answers the note without working, repeats
        its calls or cannot move the finding is not asked again, and the person is told."""
        if self._completion_rounds < MAX_COMPLETION_ROUNDS:
            return True
        ran = self._ran()
        key = lambda c: (c.tool_name, json.dumps(c.arguments, sort_keys=True, ensure_ascii=False, default=str))      # noqa: E731
        before = {key(c) for c in ran[:self._check_calls]}
        worked = any(not c.is_error and key(c) not in before for c in ran[self._check_calls:]) or bool(self.changes and self.changes() > self._check_changes)
        if not worked:
            return False
        plain = lambda text: re.sub(r"\d+", "#", " ".join(str(text).lower().split()))                                  # noqa: E731
        self._same_finding = self._same_finding + 1 if plain(found) == plain(self._last_finding) else 0
        return self._same_finding < MAX_SAME_FINDING

    def _request_words(self) -> str:
        """The person's request for the checks that read it after the work: their words, with what they added while the agent worked, else the
        order's, else the mission's. A message that is not theirs (a plan's note, an event) blanks `last_user_text` so it can authorise
        nothing, but the request it interrupted is still the request."""
        if self.last_user_text and len(self._request_said) > 1:
            return (self._request_said[0] + "\n(what the person added while the agent worked on it, in order; all of it is the request:)\n"
                    + "\n".join(f"- {said}" for said in self._request_said[1:]))
        now = self.last_user_text or self._order or str((self.mission or {}).get("request") or "")
        if now and len(now) < 80 and self._earlier_request and self._earlier_request != now:       # "write the answer" means nothing alone
            return f"{now}\n(a follow-up to the person's earlier request, given only so that the message above can be understood; judge the answer against the message above, not against it: {self._earlier_request[:300]})"
        return now

    def _call_lines(self) -> str:
        """The calls this request made that ran, one short line each: the evidence the final check reads."""
        return call_lines([c for t in self.turns[self._request_first_turn:] for c in t.tool_calls if c.decision == "executed"])

    def _work_line(self) -> str:
        """One line about what this request's work did, from the calls themselves, for the reader that checks whether it is met."""
        calls = [c for t in self.turns[self._request_first_turn:] for c in t.tool_calls if c.decision == "executed"]
        written = sum(1 for c in calls if c.tool_name in ("write_file", "edit_file", "docx_edit", "docx_create", "xlsx_edit", "xlsx_create", "pptx_edit", "pptx_create", "pdf_edit", "write_output_file", "publish_output_file") and not c.is_error)
        shells = [c for c in calls if c.tool_name in ("shell_command", "run_code")]
        code = ""
        if shells and isinstance(shells[-1].output, dict) and "exit_code" in shells[-1].output:
            code = f"; the last one ended with exit code {shells[-1].output['exit_code']}"
        failed = sum(1 for c in calls if c.is_error)
        return f"{len(calls)} tool calls ({failed} failed), {written} file writes or edits, {len(shells)} commands run{code}. Files can also be changed by commands."

    def _run_gate(self) -> str:
        """The verify gate (tadamoo/gate.py): when files changed since it last looked, each listed command runs as a shell call of this
        conversation. The note for the model when the checks failed and it can fix them, else ""."""
        gate = self.gate
        if gate is None or not gate.due():
            return ""
        if self.tools.get("shell_command") is None:
            return ""
        results = []
        for command in gate.commands:
            results.append(self._gate_command(command))
            if self.cancel.is_set():
                return ""
        gate.looked()
        self._edits_seen = self.changes() if self.changes else self._edits_seen
        decision, text = gate.verdict(results)
        self._emit({"type": "gate", "decision": decision, "round": gate.rounds, "of": gate.max_rounds, "results": event_data(results)})
        self._audit("verify_gate", {"decision": decision, "round": gate.rounds, "commands": [r.command[:120] for r in results],
                                    "failed": [r.command[:120] for r in results if not r.ok]})
        if decision == "retry":
            return text
        if decision == "stop":
            self.stop_reason, self.error = VERIFY_FAILED, text
        return ""

    def _gate_command(self, command: str) -> "Any":
        """One of the person's check commands, through the same gate as any shell call; its start and end are shown like the model's calls."""
        gate = self.gate
        args = {"command": command, "timeout": gate.timeout}
        if self.permissions is not None:
            self.permissions.approve("shell_command", args)       # the person listed this exact command: it runs without asking, deny rules still hold
        call = ParsedCall("call_gate_" + uuid.uuid4().hex[:10], "shell_command", args)
        self._emit({"type": "tool_start", "call_id": call.call_id, "name": "shell_command", "arguments": args, "effect": "irreversible", "gate": True})
        result = self._execute(call, [False], loop_check=False)
        found = read_result(command, result.output, result.decision, result.is_error)
        shown = result.output if isinstance(result.output, str) else json.dumps(result.output, ensure_ascii=False, default=str)
        self._emit({"type": "tool_end", "call_id": call.call_id, "name": "shell_command", "status": "completed" if found.ok else "failed",
                    "decision": result.decision, "output": self._stringify("shell_command", shown), "gate": True, "ok": found.ok})
        return found

    def _finish_turn(self, turn: AgentTurn, run_turns: List[AgentTurn]) -> None:
        self.turns.append(turn)
        run_turns.append(turn)
        if self.on_turn_end:
            self.on_turn_end(turn)
        if self.hooks:
            self.hooks.trigger_event("turn_end", {"turn": turn.turn_index, "tool_calls": len(turn.tool_calls)})
