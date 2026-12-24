"""The agent's tool for the person's screen: open an address in their browser, or a file or folder with its own program."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from tadamoo.tools.registry import EffectClass


def register_desktop_tools(registry: Any) -> None:
    def open_on_desktop(target: str, program: str = "") -> str:
        from tadamoo.desktop import open_url, outside_desktop
        from tadamoo.desktop.bridge import DesktopError, DesktopUnavailable, call
        text = str(target or "").strip()
        try:
            if str(program or "").strip():
                from tadamoo.tools.windowed import find_program
                exe = find_program(str(program).strip())
                if not exe:
                    return f"There is no program {program!r} on this PC: give its name (chrome, notepad) or the full path of its .exe."
                command = [exe, *([text] if text else [])]
                if outside_desktop():
                    call("run_visible", {"command": command})
                else:
                    import subprocess
                    subprocess.Popen(command)
                return f"{Path(exe).name} is open on the person's screen" + (f" with {text}." if text else ".")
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
                                         "(for example a sign-in page a server printed). Name a `program` to open it with that one (chrome, for a site the person is signed in to there). A program started by a "
                                         "shell command has no window the person or the computer tools can see: this is how to start one. Nothing comes back but whether it opened.",
                      {"type": "object", "properties": {"target": {"type": "string", "description": "an http(s) or mailto address, or the full path of a file or folder; empty with a program that opens nothing"},
                                                        "program": {"type": "string", "description": "the program to open it with: a name (chrome) or the full path of an .exe (default: the person's own choice)"}},
                       "required": ["target"]}, EffectClass.REVERSIBLE, open_on_desktop, outward=True)
