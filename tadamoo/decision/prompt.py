"""The question a decision engine reads: the options as letters, and the way back from a letter to the option."""
from __future__ import annotations

from typing import Dict, List, Tuple

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
QUESTION_CHARS = 600
CONTEXT_CHARS = 4000


def build(question: str, options: Dict[str, str], context: str = "", label: str = "Command") -> Tuple[List[Dict[str, str]], List[str], List[str]]:
    """(messages, the letters offered, the option names in the same order). The shape is the one the engines were measured with: the question, the
    options on one line, the text last under its `label`, then the instruction to answer with a letter."""
    names = list(options)[:len(LETTERS)]
    letters = list(LETTERS[:len(names)])
    listing = " ".join(f"{letter} = {options[name].rstrip('. ')}." for letter, name in zip(letters, names))
    text = f"{question[:QUESTION_CHARS]}\n{listing}\n"
    if context:
        text += f"{label}: {context[:CONTEXT_CHARS]}\n"
    text += "Answer with one letter, " + ", ".join(letters[:-1]) + (" or " if len(letters) > 1 else "") + letters[-1] + "."
    return [{"role": "user", "content": text}], letters, names


def pick(probs: Dict[str, float], letters: List[str], names: List[str], floor: float = 0.0) -> Tuple[str | None, Dict[str, float]]:
    """The option with the most probability, or None when even that is below `floor`; and every option's probability by name."""
    scores = {name: float(probs.get(letter, 0.0)) for letter, name in zip(letters, names)}
    if not scores:
        return None, scores
    best = max(scores, key=scores.get)
    return (best if scores[best] >= floor else None), scores
