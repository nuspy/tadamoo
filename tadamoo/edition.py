"""Which edition of TaDaMoo this copy is. The Microsoft Store edition (tools/windows/msix) carries the file `store-edition` in its folder: what the Store does not allow
is not offered there (drivers, the dark web option, the models whose refusals were removed). Every other copy is the full one."""
from __future__ import annotations

import os
from pathlib import Path

MARK = "store-edition"
ROOT = Path(__file__).resolve().parents[1]
NOT_IN_STORE = frozenset({"darkweb", "phone", "zadig", "tor"})              # functions (serve/installs.py) and parts (serve/components.py)


def store() -> bool:
    return os.environ.get("TADAMOO_EDITION") == "store" or (ROOT / MARK).is_file()


def offered(what: str) -> bool:
    return not (what in NOT_IN_STORE and store())
