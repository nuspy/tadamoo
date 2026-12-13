"""The settings a phone call runs with: the Voice's own, with what Settings > Voice > Phone calls chose for calls laid over them (serve/voice_calls.py;
voice/settings_bridge.py hands it over as `call_overrides`, the Config's own field names). A call reads this when it starts, so a change reaches the next
call and never one in progress."""
from __future__ import annotations

from dataclasses import replace


def call_config(cfg):
    """A copy of `cfg` with the choices made for calls; `cfg` itself when none were made."""
    chosen = {k: v for k, v in (getattr(cfg, "call_overrides", None) or {}).items() if hasattr(cfg, k)}
    return replace(cfg, **chosen) if chosen else cfg


def call_voice(cfg, fallback: str) -> str:
    """The voice calls speak with: the one chosen for calls, else `fallback` (the personality's)."""
    return getattr(cfg, "call_voice", "") or fallback
