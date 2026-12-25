"""The server's side of the bridge to the person's desktop: one request, one answer, over the helper's pipe.

`call(op, args)` answers the helper's result or raises DesktopUnavailable (no helper: nobody is signed in, or it did not start) or
DesktopError (the helper could not do it, in its words). `BridgeBackend` is the computer tools' backend that does everything through it.
"""
from __future__ import annotations

import base64
import json
from multiprocessing.connection import Client
from typing import Any, Dict, List, Optional, Tuple

from tadamoo.computer.backend import Backend, ComputerError, Monitor, RowList, UiNode, Window
from tadamoo.desktop import TASK_NAME, key_file, pipe_address

TIMEOUT_S = 30.0


class DesktopUnavailable(RuntimeError):
    """The person's desktop cannot be reached: the message says why and what starts the helper."""


class DesktopError(RuntimeError):
    """The helper was reached and could not do what was asked."""


def _key() -> bytes:
    try:
        return key_file().read_bytes()
    except OSError:
        raise DesktopUnavailable(f"the desktop helper is not running: it starts at the person's login (scheduled task «{TASK_NAME}»)") from None


def call(op: str, args: Optional[Dict[str, Any]] = None, timeout: float = TIMEOUT_S) -> Any:
    """One request to the helper; its result, or DesktopUnavailable / DesktopError."""
    try:
        conn = Client(pipe_address(), family="AF_PIPE", authkey=_key())
    except (OSError, EOFError) as e:
        raise DesktopUnavailable(f"the person's desktop is not reachable: nobody is signed in, or the desktop helper is not running "
                                 f"(scheduled task «{TASK_NAME}», it starts at login) ({type(e).__name__})") from None
    except Exception as e:                                   # a wrong key: the helper was restarted and wrote a new one, or someone else answered
        raise DesktopUnavailable(f"the desktop helper did not accept the key ({type(e).__name__}): it may be restarting, try again") from None
    try:
        conn.send_bytes(json.dumps({"op": op, "args": args or {}}).encode("utf-8"))
        if not conn.poll(timeout):
            raise DesktopError(f"the desktop helper did not answer '{op}' within {timeout:.0f} s")
        reply = json.loads(conn.recv_bytes().decode("utf-8"))
    except (OSError, EOFError):
        raise DesktopUnavailable("the desktop helper closed the connection") from None
    finally:
        conn.close()
    if not reply.get("ok"):
        raise DesktopError(str(reply.get("error") or "the desktop helper could not do it"))
    return reply.get("result")


class BridgeBackend(Backend):
    """The computer tools' backend when the server runs outside the person's desktop: every primitive is done by the helper, with the
    backend it picks there (the same choice: agent-desktop when installed, else Windows' own)."""

    name = "desktop-helper"

    def __init__(self, choice: str = "auto") -> None:
        self.choice = choice
        self._facts: Dict[str, Any] = {}

    def _do(self, method: str, *args: Any) -> Any:
        try:
            return call("computer", {"choice": self.choice, "method": method, "args": list(args)})
        except DesktopUnavailable as e:
            raise ComputerError(str(e)) from None
        except DesktopError as e:
            raise ComputerError(str(e)) from None

    def _fact(self, name: str) -> Any:
        if not self._facts:
            try:
                self._facts = call("computer_facts", {"choice": self.choice}) or {}
            except (DesktopUnavailable, DesktopError):
                return False
        return self._facts.get(name)

    @property
    def gestures(self) -> bool:                       # type: ignore[override]
        return bool(self._fact("gestures"))

    @property
    def clipboard(self) -> bool:                      # type: ignore[override]
        return bool(self._fact("clipboard"))

    @property
    def tree_note(self) -> str:                       # type: ignore[override]
        return str(self._do("tree_note") or "") if self._facts else ""

    def unavailable(self) -> str:
        try:
            facts = call("computer_facts", {"choice": self.choice}) or {}
        except (DesktopUnavailable, DesktopError) as e:
            return str(e)
        self._facts = facts
        return str(facts.get("unavailable") or "")

    def can_see_cursor(self) -> bool:
        return bool(self._do("can_see_cursor"))

    def monitors(self) -> List[Monitor]:
        return [Monitor(**m) for m in self._do("monitors")]

    def capture(self, left: int, top: int, width: int, height: int, out_width: int, out_height: int) -> bytes:
        return base64.b64decode(self._do("capture", left, top, width, height, out_width, out_height))

    def windows(self) -> List[Window]:
        return [Window(**w) for w in self._do("windows")]

    def focus(self, window_id: int) -> None:
        self._do("focus", window_id)

    def ui_tree(self, window_id: int, limit: int) -> List[UiNode]:
        return [UiNode(**n) for n in self._do("ui_tree", window_id, limit)]

    def cursor(self) -> Tuple[int, int]:
        x, y = self._do("cursor")
        return int(x), int(y)

    def move_to(self, x: int, y: int) -> None:
        self._do("move_to", x, y)

    def button(self, name: str, down: bool) -> None:
        self._do("button", name, down)

    def wheel(self, dx: int, dy: int) -> None:
        self._do("wheel", dx, dy)

    def key(self, name: str, down: bool) -> None:
        self._do("key", name, down)

    def char(self, ch: str) -> None:
        self._do("char", ch)

    def click(self, target: Any, button: str, count: int) -> str:
        return str(self._do("click", list(target) if isinstance(target, tuple) else target, button, count))

    def drag(self, source: Any, destination: Any) -> str:
        return str(self._do("drag", list(source) if isinstance(source, tuple) else source, list(destination) if isinstance(destination, tuple) else destination))

    def scroll(self, target: Any, direction: str, amount: int) -> str:
        return str(self._do("scroll", list(target) if isinstance(target, tuple) else target, direction, amount))

    def press(self, keys: List[str]) -> str:
        return str(self._do("press", keys))

    def type_into(self, ref: str, text: str) -> str:
        return str(self._do("type_into", ref, text))

    def lists(self, window_id: int, whole: bool = True) -> List[RowList]:
        return [RowList(**x) for x in self._do("lists", window_id, whole)]

    def scroll_to(self, ref: str) -> str:
        return str(self._do("scroll_to", ref))

    def set_value(self, ref: str, role: str, value: str) -> str:
        return str(self._do("set_value", ref, role, value))

    def type_focus(self, text: str) -> str:
        return str(self._do("type_focus", text))

    def clipboard_get(self) -> str:
        return str(self._do("clipboard_get"))

    def clipboard_set(self, text: str) -> str:
        return str(self._do("clipboard_set", text))
