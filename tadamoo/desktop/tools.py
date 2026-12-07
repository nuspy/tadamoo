"""The agent's tool for the person's screen: open an address in their browser, or a file or folder with its own program."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from tadamoo.tools.registry import EffectClass


def register_desktop_tools(registry: Any) -> None:
    def open_on_desktop(target: str) -> str:
        from tadamoo.desktop import open_url, outside_desktop
        from tadamoo.desktop.bridge import DesktopError, DesktopUnavailable, call
        text = str(target or "").strip()
        try:
            if re.match(r"(?i)^(https?|mailto):", text):
                return "The page is open on the person's screen." if open_url(text) else ""
            path = Path(text)
            if not path.is_absolute() or not path.exists():
                return f"There is no file or folder at {text}: give an http(s) address or the full path of a file or folder."
            if outside_desktop():
                call("open_path", {"path": str(path)})
            else:
                import os
                os.startfile(str(path))                          # type: ignore[attr-defined]
            return "It is open on the person's screen."
        except (DesktopUnavailable, DesktopError, ValueError, OSError) as e:
            return f"It could not be opened: {e}"

    registry.register("open_on_desktop", "Opens an http(s) address in the person's own browser, or a file or folder of this PC with its program, on their screen "
                                         "(for example a sign-in page a server printed). Nothing comes back but whether it opened.",
                      {"type": "object", "properties": {"target": {"type": "string", "description": "an http(s) or mailto address, or the full path of a file or folder"}},
                       "required": ["target"]}, EffectClass.REVERSIBLE, open_on_desktop, outward=True)
