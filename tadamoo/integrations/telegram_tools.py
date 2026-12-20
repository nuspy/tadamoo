"""The Telegram tool: the agent writes a message to the person's own Telegram chat (the home channel set in Message channels), through the
server's Telegram service. It reaches nobody else: the chat is the one the person set, never one the model names."""
from __future__ import annotations

from typing import Any, Dict, Optional

from ._http import ServiceError, request_json
from tadamoo import control_secret
from tadamoo.tools.registry import EffectClass

TEXT_MAX = 3500


def register_telegram_tools(registry: Any, endpoint: str, api_key: Optional[str] = None) -> None:
    base = endpoint.rstrip("/")

    def telegram_send(text: str) -> Dict[str, Any]:
        words = str(text or "").strip()
        if not words:
            raise ValueError("Write the message to send.")
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        headers.update(control_secret.header_for(base))
        try:
            done = request_json("POST", base + "/api/telegram/send", {"text": words[:TEXT_MAX]}, headers, 30.0)
        except ServiceError as exc:
            return {"sent": False, "reason": str(exc)[:300]}
        if not isinstance(done, dict) or not done.get("ok"):
            return {"sent": False, "reason": str((done or {}).get("message") or "the Telegram service did not send it")}
        return {"sent": True, "note": "Sent to the person's own Telegram chat." + (" The text was cut to fit one message." if len(words) > TEXT_MAX else "")}

    registry.register("telegram_send", "Sends a message to the user's own Telegram chat (the home channel of Message channels), for example to tell them a long job is finished "
                      "when they asked to be told there. It cannot write to anyone else.",
                      {"type": "object", "properties": {"text": {"type": "string", "description": "The message, in plain text"}}, "required": ["text"]},
                      EffectClass.IRREVERSIBLE, telegram_send, outward=True)
