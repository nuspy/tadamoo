"""Programs with windows, started by a shell command.

A command runs in the process of the agent, which can be a service outside the person's desktop: a program with windows started there runs, but nobody
sees it, and a command that starts one directly lasts as long as the program stays open. `window_program` recognises such a command from the program
file itself (the subsystem in its header), so the shell tool can say so and not wait."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

WINDOWS_GUI = 2                         # IMAGE_SUBSYSTEM_WINDOWS_GUI
_PARTS = re.compile(r"&&|\|\||[&|;\r\n]")
# asked to work without a window, or only to answer and end
_NO_WINDOW = re.compile(r"(?i)(?:^|\s)(?:--?headless\S*|--?version|--?help|-h|-v|/\?|/s|/qn?|/quiet|/silent|/verysilent|--?quiet|--?silent|--print-to-pdf\S*|--?convert-to)(?=\s|$)")
_START_SWITCH = re.compile(r"(?i)^/(?:d\S*|i|min|max|separate|shared|low|normal|high|realtime|abovenormal|belownormal|node|affinity|b|machine)$")


def is_window_program(path: str) -> bool:
    """Whether an .exe is built for windows, from its header; False for anything that cannot be read."""
    try:
        with open(path, "rb") as f:
            head = f.read(64)
            if head[:2] != b"MZ":
                return False
            f.seek(struct.unpack_from("<I", head, 0x3C)[0])
            pe = f.read(24 + 70)
        return pe[:4] == b"PE\0\0" and struct.unpack_from("<H", pe, 24 + 68)[0] == WINDOWS_GUI
    except (OSError, struct.error):
        return False


def _registered(name: str) -> str:
    """The path Windows keeps for a program's name (App Paths), or ""."""
    if sys.platform != "win32":
        return ""
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{name}") as key:
                return os.path.expandvars(str(winreg.QueryValue(key, None) or "").strip('"'))
        except OSError:
            continue
    return ""


def find_program(name: str) -> str:
    """The full path of a program given by name or path; "" when it is not on this PC."""
    text = os.path.expandvars(name.strip().strip('"'))
    if any(s in text for s in "\\/"):
        return text if Path(text).is_file() else ""
    with_ext = text if "." in text else text + (".exe" if sys.platform == "win32" else "")
    return shutil.which(text) or _registered(with_ext)


@dataclass
class Windowed:
    name: str
    waits: bool                          # the command lasts as long as the program stays open
    seen: bool                           # its windows are on the person's screen

    def note(self) -> str:
        if self.seen:
            return f"{self.name} has windows and stays open until it is closed"
        return (f"{self.name} has windows, and commands run outside the person's desktop: nobody sees them, the computer tools neither. "
                f"open_on_desktop(target, program={Path(self.name).stem!r}) opens it on the screen")


def _words(part: str) -> List[str]:
    try:
        return [w.strip("\"'") for w in shlex.split(part, posix=False)]
    except ValueError:
        return part.split()


def window_program(command: str, shell: str = "cmd") -> Optional[Windowed]:
    """The program with windows a command starts, or None: another kind of program, or one asked to work without its window."""
    if sys.platform != "win32":
        return None
    for part in _PARTS.split(command or ""):
        words = [w for w in _words(part.strip()) if w]
        if not words or _NO_WINDOW.search(part):
            continue
        started = words[0].lower() in ("start", "start-process", "saps")
        if started:
            words = words[1:]
            if shell == "cmd":
                if words and " " in words[0] and not Path(words[0]).suffix:
                    words = words[1:]                          # start "title" program
                while words and _START_SWITCH.match(words[0]):
                    words = words[1:]
            else:
                words = [w for w in words if not w.startswith("-")]
        elif words[0] == "&" and len(words) > 1:
            words = words[1:]
        path = find_program(words[0]) if words else ""
        if path and is_window_program(path):
            from tadamoo.desktop import outside_desktop
            return Windowed(Path(path).name, waits=not started, seen=not outside_desktop())
    return None
