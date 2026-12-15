"""A long text cut into parts the engines read well, at the ends of sentences. Used when an engine's "read the text in parts" setting is on: each part is
synthesised alone and the audio is joined with a short pause. Standard library only."""
from __future__ import annotations

import re

_SENTENCE = re.compile(r"(?<=[.!?…])[\"')\]]*\s+|\n+")
_CLAUSE = re.compile(r"(?<=[,;:])\s+")


def _pieces(text: str, limit: int) -> list:
    """Sentences; one longer than the limit is cut at its commas, then at spaces."""
    out: list = []
    for sentence in (p.strip() for p in _SENTENCE.split(text)):
        if not sentence:
            continue
        if len(sentence) <= limit:
            out.append(sentence)
            continue
        line = ""
        for clause in _CLAUSE.split(sentence):
            for word in _words(clause, limit):
                if line and len(line) + 1 + len(word) > limit:
                    out.append(line)
                    line = word
                else:
                    line = f"{line} {word}".strip()
        if line:
            out.append(line)
    return out


def _words(clause: str, limit: int) -> list:
    """A clause as it is when it fits; else its words (a word longer than the limit is cut at the limit)."""
    if len(clause) <= limit:
        return [clause]
    out = []
    for word in clause.split():
        while len(word) > limit:
            out.append(word[:limit])
            word = word[limit:]
        out.append(word)
    return out


def split(text: str, limit: int) -> list:
    """The parts, each of at most `limit` characters where a space allows, at least one sentence long when it fits (short sentences are joined)."""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    parts: list = []
    current = ""
    for piece in _pieces(text, limit):
        if current and len(current) + 1 + len(piece) > limit:
            parts.append(current)
            current = piece
        else:
            current = f"{current} {piece}".strip()
    if current:
        parts.append(current)
    return parts
