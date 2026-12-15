"""What kind of thing a value is, found by code: a phone number, an address, a date, a number, a path, a text.

A closed kind has a shape that code can recognise in a sentence without doubt; an open one (free text, a path, a list) has not."""
from __future__ import annotations

import re
from typing import Any, List, Tuple

from tadamoo.repeats import request_signature

CLOSED = ("phone", "email", "url", "date", "number", "bool")
OPEN = ("text", "path", "list")
PHONE_DIGITS = 8

_URL = re.compile(r"\bhttps?://[^\s<>\"']+", re.I)
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/.]\d{1,2}[/.]\d{2,4}\b")
_PHONE = re.compile(r"(?<![\w.])\+?\d[\d\s().-]{5,18}\d(?![\w])")
_PATH = re.compile(r"(?<![\w])(?:[A-Za-z]:[\\/]|~[\\/]|\.{1,2}[\\/]|/)[^\s\"'<>|*?]+|(?<![\w/\\])[\w.-]+(?:[\\/][\w.-]+)+")
_NUMBER = re.compile(r"(?<![\w.])-?\d+(?:[.,]\d+)?(?![\w])")
_QUOTED = re.compile(r"\"([^\"\n]{1,400})\"|«([^»\n]{1,400})»|“([^”\n]{1,400})”")
_ORDER = (("url", _URL), ("email", _EMAIL), ("text", _QUOTED), ("date", _DATE), ("phone", _PHONE), ("path", _PATH), ("number", _NUMBER))


def _is_phone(text: str) -> bool:
    return text.lstrip().startswith("+") or sum(c.isdigit() for c in text) >= PHONE_DIGITS


def find(text: str) -> List[Tuple[str, str, int, int]]:
    """The typed values written in a text, in order: (kind, value, start, end). They do not overlap; the more specific kind wins."""
    found: List[Tuple[str, str, int, int]] = []
    for kind, pattern in _ORDER:
        for m in pattern.finditer(text):
            if kind == "phone" and not _is_phone(m.group(0)):
                continue
            if any(m.start() < e and s < m.end() for _, _, s, e in found):
                continue
            value = next((g for g in m.groups() if g), m.group(0)) if kind == "text" else m.group(0)
            found.append((kind, value, m.start(), m.end()))
    return sorted(found, key=lambda f: f[2])


def kind_of(value: Any) -> str:
    """The kind of one value of a call's arguments."""
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, (list, tuple)):
        return "list"
    text = str(value).strip()
    for kind, pattern in _ORDER:
        if kind != "text" and pattern.fullmatch(text) and (kind != "phone" or _is_phone(text)):
            return kind
    return "text"


def blank(text: str) -> str:
    """The text with each typed value replaced by a word for its kind, so two requests that differ only in their values read the same."""
    out, at = [], 0
    for kind, _, start, end in find(text):
        out += [text[at:start], f" {kind}value "]
        at = end
    return "".join(out + [text[at:]])


def signature(request: str) -> str:
    """What makes two requests the same kind of request: their meaningful words with the values taken out, in a fixed order ("" for a
    text too short to tell requests apart)."""
    return request_signature(blank(request))
