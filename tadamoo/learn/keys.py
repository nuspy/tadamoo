"""How the keys the person pressed become events: letters and digits collect into one text per field, a special key or a shortcut is an event of its own and ends the text.
Nothing here knows the operating system: the recorder gives it the virtual-key code, the modifiers and the character the keyboard layout made of the key."""
from __future__ import annotations

from typing import List, Optional, Tuple

SPECIAL = {0x08: "backspace", 0x09: "tab", 0x0D: "enter", 0x1B: "esc", 0x21: "pageup", 0x22: "pagedown", 0x23: "end", 0x24: "home", 0x25: "left", 0x26: "up", 0x27: "right", 0x28: "down",
           0x2D: "insert", 0x2E: "delete", 0x5D: "menu", 0x2C: "printscreen", 0x13: "pause"}
MODIFIER_KEYS = frozenset((0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C, 0x14, 0x90, 0x91))      # shift, ctrl, alt, the windows keys, caps lock, num lock, scroll lock


def key_name(vk: int) -> Optional[str]:
    if vk in SPECIAL:
        return SPECIAL[vk]
    if 0x70 <= vk <= 0x87:
        return f"f{vk - 0x6F}"
    if 0x41 <= vk <= 0x5A:
        return chr(vk).lower()
    if 0x30 <= vk <= 0x39:
        return chr(vk)
    return {0x20: "space"}.get(vk)


def classify(vk: int, ctrl: bool, alt: bool, shift: bool, win: bool, char: str) -> Tuple[str, str]:
    """('ignore', ''), ('char', 'a'), ('backspace', ''), or ('key', 'ctrl+c' | 'enter' | ...). `char` is what the layout makes of the key, '' when it makes none; `alt` is a real
    Alt, not the Alt Gr that some layouts use for characters."""
    if vk in MODIFIER_KEYS:
        return "ignore", ""
    if ctrl or alt or win:
        name = key_name(vk) or f"vk{vk:02x}"
        mods = [m for m, on in (("ctrl", ctrl), ("alt", alt), ("shift", shift), ("win", win)) if on]
        return "key", "+".join(mods + [name])
    if vk == 0x08:
        return "backspace", ""
    if vk in SPECIAL or 0x70 <= vk <= 0x87:
        return "key", ("shift+" if shift else "") + (key_name(vk) or "")
    if char and char.isprintable():
        return "char", char
    return "ignore", ""


class TextBuffer:
    """The characters typed since the last special key, click or change of window."""

    def __init__(self) -> None:
        self.chars: List[str] = []
        self.t0: Optional[float] = None

    def __bool__(self) -> bool:
        return bool(self.chars)

    def feed(self, ch: str, t: float) -> None:
        if not self.chars:
            self.t0 = t
        self.chars.append(ch)

    def backspace(self) -> bool:
        """Takes the last character back; False when there was none (the key then is an edit of text typed earlier, an event of its own)."""
        if self.chars:
            self.chars.pop()
            return True
        return False

    def take(self) -> Tuple[str, Optional[float]]:
        text, t0 = "".join(self.chars), self.t0
        self.chars, self.t0 = [], None
        return text, t0
