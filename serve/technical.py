"""The technical session for the server's own quick jobs, and for the voice service, which speaks HTTP and has no routed client.

What decides where a job runs is tadamoo/llm/technical.py. Here a job of the Chat page (the record of an old reply, the summary of a
conversation, a text at a level), one of the voice service or one of a long answer is sent to the provider when the decision is a provider;
otherwise the engine's own session serves it as it always does."""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, Callable, Dict, List, Optional

from tadamoo import side_uses
from tadamoo.client import TadamooError
from tadamoo.llm import registry as default_registry, technical
from tadamoo.llm.client import RoutedClient

TIMEOUT_S = 180.0
CHARS_PER_TOKEN = 4


class _Engine:
    """The loaded model as a routed client sees it, for its session only: the calls that stay here are made by the caller."""

    def __init__(self, svc: Any) -> None:
        self.svc = svc

    def side_context(self) -> int:
        info = self.svc.side_slot_info() if hasattr(self.svc, "side_slot_info") else None
        return int(info["context"]) if info else 0

    def chat_completion(self, **_kw: Any) -> Dict[str, Any]:
        raise TadamooError(503, "the technical session of the engine is not reached this way")


def client(svc: Any, conversation: str = "chat") -> RoutedClient:
    """A client of the function `technical` for the quick jobs of `conversation`."""
    out = RoutedClient(technical.FUNCTION, getattr(svc, "llm_registry", None) or default_registry(), _Engine(svc), level="none",
                       usage=getattr(svc, "usage_log", None))
    out.serves = conversation
    return out


def session(svc: Any, use: Optional[str] = None, conversation: str = "chat") -> Optional[Dict[str, Any]]:
    """{"context": tokens, "provider": id, or "" for the engine's own session} for the job `use`; None when it has no technical session."""
    if use is not None and not side_uses.enabled(use):
        return None
    here = client(svc, conversation)
    tokens, place = here.side_context(use), here._side_place(use)
    return {"context": tokens, "provider": "" if place == technical.HERE else place} if tokens > 0 else None


def write(svc: Any, messages: List[Dict[str, Any]], use: str, max_tokens: int, temperature: float, extra: Dict[str, Any],
          conversation: str = "chat", response_format: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The answer of the provider that has the technical session; None when the session is the engine's own (the caller runs the job there)."""
    info = session(svc, use, conversation)
    if not info or not info["provider"]:
        return None
    return client(svc, conversation).chat_completion(messages=messages, temperature=temperature, max_tokens=max_tokens, timeout=TIMEOUT_S,
                                                     response_format=response_format, extra={**extra, "cache_slot": "side_only", "side_use": use})


def counter(svc: Any) -> Callable[[List[Dict[str, Any]]], int]:
    """Counts the tokens of messages with the loaded model's own tokenizer, or by their length when no model is loaded here."""
    from serve import chatctx
    if chatctx._limit(svc) > 0:
        return chatctx.Counter(svc, {})
    return lambda messages: sum(len(chatctx._text(m.get("content"))) for m in messages) // CHARS_PER_TOKEN + 1


def limit(svc: Any, use: str) -> int:
    """The context a job of the Chat page plans by: the loaded model's, else the technical session's; 0 when there is neither."""
    from serve import chatctx
    here = chatctx._limit(svc)
    return here if here > 0 else int((session(svc, use) or {}).get("context") or 0)


# -- the voice service ---------------------------------------------------------------------------------------------------

def voice_job(svc: Any, raw: bytes) -> Optional[Dict[str, Any]]:
    """The request of the voice service when it asks for the technical session and that session is on a provider; None for any other."""
    if b"cache_slot" not in (raw or b""):
        return None
    try:
        req = json.loads(raw)
    except ValueError:
        return None
    use = req.get("side_use") if isinstance(req, dict) else None
    if not isinstance(use, str) or req.get("cache_slot") not in ("side", "side_only"):
        return None
    info = session(svc, use, "voice")
    return req if info and info["provider"] else None


def answer_voice(handler: Any, svc: Any, req: Dict[str, Any]) -> None:
    """Answers `req` with the provider's words, as `/v1/chat/completions` would: whole, or in pieces when it asked for a stream."""
    from serve.heavy_forward import without_archives
    who = client(svc, "voice")
    messages = without_archives(req.get("messages")) if who.side_leaves_pc(req["side_use"]) else req.get("messages")
    head = {"id": "chatcmpl-" + uuid.uuid4().hex[:24], "created": int(time.time()), "model": str(getattr(svc, "model", "") or "")}
    begun = [False]

    def piece(delta: Dict[str, Any], finish: Optional[str] = None) -> None:
        if not begun[0]:
            begun[0] = True
            handler._sse()
        chunk = {**head, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
        handler.wfile.write(b"data: " + json.dumps(chunk, ensure_ascii=False).encode() + b"\n\n")
        handler.wfile.flush()

    streamed = bool(req.get("stream"))
    extra = {k: req[k] for k in ("top_p", "seed", "stop", "cache_slot", "side_use") if k in req}
    try:
        done = who.chat_completion(messages=messages, tools=req.get("tools"), tool_choice=req.get("tool_choice"), temperature=req.get("temperature"),
                                   max_tokens=req.get("max_tokens"), timeout=TIMEOUT_S, response_format=req.get("response_format"), extra=extra,
                                   on_delta=(lambda kind, text: piece({"content": text}) if kind == "content" else None) if streamed else None)
    except TadamooError as e:
        error = {"error": {"type": "server_error", "message": str(e)}}
        if begun[0]:
            handler.wfile.write(b"data: " + json.dumps(error, ensure_ascii=False).encode() + b"\n\n")
        else:
            handler._json(e.status if 400 <= e.status < 600 else 502, error)
        return
    except OSError:
        return                                               # the voice service left: nothing more to say to it
    if not streamed:
        handler._json(200, {**head, "object": "chat.completion", **done})
        return
    choice = done["choices"][0]
    message = choice.get("message") or {}
    try:
        if not begun[0] and message.get("content"):           # a provider that does not stream (Claude Code, Codex) says it all at once
            piece({"content": message["content"]})
        calls = message.get("tool_calls")
        piece({"tool_calls": [{"index": i, **c} for i, c in enumerate(calls)]} if calls else {}, choice.get("finish_reason") or "stop")
        handler.wfile.write(b"data: [DONE]\n\n")
        handler.wfile.flush()
    except OSError:
        pass
