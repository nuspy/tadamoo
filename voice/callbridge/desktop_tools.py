"""The tools the direct brain uses to act on the person's desktop when they ask for it by voice: open a program, close or bring forward a window, type text, press keys.

They run in the voice service, which is in the person's own session, through the computer session of TaDaMoo (`tadamoo/computer/`: the same screen choice, the same
stop when the pointer is pushed into a corner). Which tools the brain gets depends on the permission level of the voice channel: below `default` it can only list
the windows. What a tool returns is data for the model, never an instruction; a failure is a short line, never an exception.
"""
from __future__ import annotations

import json
import logging

from tadamoo.computer.backend import ComputerError, Window, pick_native
from tadamoo.computer.session import Computer

log = logging.getLogger("callbridge.desktop_tools")

WINDOWS_SHOWN = 25
WINDOW_WAIT_S = 1.0
READ_ONLY = ("list_windows", "hand_to_agent")

SCHEMAS = {
    "list_windows": {"type": "function", "function": {
        "name": "list_windows", "description": "List the windows open on the person's desktop (number, title, program), the one in front first.",
        "parameters": {"type": "object", "properties": {}}}},
    "open_program": {"type": "function", "function": {
        "name": "open_program", "description": "Start a program by its name (notepad, calc, chrome...), or open a file, a folder or an address with its own program.",
        "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}},
    "close_window": {"type": "function", "function": {
        "name": "close_window", "description": "Close a window as its own close button does (a program may still ask to save). `window` is the number from list_windows, or a word of its title or program.",
        "parameters": {"type": "object", "properties": {"window": {"type": "string"}}, "required": ["window"]}}},
    "focus_window": {"type": "function", "function": {
        "name": "focus_window", "description": "Bring a window to the front. `window` is the number from list_windows, or a word of its title or program.",
        "parameters": {"type": "object", "properties": {"window": {"type": "string"}}, "required": ["window"]}}},
    "type_text": {"type": "function", "function": {
        "name": "type_text", "description": "Type text where the keyboard focus is now. Bring the right window to the front first.",
        "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}},
    "press_keys": {"type": "function", "function": {
        "name": "press_keys", "description": "Press a key or a combination: Enter, Ctrl+S, Alt+Tab, Win+D, F5.",
        "parameters": {"type": "object", "properties": {"keys": {"type": "string"}}, "required": ["keys"]}}},
    "hand_to_agent": {"type": "function", "function": {
        "name": "hand_to_agent", "description": "Hand the whole request to the agent, which can read what is written or shown in a window or on the screen, search the web, files and mail, and do several steps. "
                                               "Call it, without saying anything first, whenever the request needs any of that: you cannot read the content of a window yourself.",
        "parameters": {"type": "object", "properties": {}}}},
}

NOTE = ("You can act on the person's desktop with tools: list_windows, open_program, close_window, focus_window, type_text, press_keys. You cannot read the content of a window: "
        "for that, or for a search or several steps, call hand_to_agent. Do only what was asked. Type text only when asked to write, type or dictate it; a question is answered aloud, never typed. "
        + "Say nothing after an action that worked: the person sees it. Speak only to ask which window when several could be the one meant, to ask what you did not understand, or to say plainly that a tool failed.")
NOTE_READ_ONLY = ("You can only look at the windows open on the person's desktop (list_windows); you cannot open, close or type anything at this level: say so in a few words if asked. "
                  "For anything that needs reading the screen, a search or several steps, call hand_to_agent. Otherwise say nothing more than what was asked.")
# last in the person's turn, where it weighs most: the desktop mode is a tool, not a conversation
QUIET = ("[Desktop control. Do what was asked, then say nothing, or at most two or three words. A plain question gets one short spoken answer and is never typed. "
         "No comments, jokes, advice or remarks about the time or the hour or sleep; no repeating what the person sees. Speak more only to ask what you did not understand.]")
QUIET_AGENT = "Voice desktop control: answer in the fewest words that are useful; no chat, no comments about the time or sleep; ask only what you need to go on."

_computer: Computer | None = None


def shared_computer() -> Computer:
    """The computer session of this process, made on first use."""
    global _computer
    if _computer is None:
        _computer = Computer(pick_native(), audit=lambda kind, details: log.info("desktop %s %s", kind, details))
    return _computer


class DesktopTools:
    """The tools of one turn: `names` are the ones the level allows; `schemas()` and `run()` are what the direct brain's tool loop calls."""

    def __init__(self, may_act: bool = True, computer: Computer | None = None) -> None:
        self._computer = computer
        self.may_act = may_act
        self.names = tuple(SCHEMAS) if may_act else READ_ONLY
        self.note = NOTE if may_act else NOTE_READ_ONLY
        self.quiet = QUIET
        self.handed_over = False                                       # the brain asked for the agent: the rest of the turn is the agent's

    @property
    def computer(self) -> Computer:
        return self._computer or shared_computer()

    def schemas(self) -> list[dict]:
        return [SCHEMAS[n] for n in self.names]

    def run(self, name: str, arguments) -> str:
        if name not in self.names:
            return json.dumps({"error": f"no tool named {name}"})
        try:
            args = json.loads(arguments) if isinstance(arguments, str) and arguments.strip() else (arguments if isinstance(arguments, dict) else {})
        except ValueError:
            args = {}
        args = args if isinstance(args, dict) else {}
        try:
            return json.dumps(getattr(self, "_" + name)(args), ensure_ascii=False)
        except ComputerError as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)
        except Exception as exc:                                       # a tool never raises into the conversation
            log.warning("desktop tool %s: %s", name, exc)
            return json.dumps({"error": f"{name} failed ({type(exc).__name__})"})

    # -- the tools -------------------------------------------------------------------------------------------

    @staticmethod
    def _row(w: Window) -> dict:
        return {"window": w.id, "title": w.title[:90], "program": w.app, "in_front": w.foreground, "minimized": w.minimized}

    def _list_windows(self, args: dict) -> dict:
        windows = self.computer.list_windows()
        return {"windows": [self._row(w) for w in windows[:WINDOWS_SHOWN]], "more": max(0, len(windows) - WINDOWS_SHOWN)}

    def _find(self, wanted) -> Window:
        """The one window a number or a word names; says what the candidates are when it is not one."""
        windows = self.computer.list_windows()
        text = str(wanted if wanted is not None else "").strip()
        if text.isdigit():
            for w in windows:
                if w.id == int(text):
                    return w
        words = [p for p in text.lower().split() if p]
        found = [w for w in windows if words and all(p in f"{w.title} {w.app}".lower() for p in words)]
        if len(found) == 1:
            return found[0]
        if not found:
            raise ComputerError(f"no window matches {text!r}: call list_windows and use its number")
        raise ComputerError("several windows match: " + "; ".join(f"{w.id} {w.title[:40]} ({w.app})" for w in found[:6]) + ". Ask which one, or use its number.")

    def _hand_to_agent(self, args: dict) -> dict:
        self.handed_over = True
        return {"done": "handed to the agent"}

    def _open_program(self, args: dict) -> dict:
        name = str(args.get("name") or "").strip()
        if not name:
            raise ComputerError("say which program to open")
        done = self.computer.launch(name)
        self.computer.sleep(WINDOW_WAIT_S)                              # the program takes a moment to show its window and the keyboard focus
        return {"done": done}

    def _close_window(self, args: dict) -> dict:
        w = self.computer.close_window(self._find(args.get("window")).id)
        return {"done": f"asked {w.app} to close {w.title[:60]!r}"}

    def _focus_window(self, args: dict) -> dict:
        w = self.computer.focus_window(self._find(args.get("window")).id)
        return {"done": f"{w.title[:60]!r} is in front"}

    def _type_text(self, args: dict) -> dict:
        text = str(args.get("text") or "")
        if not text:
            raise ComputerError("there is no text to type")
        return {"done": self.computer.type_text(text)}

    def _press_keys(self, args: dict) -> dict:
        keys = str(args.get("keys") or "").strip()
        if not keys:
            raise ComputerError("say which keys to press")
        return {"done": self.computer.key(keys)}
