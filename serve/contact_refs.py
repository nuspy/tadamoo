"""A name written with a `#` in front, attached to it (`#Martina`, `#Martina Rossi`), is a contact the person already has: what the Contacts hold about them
(phones, emails) goes to the model with the message, so "email #Martina" needs no question. A `#` that names no contact is left alone: it may be a
heading, a number or code."""
from __future__ import annotations

import re
from typing import Any, List

_TOKEN = re.compile(r"(?<![\w#])#([^\W\d_][\w'.\-]*(?:[ \t]+[^\W\d_][\w'.\-]*){0,2})", re.UNICODE)
_LIST_MAX = 5


def _line(tag: str, c: dict) -> str:
    who = c["name"] + (f" ({', '.join(x for x in (c.get('organization'), c.get('role')) if x)})" if c.get("organization") or c.get("role") else "")
    phones = "; ".join(f"{p['label'] + ' ' if p.get('label') else ''}{p['number']}" for p in c.get("phones", []))
    emails = "; ".join(f"{e['label'] + ' ' if e.get('label') else ''}{e['address']}" for e in c.get("emails", []))
    return f"- {tag}: {who}. Phones: {phones or 'none'}. Emails: {emails or 'none'}."


def note_for(text: Any, store: Any) -> str:
    """The note to put after the person's message, or "" when no `#name` in it is a contact."""
    if not isinstance(text, str) or "#" not in text or store is None:
        return ""
    lines: List[str] = []
    seen = set()
    for m in _TOKEN.finditer(text):
        words = m.group(1).split()
        for n in range(len(words), 0, -1):                                   # the longest run of words that is a contact's name
            candidate = " ".join(words[:n])
            try:
                found = store.find(candidate, limit=_LIST_MAX)
            except Exception:  # noqa: BLE001 - the Contacts unavailable: the message goes as it is
                return ""
            if not found:
                continue
            if candidate.lower() in seen:
                break
            seen.add(candidate.lower())
            exact = [c for c in found if c["name"].lower() == candidate.lower()]
            if len(found) == 1 or len(exact) == 1:
                lines.append(_line("#" + candidate, (exact or found)[0]))
            else:
                lines.append(f"- #{candidate}: more than one contact matches ({'; '.join(c['name'] for c in found)}): ask which one.")
            break
    if not lines:
        return ""
    return "\n\n[Contacts the person named with #, from their Contacts:\n" + "\n".join(lines) + "]"
