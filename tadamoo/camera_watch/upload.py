"""Sends the recordings away and removes the old ones.

`target` is a folder (copied into) or `user@host:/folder` (scp over ssh with the user's own key). A file that could not be sent stays where it
is and is tried again at the next round; a sent file moves into `sent/` of the recordings folder until it is older than `keep_days`."""
from __future__ import annotations

import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import List

_REMOTE = re.compile(r"^(?P<host>[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+|[A-Za-z0-9_.-]+):(?P<dir>/.*)$")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def send(path: Path, target: str, timeout_s: float = 900) -> None:
    """Copies one file to `target`; raises when it did not arrive."""
    remote = _REMOTE.match(target)
    if remote is None:
        dest = Path(target)
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest / path.name)
        return
    host, folder = remote["host"], remote["dir"]
    opts = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]
    subprocess.run(["ssh", *opts, host, f"mkdir -p '{folder}'"], check=True, timeout=60, capture_output=True, creationflags=_NO_WINDOW)
    subprocess.run(["scp", *opts, str(path), f"{host}:{folder}/"], check=True, timeout=timeout_s, capture_output=True, creationflags=_NO_WINDOW)


def pending(folder: Path) -> List[Path]:
    return sorted(p for p in folder.glob("*.mp4") if p.is_file())


def round_(folder: Path | str, target: str, keep_days: int, now: float | None = None) -> dict:
    """One pass: sends what waits, then clears `sent/`. Returns {"sent": n, "failed": n, "removed": n}."""
    folder = Path(folder)
    done = folder / "sent"
    sent = failed = removed = 0
    for p in pending(folder):
        try:
            send(p, target)
        except Exception:
            failed += 1
            continue
        done.mkdir(exist_ok=True)
        shutil.move(str(p), str(done / p.name))
        sent += 1
    limit = (now if now is not None else time.time()) - keep_days * 86400
    for p in done.glob("*.mp4"):
        if p.stat().st_mtime < limit:
            p.unlink()
            removed += 1
    return {"sent": sent, "failed": failed, "removed": removed}
