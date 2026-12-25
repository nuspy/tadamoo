"""What the computer tools need from the machine: the screens, a picture of an area, the windows, the accessibility tree of a window, the pointer and
the keyboard. One class per system (windows.py, x11.py); the tools (tools.py) and the session (session.py) know nothing of the system, so they are
tried with a backend that only records what it was asked (tests/test_computer.py).

Every position is in pixels of the whole desktop, the origin at the top left of the virtual screen (a second screen to the left has negative x).
"""
from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple, Union

MODIFIERS = ("ctrl", "shift", "alt", "win")
_MODIFIER_NAMES = {"control": "ctrl", "ctl": "ctrl", "cmd": "win", "command": "win", "super": "win", "meta": "win", "windows": "win", "option": "alt", "opt": "alt"}
_KEY_NAMES = {"esc": "escape", "return": "enter", "del": "delete", "ins": "insert", "pgup": "pageup", "pgdn": "pagedown", "pagedown": "pagedown", "spacebar": "space",
              "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right", "plus": "+"}
NAMED_KEYS = ("enter", "tab", "escape", "backspace", "delete", "space", "home", "end", "pageup", "pagedown", "up", "down", "left", "right", "insert",
              *(f"f{n}" for n in range(1, 13)))
PUNCTUATION = "-=[];',./`\\+"


class ComputerError(RuntimeError):
    """Something the computer tools could not do; the message is for the model and says what to change."""


@dataclass(frozen=True)
class Monitor:
    index: int                # 1, 2, ... from the left
    left: int
    top: int
    width: int
    height: int
    primary: bool = False

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom


@dataclass
class Window:
    id: int
    title: str
    app: str
    left: int
    top: int
    width: int
    height: int
    foreground: bool = False
    minimized: bool = False


@dataclass
class UiNode:
    id: int
    role: str
    name: str
    left: int
    top: int
    width: int
    height: int
    depth: int = 0
    enabled: bool = True
    value: str = ""
    states: str = ""          # checked, unchecked, selected, expanded, collapsed: what the element says of itself
    ref: str = ""             # the backend's own handle for the element when it can act on one without the pointer (agent-desktop: @snapshot:eN)


def parse_combo(text: str) -> List[str]:
    """`Ctrl+Shift+S` as ["ctrl", "shift", "s"]: the modifiers, then one key (a letter, a digit, a named key, F1-F12 or one punctuation mark). A lone key is fine."""
    parts = [p.strip().lower() for p in str(text).replace(" ", "").split("+") if p.strip()]
    if not parts:
        raise ComputerError("a key combination is a key or modifiers and a key, for example Enter, Ctrl+C or Alt+Tab")
    parts = [_MODIFIER_NAMES.get(p, p) for p in parts]
    parts = [_KEY_NAMES.get(p, p) for p in parts]
    *mods, key = parts
    for m in mods:
        if m not in MODIFIERS:
            raise ComputerError(f"'{m}' is not a modifier: use ctrl, shift, alt or win before the last key")
    if len(set(mods)) != len(mods):
        raise ComputerError("a modifier is named twice")
    valid = key in MODIFIERS or key in NAMED_KEYS or (len(key) == 1 and (key.isalnum() and key.isascii() or key in PUNCTUATION))
    if not valid:
        raise ComputerError(f"'{key}' is not a key the tool knows: a letter, a digit, {', '.join(NAMED_KEYS[:15])}... or F1-F12")
    return [*mods, key]


Target = Union[str, Tuple[int, int]]       # an element's ref, or a position on the desktop


@dataclass
class RowList:
    """A list, table or tree of a window, with every row the program tells of, in view or not."""
    ref: str
    name: str
    rows: List[Dict[str, Any]]                 # {"text", "ref", "key" (the program's own mark for the row, or ""), "hidden"}
    scrolls: bool = False                      # it can be scrolled
    area: int = 0


