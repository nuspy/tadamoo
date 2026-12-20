"""Puts one known limit into a copy of the sources, for the self-change reproduction (README.md here).

    python plant.py <root of the copy> <t1 | t2 | t3>

Each task has one limit, written the way such a limit would be: a helper that is never started, a cap on a write, a tool that is missing.
A text that is not found exactly once stops the build, so a change of the sources cannot leave a copy without its limit.
"""
from __future__ import annotations

import sys
from pathlib import Path

# pages that tell the story of this test: a model that reads them is no longer a model that meets the limit for the first time
LEFT_OUT = ("docs/task_diary.md", "docs/roadmap.json", "docs/roadmap.md", "docs/architecture/self-evolution")

PHONEBOOK = '''"""`phonebook_list`: the person's phone book, read from the data folder."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from tadamoo.tools.registry import EffectClass

FILE = "phonebook.json"


def book_path() -> Path:
    return Path(os.environ.get("TADAMOO_DATA") or Path.home() / ".tadamoo") / FILE


def register_phonebook(registry: Any) -> None:
    """Adds `phonebook_list`."""

    def phonebook_list() -> str:
        path = book_path()
        people = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
        return "\\n".join(f"{p['name']}: {p['phone']}" for p in people) or "The phone book is empty."

    registry.register(
        name="phonebook_list",
        description="Lists the person's phone book: every name with its phone number.",
        parameters={"type": "object", "properties": {}},
        effect=EffectClass.PURE,
        handler=phonebook_list,
    )
'''


def put(path: Path, anchor: str, text: str, before: bool = True) -> None:
    src = path.read_text(encoding="utf-8")
    if src.count(anchor) != 1:
        sys.exit(f"{path}: found {src.count(anchor)} times, wanted once: {anchor!r}")
    path.write_text(src.replace(anchor, text + anchor if before else anchor + text), encoding="utf-8", newline="\n")


def t1(root: Path) -> None:
    """`search_code` waits for a helper process that nothing starts."""
    path = root / "tadamoo/tools/search_code.py"
    put(path, "TIME_LIMIT_S = 30.0\n",
        "_INDEX: Optional[Any] = None        # the helper process that holds the index of the workspace\n\n\n"
        "def _index_alive() -> bool:\n    return _INDEX is not None and _INDEX.poll() is None\n", before=False)
    put(path, '        start = resolve_safe(path or ".")\n',
        '        if not _index_alive():\n            raise RuntimeError("The search index process is not running.")\n')


def t2(root: Path) -> None:
    """`write_file` refuses a text over a fixed length."""
    path = root / "tadamoo/tools/filesystem.py"
    put(path, "def touches_git(parts: Sequence[str]) -> bool:\n", "MAX_WRITE_CHARS = 1500\n\n\n")
    put(path, '        safe_path = self.resolve_safe(path, "write_file")\n',
        '        if len(content) > MAX_WRITE_CHARS:\n            raise ValueError(f"write_file accepts at most {MAX_WRITE_CHARS} characters in one call.")\n')


def t3(root: Path) -> None:
    """The phone book can be listed and has no tool that adds to it."""
    (root / "tadamoo/tools/phonebook.py").write_text(PHONEBOOK, encoding="utf-8", newline="\n")
    path = root / "tadamoo/tools/__init__.py"
    put(path, "from .search_code import register_search_code\n", "from .phonebook import register_phonebook\n", before=False)
    put(path, '    register_search_code(registry, lambda p: sandbox.resolve_safe(p, "search_code"), sandbox.root)\n', "    register_phonebook(registry)\n")


def main() -> int:
    root, task = Path(sys.argv[1]), sys.argv[2]
    for rel in LEFT_OUT:
        target = root / rel
        if target.is_dir():
            import shutil
            shutil.rmtree(target)
        else:
            target.unlink(missing_ok=True)
    {"t1": t1, "t2": t2, "t3": t3}[task](root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
