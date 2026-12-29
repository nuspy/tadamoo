"""A client for each function: it asks the provider the function is pointed at, and falls back only to a route as local or more.

`RoutedClient` has the same `chat_completion` as `TadamooClient`, so the agent's loop, the summaries and the judges use it
without knowing where the words come from. With nothing assigned it IS the loaded model of this TaDaMoo. With a provider
assigned it speaks that provider's dialect (OpenAI-compatible, Anthropic, a command-line agent for text), translates the
reasoning level, counts the tokens against the provider's daily cap and refuses, with the reason, what the registry's rules
do not allow. Errors are the same `TadamooError`s the loop already knows how to retry.

A call that the chosen route does not take never moves to another model by itself: the conversation tells the person which model did not
answer and they pick one of the others, or none (`Handover`); `on_route` tells the conversation who answered when it is not the chosen route.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional

import requests

from tadamoo.client import TadamooError, _collect_stream
from tadamoo.longform import GENERAL_REPLY_TOKENS
from tadamoo import side_uses
from tadamoo.llm import functions, power, technical
from tadamoo.llm.profile import ASSUMED_WINDOW, RouteProfile, route_profile
from tadamoo import min_context
from tadamoo.llm.usage import UsageLog, counts
from tadamoo.llm.store import Ledger, SecureRegistry, is_local, runs_here
from tadamoo.llm.switch_gate import GATE
from tadamoo.llmswitch import reasoning
from tadamoo.llmswitch.providers import TYPES

log = logging.getLogger("tadamoo.llm")

ANTHROPIC_VERSION = "2023-06-01"
THIS_SERVER_ONLY = ("end_turn_bias", "repetition_penalty", "cache_slot", "side_use")      # options only the loaded model's server understands (a sampling option, the slot a call runs in)


class NotAllowed(TadamooError):
    """The route is not allowed (a daily cap, a provider that cannot do the work): not worth trying again."""

    def __init__(self, message: str) -> None:
        super().__init__(400, message)


class NoModel(TadamooError):
    """The local engine is where the call goes and no model is loaded in it (and none could be loaded for the call)."""

    def __init__(self) -> None:
        super().__init__(503, "No model is loaded in the local engine")


ASK_KIND = "llm_handover"
USE, LATER, STOP, MANUAL, RETRY = "use:", "later", "stop", "manual", "retry"      # the answers to "this model did not answer": use that one, not now, do not do the task, I change it by hand, ask the same one again
LOCAL_ROUTE = "local"                                             # how the local engine is named in an answer and in what is kept
LATER_S = 600.0                                                   # after "not now" the question is not put again for this long
MAX_CHOICES = 6
_UNSET: Any = object()


class Handover:
    """What the person chose, in this process, when a model did not answer. No call ever moves to another model by itself: the person is told
    which model did not answer and picks one of the others, or none. A conversation is one process, so the model they picked takes the later
    calls the chosen one does not take, for every function of the conversation, without asking again. Where nobody can be asked (the server's
    own jobs, a run nobody watches) the call stays where the person pointed it."""

    def __init__(self) -> None:
        self.use: Optional[str] = None                # the route picked for this conversation: a provider id, or LOCAL_ROUTE
        self.not_before = 0.0                         # "not now": no question until this time
        self.lock = threading.Lock()                  # one question at a time: a call that waited behind it reads the answer

    def reset(self) -> None:
        self.use, self.not_before = None, 0.0


handover = Handover()


def _lines(resp: "requests.Response"):
    for raw in resp.iter_lines():
        yield raw + b"\n"


def _http_error(prov: Dict[str, Any], resp: "requests.Response") -> TadamooError:
    try:
        detail = resp.json().get("error", {})
        detail = detail.get("message") if isinstance(detail, dict) else str(detail)
    except ValueError:
        detail = ""
    return TadamooError(resp.status_code, f"{prov.get('name') or prov.get('id')}: {detail or 'HTTP ' + str(resp.status_code)}")


# -- Anthropic: the messages and the tools in its own shape ----------------------------------------------------

def to_anthropic(messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]], cache: bool = False) -> Dict[str, Any]:
    """Anthropic's shape of a request. With `cache`, the end of the tool list and the end of the system text are marked as cache points:
    the stable start of the prompt, which is read from the provider's cache on the next call instead of being paid for again."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system" and isinstance(m.get("content"), str))
    out: List[Dict[str, Any]] = []
    for m in messages:
        role = m["role"]
        if role == "system":
            continue
        if role == "assistant":
            blocks: List[Dict[str, Any]] = []
            if m.get("content"):
                blocks.append({"type": "text", "text": m["content"]})
            for tc in m.get("tool_calls") or []:
                fn = tc["function"]
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                blocks.append({"type": "tool_use", "id": tc.get("id") or "call", "name": fn["name"], "input": args})
            out.append({"role": "assistant", "content": blocks or [{"type": "text", "text": ""}]})
        elif role == "tool":
            block = {"type": "tool_result", "tool_use_id": m.get("tool_call_id"), "content": str(m.get("content") or "")}
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list) and out[-1]["content"][0].get("type") == "tool_result":
                out[-1]["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
        else:
            text = m.get("content")
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], str):
                out[-1]["content"] += "\n\n" + str(text)
            else:
                out.append({"role": "user", "content": text if isinstance(text, (str, list)) else str(text)})
    body: Dict[str, Any] = {"messages": out}
    mark = {"cache_control": {"type": "ephemeral"}}
    if system:
        body["system"] = [{"type": "text", "text": system, **mark}] if cache else system
    if tools:
        body["tools"] = [{"name": t["function"]["name"], "description": t["function"].get("description", ""),
                          "input_schema": t["function"].get("parameters") or {"type": "object", "properties": {}}} for t in tools]
        if cache:
            body["tools"][-1].update(mark)
    return body


