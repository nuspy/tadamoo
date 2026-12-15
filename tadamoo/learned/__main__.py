"""`python -m tadamoo.learned <folder>`: prints the numbers of the library in that folder as JSON. It reads and never writes."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .report import report
from .store import Library


def main(argv: "list[str]") -> int:
    if len(argv) != 1 or not Path(argv[0]).is_dir():
        print("usage: python -m tadamoo.learned <the learned folder of the user data>", file=sys.stderr)
        return 2
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(report(Library(argv[0])), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
