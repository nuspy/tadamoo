"""A text file written so that a reader, or a stop at any moment, finds the old one or the new one, never part of it."""
from __future__ import annotations

import os
import shutil
import tempfile
import time
from pathlib import Path


def write_whole(path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            shutil.copymode(path, tmp)
        for attempt in range(20):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:                  # a reader has it open for a moment (Windows)
                if attempt == 19:
                    raise
                time.sleep(0.025)
    finally:
        Path(tmp).unlink(missing_ok=True)
