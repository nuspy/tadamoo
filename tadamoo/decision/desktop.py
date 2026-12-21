"""Voice control of the desktop: where a spoken command goes, and whether the person is asked first.

Two questions, both for the engine the function `voice_desktop` is pointed at (Models > Decisional):

* **route**: `direct` (one simple immediate action or a short answer: the question goes straight to the model) or `agent` (it needs a search, the
  person's files, several steps: the harness takes it). An engine that does not answer leaves it to the agent, which can do both.
* **risky**: whether the command is truly dangerous or hard to undo. A fixed list of notoriously dangerous words is looked at first and always asks,
  whatever the engine says. With the level `default` the engine is asked about the rest; with `auto` it is not asked, and a command that is not on the
  list goes through. Without an answer from the engine, only the list asks.

The levels are the permission levels of the voice channel: `plan` and `read_only` let the voice look (list the windows) and answer, but not act (`may_act`
is false, so nothing is asked either); `default` and `auto` let it act.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, Optional

ROUTE_QUESTION = ("You decide how a voice command given to a desktop assistant is handled. A = DIRECT: one simple immediate action or a short answer that needs no "
                  "search, no documents and no several steps (open, close or move a window, type or dictate text, a quick translation, rewrite or answer). "
                  "B = AGENT: it needs to look something up, search the web or the user's files or knowledge base, read mail, or do several steps or operations.")
ROUTE_OPTIONS = {"direct": "DIRECT", "agent": "AGENT"}
DANGER_QUESTION = ("Does this voice command ask the assistant to DO something truly dangerous or hard to undo: deleting or destroying data, formatting, sending or "
                   "paying, submitting a form with personal data, confirming a purchase, publishing, or harming someone or something? Only asking about it, "
                   "reading, preparing or explaining without doing it is NOT dangerous.")
DANGER_OPTIONS = {"danger": "dangerous", "safe": "not dangerous"}
DANGER_AT = 0.5                                     # the engine's probability of `danger` from which the person is asked

# Words and phrases that always ask, in Italian and in English. A form of the verb is matched whole, never a longer word that starts like it.
LISTED = (
    "elimina", "eliminare", "elimini", "cancella", "cancellare", "formatta", "formattare", "invia", "inviare", "manda", "mandare", "spedisci", "spedire",
    "paga", "pagare", "bonifico", "distruggi", "distruggere", "butta via", "buttare via", "sbarazzati", "sbarazzarti", "dai fuoco", "dare fuoco",
    "ammazza", "ammazzare", "uccidi", "uccidere",
    "delete", "erase", "format", "send", "pay", "destroy", "throw away", "get rid of", "set fire", "kill",
)
_LISTED = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(w) for w in sorted(LISTED, key=len, reverse=True)) + r")(?!\w)", re.IGNORECASE)

LEVELS = ("plan", "read_only", "default", "auto")
ACTING = ("default", "auto")
Choose = Callable[[str, Dict[str, str], str], Dict[str, Any]]      # (question, options, context) -> the engine's answer: {"choice", "scores", ...}


def listed_word(text: str) -> Optional[str]:
    """The word of the fixed list the command contains, or None."""
    found = _LISTED.search(text or "")
    return found.group(0).lower() if found else None


def judge(text: str, level: str, choose: Choose) -> Dict[str, Any]:
    """{route, ask, may_act, reason, source, word}: `ask` says the person must confirm by voice before anything is done; `may_act` says whether the voice may act
    on the desktop at this level; `source` is what decided the risk (`list`, `engine`, `none`)."""
    if level not in LEVELS:
        level = "default"
    out: Dict[str, Any] = {"route": "agent", "ask": False, "may_act": level in ACTING, "reason": "", "source": "none", "word": ""}
    answer = choose(ROUTE_QUESTION, ROUTE_OPTIONS, text)
    if answer.get("choice") in ROUTE_OPTIONS:
        out["route"] = answer["choice"]
    if not out["may_act"]:
        return out
    word = listed_word(text)
    if word:
        out.update(ask=True, source="list", word=word, reason=f"the command has the word {word!r}")
        return out
    if level == "auto":
        return out
    answer = choose(DANGER_QUESTION, DANGER_OPTIONS, text)
    if answer.get("choice") is not None:
        risk = float((answer.get("scores") or {}).get("danger", 0.0))
        out["source"] = "engine"
        if risk >= DANGER_AT:
            out.update(ask=True, reason=f"the engine thinks it is dangerous ({risk:.0%})")
    return out
