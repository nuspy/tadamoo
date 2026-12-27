"""Where a quick job runs: the technical session of the model loaded here, or the provider of the function `technical`.

A quick job names itself with `cache_slot` in its request (tadamoo/side.py), whatever function its client belongs to, so every one of them is
decided here:

* the provider the person forced for the technical session takes them all, also with the conversation on this PC;
* else a function on the loaded model uses that model's session, when it has one;
* else the provider of the function `technical` (with no choice of its own it follows the Primary model) takes the job: a separate request,
  with only the text that job reads. A provider outside this PC takes it when the conversation is outside already, or when the person let the
  quick jobs leave this PC (tadamoo/side_uses.py `external_on`);
* else there is no session, and the job is an ordinary call or is not made, as its caller decides."""
from __future__ import annotations

from typing import Any, Optional

from tadamoo import side_uses
from tadamoo.llm import functions
from tadamoo.llm.store import PRIMARY, SecureRegistry, runs_here

HERE = "@here"                       # the technical session of the model loaded in this server
ORDINARY = ""                        # no technical session for this job
FUNCTION = "technical"
REPLIES = ("voice_reply",)           # answers of a conversation, which stay with the model the person chose to talk to


def outside(registry: SecureRegistry, pid: Optional[str]) -> bool:
    """Whether what is sent to this route leaves the PC."""
    return bool(pid) and not runs_here(registry._find(registry.load(), pid), registry.local_hosts)


def provider(registry: SecureRegistry) -> Optional[str]:
    """The provider of the function `technical` now; None when it is the loaded model."""
    return registry.resolve_route(FUNCTION)[0]


def forced(registry: SecureRegistry) -> bool:
    """Whether the person forced the provider the function `technical` has now: the choice is of that provider, so another one is not forced."""
    pid = provider(registry)
    return pid is not None and registry.technical_forced() == pid


def place(registry: SecureRegistry, function: str, use: Optional[str], session_here: bool, conversation: str = "executor") -> str:
    """HERE, ORDINARY or the id of the provider that takes the job `use` (a name in tadamoo/side_uses.py) of a client of `function`.
    `conversation` is the function of the conversation a client of `technical` works for."""
    pid = provider(registry)
    if pid is not None and forced(registry):
        return pid
    asks = conversation if function == FUNCTION else function
    own = registry.resolve_route(asks)[0]
    if own is None and session_here:
        return HERE
    if use in REPLIES:
        return ORDINARY
    spec = side_uses.BY_ID.get(use or "")
    if function != FUNCTION and own is not None and not (spec is not None and spec.needs_session) and (own == pid or registry.chosen(asks) != PRIMARY):
        return ORDINARY                                      # its own provider does it as well: the person's choice for that function stands
    if pid is None:
        return HERE if session_here else ORDINARY
    judges = functions.spec(asks)["kind"] == "judge" and own is None      # a judge never follows the Primary model: the conversation it judges tells
    away = registry.resolve_route(conversation)[0] if judges else own
    if not outside(registry, pid) or side_uses.external_on() or outside(registry, away):
        return pid
    return ORDINARY


def window(profile_window: Any) -> int:
    """The tokens a quick job may use on a provider: the window the person set for it, never more than the technical session's own size."""
    return min(int(profile_window or 0) or side_uses.EXTERNAL_WINDOW, side_uses.EXTERNAL_WINDOW)