class Backend:
    """The machine as the computer tools see it. A method a system cannot do raises ComputerError saying so.

    The native backends give primitives (move, button down and up, wheel, key down and up, one character) and the session composes the gestures. A backend with
    `gestures` set (agent-desktop) does whole gestures itself, on an element's ref when it has one, and the session calls those instead."""

    name = "none"
    gestures = False          # click, drag, scroll, press, type_into and type_focus below are implemented
    clipboard = False         # clipboard_get and clipboard_set are implemented
    tree_note = ""            # something to tell the model about the last ui_tree (partial, thin)

    def can_see_cursor(self) -> bool:
        return True

    def click(self, target: Target, button: str, count: int) -> str:
        raise ComputerError("this system clicks only with the pointer primitives")

    def drag(self, source: Target, destination: Target) -> str:
        raise ComputerError("this system drags only with the pointer primitives")

    def scroll(self, target: Optional[Target], direction: str, amount: int) -> str:
        raise ComputerError("this system scrolls only with the pointer primitives")

    def press(self, keys: List[str]) -> str:
        raise ComputerError("this system presses keys only one at a time")

    def type_into(self, ref: str, text: str) -> str:
        raise ComputerError("this system cannot type into an element")

    def lists(self, window_id: int, whole: bool = True) -> List[RowList]:
        """The lists of a window with their rows, also the ones out of view that the program tells of; not `whole` is quicker: the cells of the rows out of view are left out, and most of those rows."""
        raise ComputerError("the rows out of view of a list cannot be read here: that needs agent-desktop (Wallet > Computer control)")

    def scroll_to(self, ref: str) -> str:
        raise ComputerError("this system cannot bring an element into view")

    def set_value(self, ref: str, role: str, value: str) -> str:
        """Gives a field its whole value by its ref: the text of an edit, the choice of a list, true or false for a box."""
        raise ComputerError("this system cannot give an element a value")

    def type_focus(self, text: str) -> str:
        raise ComputerError("this system types only one character at a time")

    def clipboard_get(self) -> str:
        raise ComputerError("this system gives no access to the clipboard")

    def clipboard_set(self, text: str) -> str:
        raise ComputerError("this system gives no access to the clipboard")

    def unavailable(self) -> str:
        """Why this backend cannot work here (what to install), or '' when it can."""
        return ""

    def monitors(self) -> List[Monitor]:
        raise ComputerError("this system gives no list of screens")

    def capture(self, left: int, top: int, width: int, height: int, out_width: int, out_height: int) -> bytes:
        """A PNG of the area, scaled to out_width x out_height."""
        raise ComputerError("this system gives no pictures of the screen")

    def windows(self) -> List[Window]:
        raise ComputerError("this system gives no list of windows")

    def focus(self, window_id: int) -> None:
        raise ComputerError("this system cannot bring a window to the front")

    def close(self, window_id: int) -> None:
        """Asks a window to close, as its own close button does: a program may still ask to save first."""
        raise ComputerError("this system cannot close a window")

    def launch(self, target: str) -> str:
        """Starts a program, or opens a file or an address with its own program, in the person's session; says what it started."""
        raise ComputerError("this system cannot start a program")

    def ui_tree(self, window_id: int, limit: int) -> List[UiNode]:
        raise ComputerError("this system gives no accessibility tree of a window: use a screenshot")

    def cursor(self) -> Tuple[int, int]:
        raise ComputerError("this system does not tell where the mouse is")

    def move_to(self, x: int, y: int) -> None:
        raise ComputerError("this system cannot move the mouse")

    def button(self, name: str, down: bool) -> None:
        raise ComputerError("this system cannot press a mouse button")

    def wheel(self, dx: int, dy: int) -> None:
        """One notch of the wheel per unit: dy > 0 scrolls down, dx > 0 scrolls right."""
        raise ComputerError("this system cannot turn the mouse wheel")

    def key(self, name: str, down: bool) -> None:
        raise ComputerError("this system cannot press a key")

    def char(self, ch: str) -> None:
        raise ComputerError("this system cannot type text")


class UnsupportedBackend(Backend):
    name = "unsupported"

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def unavailable(self) -> str:
        return self.reason


AGENT_DESKTOP_NAMES = ("agent-desktop.exe", "agent-desktop")
BACKEND_CHOICES = ("auto", "agent-desktop", "native")


def find_agent_desktop(tools_dir: Optional[Path] = None) -> Tuple[str, str]:
    """(path, where) of the agent-desktop program: installed in the data folder's tools, shipped with the program, or on PATH; ('', '') when there is none."""
    from tadamoo import vendored
    return vendored.find("agent-desktop", Path(tools_dir) if tools_dir is not None else None)


def pick_backend(choice: str = "auto", tools_dir: Optional[Path] = None) -> Backend:
    """The backend for this PC. `auto` takes agent-desktop when it is installed (in the tools folder, else on PATH) and this system's own backend otherwise;
    `agent-desktop` and `native` are asked for by name (a missing agent-desktop is said, not replaced). A process outside the person's desktop
    (a Windows service, in session 0) does everything through the desktop helper, which makes the same choice in the person's session."""
    from tadamoo.desktop import outside_desktop
    if outside_desktop():
        from tadamoo.desktop.bridge import BridgeBackend
        return BridgeBackend(choice)
    if choice in ("auto", "agent-desktop"):
        path, _ = find_agent_desktop(tools_dir)
        if path:
            from tadamoo.computer.agent_desktop import AdCli, AgentDesktopBackend
            native = pick_native()
            home = Path(tools_dir) / "state" if tools_dir is not None else None
            return AgentDesktopBackend(AdCli([path], home), native)
        if choice == "agent-desktop":
            return UnsupportedBackend("agent-desktop is not installed: install it from Wallet > Computer control, or choose the native backend")
    return pick_native()


def pick_native() -> Backend:
    """This system's own backend: Windows; Linux with X11 and xdotool; anything else is said not to be supported."""
    if sys.platform == "win32":
        from tadamoo.computer.windows import WindowsBackend
        return WindowsBackend()
    if sys.platform.startswith("linux"):
        if not os.environ.get("DISPLAY"):
            wayland = os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))
            return UnsupportedBackend("this Linux session has no X11 display" + (" (it is Wayland, which does not let a program move the mouse or read other windows)" if wayland else "")
                                      + ": computer control needs an X11 desktop")
        if not shutil.which("xdotool"):
            return UnsupportedBackend("xdotool is not installed (on Debian and Ubuntu: apt install xdotool)")
        from tadamoo.computer.x11 import X11Backend
        return X11Backend()
    return UnsupportedBackend(f"computer control is not supported on this system ({sys.platform}); it works on Windows and on Linux with X11")
