"""Programs outside TaDaMoo on its own port (7232): their OpenAI and Anthropic requests are answered by the agent, and the model alone is on the
engine port. One conversation of the agent for each program, named by `X-Session-Id` or by the request's `user` (Anthropic's
`metadata.user_id`); without either, each request has a conversation of its own. The agent works in the automatic mode and says yes to its own
confirmations; the program gets the final answer only, in the interface it spoke. TaDaMoo's own pieces (the Chat page, the voice service, its
clients) name themselves (api_shapes.is_internal) and keep the model's answers."""
from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional

from serve import api_shapes, userdata

PATHS = ("/v1/chat/completions", "/v1/completions", "/v1/messages", "/v1/responses")
MODE = "auto"
MODEL = "tadamoo-agent"
STATE_FILE = "external-agent.json"           # program -> its conversation, kept across restarts
POLL_S = 0.25
KEEPALIVE_S = 10.0
SESSION_HEADER = "X-Session-Id"


def wants(handler, path: str) -> bool:
    return path in PATHS and not handler.engine_listener and not api_shapes.is_internal(handler.headers)


class _Programs:
    """Which conversation each program has, and one request at a time for each of them."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._turns: Dict[str, threading.Lock] = {}

    def _read(self) -> Dict[str, str]:
        try:
            data = json.loads(userdata.path(STATE_FILE).read_text(encoding="utf-8"))
        except OSError:                              # not there, or held for a moment by a writer
            return {}
        except ValueError:
            data = None
        if not isinstance(data, dict):
            userdata.set_aside_damaged(userdata.path(STATE_FILE))
            return {}
        return {str(k): str(v) for k, v in data.items()}

    def get(self, key: str) -> Optional[str]:
        with self._lock:
            return self._read().get(key)

    def put(self, key: str, sid: str) -> None:
        with self._lock:
            data = self._read()
            data[key] = sid
            path = userdata.path(STATE_FILE)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            userdata.replace_file(tmp, path)

    def turn(self, key: str) -> threading.Lock:
        with self._lock:
            return self._turns.setdefault(key, threading.Lock())


PROGRAMS = _Programs()


def program_of(headers, req: Dict[str, Any]) -> str:
    """The name of the program's conversation; empty: one conversation for this request alone."""
    given = str(headers.get(SESSION_HEADER) or "").strip()
    if not given:
        meta = req.get("metadata") if isinstance(req.get("metadata"), dict) else {}
        given = str(req.get("user") or meta.get("user_id") or "").strip()
    return given[:200]


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(b.get("text") or "") for b in content if isinstance(b, dict) and b.get("type") in ("text", "input_text", "output_text"))
    return ""


def turns_of(path: str, req: Dict[str, Any]) -> List[Dict[str, str]]:
    """The request's conversation as [{"role", "text"}], the system prompt first when there is one."""
    if path == "/v1/completions":
        prompt = req.get("prompt")
        prompt = prompt[0] if isinstance(prompt, list) and prompt else prompt
        return [{"role": "user", "text": prompt if isinstance(prompt, str) else ""}]
    out: List[Dict[str, str]] = []
    system = req.get("system") if path == "/v1/messages" else req.get("instructions") if path == "/v1/responses" else None
    if _text(system):
        out.append({"role": "system", "text": _text(system)})
    if path == "/v1/responses":
        given = req.get("input")
        items = [{"role": "user", "content": given}] if isinstance(given, str) else given if isinstance(given, list) else []
    else:
        items = req.get("messages") if isinstance(req.get("messages"), list) else []
    for m in items:
        if isinstance(m, dict) and m.get("role") in ("system", "developer", "user", "assistant"):
            out.append({"role": "system" if m["role"] == "developer" else m["role"], "text": _text(m.get("content"))})
    return out


def prompt_for(turns: List[Dict[str, str]], fresh: bool) -> str:
    """What the agent is sent: the program's last message; for a new conversation, what came before it too."""
    last = next((i for i in range(len(turns) - 1, -1, -1) if turns[i]["role"] == "user" and turns[i]["text"].strip()), None)
    if last is None:
        raise ValueError("the request holds no user message with text")
    before = turns[:last] if fresh else [t for t in turns[:last] if t["role"] == "system"]
    if not before:
        return turns[last]["text"]
    lines = [f"[{t['role']}] {t['text']}" for t in before if t["text"].strip()]
    return "The program that calls you sent this before its message:\n" + "\n\n".join(lines) + "\n\nIts message:\n" + turns[last]["text"]


class Cancelled(Exception):
    """The caller stopped the run: the agent was told to stop."""


