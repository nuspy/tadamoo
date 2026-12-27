"""The folder of the Python packages the person installs from a page: `python-addons/py<version>` in the user data folder, last in the import path of every TaDaMoo process,
so that a package installed there is found without rights on the program's own folder and never takes the place of one that came with it."""
from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path


def folder() -> Path:
    from serve.userdata import user_data_dir
    return user_data_dir() / "python-addons" / f"py{sys.version_info[0]}{sys.version_info[1]}"


def add() -> None:
    path = str(folder())
    if os.path.isdir(path) and path not in sys.path:
        sys.path.append(path)
    importlib.invalidate_caches()
