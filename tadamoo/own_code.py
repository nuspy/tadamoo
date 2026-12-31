"""TaDaMoo's own code: which calls of the model would change it or put a change in use.

At the Auto level nothing is asked, except this: a change of the program itself is made, and installed, only after the person's yes
(tadamoo/permissions.py). The changes TaDaMoo proposes have their own way (tadamoo/selfstudy.py, tadamoo/selfgit.py), which asks at both
steps; this covers a file tool or a command that reaches the same files directly.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Tuple

from tadamoo.permissions import GROUPS, OUTSIDE_READ_TOOLS, statements

CHANGE, INSTALL = "change", "install"
READERS = frozenset(GROUPS["read"]) | OUTSIDE_READ_TOOLS
_INSTALL = re.compile(r"local_release|local-release|self-limits/(?:decide|proposal|copy)", re.I)
_PATH_KEY = re.compile(r"path|file|folder|dir|dest|target|cwd|workspace", re.I)
_TEXT_KEY = ("command", "code", "script")
_WRITES = re.compile(r"write|open\s*\([^)]*['\"][rb]*[wax]|unlink|remove|rename|replace\s*\(|copy|move|delete|mkdir|rmtree|subprocess|system\s*\(|exec|spawn|git", re.I)
_RUNNERS = frozenset("python python3 py node pytest powershell pwsh".split())      # they run a program of TaDaMoo: using it is not changing it
_INLINE = re.compile(r"\s-(?:c|e|command|encodedcommand|m\s+(?!pytest))\b", re.I)
_READ_VERBS = frozenset("ls dir cat type head tail grep rg findstr find wc cd pwd get-content get-childitem select-string test-path".split())
_GIT_READS = frozenset("status diff log show blame grep ls-files rev-parse".split())


def _harmless(command: str) -> bool:
    """Every statement of the command only reads, or runs a program from its file, and none writes its output to a file."""
    parts = statements(command)
    if not parts:
        return False
    for part in parts:
        words = part.replace('"', " ").replace("'", " ").split()
        plain = re.sub(r"2>&1|2>\s*(?:/dev/null|\$null|nul)\b", " ", part, flags=re.I)
        if not words or ">" in plain or re.search(r"\s-(?:exec|execdir|delete|ok|fprint)", part):
            return False
        verb = words[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
        name = verb[:-4] if verb.endswith(".exe") else verb
        if (name in _RUNNERS and not _INLINE.search(part)) or verb.endswith((".ps1", ".bat", ".cmd")):
            continue
        if verb == "git" and len(words) > 1 and words[1].lower() in _GIT_READS and "--output" not in part:
            continue
        if verb not in _READ_VERBS:
            return False
    return True


def _reads(text: str) -> bool:
    """The text only looks at the installer's file (a search, a print): its first word is a verb that reads."""
    return bool(text.split()) and text.split()[0].lower() in _READ_VERBS | {"git"}


def _strings(value: Any, key: str = "") -> Iterator[Tuple[str, str]]:
    if isinstance(value, str):
        yield key, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, str(k))
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v, key)


def _flat(path: Any) -> str:
    return os.path.normcase(os.path.normpath(str(path))).replace("\\", "/").rstrip("/").lower()


def watcher(roots: Iterable[Any], workspace: Any) -> Callable[[str, Dict[str, Any]], str]:
    """The check a conversation's permissions use: "change" or "install" when the call reaches the program's own code in `roots`, else ""."""
    own: List[str] = list(dict.fromkeys(_flat(Path(r).resolve()) for r in roots if r))
    inside = lambda path: any(path == r or path.startswith(r + "/") for r in own)
    base = Path(workspace).resolve()
    at_home = inside(_flat(base))

    def check(tool: str, arguments: Dict[str, Any]) -> str:
        found = ""
        for key, text in _strings(arguments):
            if key in _TEXT_KEY:
                fine = _harmless(text) if key == "command" else not _WRITES.search(text)
                if _INSTALL.search(text) and not (fine and _reads(text)):
                    return INSTALL
                there = at_home or any(r in re.sub(r"[\\/]+", "/", text).lower() for r in own)
                if there and not fine:
                    found = CHANGE
            elif tool not in READERS and _PATH_KEY.search(key) and len(text) < 1000 and "\n" not in text:
                try:
                    if inside(_flat((base / text).resolve())):
                        found = CHANGE
                except (OSError, ValueError):
                    continue
        return found
    return check
