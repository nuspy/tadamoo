"""The two brains of the voice and the one interface the sessions use.

`respond_stream(text, source="mic", context_note="")` yields text chunks to be spoken; the session cuts them into sentences. `context_note` is
read by the direct brain for this turn only (the interruption manager's "you were saying..."); the harness leaves it out. `ask_stream(text)` yields the
full answer text, for what is read on a screen (analyses, Telegram, the copilot). `source` says where the words came from: only "mic", the
person's own microphone, can answer an approval question.

DIRECT: TaDaMoo's own OpenAI-compatible server on loopback, no tools, a short rolling context. The system message is the voice base prompt,
the personality's block, and the notes TaDaMoo recalls for the request (`/api/personas/<slug>/compose`, fenced there as data). The passages of the knowledge archives
the session chose (`rag_client.Knowledge`, one for each session) go after the person's words in the last message, as a data block, and are not kept in the history.
HARNESS: an agent conversation of TaDaMoo (`/api/agent/sessions`), with its permissions, Rule of Two and tools; the server gives every turn
the voice's own permission level, and the voice never asks for one. The voice never reads its
code, commands, tool output or reasoning: it says one sentence built from the counts of what the turn did (`spoken.what_was_done`), or, when
the agent only answered, the answer made speakable. The full text stays on the screen (`last_exchange`). An approval question is put by voice
only for a file change (`spoken.FILE_TOOLS`); everything else (phone calls, payments, a command, orders found in outside text, the Rule of Two)
is left on the screen, and it never holds the voice: the next words withdraw it (the agent is told no and goes on) and are a new message, and a
session that closes withdraws it too. A question card of the agent (`ask_user`) is read aloud with its choices; the next words are the answer.

LANGUAGE: the session tells its brain the language of the answer with `set_reply_language(name, code)`. The direct brain gets "Reply in <name>." in its
system message; and, once for each change, one line `[state] reply_language=<code>` (callbridge/language_session.py `state_note`) after the notes
of the turn, which is the last thing before the person's words and so never part of a cached prefix. The harness has no field for it: the line goes in
front of the person's message in the turn that follows the change, and again when a new conversation is made."""
from __future__ import annotations

import collections
import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field

from tadamoo.local_time import local_now, local_time_line

from . import call_tools, spoken, voice_style
from .config import Config
from .language_follow import iso
from .language_session import state_note
from .tadamoo_api import ApiError, TadamooApi

log = logging.getLogger("callbridge.brains")

MODES = ("direct", "harness")
# The spoken answer runs in the server's technical session, so it does not wait behind a conversation's long turn; a server without one serves it as usual.
SIDE = {"cache_slot": "side", "side_use": "voice_reply"}   # the name in tadamoo/side_uses.py


def _with_effort(extra: dict, cfg) -> dict:
    """The request's extra fields with the voice's reasoning level, when one is chosen (Voice/Avatar > Common, under the brain)."""
    effort = str(getattr(cfg, "brain_effort", "") or "")
    return {**extra, "reasoning_effort": effort} if effort else extra
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")
_NAME = re.compile(r"[^A-Za-z0-9._-]")


@dataclass
class Exchange:
    """One turn, for the screen: what the person said, the full answer, what was spoken, who answered."""
    user: str
    reply: str
    spoken: str
    mode: str
    at: float = field(default_factory=time.time)
    error: str = ""
    note: str = ""                    # about the knowledge archives: which were used, or why the search was not complete


def _api_of(cfg: Config, given) -> TadamooApi:
    return given if given is not None else TadamooApi(cfg.tadamoo_base_url, cfg.tadamoo_token)


def _persona_slug(value) -> str:
    return value if isinstance(value, str) and _SLUG.match(value) else ""


def _error_line(e: ApiError, lang: str) -> str:
    key = "down" if e.status == 0 else "not_ready" if e.status == 503 else "no_answer" if e.status in (502, 504) else "refused"
    log.warning("voice: the brain's request failed (%s): %s", e.status, e)
    return spoken.saying(key, lang)


