"""The inference settings a command run by a conversation takes for its own model calls: the whole profile of that conversation, not only the thinking level.

The conversation's manager gives a command its settings when it starts (the environment variable TADAMOO_INFERENCE, the settings as JSON) and keeps them up to date: the
command reads them again before each call (`GET /api/agent/sessions/<id>/inference-now`, with the id and token the manager gave it), so a profile changed while
the command runs reaches its next call. Where the server cannot be reached the copy it started with is used; with neither, nothing is asked of the model but the call.
"""
from __future__ import annotations

import json
import os
import urllib.request
from typing import Any, Dict

from tadamoo.llmswitch import reasoning

ENV = "TADAMOO_INFERENCE"
SAMPLING = ("top_p", "top_k", "min_p", "repetition_penalty", "presence_penalty", "frequency_penalty", "penalty_last_n", "seed")
SESSION_HEADER = "X-Tadamoo-Session"


def current(timeout: float = 3.0) -> Dict[str, Any]:
    """The settings in force now for the conversation this process belongs to, or the ones it started with, or {}."""
    sid, token, url = os.environ.get("TADAMOO_SESSION_ID", ""), os.environ.get("TADAMOO_SESSION_TOKEN", ""), os.environ.get("TADAMOO_URL", "").rstrip("/")
    if sid and token and url:
        headers = {SESSION_HEADER: f"{sid}.{token}"}
        if os.environ.get("TADAMOO_API_KEY"):
            headers["Authorization"] = "Bearer " + os.environ["TADAMOO_API_KEY"]
        try:
            req = urllib.request.Request(f"{url}/api/agent/sessions/{sid}/inference-now", headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                got = json.loads(resp.read().decode("utf-8"))
            if isinstance(got.get("settings"), dict):
                return got["settings"]
        except (OSError, ValueError):
            pass
    try:
        started = json.loads(os.environ.get(ENV) or "{}")
    except ValueError:
        return {}
    return started if isinstance(started, dict) else {}


def level(settings: Dict[str, Any]) -> str:
    """The thinking level of the settings: one of the levels, or `inherit` (the model's own)."""
    asked = str(settings.get("effort") or "").strip().lower()
    return asked if reasoning.valid(asked, allow_inherit=False) else reasoning.INHERIT


def request_fields(settings: Dict[str, Any]) -> Dict[str, Any]:
    """The settings as the fields of one model call: the temperature, the most a reply may write, the other sampling in `extra`, and the thinking level in `extra`."""
    out: Dict[str, Any] = {}
    extra: Dict[str, Any] = {}
    if isinstance(settings.get("temperature"), (int, float)) and not isinstance(settings.get("temperature"), bool):
        out["temperature"] = float(settings["temperature"])
    if isinstance(settings.get("max_tokens"), (int, float)) and not isinstance(settings.get("max_tokens"), bool) and settings["max_tokens"] >= 1:
        out["max_tokens"] = int(settings["max_tokens"])
    for key in SAMPLING:
        value = settings.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            extra[key] = value
    if level(settings) != reasoning.INHERIT:
        extra["reasoning_effort"] = level(settings)
    if extra:
        out["extra"] = extra
    return out


class ProfiledClient:
    """A model client that adds inference settings to each call; what the call itself says wins. With no settings given they are the conversation's, read before each call."""

    def __init__(self, client: Any, settings: Any = None) -> None:
        self.client, self.settings = client, settings

    def chat_completion(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        fields = request_fields(self.settings if isinstance(self.settings, dict) else current())
        extra = {**fields.pop("extra", {}), **(kwargs.get("extra") or {})}
        for key, value in fields.items():
            kwargs.setdefault(key, value)
        if extra:
            kwargs["extra"] = extra
        return self.client.chat_completion(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.client, name)
