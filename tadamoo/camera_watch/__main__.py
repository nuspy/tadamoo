"""`python -m tadamoo.camera_watch [--data FOLDER] [--server URL]`: runs the camera watch until it is stopped."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import settings
from .effects import RealEffects
from .runner import Watch


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
        return bool(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def main() -> int:
    ap = argparse.ArgumentParser(prog="tadamoo.camera_watch")
    ap.add_argument("--data", help="the user data folder (default: the one TaDaMoo uses)")
    ap.add_argument("--server", default="http://127.0.0.1:7242", help="TaDaMoo's server, for the notice and the question in the app")
    args = ap.parse_args()
    if args.data:
        os.environ["TADAMOO_DATA"] = args.data
    from serve import userdata
    directory = Path(args.data) if args.data else userdata.user_data_dir()
    status = directory / settings.STATUS_FILE
    try:
        other = json.loads(status.read_text(encoding="utf-8"))
        if other.get("pid") != os.getpid() and _alive(int(other.get("pid", 0))) and time.time() - float(other.get("updated", 0)) < 15:
            print(f"the camera watch already runs (pid {other['pid']})", file=sys.stderr)
            return 1
    except (OSError, ValueError, TypeError):
        pass
    watch = Watch(directory, RealEffects(directory / "camera_watch", args.server))
    try:
        watch.run()
    except KeyboardInterrupt:
        watch.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