def from_anthropic(data: Dict[str, Any]) -> Dict[str, Any]:
    text, calls = [], []
    for block in data.get("content") or []:
        if block.get("type") == "text":
            text.append(block.get("text", ""))
        elif block.get("type") == "tool_use":
            calls.append({"id": block.get("id"), "type": "function", "function": {"name": block.get("name"), "arguments": json.dumps(block.get("input") or {})}})
    message: Dict[str, Any] = {"role": "assistant", "content": "".join(text) or None}
    if calls:
        message["tool_calls"] = calls
    stop = data.get("stop_reason")
    usage = data.get("usage") or {}
    finish = "tool_calls" if calls else {"end_turn": "stop", "max_tokens": "length", "stop_sequence": "stop"}.get(stop, "stop")
    read, written = int(usage.get("cache_read_input_tokens") or 0), int(usage.get("cache_creation_input_tokens") or 0)
    prompt = usage.get("input_tokens", 0) + read + written                  # input_tokens leaves out what the cache served or stored
    result = {"choices": [{"index": 0, "message": message, "finish_reason": finish}],
              "usage": {"prompt_tokens": prompt, "completion_tokens": usage.get("output_tokens", 0),
                        "total_tokens": prompt + usage.get("output_tokens", 0)}}
    if read:
        result["usage"]["prompt_tokens_details"] = {"cached_tokens": read}
    return result


# -- Anthropic: a JSON answer ------------------------------------------------------------------------------------

JSON_DIRECTIVE = "Answer with one JSON value only: no text before or after it and no code fence."


def json_format(response_format: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """{"schema": dict or None} for an OpenAI-style `response_format` that asks for JSON, else None."""
    if not isinstance(response_format, dict) or response_format.get("type") not in ("json_schema", "json_object"):
        return None
    schema = (response_format.get("json_schema") or {}).get("schema") if response_format["type"] == "json_schema" else None
    return {"schema": schema if isinstance(schema, dict) else None}


def with_json_directive(body: Dict[str, Any]) -> Dict[str, Any]:
    """The request with the one-line instruction to answer in JSON added to its system text."""
    system = body.get("system")
    if isinstance(system, list):
        system = [*system, {"type": "text", "text": JSON_DIRECTIVE}]
    else:
        system = (system + "\n\n" if system else "") + JSON_DIRECTIVE
    return {**body, "system": system}


def with_json_format(body: Dict[str, Any], asked: Dict[str, Any]) -> Dict[str, Any]:
    """The request asking for JSON in Anthropic's words: a schema goes in `output_config.format`, and a bare JSON object (which has no
    form there) becomes the instruction."""
    out = dict(body)
    if asked["schema"] is not None:
        config = dict(out.get("output_config") or {})
        config["format"] = {"type": "json_schema", "schema": asked["schema"]}
        out["output_config"] = config
        return out
    return with_json_directive(out)


def json_in(text: str) -> Optional[str]:
    """The JSON value inside `text` (the whole of it, a fenced block, or the first object or array in the prose) as compact text, else None."""
    decoder = json.JSONDecoder()
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S | re.I)
    for candidate in ([text] if not fence else [text, fence.group(1).strip()]):
        try:
            json.loads(candidate)
            return candidate
        except ValueError:
            pass
    for at in (m.start() for m in re.finditer(r"[\[{]", text)):
        try:
            value, end = decoder.raw_decode(text, at)
        except ValueError:
            continue
        if isinstance(value, (dict, list)):
            return text[at:end]
    return None


