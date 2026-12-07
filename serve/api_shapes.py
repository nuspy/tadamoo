"""The shapes of an answer in the OpenAI and Anthropic interfaces, whole or streamed, for an answer that does not come from the engine (the agent's
final answer to a program outside TaDaMoo, serve/external_agent.py), and how TaDaMoo's own pieces name themselves."""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, Callable, Dict, List, Optional

INTERNAL_HEADERS = ("X-Tadamoo-Function", "X-Tadamoo-Compress", "X-Tadamoo-Bili-Hop", "X-Tadamoo-Session", "X-Tadamoo-Control")
STOP = {"stop": "end_turn", "length": "max_tokens", "tool_calls": "tool_use"}


class Gone(Exception):
    """The program that asked left before the answer was complete."""


def is_internal(headers) -> bool:
    """A request of TaDaMoo's own pieces, which are answered by the function they name and not by this one."""
    return str(headers.get("User-Agent") or "").startswith("TaDaMoo") or any(headers.get(h) for h in INTERNAL_HEADERS)


def _message(result: Dict[str, Any]) -> Dict[str, Any]:
    return (result.get("choices") or [{}])[0].get("message") or {}


def _finish(result: Dict[str, Any]) -> str:
    return (result.get("choices") or [{}])[0].get("finish_reason") or "stop"


def _usage(result: Dict[str, Any]) -> Dict[str, int]:
    u = result.get("usage") or {}
    prompt, done = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
    return {"prompt_tokens": prompt, "completion_tokens": done, "total_tokens": int(u.get("total_tokens") or prompt + done)}


def _arguments(call: Dict[str, Any]) -> Dict[str, Any]:
    try:
        value = json.loads((call.get("function") or {}).get("arguments") or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def openai_body(result: Dict[str, Any], model: str) -> Dict[str, Any]:
    message = _message(result)
    return {"id": "chatcmpl-" + uuid.uuid4().hex[:24], "object": "chat.completion", "created": int(time.time()), "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": message.get("content"), **({"tool_calls": message["tool_calls"]} if message.get("tool_calls") else {})},
                         "finish_reason": _finish(result)}], "usage": _usage(result)}


def anthropic_body(result: Dict[str, Any], model: str) -> Dict[str, Any]:
    message = _message(result)
    content: List[Dict[str, Any]] = [{"type": "text", "text": message["content"]}] if message.get("content") else []
    content += [{"type": "tool_use", "id": c.get("id") or "toolu_" + uuid.uuid4().hex[:20], "name": (c.get("function") or {}).get("name"), "input": _arguments(c)}
                for c in message.get("tool_calls") or []]
    u = _usage(result)
    return {"id": "msg_" + uuid.uuid4().hex[:24], "type": "message", "role": "assistant", "model": model, "content": content,
            "stop_reason": STOP.get(_finish(result), "end_turn"), "stop_sequence": None, "usage": {"input_tokens": u["prompt_tokens"], "output_tokens": u["completion_tokens"]}}


class OpenAIStream:
    """The answer as `chat.completion.chunk`s: the text as it arrives, then the tool calls whole, the finish and the usage."""

    def __init__(self, send: Callable[[Optional[str], Dict[str, Any]], None], model: str) -> None:
        self.send, self.model, self.id, self.began = send, model, "chatcmpl-" + uuid.uuid4().hex[:24], False

    def _chunk(self, delta: Dict[str, Any], finish: Optional[str] = None, **extra: Any) -> None:
        if not self.began:
            delta, self.began = {"role": "assistant", **delta}, True
        self.send(None, {"id": self.id, "object": "chat.completion.chunk", "created": int(time.time()), "model": self.model,
                         "choices": [{"index": 0, "delta": delta, "finish_reason": finish}], **extra})

    def text(self, piece: str) -> None:
        self._chunk({"content": piece})

    def finish(self, result: Dict[str, Any], spoken: bool) -> None:
        message = _message(result)
        if message.get("content") and not spoken:
            self.text(message["content"])
        calls = message.get("tool_calls") or []
        if calls:
            self._chunk({"tool_calls": [{"index": i, "id": c.get("id"), "type": "function", "function": c.get("function") or {}} for i, c in enumerate(calls)]})
        self._chunk({}, _finish(result))
        self.send(None, {"id": self.id, "object": "chat.completion.chunk", "created": int(time.time()), "model": self.model, "choices": [], "usage": _usage(result)})
        self.send("[DONE]", {})


class AnthropicStream:
    """The answer as Anthropic's events: a text block that grows, then one block for each tool use."""

    def __init__(self, send: Callable[[Optional[str], Dict[str, Any]], None], model: str) -> None:
        self.send, self.model, self.began, self.index, self.text_open = send, model, False, 0, False

    def _start(self) -> None:
        if not self.began:
            self.began = True
            self.send("message_start", {"type": "message_start", "message": {"id": "msg_" + uuid.uuid4().hex[:24], "type": "message", "role": "assistant", "model": self.model,
                                                                          "content": [], "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 0, "output_tokens": 0}}})

    def text(self, piece: str) -> None:
        self._start()
        if not self.text_open:
            self.text_open = True
            self.send("content_block_start", {"type": "content_block_start", "index": self.index, "content_block": {"type": "text", "text": ""}})
        self.send("content_block_delta", {"type": "content_block_delta", "index": self.index, "delta": {"type": "text_delta", "text": piece}})

    def _close_text(self) -> None:
        if self.text_open:
            self.send("content_block_stop", {"type": "content_block_stop", "index": self.index})
            self.text_open, self.index = False, self.index + 1

    def finish(self, result: Dict[str, Any], spoken: bool) -> None:
        message = _message(result)
        if message.get("content") and not spoken:
            self.text(message["content"])
        self._start()
        self._close_text()
        for c in message.get("tool_calls") or []:
            self.send("content_block_start", {"type": "content_block_start", "index": self.index, "content_block": {
                "type": "tool_use", "id": c.get("id") or "toolu_" + uuid.uuid4().hex[:20], "name": (c.get("function") or {}).get("name"), "input": {}}})
            self.send("content_block_delta", {"type": "content_block_delta", "index": self.index,
                                              "delta": {"type": "input_json_delta", "partial_json": (c.get("function") or {}).get("arguments") or "{}"}})
            self.send("content_block_stop", {"type": "content_block_stop", "index": self.index})
            self.index += 1
        self.send("message_delta", {"type": "message_delta", "delta": {"stop_reason": STOP.get(_finish(result), "end_turn"), "stop_sequence": None},
                                    "usage": {"output_tokens": _usage(result)["completion_tokens"]}})
        self.send("message_stop", {"type": "message_stop"})


def error_body(anthropic: bool, message: str, kind: str = "api_error") -> Dict[str, Any]:
    return {"type": "error", "error": {"type": kind, "message": message}} if anthropic else {"error": {"type": kind if kind != "api_error" else "server_error", "message": message}}
