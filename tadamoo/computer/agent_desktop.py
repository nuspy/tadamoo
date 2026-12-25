"""The agent-desktop backend (https://github.com/vercel-labs/agent-desktop, Apache-2.0): a program that reads the accessibility tree of a window and acts on its elements
by a ref, without moving the mouse. It is run as a subprocess, one command at a time; every command prints one JSON envelope (`ok`, `data` or `error` with `code` and
`disposition`). The tools and the session are the same as with the native backend (docs/computer-control.md): element numbers are mapped to the refs here.

What it does that the native backend cannot: act on an element without the pointer or the focus (click, set a value, scroll), on any window, also one behind another.
What it still does with the real pointer and keyboard (`--headed`): double and right click, dragging, typing where the program says it needs it, and anything by position that no
element at that point can take. From release 1.4 it tries without the pointer first for typing on Windows and for a plain left click by position, and asks for real input only
for what takes the keyboard focus, the clipboard or the window in front by itself (a key, the clipboard, bringing a window forward).
Typed text goes to the program on its standard input, never in its arguments (a vault value would show in the list of processes).
Pictures, the list of screens and the pointer position come from this system's native backend when it can give them (a picture of an area, scaled), else from the program.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from tadamoo.acting import yes
from tadamoo.computer.backend import Backend, ComputerError, Monitor, RowList, Target, UiNode, Window
from tadamoo.sandbox import cancelled

PROTOCOL = "2"                       # the major version of the JSON envelope this code reads
CALL_SECONDS = 60.0
MODERN = (1, 4, 0)                   # from this release the default mode refuses a key, the clipboard and the window in front without real input, and a click by position can be made without the pointer
FAST_REFS_VARIABLE = "AGENT_DESKTOP_FAST_REFS"          # the program's own switch: a ref unique at capture is landed at its recorded path and confirmed, without counting the whole window
VIEW_ROWS_VARIABLE = "AGENT_DESKTOP_VIEW_ROWS"          # the program's own switch: of a list, only the rows in view are read with their cells
FAST_REFS_OFF = "TADAMOO_COMPUTER_FAST_REFS"            # set to 0 to keep the program's full resolution of every ref (slower, and it refuses a ref that turned ambiguous after the tree was read)
SNAPSHOT_MS = 8000                   # the observation budget of a snapshot (a Chromium window can take a while to settle)
TREE_DEPTH = 14
# Commands that need real pointer or keyboard input (--headed) whatever the system; and those that need it on Windows only.
ALWAYS_HEADED = {"mouse-click", "mouse-move", "mouse-wheel", "drag", "double-click", "triple-click", "hover"}
WINDOWS_HEADED = {"type", "right-click", "focus"}
# On other systems these are tried without the pointer first; a refusal for want of physical input (POLICY_DENIED) is tried once with it.
LIST_ROLES = ("listbox", "list", "table", "grid", "datagrid", "treegrid", "outline", "tree")
ROW_ROLES = ("option", "listitem", "row", "dataitem", "treeitem", "cell")
FIELD_ROLES = ("textfield", "edit", "combobox")
LIST_MS = 30000                  # how long a window with a long list may take to be read
SAID_STATES = ("checked", "unchecked", "mixed", "selected", "expanded", "collapsed", "readonly")      # the states of an element the model is told
RETRY_HEADED = {"type", "right-click", "focus", "focus-window", "scroll"}
# From MODERN: asked for with real input at once, because refusing them is what the program does by default.
MODERN_HEADED = {"press", "clipboard-set", "clipboard-clear", "focus-window"}
# Real input is never cut short by Stop: a pointer button or a key left pressed would be worse than the second it takes to finish.
UNINTERRUPTIBLE = ALWAYS_HEADED | {"press", "type", "right-click", "click", "set-value", "clear", "select", "toggle", "check", "uncheck", "expand", "collapse", "scroll", "clipboard-set"}
KEY_NAMES = {"enter": "return", "win": "cmd", "escape": "escape", "backspace": "backspace"}
ERROR_ADVICE = {
    "STALE_REF": "the element is gone or has changed: read the tree again with computer_ui_tree",
    "AMBIGUOUS_TARGET": "several identical elements match, so none is chosen: pick another element, or click by x and y of a picture",
    "ELEMENT_NOT_FOUND": "that element is not there any more: read the tree again with computer_ui_tree",
    "SNAPSHOT_NOT_FOUND": "the tree you used has expired: read it again with computer_ui_tree",
    "POLICY_DENIED": "that was refused, either as a dangerous shortcut (Alt+F4, Win+L, Alt+Tab and the like are never forced) or because it needs real mouse and keyboard input",
    "PERM_DENIED": "the system has not given accessibility access to this program",
    "APP_NOT_FOUND": "that program is not running",
    "WINDOW_NOT_FOUND": "that window does not exist (any more): list the windows again",
    "ACTION_NOT_SUPPORTED": "that element does not offer this action: try another element, or click by x and y of a picture",
    "ACTION_FAILED": "the action was rejected or its result did not match what was asked: look at the element again",
    "APP_UNRESPONSIVE": "the program is not answering: wait, then read the tree again",
    "TIMEOUT": "it took too long: wait and read the tree again",
    "INVALID_ARGS": "the request was not valid for agent-desktop",
    "PLATFORM_NOT_SUPPORTED": "this system does not support that",
    "INTERNAL": "agent-desktop failed inside",
}


class AdError(ComputerError):
    """An error envelope of agent-desktop, with its code and whether repeating the command is safe (it sent nothing)."""

    def __init__(self, message: str, code: str = "", retry: str = "unknown") -> None:
        super().__init__(message)
        self.code, self.retry = code, retry


def explain(error: Dict[str, Any]) -> AdError:
    code = str(error.get("code") or "")
    retry = str((error.get("disposition") or {}).get("retry") or "unknown")
    detail = " ".join(str(error.get("message") or "").split())[:200]
    advice = ERROR_ADVICE.get(code, "agent-desktop refused")
    tail = {"safe": " Nothing was sent, so trying again is safe.", "unsafe": " It may already have happened: look at the screen before doing it again."}.get(retry, "")
    return AdError(f"{advice} ({code}: {detail}).{tail}", code, retry)


class AdCli:
    """Runs agent-desktop commands and returns the `data` of the envelope, or raises AdError. `command` is the program (a list: the fake one in the tests is a script)."""

    def __init__(self, command: List[str], home: Optional[Path] = None, timeout: float = CALL_SECONDS, popen: Callable[..., Any] = subprocess.Popen) -> None:
        self.command, self.home, self.timeout, self.popen = list(command), home, timeout, popen

    def env(self) -> Dict[str, str]:
        env = dict(os.environ)
        if self.home is not None:
            self.home.parent.mkdir(parents=True, exist_ok=True)     # the program makes the folder itself: it refuses one it did not make (its permissions must be private)
            env["AGENT_DESKTOP_HOME"] = str(self.home)             # snapshots can hold private screen text: they stay in TaDaMoo's own folder
        if env.get(FAST_REFS_OFF, "") == "0":
            env.pop(FAST_REFS_VARIABLE, None)
        else:
            env[FAST_REFS_VARIABLE] = "1"                           # a program without the switch ignores it
        return env

    def run(self, args: List[str], stdin: Optional[str] = None, headed: bool = False, timeout: Optional[float] = None, interruptible: bool = True, view_rows: bool = False) -> Dict[str, Any]:
        argv = [*self.command, *(["--headed"] if headed else []), *args]
        flags = 0x08000000 if sys.platform == "win32" else 0                # no console window
        try:
            proc = self.popen(argv, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env={**self.env(), **({VIEW_ROWS_VARIABLE: "1"} if view_rows else {})}, creationflags=flags)
        except OSError as e:
            raise ComputerError(f"agent-desktop could not be started: {e}") from None
        payload = stdin.encode("utf-8") if stdin is not None else None
        deadline = time.monotonic() + (timeout or self.timeout)
        while True:
            try:
                out, err = proc.communicate(input=payload, timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                payload = None                                                         # the input was sent with the first try; a second try must not send it again
                if interruptible and cancelled():
                    proc.kill()
                    proc.communicate()
                    raise ComputerError("Stopped: the person pressed Stop. Do nothing more on the computer for this request.") from None
                if time.monotonic() > deadline:
                    proc.kill()
                    proc.communicate()
                    raise ComputerError(f"agent-desktop did not answer {args[0]} in {timeout or self.timeout:g} seconds") from None
        text = (out or b"").decode("utf-8-sig", "replace").strip()
        try:
            envelope = json.loads(text)
        except ValueError:
            raise ComputerError(f"agent-desktop did not answer with JSON ({(err or b'').decode('utf-8', 'replace').strip()[:150] or text[:150]!r})") from None
        if not isinstance(envelope, dict) or str(envelope.get("version", "")).split(".")[0] != PROTOCOL:
            raise ComputerError(f"agent-desktop speaks version {envelope.get('version') if isinstance(envelope, dict) else '?'} of its JSON; this code reads {PROTOCOL}.x: update TaDaMoo or install the matching agent-desktop")
        if not envelope.get("ok"):
            raise explain(envelope.get("error") or {})
        return envelope.get("data") or {}


def row_cells(n: Dict[str, Any]) -> List[str]:
    """The cells of a row of a table that holds only text: it is told as one element, not one for each cell. Empty for anything else."""
    kids = n.get("children") or []
    if n.get("role") not in ROW_ROLES or len(kids) < 2 or any(k.get("role") != "statictext" or k.get("children") for k in kids):
        return []
    return [str(k.get("name") or k.get("value") or "").strip() for k in kids]


def long_lists(tree: Dict[str, Any]) -> List[Tuple[str, int]]:
    """The lists of a window with rows out of view: (name, how many the program tells of, 0 when it only shows a scroll bar)."""
    out: List[Tuple[str, int]] = []

    def walk(n: Dict[str, Any]) -> None:
        kids = n.get("children") or []
        rows = [c for c in kids if c.get("role") in ROW_ROLES]
        if n.get("role") in LIST_ROLES and rows and "offscreen" not in (n.get("states") or []):
            hidden = sum("offscreen" in (c.get("states") or []) for c in rows)
            hidden = max(hidden, int(n.get("row_count") or 0) - (len(rows) - hidden))
            if hidden or any(c.get("role") == "scrollbar" and str(c.get("name") or "").lower().startswith("vert") for c in kids):
                out.append((str(n.get("name") or n.get("role")), hidden))
        for c in kids:
            walk(c)

    walk(tree)
    return out


def version_tuple(text: str) -> Tuple[int, int, int]:
    """'1.4.1' as (1, 4, 1); (0, 0, 0) for anything else."""
    m = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?", str(text))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)) if m else (0, 0, 0)


def _window_number(window_id: str) -> Optional[int]:
    m = re.fullmatch(r"w-(\d+)", str(window_id))
    return int(m.group(1)) if m else None


class AgentDesktopBackend(Backend):
    name = "agent-desktop"
    gestures = True
    clipboard = True

    def __init__(self, cli: AdCli, native: Optional[Backend] = None, platform: str = sys.platform) -> None:
        self.cli, self.native, self.platform = cli, native, platform
        self.version = ""
        self._windows: Dict[int, Window] = {}
        self._screens: List[Tuple[Monitor, int]] = []

    # -- what is there -------------------------------------------------------------------------------------------------

    def unavailable(self) -> str:
        if self.version:
            return ""
        try:
            self.version = str(self.cli.run(["version"], interruptible=False).get("version") or "?")
        except ComputerError as e:
            return str(e)
        return ""

    def _modern(self) -> bool:
        return not self.unavailable() and version_tuple(self.version) >= MODERN

    def _native(self) -> Optional[Backend]:
        return self.native if self.native is not None and not self.native.unavailable() else None

    def can_see_cursor(self) -> bool:
        return self._native() is not None

    def cursor(self) -> Tuple[int, int]:
        native = self._native()
        if native is None:
            raise ComputerError("this system does not tell where the mouse is")
        return native.cursor()

    def monitors(self) -> List[Monitor]:
        native = self._native()
        if native is not None:
            return native.monitors()
        found = self.cli.run(["list-displays"])
        rows = found if isinstance(found, list) else found.get("displays") or []
        self._screens = []
        for i, d in enumerate(rows):
            b = d.get("bounds") or {}
            self._screens.append((Monitor(0, int(b.get("x", 0)), int(b.get("y", 0)), int(b.get("width", 0)), int(b.get("height", 0)), bool(d.get("is_primary"))), i))
        self._screens.sort(key=lambda s: (s[0].left, s[0].top))
        self._screens = [(Monitor(n + 1, m.left, m.top, m.width, m.height, m.primary), i) for n, (m, i) in enumerate(self._screens)]
        return [m for m, _ in self._screens]

    def capture(self, left: int, top: int, width: int, height: int, out_width: int, out_height: int) -> bytes:
        native = self._native()
        if native is not None:
            return native.capture(left, top, width, height, out_width, out_height)
        self.monitors()
        for m, index in self._screens:
            if (m.left, m.top, m.width, m.height) == (left, top, width, height):
                with tempfile.TemporaryDirectory() as folder:
                    path = os.path.join(folder, "screen.png")
                    self.cli.run(["screenshot", "--screen", str(index), path])
                    with open(path, "rb") as f:
                        return f.read()
        raise ComputerError("without this system's own backend only a whole screen can be pictured, at its own size")

    def windows(self) -> List[Window]:
        rows = self.cli.run(["list-windows"])
        rows = rows if isinstance(rows, list) else rows.get("windows") or []
        out: List[Window] = []
        self._windows = {}
        for r in rows:
            number = _window_number(r.get("id", ""))
            if number is None:
                continue
            b = r.get("bounds") or {}
            w = Window(number, str(r.get("title") or ""), str(r.get("app_name") or ""), int(b.get("x", 0)), int(b.get("y", 0)), int(b.get("width", 0)), int(b.get("height", 0)),
                       foreground=bool(r.get("is_focused")), minimized=bool(r.get("minimized")))
            self._windows[number] = w
            out.append(w)
        return out

    def _window(self, window_id: int) -> Window:
        if window_id not in self._windows:
            self.windows()
        if window_id not in self._windows:
            raise ComputerError(f"there is no window {window_id}: list the windows again with computer_list_windows")
        return self._windows[window_id]

    def focus(self, window_id: int) -> None:
        self._act("focus-window", ["--window-id", f"w-{window_id}"])

    # -- the tree -----------------------------------------------------------------------------------------------------

    def ui_tree(self, window_id: int, limit: int) -> List[UiNode]:
        w = self._window(window_id)
        if w.minimized:
            raise ComputerError(f"the window {window_id} is minimized: its elements cannot be read; bring it up with computer_focus_window")
        data = self.cli.run(["snapshot", "--app", w.app, "--window-id", f"w-{window_id}", "--compact", "--include-bounds", "--max-depth", str(TREE_DEPTH), "--timeout-ms", str(SNAPSHOT_MS)], view_rows=True)
        return self._flatten(data, limit)

    def lists(self, window_id: int, whole: bool = True) -> List[RowList]:
        w = self._window(window_id)
        if w.minimized:
            raise ComputerError(f"the window {window_id} is minimized: its elements cannot be read; bring it up with computer_focus_window")
        data = self.cli.run(["snapshot", "--app", w.app, "--window-id", f"w-{window_id}", "--include-bounds", "--max-depth", str(TREE_DEPTH), "--timeout-ms", str(LIST_MS)], view_rows=not whole)
        found: List[RowList] = []

        def words(n: Dict[str, Any], into: List[str]) -> None:
            for text in ((n.get("value") or n.get("name")) if n.get("role") in FIELD_ROLES else (n.get("name") or n.get("value")),):
                text = "".join(c for c in str(text or "") if c.isprintable() and c not in "\u200e\u200f").strip()
                if text and (not into or into[-1] != text) and n.get("role") not in ("image", "button", "scrollbar"):
                    into.append(text)
            for c in n.get("children") or []:
                words(c, into)

        def walk(n: Dict[str, Any]) -> None:
            kids = n.get("children") or []
            items = [c for g in ([n] + [k for k in kids if k.get("role") == "group"]) for c in g.get("children") or [] if c.get("role") in ROW_ROLES]
            if n.get("role") in LIST_ROLES and items:
                rows = []
                for c in items:
                    text: List[str] = []
                    words(c, text)
                    key = str((c.get("native_id") or {}).get("value") or "")
                    rows.append({"text": " | ".join(text), "ref": str(c.get("ref_id") or ""), "key": key, "hidden": "offscreen" in (c.get("states") or [])})
                if len({r["key"] for r in rows}) < len(rows):
                    rows = [{**r, "key": ""} for r in rows]                      # the marks do not tell the rows apart
                b = n.get("bounds") or {}
                found.append(RowList(str(n.get("ref_id") or ""), str(n.get("name") or ""), rows,
                                     "Scroll" in (n.get("available_actions") or []) and any(k.get("role") == "scrollbar" for k in kids), int(b.get("width", 0) * b.get("height", 0))))
            for c in kids:
                walk(c)

        if data.get("tree"):
            walk(data["tree"])
        return found

    def scroll_to(self, ref: str) -> str:
        return self._act("scroll-to", [ref])

    def _flatten(self, data: Dict[str, Any], limit: int) -> List[UiNode]:
        nodes: List[UiNode] = []
        total = [0]

        def walk(n: Dict[str, Any], depth: int, root: bool = False) -> None:
            states = n.get("states") or []
            b = n.get("bounds") or {}
            shows = not root and (n.get("ref_id") or n.get("name") or n.get("value")) and "offscreen" not in states and b.get("width", 0) > 0 and b.get("height", 0) > 0
            cells = row_cells(n) if shows else []
            if shows:
                total[0] += 1
                if len(nodes) < limit:
                    nodes.append(UiNode(len(nodes) + 1, str(n.get("role") or ""), " | ".join(cells) or str(n.get("name") or ""), int(b["x"]), int(b["y"]), int(b["width"]), int(b["height"]), depth,
                                        "disabled" not in states, str(n.get("value") or ""), " ".join(s for s in SAID_STATES if s in states), str(n.get("ref_id") or "")))
            for c in [] if cells else n.get("children") or []:
                walk(c, depth + (1 if shows else 0))

        if data.get("tree"):
            walk(data["tree"], 0, True)                        # the root is the window itself: not an element to act on
        notes = []
        if data.get("complete") is False or data.get("truncated"):
            notes.append("The program was still building its tree, or it is large: the list is partial. Ask again in a moment.")
        if data.get("identity_unproven"):
            notes.append("The window could not be read whole in time, so the elements cannot be acted on by number yet: ask again.")
        if total[0] > len(nodes):
            notes.append(f"{total[0] - len(nodes)} more element(s) were not listed: ask for a larger limit.")
        if nodes and not any(n.ref for n in nodes):
            notes.append("No element offers an action here (a web page or a canvas may expose nothing): use a picture and click by x and y.")
        for name, hidden in long_lists(data.get("tree") or {}):
            notes.append(f"The list {name!r} goes on out of view" + (f" ({hidden} rows more, at least)" if hidden else "") + ": computer_rows gives all its rows.")
        self.tree_note = " ".join(notes)
        return nodes

    # -- acting -------------------------------------------------------------------------------------------------------

    def _act(self, command: str, args: List[str], stdin: Optional[str] = None, interruptible: Optional[bool] = None, headed: Optional[bool] = None) -> str:
        """One command that changes something; returns a few words about its delivery. Real input (`--headed`) only where it is needed."""
        modern = self._modern()
        if headed is None:
            windows_headed = WINDOWS_HEADED - {"type"} if modern else WINDOWS_HEADED          # from MODERN typing is tried without real input first
            headed = command in ALWAYS_HEADED or (self.platform == "win32" and command in windows_headed) or (modern and command in MODERN_HEADED)
        flexible = interruptible if interruptible is not None else command not in UNINTERRUPTIBLE
        try:
            data = self.cli.run([command, *args], stdin=stdin, headed=headed, interruptible=flexible)
        except AdError as e:
            refused = e.code == "POLICY_DENIED" or (modern and command == "type" and e.code == "ACTION_NOT_SUPPORTED")
            if headed or not refused or command not in RETRY_HEADED or (modern and e.retry == "unsafe"):
                raise
            data = self.cli.run([command, *args], stdin=stdin, headed=True, interruptible=flexible)
        delivery = str((data.get("disposition") or {}).get("delivery") or "")
        return "" if delivery in ("", "delivered_verified", "not_delivered") else "It was delivered but not confirmed: look at the screen."

    @staticmethod
    def _xy(point: Tuple[int, int]) -> str:
        return f"{point[0]},{point[1]}"

    def move_to(self, x: int, y: int) -> None:
        self._act("mouse-move", [f"--xy={x},{y}"])

    def click(self, target: Target, button: str, count: int) -> str:
        if isinstance(target, str):
            if button == "left" and count == 1:
                return self._act("click", [target])
            if button == "right" and count == 1:
                return self._act("right-click", [target])
            if button == "left" and count == 2:
                return self._act("double-click", [target])
            raise ComputerError("that click needs a position (x and y), not an element")
        if button == "left" and count == 1 and self._modern():
            done = self._click_in_window(target)
            if done is not None:
                return done
        return self._act("mouse-click", [f"--xy={self._xy(target)}", "--button", button, "--count", str(count)])

    def _click_in_window(self, point: Tuple[int, int]) -> Optional[str]:
        """A plain left click on what is pressable at `point` of the one window that covers it, without the pointer and without raising the window. None when it cannot be done
        that way (no window or several cover the point, or nothing there can be pressed), so the click is made with the pointer."""
        covering = [w for w in self.windows() if not w.minimized and w.left <= point[0] < w.left + w.width and w.top <= point[1] < w.top + w.height]
        if len(covering) != 1:
            return None
        w = covering[0]
        try:
            return self._act("mouse-click", ["--window-id", f"w-{w.id}", f"--window-xy={point[0] - w.left},{point[1] - w.top}", "--button", "left", "--count", "1"], headed=False)
        except AdError as e:
            if e.code in ("ACTION_NOT_SUPPORTED", "POLICY_DENIED") and e.retry != "unsafe":
                return None
            raise

    def drag(self, source: Target, destination: Target) -> str:
        args: List[str] = []
        for flag, end in (("from", source), ("to", destination)):
            args += [f"--{flag}", end] if isinstance(end, str) else [f"--{flag}-xy={self._xy(end)}"]
        return self._act("drag", args)

    def scroll(self, target: Optional[Target], direction: str, amount: int) -> str:
        if isinstance(target, str):
            return self._act("scroll", [target, "--direction", direction, "--amount", str(amount)])
        where = target if target is not None else self.cursor()
        dx, dy = {"up": (0, amount), "down": (0, -amount), "left": (-amount, 0), "right": (amount, 0)}[direction]       # lines: up and right are positive
        return self._act("mouse-wheel", [f"--x={where[0]}", f"--y={where[1]}", f"--dy={dy}", f"--dx={dx}"])

    def press(self, keys: List[str]) -> str:
        return self._act("press", ["+".join(KEY_NAMES.get(k, k) for k in keys)])

    def type_into(self, ref: str, text: str) -> str:
        return self._act("type", [ref, "--stdin"], stdin=text)

    def set_value(self, ref: str, role: str, value: str) -> str:
        kind = role.lower().replace(" ", "")
        if kind in ("checkbox", "switch", "togglebutton", "radiobutton", "radio"):
            wanted = yes(value)
            if wanted is None:
                raise ComputerError(f"it is a {role}: its value is true or false")
            if kind in ("radiobutton", "radio"):
                if not wanted:
                    raise ComputerError("a radio button is not taken away: choose another one of its group")
                return self._act("click", [ref])
            return self._act("check" if wanted else "uncheck", [ref])
        if kind in ("combobox", "list", "listbox", "popupbutton"):
            try:
                return self._act("select", [ref, value])
            except AdError as e:
                if e.code == "ELEMENT_NOT_FOUND" and "item matched" in str(e):
                    raise ComputerError(f"this list has no choice called {value!r}: click it to see its choices, and take one as it is written there") from None
                if e.code not in ("ACTION_NOT_SUPPORTED", "INVALID_ARGS") or e.retry == "unsafe":
                    raise                                        # an editable list takes its text
        return self._act("set-value", [ref, "--stdin"], stdin=value)

    def type_focus(self, text: str) -> str:
        """Types into the element that has the keyboard focus (found in the window in front); the person clicks a field first, or the model does with computer_click."""
        data = self.cli.run(["snapshot", "--surface", "focused", "--include-bounds", "--max-depth", str(TREE_DEPTH), "--timeout-ms", str(SNAPSHOT_MS)])
        found: List[str] = []

        def walk(n: Dict[str, Any]) -> None:
            if n.get("ref_id") and "focused" in (n.get("states") or []):
                found.append(str(n["ref_id"]))
            for c in n.get("children") or []:
                walk(c)

        if data.get("tree"):
            walk(data["tree"])
        if found:
            return self.type_into(found[-1], text)
        native = self._native()
        if native is None:
            raise ComputerError("no element has the keyboard focus: click the field first (computer_click), then type")
        for ch in text:                                  # a field the tree does not show (a web form in a frame): the keys go where the click put the focus
            if ch == "\n":
                native.key("enter", True)
                native.key("enter", False)
            else:
                native.char(ch)
        return "typed with the keyboard where the focus is: the field is not in the window's tree, look at the screen to check it"

    def clipboard_get(self) -> str:
        data = self.cli.run(["clipboard-get", "--format", "text"])
        if data.get("found") is False:
            return ""
        return str(data.get("text") or "")

    def clipboard_set(self, text: str) -> str:
        return self._act("clipboard-set", ["--stdin"], stdin=text)
