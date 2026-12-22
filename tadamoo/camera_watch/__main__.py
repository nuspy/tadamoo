"""`python -m tadamoo.camera_watch [--data FOLDER] [--server URL]`: runs the camera watch until it is stopped.

Started again by Windows every minute (the task "TaDaMoo camera watch"): a copy that finds a healthy one running leaves at once; a copy that finds
the other gone starts; one that finds the other alive but not writing its status for `HANG_S` seconds ends it and takes its place."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Callable, Optional

from . import settings

HANG_S = 120.0                  # a status older than this, in a process that still exists, is a stuck program
LOG_MAX = 5 * 1024 * 1024


def decide(status: Optional[dict], me: int, now: float, alive: Callable[[int], bool], hang_s: float = HANG_S) -> str:
    """"run" when none runs, "wait" when a healthy one does, "replace" when one exists but is stuck."""
    pid = int((status or {}).get("pid") or 0)
    if not pid or pid == me or not alive(pid):
        return "run"
    return "replace" if now - float((status or {}).get("updated") or 0) > hang_s else "wait"


def _is_watch(pid: int) -> bool:
    """True when `pid` is a camera watch (not another program that took the number)."""
    import psutil
    try:
        return "tadamoo.camera_watch" in " ".join(psutil.Process(pid).cmdline())
    except (psutil.Error, OSError):
        return False


def _end(pid: int) -> None:
    import psutil
    try:
        p = psutil.Process(pid)
        for child in p.children(recursive=True):
            child.kill()
        p.kill()
        p.wait(10)
    except (psutil.Error, OSError):
        pass


def _log_to_file(directory: Path) -> None:
    """Without a console (the program runs hidden) what it prints goes to `camera_watch.log`, which is renamed to `.1` when it grows."""
    if sys.stdout is not None and sys.stderr is not None and "pythonw" not in os.path.basename(sys.executable).lower():
        return
    log = directory / "camera_watch.log"
    try:
        if log.exists() and log.stat().st_size > LOG_MAX:
            os.replace(log, log.with_suffix(".log.1"))
    except OSError:
        pass
    sys.stdout = sys.stderr = open(log, "a", encoding="utf-8", buffering=1)


def main() -> int:
    ap = argparse.ArgumentParser(prog="tadamoo.camera_watch")
    ap.add_argument("--data", help="the user data folder (default: the one TaDaMoo uses)")
    ap.add_argument("--server", default="http://127.0.0.1:7242", help="TaDaMoo's server, for the notice and the question in the app")
    args = ap.parse_args()
    if args.data:
        os.environ["TADAMOO_DATA"] = args.data
    from serve import userdata
    directory = Path(args.data) if args.data else userdata.user_data_dir()
    try:
        status = json.loads((directory / settings.STATUS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        status = None
    verdict = decide(status, os.getpid(), time.time(), _is_watch)
    if verdict == "wait":
        return 0
    _log_to_file(directory)
    if verdict == "replace":
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} the watch (pid {status['pid']}) is stuck: ended, taking its place", flush=True)
        _end(int(status["pid"]))
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} camera watch starts (pid {os.getpid()})", flush=True)
    from .effects import RealEffects
    from .runner import Watch
    watch = Watch(directory, RealEffects(directory / "camera_watch", args.server))
    try:
        watch.run()
    except KeyboardInterrupt:
        watch.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
