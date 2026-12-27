"""The voice service of TaDaMoo. Its modules import `callbridge` by that name, so this folder is put on sys.path."""
import sys
from pathlib import Path

_here = str(Path(__file__).resolve().parent)
if _here not in sys.path:
    sys.path.insert(0, _here)


def addons() -> None:
    """The packages the person installed from a page (tadamoo/addon_path.py), importable from here on; called again when one is missing, it may just have been installed."""
    try:
        from tadamoo import addon_path
        addon_path.add()
    except Exception:                    # noqa: BLE001 (the service works without them)
        pass


addons()