def run(sessions, key: str, prompt: str, alive: Callable[[], None], cancelled: Optional[Callable[[], bool]] = None, asked: Optional[list] = None,
        mode: str = MODE, confirm: bool = True, said: Optional[Callable[[str], None]] = None, back: bool = False) -> str:
    """Sends the prompt to the program's conversation and waits for the agent's final answer. `alive` is called while it works; `cancelled` is asked
    every turn of the wait, and when it says yes the agent is stopped (Cancelled); a question for the person is also put in `asked` when one is given.
    `mode` is the mode a new conversation starts in; with `confirm` off the agent's requests for a confirmation are declined instead of accepted. `said` is
    given what the agent says on its way to the final answer. `back`: the request is one the server left halfway, and the prompt holds it whole."""
    with PROGRAMS.turn(key or uuid.uuid4().hex):
        sid = PROGRAMS.get(key) if key else None
        if sid is not None:
            try:
                if sessions.get(sid).get("state") == "closed":
                    sid = None
            except Exception:
                sid = None
        if sid is None:
            sid = sessions.create(None, mode=mode, title="API: " + (key or "one request"))["id"]
            sessions.for_program(sid)
            if key:
                PROGRAMS.put(key, sid)
        cursor = int(sessions.events(sid, 0).get("next") or 0)
        if back:
            sessions.forget_unconfirmed(sid)            # else the request the agent had not taken yet would come to it twice
        sessions.send(sid, prompt)
        answer, pieces, beat = "", [], time.monotonic()
        while True:
            if cancelled is not None and cancelled():
                sessions.cancel(sid)
                raise Cancelled()
            out = sessions.events(sid, cursor)
            for ev in out.get("events", []):
                kind = ev.get("event")
                if kind == "delta" and ev.get("kind") == "content":
                    pieces.append(str(ev.get("text") or ""))
                elif kind == "agent" and isinstance(ev.get("data"), dict) and ev["data"].get("type") == "assistant":
                    if said is not None and answer.strip():
                        said(answer.strip())
                    answer, pieces = str(ev["data"].get("content") or ""), []
                elif kind == "ask" and ev.get("mode") == "confirm" and not ev.get("free") and ev.get("id"):
                    sessions.answer(sid, ev["id"], "confirm" if confirm else "cancel")          # full automatic authorization, or none
                elif kind == "ask":                                     # a question for the person: the program's next message answers it
                    question = str(ev.get("question") or ev.get("kind") or "?").strip()
                    if asked is not None:
                        asked.append(question)
                    return question
                elif kind == "blocked":
                    raise RuntimeError(str(ev.get("detail") or ev.get("reason") or "the agent stopped"))
                elif kind == "done" and not ev.get("more"):
                    return (answer or "".join(pieces)).strip()
            cursor = max(cursor, int(out.get("next") or 0))
            if time.monotonic() - beat >= KEEPALIVE_S:
                beat = time.monotonic()
                alive()
            time.sleep(POLL_S)


def _result(text: str) -> Dict[str, Any]:
    return {"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}], "usage": {}}


def _responses_body(text: str, model: str) -> Dict[str, Any]:
    return {"id": "resp_" + uuid.uuid4().hex[:24], "object": "response", "created_at": int(time.time()), "status": "completed", "model": model,
            "output": [{"type": "message", "id": "msg_" + uuid.uuid4().hex[:24], "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": text, "annotations": []}]}],
            "output_text": text, "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}}


def _completion_body(text: str, model: str) -> Dict[str, Any]:
    return {"id": "cmpl-" + uuid.uuid4().hex[:24], "object": "text_completion", "created": int(time.time()), "model": model,
            "choices": [{"index": 0, "text": text, "finish_reason": "stop"}], "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}


def answer(handler, path: str, raw: bytes, sessions) -> None:
    """Answers the request with the agent. Only called when `wants` said yes."""
    anthropic = path == "/v1/messages"

    def fail(status: int, message: str, kind: str = "api_error") -> None:
        handler._json(status, api_shapes.error_body(anthropic, message, kind))

    try:
        req = json.loads(raw or b"{}")
        if not isinstance(req, dict):
            raise ValueError("send a JSON object")
        key = program_of(handler.headers, req)
        turns = turns_of(path, req)
        prompt_for(turns, True)                       # a request without a user message is a 400 before anything starts
    except ValueError as e:
        return fail(400, str(e), "invalid_request_error")
    model = req.get("model") if isinstance(req.get("model"), str) and req.get("model") else MODEL
    stream = bool(req.get("stream"))
    started = [False]

    def write(line: str) -> None:
        if not started[0]:
            started[0] = True
            handler._sse()
        try:
            handler.wfile.write(line.encode())
            handler.wfile.flush()
        except OSError:
            raise api_shapes.Gone() from None

    def alive() -> None:
        if stream:
            write(": keep-alive\n\n")

    try:
        fresh = not key or PROGRAMS.get(key) is None
        text = run(sessions, key, prompt_for(turns, fresh), alive)
    except api_shapes.Gone:
        handler.close_connection = True
        return
    except Exception as e:                            # the conversation could not start or the agent stopped
        if started[0]:
            handler.close_connection = True
            return
        return fail(502, f"the agent did not answer: {e}")
    if not stream:
        body = (api_shapes.anthropic_body(_result(text), model) if anthropic else
                _responses_body(text, model) if path == "/v1/responses" else
                _completion_body(text, model) if path == "/v1/completions" else
                api_shapes.openai_body(_result(text), model))
        return handler._json(200, body)

    def send(event: Optional[str], data: Dict[str, Any]) -> None:
        write("data: [DONE]\n\n" if event == "[DONE]" else (f"event: {event}\n" if event else "") + "data: " + json.dumps(data, ensure_ascii=False) + "\n\n")

    try:
        if path == "/v1/responses":
            body = _responses_body(text, model)
            send("response.output_text.delta", {"type": "response.output_text.delta", "output_index": 0, "content_index": 0, "delta": text})
            send("response.completed", {"type": "response.completed", "response": body})
        elif path == "/v1/completions":
            body = _completion_body(text, model)
            send(None, {**body, "object": "text_completion.chunk"})
            send("[DONE]", {})
        else:
            (api_shapes.AnthropicStream if anthropic else api_shapes.OpenAIStream)(send, model).finish(_result(text), False)
    except api_shapes.Gone:
        handler.close_connection = True


def models(anthropic: bool) -> Dict[str, Any]:
    """The one model the programs are shown: the agent."""
    if anthropic:
        return {"data": [{"type": "model", "id": MODEL, "display_name": "TaDaMoo agent", "created_at": "1970-01-01T00:00:00Z"}],
                "has_more": False, "first_id": MODEL, "last_id": MODEL}
    return {"object": "list", "data": [{"id": MODEL, "object": "model", "created": 0, "owned_by": "tadamoo"}]}
