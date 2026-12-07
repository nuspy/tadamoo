"""The bridge to the person's desktop.

TaDaMoo's server can run as a Windows service, in session 0, where nothing it opens reaches the person's screen: no browser page, no
window, no picture of the desktop. The desktop helper (`helper.py`) runs in the person's own session, started at their login by a
scheduled task, and does those things for the server over a local pipe (`bridge.py`): open an address or a file, start a program with
its window, and the computer tools' primitives. The pipe is named after the user and opens only with the key the helper writes in the
user's data folder, which only that user (and the administrators) can read.
"""
from __future__ import annotations

import ctypes
import getpass
import os
import re
import sys
from pathlib import Path

TASK_NAME = "TaDaMoo Desktop Helper"
FORCE_ENV = "TADAMOO_DESKTOP_BRIDGE"           # "1": use the bridge even outside session 0 (tests); "0": never
URL_SCHEMES = ("http", "https", "mailto")


def pipe_address() -> str:
    """The helper's pipe: one per user, so two people on one PC each have their own."""
    user = re.sub(r"[^A-Za-z0-9_.-]", "_", getpass.getuser())[:60] or "user"
    return rf"\\.\pipe\tadamoo-desktop-{user}"


def data_dir() -> Path:
    from serve.userdata import user_data_dir
    return Path(user_data_dir())


def key_file() -> Path:
    return data_dir() / "desktop-helper.key"


def info_file() -> Path:
    return data_dir() / "desktop-helper.json"


def session_id(pid: int = 0) -> int:
    """The Windows session a process runs in (0: the services'); -1 where there are no sessions."""
    if sys.platform != "win32":
        return -1
    out = ctypes.c_ulong(0)
    if not ctypes.windll.kernel32.ProcessIdToSessionId(pid or os.getpid(), ctypes.byref(out)):
        return -1
    return int(out.value)


def outside_desktop() -> bool:
    """Whether this process cannot reach the person's desktop by itself and goes through the helper."""
    forced = os.environ.get(FORCE_ENV, "")
    if forced in ("0", "1"):
        return forced == "1"
    return session_id() == 0


def open_url(url: str) -> str:
    """Opens an address in the person's browser: through the helper when this process is a service, else here. Returns how it went."""
    if not re.match(r"(?i)^(%s):" % "|".join(URL_SCHEMES), str(url or "")):
        raise ValueError("only http, https and mailto addresses are opened")
    if outside_desktop():
        from tadamoo.desktop.bridge import call
        call("open_url", {"url": url})
        return "opened on the person's desktop"
    import webbrowser
    webbrowser.open(url)
    return "opened"
