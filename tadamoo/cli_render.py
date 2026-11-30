"""The text of an answer, coloured for a terminal: Markdown (headings, bold and italic, lists, quotes, links, tables, code with its syntax) drawn with the `rich` library at the
width of the window, and given back as text with ANSI colour codes. The terminal module prints what comes back as it is.

The colours follow one theme: the accent (the colour of the bar at the left of an answer, `color` in terminal.json) and a few more, changed in `theme` of terminal.json (name -> colour or
style, as `rich` writes them: "bold #2E7BFF", "dim", "italic cyan")."""
from __future__ import annotations

import io
import re
from typing import Any, Dict, Optional

from rich.console import Console
from rich.markdown import Markdown
from rich.theme import Theme

WIDTH = (20, 400)
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

DEFAULT_ACCENT = "#2E7BFF"


def default_theme(accent: str = DEFAULT_ACCENT) -> Dict[str, str]:
    """The styles by name: what each part of an answer looks like."""
    return {
        "markdown.h1": f"bold {accent} underline", "markdown.h2": f"bold {accent}", "markdown.h3": "bold bright_cyan", "markdown.h4": "bold cyan", "markdown.h5": "bold", "markdown.h6": "italic",
        "markdown.strong": "bold", "markdown.em": "italic", "markdown.s": "strike", "markdown.code": "bold bright_yellow", "markdown.code_block": "bright_white on #1c1f26",
        "markdown.block_quote": "italic bright_black", "markdown.link": f"underline {accent}", "markdown.link_url": "underline bright_black", "markdown.item.bullet": f"bold {accent}",
        "markdown.item.number": f"bold {accent}", "markdown.hr": "bright_black", "markdown.table.header": f"bold {accent}", "markdown.table.border": "bright_black",
    }


def _width(value: Any) -> int:
    try:
        return max(WIDTH[0], min(WIDTH[1], int(value)))
    except (TypeError, ValueError):
        return 100


def render(text: Any, width: Any = 100, accent: str = DEFAULT_ACCENT, theme: Optional[Dict[str, str]] = None) -> str:
    """`text` (Markdown) as lines of text with colour codes, `width` columns wide. A style that `rich` does not know is left out."""
    accent = accent if isinstance(accent, str) and HEX.match(accent) else DEFAULT_ACCENT
    styles = default_theme(accent)
    for name, style in (theme or {}).items():
        if isinstance(name, str) and isinstance(style, str) and len(style) < 80:
            styles[name] = style
    try:
        sheet = Theme(styles)
    except Exception:                                           # a style that is not one: the program's own
        sheet = Theme(default_theme(accent))
    buffer = io.StringIO()
    console = Console(file=buffer, force_terminal=True, color_system="truecolor", width=_width(width), theme=sheet, legacy_windows=False, highlight=False)
    console.print(Markdown(str(text or ""), code_theme="monokai", hyperlinks=False))
    return buffer.getvalue().rstrip("\n")
