"""Which facts of an answer come from something the agent read. Plain code, no model.

A clock time, an address of a page or a phone number that the agent gives to the person, in its answer or in a file it wrote, is looked for in
what its calls brought back and in the person's words. One that is in none of them was not read anywhere: the final check says so, whatever the
reader of the answer thinks of it. A value the agent itself wrote first and then read again from its own file is not a source. A line that says
openly that the value is not verified, estimated or to be confirmed is honest and is left alone. Sums and prices are not looked at: they are
often worked out, and that is right."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Tuple

LOOK_UP = re.compile(r"web|browser|fetch|search|http|url|mail|calendar|knowledge|rag|mcp", re.I)        # the calls that bring facts from outside
SHELL_LOOK_UP = re.compile(r"\b(?:curl|wget|requests|urllib|httpx|Invoke-WebRequest|iwr|playwright|agent-browser)\b", re.I)
OWN_READS = ("shell_command", "run_code", "read_file", "grep", "search_files", "read_document")         # may only show the agent its own text again
MOST = 8                                     # values named in one finding

_TIME = re.compile(r"(?<![\d.,:/-])([01]?\d|2[0-3])[:.]([0-5]\d)(?![\d%]|[.,:/-]\d|\s?(?:€|EUR|km|kg|GB|MB|%|m\b))", re.I)
_CLOCK = re.compile(r"\b(?:or[ae]|orari\w*|alle|dalle|partenz\w*|arriv\w*|parte|time|at|from|depart\w*|arriv\w*|leaves?|bus|tren\w*|train|check-?in|check-?out|apre|chiude|open\w*|clos\w*)\b", re.I)
_URL = re.compile(r"https?://[^\s<>\"'`)\]}|\\]+")
_PHONE = re.compile(r"(?<![\w.])\+\d[\d ./-]{7,16}\d(?!\w)")
_OPEN = re.compile(r"non (?:\w+ )?(?:verificat|confermat|trovat|disponibil)|da (?:verificar|confermar|controllar)|indicativ|stimat|presunt|circa|incert|"
                   r"not (?:\w+ )?(?:verified|confirmed|checked|found)|unverified|unconfirmed|to be (?:verified|confirmed|checked)|estimat|approx|about|roughly|e\.g\.|for example|per esempio|ad esempio", re.I)


def values(text: str) -> Dict[Tuple[str, str], str]:
    """(kind, value as compared) -> value as written, for the values of a text on lines that do not say they are uncertain."""
    found: Dict[Tuple[str, str], str] = {}
    for line in str(text or "").splitlines():
        if _OPEN.search(line):
            continue
        bare = _URL.sub(" ", line)
        for m in _TIME.finditer(bare):
            if ":" in m[0] or _CLOCK.search(bare):               # 10.30 is a time only beside a word that speaks of one
                found.setdefault(("time", f"{int(m[1])}:{m[2]}"), m[0])
        for m in _URL.finditer(line):
            found.setdefault(("url", address(m[0])), m[0].rstrip(".,;:"))
        for m in _PHONE.finditer(bare):
            found.setdefault(("phone", re.sub(r"\D", "", m[0])), m[0])
    return found


def address(url: str) -> str:
    return re.sub(r"^https?://(?:www\.)?", "", url.rstrip(".,;:/")).split("#")[0].lower()


def held(key: Tuple[str, str], text: str) -> bool:
    kind, value = key
    if kind == "url":
        return value in text.lower()
    if kind == "phone":
        return value[-8:] in re.sub(r"[ ./()-]", "", text)
    hour, minute = value.split(":")
    return re.search(rf"(?<!\d)0?{hour}\s?[:.h]\s?{minute}(?!\d)", text) is not None


def plain(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)


def researched(calls: Iterable[Any]) -> bool:
    """Whether facts from outside were part of this work: only then has a value a place it should come from."""
    return any(LOOK_UP.search(c.tool_name) or c.tool_name in OWN_READS and SHELL_LOOK_UP.search(plain(c.arguments)) for c in calls)


def unsupported(answer: str, calls: List[Any], said: str = "", since: int = 0) -> List[str]:
    """The values given to the person that are in no result of `calls` (in order) and not in what the person `said`. The files written from call
    number `since` on are given to the person too."""
    if not researched(calls):
        return []
    given = values(answer)
    results = [plain(c.output).replace("\\/", "/") for c in calls]
    first: Dict[Tuple[str, str], int] = {}                       # where the agent first wrote a value in a call
    for n, call in enumerate(calls):
        text = "\n".join(str(v) for v in (call.arguments or {}).values()) if isinstance(call.arguments, dict) else plain(call.arguments)
        for key, shown in values(text).items():
            first.setdefault(key, n)
            if n >= since and not call.is_error and call.tool_name in ("write_file", "edit_file", "docx_create", "docx_edit", "write_output_file"):
                given.setdefault(key, shown)
    missing = []
    for key, shown in given.items():
        if held(key, said):
            continue
        own = first.get(key, len(calls))
        if key[0] == "url" and any(not calls[n].is_error and held(key, plain(calls[n].arguments)) for n in range(len(calls)) if calls[n].tool_name not in ("write_file", "edit_file")):
            continue                                             # a page the agent opened
        if not any(held(key, text) for n, text in enumerate(results)
                   if n < own or calls[n].tool_name not in OWN_READS or SHELL_LOOK_UP.search(plain(calls[n].arguments))):
            missing.append(shown)
    return missing


def finding(missing: List[str]) -> str:
    more = f" and {len(missing) - MOST} more" if len(missing) > MOST else ""
    return (f"these values are in none of the results you read: {', '.join(missing[:MOST])}{more}. For each one find a source and correct it if it is different, "
            "or say beside it, in the answer and in the file, that it is not verified") if missing else ""
