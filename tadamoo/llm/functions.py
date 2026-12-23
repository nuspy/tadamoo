"""The functions inside TaDaMoo that use a language model, and what each of them needs from its provider.

Only these functions can be pointed at another provider. `external` is the one for other programs that call this server through the OpenAI or
Anthropic interface (see `docs/harness.md`). A function names a kind of work:

* `voice`: what the voice service asks of the model: the copilot, the spoken replies of a meeting or a call, the avatar's direct brain, the minutes;
* `chat`: a conversation with tools or without (Chat, the agent's loop, the planner and its targets, the memory workers, the skill writers, summaries);
* `judge`: a short typed answer to a question (a choice, a score): the router of messages, the checks of the pipeline, the
  triage of a plan's events. A judge can be the loaded model, or a service that only judges (Jev).

`self_author` and `self_judge` are the two models of a change TaDaMoo proposes to its own code (docs/architecture/self-evolution): the first
studies the limit a conversation met and writes the proposal, the second checks that proposal before the person is asked.

`data` says what passes through the function: `personal` data (the person's plans, files, conversations) may not leave this PC
for a cloud provider without the person's yes for that function.
"""
from __future__ import annotations

import re
from typing import Any, Dict

LOCAL = ""                                         # no provider assigned: the model loaded in TaDaMoo, as always

FUNCTIONS: Dict[str, Dict[str, Any]] = {
    "chat": {"label": "Chat", "kind": "chat", "data": "personal", "tools": False},
    "executor": {"label": "Executor (the agent's loop)", "kind": "chat", "data": "personal", "tools": True},
    "voice": {"label": "Voice (copilot, meetings, calls, avatar)", "kind": "chat", "data": "personal", "tools": False},
    "planner": {"label": "Planner (re-plan, alignment, waiting conditions, targets)", "kind": "chat", "data": "personal", "tools": False},
    "memory": {"label": "Memories (personal memories, personality learning, conversation cards)", "kind": "chat", "data": "personal", "tools": False},
    "skills": {"label": "Skills (from conversations and plans, parameters, imports)", "kind": "chat", "data": "personal", "tools": False},
    "compaction": {"label": "Context compaction", "kind": "chat", "data": "personal", "tools": False},
    "technical": {"label": "Technical session (quick jobs)", "kind": "chat", "data": "personal", "tools": False},
    "eval": {"label": "Evaluation", "kind": "chat", "data": "general", "tools": True},
    "router": {"label": "Messages during a task (router)", "kind": "judge", "data": "personal"},
    "pipeline": {"label": "Checks of the answer (pipeline)", "kind": "judge", "data": "personal"},
    "triage": {"label": "Plan events (triage)", "kind": "judge", "data": "personal"},
    "relevance": {"label": "Relevance of excerpts", "kind": "judge", "data": "general"},
    "interruption": {"label": "Voice interruptions (what to do when the person speaks over the avatar)", "kind": "judge", "data": "personal"},
    "voice_desktop": {"label": "Desktop voice control (direct or agent, risky action)", "kind": "judge", "data": "personal"},
    "rag_enrich": {"label": "Knowledge archives (summaries and questions)", "kind": "chat", "data": "personal", "tools": False},
    "self_author": {"label": "Self-improvement (studies a limit of TaDaMoo, writes the proposed change)", "kind": "chat", "data": "personal", "tools": True},
    "self_judge": {"label": "Self-improvement (checks a proposed change before the person sees it)", "kind": "chat", "data": "personal", "tools": False},
    "external": {"label": "Other programs (OpenAI and Anthropic interfaces)", "kind": "chat", "data": "general", "tools": True, "direct": True},
}

COUNCIL_PREFIX = "council:"                        # one function for each role of the council, made from the role's id (tadamoo/council.py)
COUNCIL_ID = re.compile(r"^council:[a-z0-9][a-z0-9_-]{0,39}$")


def council_function(role_id: str) -> str:
    return COUNCIL_PREFIX + role_id


def is_council(function: Any) -> bool:
    return isinstance(function, str) and COUNCIL_ID.match(function) is not None


def known(function: Any) -> bool:
    return function in FUNCTIONS or is_council(function)


def starts_on_primary(function: Any) -> bool:
    """Whether a function with no choice of its own follows the Primary model. The ones that judge do not: they have their own engines (Models > Decisional), and
    with none chosen the model loaded in TaDaMoo judges. A direct function never does."""
    return not direct(function) and FUNCTIONS.get(function, {}).get("kind") != "judge" if isinstance(function, str) else False


def direct(function: Any) -> bool:
    """Whether the function is only what the person chose for it: it never follows the Primary model, never reads as a swap's provider and never falls back
    to another route. Without a choice it is the model loaded in this server."""
    return FUNCTIONS.get(function, {}).get("direct", False) if isinstance(function, str) else False


def names() -> tuple[str, ...]:
    return tuple(FUNCTIONS)


def spec(function: str) -> Dict[str, Any]:
    """What a function needs from its provider. A role of the council is a function made on the fly, with the needs the old fixed members had."""
    if function in FUNCTIONS:
        return FUNCTIONS[function]
    if is_council(function):
        return {"label": f"Council ({function[len(COUNCIL_PREFIX):]})", "kind": "chat", "data": "personal", "tools": False}
    raise KeyError(f"unknown function {function!r}; the functions are {', '.join(FUNCTIONS)}")
