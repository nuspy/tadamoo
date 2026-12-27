"""The door of the owner's editor of the interface. The editor itself (tools/gui-editor) is never packaged: without that folder everything here answers no."""
from __future__ import annotations

import importlib.util
from functools import lru_cache

from serve import ROOT

FOLDER = ROOT / "tools" / "gui-editor"


def here() -> bool:
    return (FOLDER / "editor_server.py").is_file()


@lru_cache(1)
def _editor():
    spec = importlib.util.spec_from_file_location("tadamoo_gui_editor", FOLDER / "editor_server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def add_to(page: bytes) -> bytes:
    """The page with the editor's own script and sheet, where the editor is."""
    return page.replace(b"</head>", _editor().TAGS + b"</head>", 1) if here() else page


def send_file(handler, name: str) -> None:
    _editor().send_file(handler, name)


def save(handler) -> None:
    _editor().save(handler)