# ------------------------------------------------------------------------------------------------ direct
class DirectBrain:
    mode = "direct"

    def __init__(self, cfg: Config, api=None, sink: Callable[[Exchange], None] | None = None) -> None:
        self.cfg = cfg
        self._api = api
        self._sink = sink or (lambda _e: None)
        self._persona = ""
        self._lang = cfg.default_lang
        self._reply_lang = ""
        self._history: list[dict] = []
        self._lock = threading.Lock()
        self.clock = local_now           # the person's local time, told to the model with each request (24-hour clock)
        self.knowledge = None            # the archives of the one conversation this brain serves (a call's own brain); a shared brain never holds one: sessions pass theirs
        self.tools = None                # the read-only tools a call's brain may run (call_tools.CallTools); None: it only talks

    # -- session hooks the sessions call when they exist
    def begin_session(self, persona=None) -> None:
        self._persona = _persona_slug(persona)
        self.reset_session()

    def reset_session(self) -> bool:
        with self._lock:
            self._history = []
        return True

    def set_reply_language(self, name: str) -> None:
        self._reply_lang = name or ""
        self._lang = spoken.language_of(name)

    def end(self) -> None:
        pass

    # -- the prompt
    def compose(self, api, text: str) -> tuple[str, str]:
        """(personality block, recalled notes and archive passages) for this request; empty when no personality is chosen."""
        slug = self._persona or _persona_slug(self.cfg.brain_persona)
        if not slug:
            return "", ""
        got = api.post(f"/api/personas/{slug}/compose", {"goal": text[:2000]})
        return str(got.get("system") or ""), str(got.get("memory") or "")

    def messages(self, api, text: str, note: str = "", reply_language: str = "", tail: str = "") -> list[dict]:
        """`tail`: the passages of the archives, put after the person's words in the last message (never in the system message, so the cached prefix stays) and not kept in the history."""
        persona, memory = self.compose(api, text)
        parts = [self.cfg.direct_system_prompt.strip()]
        if persona.strip():
            parts.append(persona.strip())
        parts.append(voice_style.instructions(self.cfg))                        # "" unless the voice that speaks has expression controls
        if reply_language or self._reply_lang:
            parts.append(f"Reply in {reply_language or self._reply_lang}.")
        if memory.strip():
            parts.append(memory.strip())
        if note.strip():
            parts.append(note.strip())
        keep = max(0, int(self.cfg.direct_history_turns)) * 2
        with self._lock:
            history = self._history[-keep:] if keep else []
        # the local time goes in the last message only, like the archives' passages: the cached prefix stays, and the history keeps the words alone
        said = f"{local_time_line(self.clock())}\n\n{text}"
        return [{"role": "system", "content": "\n\n".join(p for p in parts if p)}, *history, {"role": "user", "content": f"{said}\n\n{tail}" if tail else said}]

    # -- the interface
    def respond_stream(self, text: str, source: str = "mic", context_note: str = "", reply_language: str = "", knowledge=None) -> Iterator[str]:
        api = _api_of(self.cfg, self._api)
        raw: list[str] = []
        said: list[str] = []
        error = ""
        stripper = spoken.CodeStripper()
        tail, note = "", ""
        k = knowledge or self.knowledge
        if k is not None and k.enabled:
            found = k.fetch(text, how="speech")                   # inside the function's time budget; late or failed: no passages, and the note says so
            tail, note = found.block, ("; ".join(p for p in ("archives: " + ", ".join(found.names) if found.names else "", found.marker) if p))
        try:
            for piece in self._answer(api, self.messages(api, text, context_note, reply_language, tail)):
                raw.append(piece)
                clean = stripper.feed(piece)
                if clean:
                    said.append(clean)
                    yield clean
        except ApiError as e:
            error = str(e)
            line = _error_line(e, self._lang)
            said.append(line)
            yield line
        finally:
            reply = "".join(raw)
            if reply and not error:
                with self._lock:
                    self._history += [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
            self._sink(Exchange(text, reply or error, "".join(said), "direct", error=error, note=note))

    def _answer(self, api, messages: list[dict]) -> Iterator[str]:
        """The text pieces of the answer. With tools, a request for them is run and the model goes on with the result, a few times at most."""
        extra = _with_effort(SIDE, self.cfg)
        kw = {"max_tokens": int(self.cfg.direct_max_tokens) or None, "temperature": float(self.cfg.direct_temperature)}
        if self.tools is None or not self.tools.names:
            yield from api.chat_stream(messages, extra=extra, **kw)
            return
        extra = {**extra, "tools": self.tools.schemas()}
        for turn in range(call_tools.MAX_ROUNDS + 1):
            asked, said = [], []
            for kind, value in api.chat_events(messages, extra=extra if turn < call_tools.MAX_ROUNDS else {k: v for k, v in extra.items() if k != "tools"}, **kw):
                if kind == "text":
                    said.append(value)
                    yield value
                else:
                    asked = value
            if not asked:
                return
            messages = [*messages, {"role": "assistant", "content": "".join(said) or None,
                                    "tool_calls": [{"id": c["id"] or f"call_{i}", "type": "function", "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}}
                                                   for i, c in enumerate(asked)]},
                        *({"role": "tool", "tool_call_id": c["id"] or f"call_{i}", "content": self.tools.run(c["name"], c["arguments"])} for i, c in enumerate(asked))]

    def ask_stream(self, text: str, source: str = "remote") -> Iterator[str]:
        """The full answer for a screen or an analysis: the model alone, no personality, no memory, no history, nothing spoken-style."""
        api = _api_of(self.cfg, self._api)
        yield from api.chat_stream([{"role": "user", "content": text}], max_tokens=int(self.cfg.direct_max_tokens) * 8 or None)


# ------------------------------------------------------------------------------------------------ harness
class HarnessBrain:
    mode = "harness"

    def __init__(self, cfg: Config, api=None, sink: Callable[[Exchange], None] | None = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> None:
        self.cfg = cfg
        self._api = api
        self._sink = sink or (lambda _e: None)
        self._sleep, self._clock = sleep, clock
        self._lang = cfg.default_lang
        self._persona = ""
        self._sid = ""
        self._expression_told = ""       # the conversation that was told about voice tags
        self._made: tuple = ()           # (persona, workspace) the conversation was made with
        self._cursor = 0
        self._turn = ""
        self._facts = spoken.Facts()
        self._pending: dict | None = None
        self._lock = threading.Lock()

    # -- hooks
    def begin_session(self, persona=None) -> None:
        self._persona = _persona_slug(persona)

    def reset_session(self) -> bool:
        self._sid, self._turn, self._pending, self._cursor = "", "", None, 0
        return True

    def set_reply_language(self, name: str) -> None:
        self._lang = spoken.language_of(name)

    def end(self) -> None:
        pass

    @property
    def pending(self) -> dict | None:
        """What waits for the person, for the screen: {"voice": whether it can be answered by voice, "tool"}."""
        p = self._pending
        return None if p is None else {"voice": p["voice"], "tool": p.get("tool", "")}

    # -- the conversation
    def _wanted(self) -> tuple:
        return (self._persona or _persona_slug(self.cfg.brain_persona), str(self.cfg.brain_workspace or ""), tuple(getattr(self.cfg, "brain_archives", ()) or ()),
                str(getattr(self.cfg, "brain_effort", "") or ""))

    def _ensure(self, api) -> None:
        want = self._wanted()
        if self._sid and want[1:3] != self._made[1:3]:              # another folder or other archives: another conversation
            self.reset_session()
        if self._sid:
            if want[0] != self._made[0]:
                api.post(f"/api/agent/sessions/{self._sid}/persona", {"persona": want[0]})
            if want[3] != self._made[3]:
                api.post(f"/api/agent/sessions/{self._sid}/effort", {"level": want[3]})
            self._made = want
            return
        body = {"title": "Voice", "persona": want[0]}
        if want[3]:
            body["effort"] = want[3]
        if want[1]:
            body["workspace"] = want[1]
        if want[2]:
            body["knowledge"] = list(want[2])                       # the conversation's own archives (ids), besides its project's
        made = api.post("/api/agent/sessions", body)
        self._sid = str((made.get("session") or {}).get("id") or "")
        if not self._sid:
            raise ApiError("TaDaMoo did not make a conversation")
        self._made, self._cursor = want, 0

    def _events(self, api) -> dict:
        data = api.get(f"/api/agent/sessions/{self._sid}/events?after={self._cursor}")
        nxt = data.get("next")
        if isinstance(nxt, int):
            self._cursor = nxt
        return data

    def _mine(self, e: dict) -> bool:
        return not e.get("turn") or not self._turn or e.get("turn") == self._turn

    def _apply(self, e: dict) -> str:
        """Takes one event into the facts; returns "ask", "blocked" or "done" when the turn needs the voice to speak, else ""."""
        if not self._mine(e):
            return ""
        kind = e.get("event")
        facts = self._facts
        if kind == "agent":
            d = e.get("data") if isinstance(e.get("data"), dict) else {}
            if d.get("type") == "tool_start":
                facts.tool_start(str(d.get("call_id") or ""), str(d.get("name") or ""), d.get("arguments"))
            elif d.get("type") == "tool_end":
                facts.tool_end(str(d.get("call_id") or ""), str(d.get("name") or ""), str(d.get("status") or ""))
        elif kind == "delta" and e.get("kind") != "reasoning":
            facts.reply += str(e.get("text") or "")
        elif kind == "ask":
            self._pending = self._pending_of(e)
            return "card" if self._pending["card"] else "ask"
        elif kind == "blocked":
            return "blocked"
        elif kind == "done":
            facts.stop = str(e.get("stop_reason") or "")
            facts.error = bool(e.get("error"))
            facts.asked = facts.stop == "asked"
            final = e.get("final")
            if isinstance(final, str) and final.strip():
                facts.reply = final
            return "done"
        return ""

    @staticmethod
    def _pending_of(e: dict) -> dict:
        options = [str(o.get("value")) for o in e.get("options") or [] if isinstance(o, dict)]
        args = e.get("arguments") if isinstance(e.get("arguments"), dict) else {}
        voice = (e.get("mode") == "confirm" and e.get("kind") == "permission" and e.get("tool") in spoken.FILE_TOOLS
                 and not (e.get("hook") or e.get("instructions") or e.get("rule_of_two")) and "confirm" in options)
        name = _NAME.sub("", str(args.get("path") or "").replace("\\", "/").rsplit("/", 1)[-1])[:40]
        questions = e.get("questions") if isinstance(e.get("questions"), list) else []
        return {"id": str(e.get("id") or ""), "voice": voice, "tool": str(e.get("tool") or ""), "options": options, "name": name,
                "card": bool(questions) or e.get("mode") == "question", "questions": questions, "question": str(e.get("question") or "")}

    def _wait(self, api) -> Iterator[tuple[str, str]]:
        """Reads the session's events until the turn ends, asks, is blocked or the wait runs out: yields (what, sentence) once."""
        deadline = self._clock() + float(self.cfg.agent_max_wait_s)
        while True:
            data = self._events(api)
            for e in data.get("events") or []:
                what = self._apply(e)
                if what:
                    yield what, ""
                    return
            if self._clock() > deadline:
                yield "timeout", ""
                return
            self._sleep(float(self.cfg.agent_poll_s))

    def _finish(self, api, text: str, source: str, full: bool) -> Iterator[str]:
        lang = self._lang
        for what, _ in self._wait(api):
            if what == "card":
                said = self._facts.reply if full else spoken.plain_speech(self._facts.reply)
                said = said + "." if said and said[-1] not in ".!?…" else said
                line = " ".join(x for x in (said, spoken.question_aloud(self._pending, lang)) if x)
                self._pending, self._turn = None, ""                   # the card ends the turn: the next words are its answer
                yield line
                self._sink(Exchange(text, self._facts.reply, line, "harness"))
                return
            if what == "ask":
                p = self._pending
                if p["voice"] and source == "mic" and not full:
                    line = spoken.saying("ask_file_named", lang).format(name=p["name"]) if p["name"] else spoken.saying("ask_file", lang)
                    yield line
                    self._sink(Exchange(text, self._facts.reply, line, "harness"))
                else:
                    p["voice"] = False
                    line = spoken.saying("screen_go", lang)
                    yield line
                    self._sink(Exchange(text, self._facts.reply, line, "harness"))
                return
            if what == "blocked":
                line = spoken.saying("screen", lang)
            elif what == "timeout":
                line = spoken.saying("busy", lang)
                self._turn = ""
            else:
                line = self._facts.reply if full else spoken.what_was_done(self._facts, lang)
                self._turn = ""
            yield line
            self._sink(Exchange(text, self._facts.reply, line, "harness"))

    def _answer(self, api, text: str, source: str) -> Iterator[str] | None:
        """The turn is waiting for an answer. Returns the sentences to say, or None when `text` is a new message instead."""
        p = self._pending
        lang = self._lang
        if not p["voice"]:
            self.release_pending(api)                               # left on the screen: going on withdraws it, the words are a new message
            return None
        if source != "mic":
            return iter([spoken.saying("not_mic", lang)])
        verdict = spoken.parse_yes_no(text)
        if verdict is None:
            return iter([spoken.saying("ask_again", lang)])
        value = "confirm" if verdict else ("cancel" if "cancel" in p["options"] else "")
        api.post(f"/api/agent/sessions/{self._sid}/answer", {"ask": p["id"], "value": value})
        self._pending = None
        ack = spoken.saying("allowed" if verdict else "denied", lang)
        return self._ack_then_finish(api, text, ack)

    def release_pending(self, api=None) -> bool:
        """Withdraws an approval that still waits (the agent is told no and goes on; its card closes). True when there was one."""
        p = self._pending
        if p is None or not self._sid:
            return False
        api = api or _api_of(self.cfg, self._api)
        try:
            data = self._events(api)
            if not any(e.get("event") == "answered" and e.get("ask") == p["id"] for e in data.get("events") or []):
                api.post(f"/api/agent/sessions/{self._sid}/answer", {"ask": p["id"], "value": "cancel" if "cancel" in p["options"] else ""})
        except ApiError as e:
            log.warning("voice: the waiting approval was not withdrawn: %s", e)
        self._pending, self._turn = None, ""
        return True

    def _ack_then_finish(self, api, text: str, ack: str) -> Iterator[str]:
        yield ack
        yield from self._finish(api, text, "mic", False)

    def respond_stream(self, text: str, source: str = "mic", full: bool = False, state: str = "") -> Iterator[str]:
        """`state`: a `[state]` line for the agent, sent in front of `text` in this message only."""
        api = _api_of(self.cfg, self._api)
        lang = self._lang
        try:
            if self._pending is not None and self._sid:
                said = self._answer(api, text, source)
                if said is not None:
                    yield from said
                    return
            self._ensure(api)
            self._facts = spoken.Facts()
            expression = voice_style.instructions(self.cfg)
            if expression and self._expression_told != self._sid:       # once for each conversation, like the reply language
                state = "\n".join(p for p in (f"[state] voice_expression: {expression}", state) if p)
                self._expression_told = self._sid
            sent = api.post(f"/api/agent/sessions/{self._sid}/send", {"text": f"{state}\n{text}" if state else text})
            self._turn = str(sent.get("turn") or "")
            yield from self._finish(api, text, source, full)
        except ApiError as e:
            line = _error_line(e, lang)
            self._sink(Exchange(text, str(e), line, "harness", error=str(e)))
            yield line

    def ask_stream(self, text: str, source: str = "remote") -> Iterator[str]:
        return self.respond_stream(text, source, full=True)


# ------------------------------------------------------------------------------------------------ the switch
class ModeBrain:
    """What a session talks to: the direct brain or the harness, whichever is the current mode. A voice command, the Voice tab or a hotkey chooses."""

    def __init__(self, cfg: Config, direct=None, harness=None, mode: str = "", log_: collections.deque | None = None) -> None:
        self.cfg = cfg
        self._log = log_ if log_ is not None else collections.deque(maxlen=20)
        self.direct = direct if direct is not None else DirectBrain(cfg, sink=self._log.append)
        self.harness = harness if harness is not None else HarnessBrain(cfg, sink=self._log.append)
        self.mode = mode if mode in MODES else (cfg.brain_mode if cfg.brain_mode in MODES else "direct")
        self._reply_name = ""             # the language of the answer, as this session was told
        self._reply_code = ""
        self._told = ""                   # the language the brain was last given a `[state]` line for
        self.knowledge = None             # the archives of THIS session (rag_client.Knowledge); the shared brains never hold one

    def fork(self, mode: str = "") -> "ModeBrain":
        """A brain for one session: the same two brains and the same log, its own mode (the configured one when `mode` is empty) and its own archives."""
        child = ModeBrain(self.cfg, self.direct, self.harness, mode, self._log)
        child.knowledge = self.new_knowledge()
        return child

    def new_knowledge(self):
        """The archives of a new session of the avatar or the voice chat, or None when none are chosen: the person talking to the assistant, nobody else listening."""
        archives = tuple(getattr(self.cfg, "brain_archives", ()) or ())
        if not archives:
            return None
        from .rag_client import Knowledge
        return Knowledge(self.cfg, "avatar", archives, alone=True)

    @property
    def current(self):
        return self.harness if self.mode == "harness" else self.direct

    def set_mode(self, mode: str) -> bool:
        if mode not in MODES:
            return False
        self.mode = mode
        return True

    def _state_line(self) -> str:
        """The `[state]` line for the next message: once for each language the session was told, "" when the brain already has it."""
        if not self._reply_code or self._reply_code == self._told:
            return ""
        self._told = self._reply_code
        return state_note(self._reply_code)

    def respond_stream(self, text: str, source: str = "mic", context_note: str = "") -> Iterator[str]:
        line = self._state_line()
        note = "\n".join(p for p in (context_note, line) if p)
        if self.mode == "direct":
            if note or self._reply_name or self.knowledge is not None:
                return self.current.respond_stream(text, source, context_note=note, reply_language=self._reply_name, knowledge=self.knowledge)
            return self.current.respond_stream(text, source)
        return self.current.respond_stream(text, source, state=note) if note else self.current.respond_stream(text, source)

    def ask_stream(self, text: str, source: str = "remote") -> Iterator[str]:
        return self.current.ask_stream(text, source)

    def begin_session(self, persona=None) -> None:
        self.direct.begin_session(persona)
        self.harness.begin_session(persona)

    def reset_session(self) -> bool:
        self._told = ""                   # a new conversation has not heard the language yet
        return bool(self.direct.reset_session() & self.harness.reset_session())

    def set_reply_language(self, name: str, code: str = "") -> None:
        """`name` is how the answer language is written for the model ("French"); `code` its ISO code, for the `[state]` line."""
        self.direct.set_reply_language(name)
        self.harness.set_reply_language(name)
        self._reply_name, self._reply_code = name or "", iso(code)

    def end(self) -> None:
        self.direct.end()
        self.harness.end()

    def state(self) -> dict:
        last = self._log[-1] if self._log else None
        return {"mode": self.mode, "default_mode": self.cfg.brain_mode, "persona": self.cfg.brain_persona,
                "pending": self.harness.pending, "last": asdict(last) if last else None, "exchanges": [asdict(x) for x in list(self._log)[-5:]]}


def make_brain(cfg: Config) -> ModeBrain:
    """The brain of a process: both brains, in the mode the settings choose."""
    return ModeBrain(cfg)
