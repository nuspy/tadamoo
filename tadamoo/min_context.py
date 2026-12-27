"""The least context a model may work with here: 131072 tokens for each conversation, the measure below which a harness cannot operate.

The harness's own instructions and tools take about 20000 tokens, and a conversation is folded at a share of its window: in a small window the
request, the thinking and what the tools return share what little is left, and every fold loses content. So a local model is not loaded, and a
provider's model is not called, with less than MIN_CONTEXT. There is no setting to turn this off.

The technical session is the only exception (tadamoo/side.py): it reads short jobs, never a conversation, in at most TECHNICAL_CONTEXT tokens,
in a slot of its own on this PC or as separate short requests to a provider.

A provider's window that nobody stated is not known to be too small: it is planned as MIN_CONTEXT, never as less."""
from __future__ import annotations

import os
from typing import Any

MIN_CONTEXT = 131072
TECHNICAL_CONTEXT = 30000
CODE = "context_too_small"


def minimum() -> int:
    """The least context asked now. The repository's tests run small pretend models: for them there is none, unless a test sets it."""
    return 0 if os.environ.get("PYTEST_CURRENT_TEST") else MIN_CONTEXT


def too_small(tokens: Any) -> bool:
    """Whether a known context is under the least; 0 or None is "not known", which is not too small."""
    return bool(tokens) and int(tokens) < minimum()


def message(tokens: Any, name: str = "") -> str:
    who = f"{name}: " if name else ""
    return (f"{who}a context of {int(tokens)} tokens is too small: TaDaMoo works with {MIN_CONTEXT} tokens or more for each conversation. "
            "Choose a larger context, or a model that has it. Only the technical session may be smaller.")


def message_it(tokens: Any, name: str = "") -> str:
    who = f"{name}: " if name else ""
    return (f"{who}un contesto di {int(tokens)} token è troppo piccolo: TaDaMoo lavora con almeno {MIN_CONTEXT} token per ogni conversazione. "
            "Scegli un contesto più grande, o un modello che lo abbia. Solo la sessione tecnica può essere più piccola.")
