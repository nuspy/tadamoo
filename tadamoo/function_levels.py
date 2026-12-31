"""The thinking level of each function: the small jobs the program does for a conversation (summaries, memory, routing, checks) and the ones that write
a skill or a mod.

Each function has a setting `fx_<name>` in an inference profile, like every other setting (serve/inference_profiles.py): the program's own value, the profile's,
then the differences of the component that asked (a conversation, a plan, a skill, an archive). A function with no value is left to the provider
(`inherit`). A process that runs a conversation is given the levels in force for it and hears of a change (`configure`); a job of the server with no conversation
behind it reads the Machine Default (`machine`)."""
from __future__ import annotations

import threading
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from tadamoo.llmswitch import reasoning

PREFIX = "fx_"

#: name -> (the level it has unless a profile says otherwise, the name in Italian, the name in English)
FUNCTIONS: Dict[str, Tuple[str, str, str]] = {
    "compaction": ("none", "Compattazione del contesto", "Context compaction"),
    "chat_summary": ("none", "Riassunto della conversazione", "Conversation summary"),
    "diary": ("none", "Scrittura del diario", "Writing the diary"),
    "memory_consolidate": ("none", "Riordino delle memorie personali", "Tidying up personal memories"),
    "memory_extract": ("none", "Scrittura delle memorie personali", "Writing personal memories"),
    "memory_rank": ("none", "Scelta delle note di progetto", "Choosing project notes"),
    "recall_queries": ("none", "Domande per l'archivio di conoscenza", "Questions for the knowledge archive"),
    "rag_discover": ("none", "Ricerca di fonti per un archivio", "Finding sources for an archive"),
    "router": ("none", "Instradamento della richiesta", "Routing a request"),
    "triage": ("none", "Primo sguardo alla richiesta", "First look at a request"),
    "optimize": ("none", "Riscrittura del messaggio", "Rewriting the message"),
    "suggestions": ("none", "Suggerimenti dei prossimi messaggi", "Next-message suggestions"),
    "progress": ("none", "Avanzamento del lavoro", "Progress of the work"),
    "tool_extract": ("none", "Estratto dei risultati degli strumenti", "Extract of tool results"),
    "completion_check": ("none", "Controllo «lavora finché non è fatto»", "Work-until-done check"),
    "course_diagnosis": ("none", "Esame di un errore che si ripete", "Look at a failure that repeats"),
    "question_answer": ("none", "Domande dell'agente che non richiedono la persona", "Agent questions that do not need the person"),
    "auto_approve": ("none", "Approvazione automatica", "Automatic approval"),
    "inject_screen": ("none", "Controllo delle istruzioni nascoste", "Screening for hidden instructions"),
    "lessons": ("none", "Lezioni dal lavoro fatto", "Lessons from the work done"),
    "guidelines_merge": ("none", "Unione dei file AGENTS.md", "Merging AGENTS.md files"),
    "judge": ("none", "Giudice delle prove", "Judge"),
    "conversation_card": ("none", "Scheda della conversazione", "Conversation card"),
    "persona_learning": ("none", "Apprendimento della personalità", "Learning the persona"),
    "plan_wait": ("none", "Attese dei piani", "Plan waits"),
    "planner_alignment": ("none", "Allineamento del piano", "Plan alignment"),
    "diagram_fix": ("none", "Correzione dei diagrammi", "Diagram repair"),
    "interruption": ("none", "Interruzioni nella voce", "Voice interruptions"),
    "connector_review": ("none", "Controllo dei connettori", "Connector review"),
    "merge_assist": ("none", "Unione di rami e file", "Merging branches and files"),
    "skill_describe": ("none", "Descrizione delle skill", "Describing skills"),
    "skill_values": ("none", "Valori dei parametri di una skill", "Values of a skill's parameters"),
    "skill_author": ("max", "Scrittura di skill", "Writing skills"),
    "mod_author": ("max", "Scrittura di mod", "Writing mods"),
}

#: Where a job with no conversation behind it finds the levels of the Machine Default; the server sets it.
machine: Optional[Callable[[], Mapping[str, Any]]] = None

_lock = threading.Lock()
_active: Optional[Dict[str, Optional[str]]] = None


def key(name: str) -> str:
    return PREFIX + name


def keys() -> Tuple[str, ...]:
    return tuple(key(name) for name in FUNCTIONS)


def defaults() -> Dict[str, str]:
    """`fx_<name>` -> the program's own level, for every function."""
    return {key(name): spec[0] for name, spec in FUNCTIONS.items()}


def check(value: Any) -> Optional[str]:
    """A level kept for a function: one of the levels, or None (no value: the provider's own). ValueError when it is anything else."""
    if value is None or value == reasoning.INHERIT:
        return None
    if value in reasoning.LEVELS:
        return str(value)
    raise ValueError("a thinking level: " + ", ".join(reasoning.LEVELS) + ", or no value")


def levels_in(settings: Mapping[str, Any]) -> Dict[str, Optional[str]]:
    """{name: level or None} from a component's settings (the `fx_` ones); a function the settings do not have keeps the program's own level."""
    out: Dict[str, Optional[str]] = {}
    for name, (default, _, _) in FUNCTIONS.items():
        value = settings.get(key(name), default) if key(name) in settings else default
        try:
            out[name] = check(value)
        except ValueError:
            out[name] = default
    return out


def configure(levels: Optional[Mapping[str, Optional[str]]]) -> None:
    """The levels in force for the conversation this process runs; None goes back to the Machine Default."""
    global _active
    with _lock:
        picked: Dict[str, Optional[str]] = {}
        for name, value in (levels or {}).items():
            if name in FUNCTIONS:
                try:
                    picked[name] = check(value)
                except ValueError:                              # a level that is not one: the function keeps its own
                    continue
        _active = None if levels is None else picked


def level(name: str) -> str:
    """The level to send for `name`: a level, or `inherit` (the provider's own) when there is none."""
    if name not in FUNCTIONS:
        raise KeyError(name)
    with _lock:
        active = _active
    if active is not None and name in active:
        return active[name] or reasoning.INHERIT
    if machine is not None:
        try:
            return levels_in(machine())[name] or reasoning.INHERIT
        except Exception:                                       # no profile to read: the program's own level
            pass
    return FUNCTIONS[name][0]


def extra(name: str) -> Dict[str, str]:
    """`{"reasoning_effort": level}` for a call of the function; nothing for a function left to the provider."""
    got = level(name)
    return {} if got == reasoning.INHERIT else {"reasoning_effort": got}