def keep_the_json(result: Dict[str, Any]) -> None:
    """Make the answer of a call that asked for JSON the JSON alone: prose around it or a fence is taken off. Left as it is when none is found."""
    message = result["choices"][0]["message"]
    content = message.get("content")
    if isinstance(content, str):
        found = json_in(content)
        if found is not None:
            message["content"] = found


class RoutedClient:
    def __init__(self, function: str, registry: SecureRegistry, local: Any, ledger: Optional[Ledger] = None,
                 level: str = reasoning.INHERIT, session: Optional[requests.Session] = None, loader: Any = None, usage: Optional[UsageLog] = None) -> None:
        functions.spec(function)
        self.usage = usage                                   # where the tokens of each call are written (None: nowhere, as in a test)
        self.loader = loader                                 # QwenLoader: makes sure the model is there before this server is used
        self.function, self.registry, self.local = function, registry, local
        self.ledger = ledger or Ledger()
        self.level = level
        self.http = session or requests.Session()
        self.last_provider: Optional[str] = None            # who answered the last call, for the page and the audit
        self.ask_handover: Optional[Callable[[Dict[str, Any]], str]] = None       # puts "may this other provider take the call?" to the person; None: nobody to ask
        self.on_route: Optional[Callable[[Dict[str, Any]], None]] = None          # told when another route than the chosen one answers, and when the chosen one is back
        self._route_told: Any = _UNSET
        self.serves = "executor"                             # for a client of `technical`: the function of the conversation it works for

    # the loaded model's own client carries these; the loop reads them
    @property
    def base_url(self) -> str:
        return getattr(self.local, "base_url", "")

    def metrics(self, *a: Any, **k: Any) -> Any:
        return self.local.metrics(*a, **k)

    def _session_here(self) -> int:
        """The tokens of the loaded model's own technical session (0: it has none)."""
        ask = getattr(self.local, "side_context", None)
        return int(ask()) if callable(ask) else 0

    def _side_place(self, use: Optional[str], here: Optional[int] = None) -> str:
        """Where a quick job of this client runs (tadamoo/llm/technical.py)."""
        here = self._session_here() if here is None else here
        return technical.place(self.registry, self.function, use, here > 0, self.serves)

    def side_context(self, use: Optional[str] = None) -> int:
        """The tokens the technical session holds for the quick job `use` of this function, wherever it runs; 0 when there is none for it."""
        here = self._session_here()
        place = self._side_place(use, here)
        if place == technical.HERE:
            return here
        return technical.window(self.profile(place).context_window or self._loaded_with(place)) if place != technical.ORDINARY else 0

    def side_leaves_pc(self, use: Optional[str] = None) -> bool:
        """Whether the quick job `use` of this function is sent outside this PC."""
        place = self._side_place(use)
        return place not in (technical.HERE, technical.ORDINARY) and technical.outside(self.registry, place)

    def _side_call(self, call: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """A call that asks for the technical session, made where that session is; None when it is an ordinary call of this function. On a
        provider it is a request of the function `technical`: its provider, its thinking level, its line in the usage log."""
        extra = call["extra"] or {}
        if extra.get("cache_slot") not in ("side", "side_only"):
            return None
        use = extra.get("side_use")
        place = self._side_place(use if isinstance(use, str) else None)
        if place == technical.ORDINARY:
            return None
        if place == technical.HERE:
            if self._route_here_now():
                return None                                  # this function is on the loaded model: the ordinary path takes it there
            GATE.wait("technical")
            self.last_provider = None
            return self.local.chat_completion(**{k: v for k, v in call.items() if k != "on_delta" or v is not None})
        if self.function == "technical":
            return self._routed(**call)
        quick = RoutedClient("technical", self.registry, self.local, self.ledger, level="none", session=self.http, loader=self.loader, usage=self.usage)
        result = quick._routed(**call)
        self.last_provider = quick.last_provider
        return result

    def _route_here_now(self) -> bool:
        return self.registry.resolve_route(self.function)[0] is None

    def context_window(self, *a: Any, **k: Any) -> Any:
        """The window the agent plans by, for the route a call of this function takes now (the model the person picked when the chosen one
        did not answer included): the one the person gave that provider, else the one it is loaded with when TaDaMoo loads it (llama-server), else
        ASSUMED_WINDOW (the loaded model's window is not a provider's); the loaded model's own when the call goes to it."""
        pid = self._route_now()
        if pid is None:
            return self.local.context_window(*a, **k)
        return self.profile(pid).context_window or self._loaded_with(pid) or max(ASSUMED_WINDOW, min_context.minimum())

    def _large_enough(self, pid: str, extra: Optional[Dict[str, Any]]) -> None:
        """Refuses a call to a provider whose context is known and under the least a conversation works with. The technical session's quick jobs
        (the function `technical`, or a call that asks for its slot) are the only ones left out."""
        if self.function == "technical" or (extra or {}).get("cache_slot"):
            return
        window = self.profile(pid).context_window or self._loaded_with(pid)
        if min_context.too_small(window):
            raise NotAllowed(min_context.message(window, self._name(pid)))

    def _loaded_with(self, pid: str) -> int:
        """The context a provider's model is loaded with, from the settings TaDaMoo starts it with; 0 for a provider it does not start."""
        prov = self.registry._find(self.registry.load(), pid) or {}
        if prov.get("type") != "llamacpp":
            return 0
        try:
            from serve import llamacpp
            running = llamacpp.get().status()
            return int(running.get("context_per_slot") or llamacpp.get().settings().get("ctx") or 0)
        except Exception:
            return 0

    def length_limit(self, *a: Any, **k: Any) -> int:
        """How long a reply the route a call of this function takes now writes well, in tokens (0: not known): the provider's own number from its
        record, or the loaded model's (written by hand in its record, else measured) when the call goes to it. Nothing is shared between routes."""
        pid = self._route_now()
        if pid is None:
            ask = getattr(self.local, "length_limit", None)
            return int(ask(*a, **k)) if callable(ask) else 0
        return int(self.profile(pid).reply_length or 0)

    def _route_now(self) -> Optional[str]:
        """The route a call of this function goes to now: the one that answered its last call, else the one the person pointed it at."""
        return self.registry.resolve_route(self.function)[0] if self._route_told is _UNSET else self._route_told

    def profile(self, pid: Optional[str] = None) -> RouteProfile:
        """What the route this function is pointed at (or the provider `pid`) can do. The loaded model has the plain profile."""
        data = self.registry.load()
        pid = pid or (data.get("assignments") or {}).get(self.function) or ""
        prov = self.registry._find(data, pid) if pid else None
        return route_profile(prov, TYPES.get((prov or {}).get("type") or "", {}))

    def stays_on_pc(self) -> bool:
        """Whether every route this function may take runs on this PC: the loaded model, or a provider on this PC's own address. What is
        sent to such a route does not leave the PC, so the master switch for outside providers does not apply to it."""
        data = self.registry.load()
        return all(not pid or runs_here(self.registry._find(data, pid), self.registry.local_hosts) for pid in self.registry.fallback_chain(self.function))

    def stays_local(self) -> bool:
        """Whether every route this function may take is the model loaded in this TaDaMoo (nothing goes to another provider)."""
        data = self.registry.load()
        for pid in self.registry.fallback_chain(self.function):
            if pid and not TYPES.get((self.registry._find(data, pid) or {}).get("type") or "", {}).get("this_server"):
                return False
        return True

    # -- the call ---------------------------------------------------------------------------------------------

    def chat_completion(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None,
                        tool_choice: Any = None, temperature: Optional[float] = None, max_tokens: Optional[int] = None, timeout: float = 60.0,
                        response_format: Optional[Dict[str, Any]] = None, extra: Optional[Dict[str, Any]] = None,
                        on_delta: Optional[Callable[[str, str], None]] = None) -> Dict[str, Any]:
        call = {"messages": messages, "tools": tools, "tool_choice": tool_choice, "temperature": temperature, "max_tokens": max_tokens,
                "timeout": timeout, "response_format": response_format, "extra": extra, "on_delta": on_delta}
        done = self._side_call(call)
        return done if done is not None else self._routed(**call)

    def _routed(self, messages: List[Dict[str, Any]], tools: Any, tool_choice: Any, temperature: Any, max_tokens: Any, timeout: float,
                response_format: Any, extra: Optional[Dict[str, Any]], on_delta: Any) -> Dict[str, Any]:
        """The call on the route of this client's own function."""
        chain = self.registry.failover_chain(self.function)
        chosen = self._as_route(chain[0])
        if chosen is None or self._route_here() is not None:
            GATE.wait(self.function)                             # the local model is being switched: the call waits for the new one, it does not find nothing loaded
        spoken = [False]
        first: List[Optional[TadamooError]] = [None]             # why the chosen route did not take the call: what the person is told
        at: List[Optional[str]] = [None]                         # the route being asked now

        def tell(kind: str, text: str) -> None:
            if not spoken[0]:
                spoken[0] = True
                self._answered(chosen, at[0], first[0])         # who answers is said before its first words, not in the middle of them
            on_delta(kind, text)
        stream = tell if on_delta is not None else None

        def on(pid: Optional[str]) -> Dict[str, Any]:
            at[0] = pid
            if pid is None:
                self.last_provider = None
                if self.loader is not None:
                    self.loader.ensure(self._route_here())
                result = self.local.chat_completion(messages=messages, tools=tools, tool_choice=tool_choice, temperature=temperature,
                                                    max_tokens=max_tokens, timeout=timeout, response_format=response_format,
                                                    extra=extra, **({"on_delta": stream} if stream else {}))
            else:
                self._large_enough(pid, extra)
                self.last_provider = pid
                with self.registry.routed(self.function, pid):
                    result = self._call_provider(pid, messages, tools, tool_choice, temperature, max_tokens, timeout, response_format, extra, stream)
            self._answered(chosen, pid, first[0])
            return result

        try:                                                     # the route the person pointed the function at
            ok, why = self.registry.check(self.function, chosen)
            if not ok:
                raise NotAllowed(why)
            if chosen is None and self._wants_local_engine() and self._nothing_loaded() and not self._bring_up_local():
                raise NoModel()
            return on(chosen)
        except TadamooError as exc:
            if spoken[0]:                                        # what was written cannot be taken back
                raise
            first[0] = exc
        failed: List[Optional[str]] = [chosen]
        while True:                                              # it did not take the call: no other model takes it by itself
            others = [r for r in self._others(chain) if r not in failed]
            route = self._picked(chosen, others, first[0])
            try:
                return on(route)
            except TadamooError:
                if spoken[0]:
                    raise
                failed.append(route)                             # the model the person picked did not answer either: they are asked again, with the rest

    def _as_route(self, pid: Optional[str]) -> Optional[str]:
        """A route of the chain as it is called: "TaDaMoo (this server)" is the loaded model, whatever the way it is named."""
        return None if pid and TYPES.get((self.registry._find(self.registry.load(), pid) or {}).get("type") or "", {}).get("this_server") else pid

    def _others(self, chain: List[Optional[str]]) -> List[Optional[str]]:
        """The models that could take a call the chosen one did not take, in the order of the Providers page: the local engine when a model
        is loaded in it, and the providers this function may use (its rules, its daily cap). The quick jobs of the technical session leave
        this PC only while the person's switch for that is on. A function that must stay where it is pointed has none."""
        data, out = self.registry.load(), []
        for pid in chain[1:]:
            route = self._as_route(pid)
            if route in out:
                continue
            if route is None:
                if not self._nothing_loaded():
                    out.append(None)
                continue
            prov = self.registry._find(data, route)
            if prov is None or not self.registry.check(self.function, route)[0] or self.ledger.over_cap(prov):
                continue
            if self.function == "technical" and not side_uses.external_on() and not runs_here(prov, self.registry.local_hosts):
                continue
            out.append(route)
        return out

    def _picked(self, chosen: Optional[str], others: List[Optional[str]], failure: TadamooError) -> Optional[str]:
        """The model that takes the call instead of the chosen one: the one the person already picked for this conversation, else the one
        they pick now. Raises when there is none: no other model could take it, nobody can be asked, or the person said not now, no, or
        that they will change the model themselves."""
        if not others:
            raise failure
        kept = lambda: None if handover.use == LOCAL_ROUTE else handover.use      # noqa: E731
        if handover.use is not None and kept() in others:
            return kept()
        if self.ask_handover is None or self.registry.clock() < handover.not_before:
            raise failure
        with handover.lock:
            if handover.use is not None and kept() in others:     # answered while this call waited for the question
                return kept()
            if self.registry.clock() < handover.not_before:
                raise failure
            said = self.ask_handover(self._handover_question(chosen, others[:MAX_CHOICES], failure))
            name, why = self._name(chosen) or "The local engine", self._why(chosen, failure)
            if said == LATER:
                handover.not_before = self.registry.clock() + LATER_S
            elif said == STOP:
                raise NotAllowed(f"{name} did not answer ({why}) and you chose not to use another model: this request was not done.")
            elif said == MANUAL:
                raise NotAllowed(f"{name} did not answer ({why}). You chose to change the model yourself: do it in Models > Cloud & Local, then send the request again.")
            elif said == RETRY:
                return chosen                                    # the same model is asked again; if it fails again the person is asked again
            elif isinstance(said, str) and said.startswith(USE) and (None if said[len(USE):] == LOCAL_ROUTE else said[len(USE):]) in others:
                handover.use = said[len(USE):]
                return kept()
            raise failure                                        # not now, or left unanswered (the task was stopped): the chosen model's own error stands

    def _name(self, pid: Optional[str]) -> str:
        """A route as the person reads it: "Provider: model"; empty for the local engine."""
        prov = (self.registry._find(self.registry.load(), pid) or {}) if pid else {}
        return (f"{prov.get('name') or pid}: {prov['model']}" if prov.get("model") else str(prov.get("name") or pid)) if pid else ""

    def _why(self, chosen: Optional[str], failure: Optional[TadamooError]) -> str:
        """Why the chosen route did not take the call, without the provider's name in front (the question names it)."""
        if failure is None or isinstance(failure, NoModel):
            return "no model is loaded in it"
        if failure.status == 0:
            return "it cannot be reached"
        said, name = str(failure), str(((self.registry._find(self.registry.load(), chosen) or {}) if chosen else {}).get("name") or "")
        return (said[len(name) + 2:] if name and said.startswith(name + ": ") else said)[:300]

    @staticmethod
    def _why_code(failure: Optional[TadamooError]) -> str:
        """The reasons the page has its own words for: "no_model", "unreachable"; empty for a provider's own error text."""
        return "no_model" if failure is None or isinstance(failure, NoModel) else "unreachable" if failure.status == 0 else ""

    def _handover_question(self, chosen: Optional[str], others: List[Optional[str]], failure: TadamooError) -> Dict[str, Any]:
        """What the person is told when the chosen model did not take a call: which one, why, and the choices: one of the other models for
        this conversation, ask the same one again, not now, do not do this task, or "I change it by hand"."""
        frm, why = self._name(chosen), self._why(chosen, failure)
        routes = [{"value": USE + (r or LOCAL_ROUTE), "name": self._name(r)} for r in others]
        return {"mode": "confirm", "kind": ASK_KIND, "explain": "",
                "question": f"{frm or 'The local engine'} did not answer: {why}. Try again, or use another model for this conversation?",
                "facts": {"from": frm, "why": why, "why_code": self._why_code(failure), "function": self.function, "routes": routes},
                "options": [{"label": f"Use {r['name'] or 'the local engine'}", **r} for r in routes]
                + [{"label": "Try again with the same model", "value": RETRY}, {"label": "Not now", "value": LATER}, {"label": "No: do not do this task", "value": STOP},
                   {"label": "I will change it by hand", "value": MANUAL}]}

    def _answered(self, chosen: Optional[str], pid: Optional[str], failure: Optional[TadamooError]) -> None:
        """Says who answered when it is not who answered the call before (at first: not the chosen route)."""
        before = chosen if self._route_told is _UNSET else self._route_told
        self._route_told = pid
        if self.on_route is not None and pid != before:
            self.on_route({"provider": pid or "", "label": self._name(pid), "chosen": self._name(chosen), "back": pid == chosen,
                           "why": "" if pid == chosen else self._why(chosen, failure), "why_code": "" if pid == chosen else self._why_code(failure)})

    def _wants_local_engine(self) -> bool:
        """Whether the function is on the local engine by the person's choice (not on the provider "this server", which is loaded for it when needed)."""
        return self._route_here() is None

    def _nothing_loaded(self) -> bool:
        """Whether the local engine reports that no model is loaded (and none is loading). False when it cannot be asked."""
        status = self.loader.status() if self.loader is not None else None
        return status is not None and not status.get("loaded") and not status.get("loading")

    def _bring_up_local(self) -> bool:
        """The local engine is where this function goes and no model is in it: the model is loaded for this call (the route's profile, else the Machine Default) and the call
        waits for it, so a prompt starts Basalt by itself. False when it could not be loaded (another program holds the GPU, a heavy job put it aside): then the person is asked."""
        if self.loader is None or not self.registry.basalt_primary():          # with a provider outside the PC as the Primary model, a prompt does not load the GPU by itself
            return False
        try:
            self.loader.ensure(self._route_here())
        except TadamooError:
            return False
        return not self._nothing_loaded()

    def _route_here(self) -> Optional[Dict[str, Any]]:
        """The provider record this function is pointed at when it is this server (it may carry a load profile)."""
        data = self.registry.load()
        prov = self.registry._find(data, (data.get("assignments") or {}).get(self.function) or "")
        return prov if prov and TYPES.get(prov.get("type") or "", {}).get("this_server") else None

    def _call_provider(self, pid: str, messages, tools, tool_choice, temperature, max_tokens, timeout, response_format, extra, on_delta) -> Dict[str, Any]:
        data = self.registry.load()
        prov = self.registry._find(data, pid)
        spec = TYPES.get(prov.get("type") or "", {})
        capped = self.ledger.over_cap(prov)
        if capped:
            raise NotAllowed(capped)
        api = spec.get("api", "")
        if api == "cli":
            return self._cli(prov, messages)
        power.before_call(prov, self.ledger, str(getattr(self.local, "base_url", "") or ""), getattr(self.local, "api_key", None))      # a model that unloaded when idle is brought back
        resolved = self.registry.endpoint_for(self.function, carica=False)
        if resolved is None:
            raise NotAllowed(f"{self.function} has no provider")
        base, key, model = resolved
        if not base:
            raise NotAllowed(f"{prov.get('name') or pid} has no address: set it first")
        headers = dict(self.registry.headers_for(self.function))
        profile = route_profile(prov, spec)
        if api == "anthropic":
            return self._anthropic(prov, base, key, model, messages, tools, temperature, max_tokens, timeout, on_delta, profile, response_format, extra)
        body: Dict[str, Any] = {"model": model, "messages": messages}
        ttl = power.lmstudio_ttl(prov)
        if ttl:
            body["ttl"] = ttl                                # LM Studio unloads the model after this many idle seconds, by itself
        if temperature is not None:
            body["temperature"] = temperature
        if tools:
            body["tools"] = tools
        if tool_choice is not None:
            body["tool_choice"] = tool_choice
        if response_format is not None:
            body["response_format"] = response_format
        if extra:
            body.update({k: v for k, v in extra.items() if k not in reasoning._REASONING_KEYS and k not in THIS_SERVER_ONLY})
        shaped = self.registry.reasoning_for(self.function, self._level_for(extra), base=body, max_tokens=max_tokens)
        body = dict(shaped["params"])                          # the request with the reasoning said in this provider's own words
        if shaped["max_tokens"]:
            body["max_tokens"] = min(shaped["max_tokens"], profile.max_output) if profile.max_output else shaped["max_tokens"]
        elif profile.max_output:
            body["max_tokens"] = profile.max_output             # no limit of ours: the most the model writes, which the provider's own default would cut
        if on_delta is not None:
            body["stream"] = True
            body["stream_options"] = {"include_usage": True}
        headers.setdefault("Authorization", f"Bearer {key}")
        headers["Content-Type"] = "application/json"
        started = time.monotonic()
        try:
            resp = self.http.post(base.rstrip("/") + "/chat/completions", data=json.dumps(body), headers=headers, timeout=timeout, stream=on_delta is not None)
        except requests.RequestException as exc:
            raise TadamooError(0, f"cannot reach {prov.get('name') or pid}: {exc}") from None
        if resp.status_code >= 400:
            raise _http_error(prov, resp)
        result = _collect_stream(_lines(resp), on_delta) if on_delta is not None else resp.json()
        self.ledger.record(pid, int((result.get("usage") or {}).get("total_tokens") or 0))
        self._note(prov, model, result, started)
        return result

    def _level_for(self, extra: Optional[Dict[str, Any]]) -> str:
        """The thinking level of a call: the client's own when it has one (a function that never thinks), else the one the caller asked for in `reasoning_effort`, else the provider's."""
        if self.level != reasoning.INHERIT:
            return self.level
        asked = (extra or {}).get("reasoning_effort")
        return asked if reasoning.valid(asked, allow_inherit=False) else reasoning.INHERIT

    def _anthropic(self, prov, base, key, model, messages, tools, temperature, max_tokens, timeout, on_delta,
                   profile: Optional[RouteProfile] = None, response_format: Optional[Dict[str, Any]] = None, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        profile = profile or RouteProfile()
        body = to_anthropic(messages, tools, cache=profile.cache_control)
        wanted = max_tokens or profile.max_output or profile.reply_length or GENERAL_REPLY_TOKENS       # this API needs a number: the model's maximum, else its reply length
        body.update({"model": model, "max_tokens": min(wanted, profile.max_output) if profile.max_output else wanted})
        if temperature is not None:
            body["temperature"] = temperature
        shaped = self.registry.reasoning_for(self.function, self._level_for(extra), base={}, max_tokens=body["max_tokens"])
        for k, v in shaped["params"].items():
            body[k] = v
        if shaped.get("max_tokens"):
            body["max_tokens"] = min(shaped["max_tokens"], profile.max_output) if profile.max_output else shaped["max_tokens"]
        headers = {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION, "Content-Type": "application/json"}
        asked = json_format(response_format) if not tools else None          # a JSON form and tools do not go together on this route
        if asked is not None:
            body = with_json_format(body, asked)
        started = time.monotonic()
        resp = self._post_messages(prov, base, body, headers, timeout)
        if resp.status_code == 400 and asked is not None and "output_config" in body:
            body.pop("output_config")                                       # a provider that does not know the form: the directive and the extraction carry it
            resp = self._post_messages(prov, base, with_json_directive(body), headers, timeout)
        if resp.status_code >= 400:
            raise _http_error(prov, resp)
        result = from_anthropic(resp.json())
        if asked is not None:
            keep_the_json(result)
        if on_delta is not None and result["choices"][0]["message"].get("content"):
            on_delta("content", result["choices"][0]["message"]["content"])          # whole, not in pieces: this route does not stream
        self.ledger.record(prov["id"], int(result["usage"]["total_tokens"]))
        self._note(prov, model, result, started)
        return result

    def _note(self, prov: Dict[str, Any], model: Any, result: Dict[str, Any], started: float) -> None:
        if self.usage is not None:
            c = counts(result)
            self.usage.record(prov["id"], prov.get("name") or prov["id"], str(model or prov.get("model") or ""), self.function, c["prompt"], c["completion"], c["cached"],
                              ms=int((time.monotonic() - started) * 1000))

    def _post_messages(self, prov, base, body, headers, timeout) -> "requests.Response":
        try:
            return self.http.post(base.rstrip("/") + "/messages", data=json.dumps(body), headers=headers, timeout=timeout)
        except requests.RequestException as exc:
            raise TadamooError(0, f"cannot reach {prov.get('name') or prov.get('id')}: {exc}") from None

    def _cli(self, prov: Dict[str, Any], messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        """A command-line agent writes text only: no tools, nothing streams."""
        from tadamoo.llmswitch.agents import AgentError, genera
        prompt = "\n\n".join(f"{m['role'].upper()}: {m['content']}" for m in messages if isinstance(m.get("content"), str))
        try:
            text = genera(TYPES[prov["type"]].get("agent") or prov["type"].replace("_cli", ""), prompt, model=prov.get("model", ""))
        except AgentError as exc:
            raise TadamooError(503, str(exc)) from None
        return {"choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}], "usage": {}}
