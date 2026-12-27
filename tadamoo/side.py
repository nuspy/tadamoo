"""The technical session: the short context kept for the harness's own quick calls.

A quick call (a triage, a suggestion, a summary of old steps, a judge, a length estimate) sends `side_extra(client)` in its `extra`: it then
runs in the technical session, so it neither waits behind a conversation nor overwrites its remembered text. Where that session is, the
loaded model's own or a provider, is the client's business (tadamoo/llm/technical.py); the key itself never leaves this server
(tadamoo.llm.client.THIS_SERVER_ONLY). Without one the call is an ordinary one. The server falls back to the ordinary slots by itself when
a call does not fit its session, so a caller only keeps its prompt short."""
from __future__ import annotations

import inspect
from typing import Any, Dict, Optional

from tadamoo import side_uses

KEY = "cache_slot"
USE_KEY = "side_use"
SIDE_CONTEXT_TOKENS = 30000        # the size the server gives the session unless told otherwise (serve.config.SIDE_SLOT_DEFAULT)

_default: Any = None               # the local server's client, when the stack registers one


def use(client: Any) -> None:
    """Register the local server's client, for `side_extra()` called without one."""
    global _default
    _default = client


def _by_use(ask: Any) -> bool:
    """Whether a client tells its session by the job (a routed client does; the local server's own client has one session for all)."""
    try:
        return "use" in inspect.signature(ask).parameters
    except (TypeError, ValueError):
        return False


def _leaves(client: Any) -> bool:
    """Whether a client that cannot say where a job runs goes to another provider without the person's leave: it has no session then."""
    stays, on_pc = getattr(client, "stays_local", None), getattr(client, "stays_on_pc", None)
    return callable(stays) and not stays() and not side_uses.external_on() and not (callable(on_pc) and on_pc())


def side_context(client: Any = None, use: Optional[str] = None) -> int:
    """The tokens the technical session holds for the quick job `use`; 0 when it has none, cannot be asked, or `use` is switched off in the settings."""
    if use is not None and not side_uses.enabled(use):
        return 0
    who = client if client is not None else _default
    ask = getattr(who, "side_context", None)                       # a routed client says what its own route has
    if not callable(ask):
        ask = getattr(getattr(who, "local", None), "side_context", None)
    if not callable(ask):
        return 0
    routed = _by_use(ask)
    if not routed and _leaves(who):
        return 0
    try:
        return max(0, int(ask(use) if routed else ask()))
    except Exception:                                   # an unreachable server is a server without one
        return 0


def side_extra(client: Any = None, use: Optional[str] = None, only: bool = False) -> Dict[str, Any]:
    """{"cache_slot": "side"} for a call that has a technical session to run in, else {}. `use` (a name in tadamoo/side_uses.py)
    is switched off there: {}; on: it is named in the call so the server can count the session's work by use. With `only` the server refuses
    a call that does not fit the session instead of serving it from a conversation's slot."""
    if side_context(client, use) <= 0:
        return {}
    return {KEY: "side_only" if only else "side", **({USE_KEY: use} if use else {})}


def side_extra_for(client: Any, use: str, chars: int, answer_tokens: int) -> Dict[str, Any]:
    """`side_extra(client, use)` only when a text of `chars` characters and an answer of `answer_tokens` fit the session; else {}. For a
    call that must not fall back to an ordinary slot by itself (the server would serve one that does not fit from a conversation's slot)."""
    from tadamoo import digest
    window = side_context(client, use)
    if window <= 0 or chars > digest.part_chars(window, answer_tokens):
        return {}
    return side_extra(client, use, only=True)
