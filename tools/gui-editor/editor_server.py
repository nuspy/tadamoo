"""The server's side of the GUI editor: its two files, and the save. A save writes serve/web/layoutdata.js and serve/web/custom.css of this source tree, and keeps the
ones it replaces in tools/gui-editor/history."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEB = HERE.parents[1] / "serve" / "web"
HISTORY = HERE / "history"
TAGS = b'<link rel="stylesheet" href="gui-editor/editor.css">\n<script defer src="gui-editor/editor.js"></script>\n'
FILES = {"editor.js": "text/javascript; charset=utf-8", "editor.css": "text/css; charset=utf-8"}
MAX = 2 << 20
HEAD = """"use strict";
/* Where the tabs, the containers and their elements stand, when it is not as the pages draw them (layout.js applies it). Written by the GUI editor. */
window.LAYOUT = """


def _tabs(nodes, depth: int = 0) -> list:
    if not isinstance(nodes, list) or depth > 12:
        raise ValueError("the tree of the tabs is not one")
    out = []
    for n in nodes:
        if not isinstance(n, dict) or not isinstance(n.get("id"), str) or not n["id"].startswith(("v:", "s:", "e:", "=")):
            raise ValueError("a tab has no name")
        one = {"id": n["id"]}
        if isinstance(n.get("t"), list):
            one["t"] = [str(k) for k in n["t"]]
        if isinstance(n.get("text"), str):
            one["text"] = n["text"]
        if n.get("kids") is not None:
            one["kids"] = _tabs(n["kids"], depth + 1)
        out.append(one)
    return out


def checked(req) -> tuple[dict, str]:
    if not isinstance(req, dict) or not isinstance(req.get("layout"), dict) or not isinstance(req.get("css"), str):
        raise ValueError("send the layout and the css")
    layout, given = {}, req["layout"]
    if given.get("tabs"):
        layout["tabs"] = _tabs(given["tabs"])
    blocks = given.get("blocks") or {}
    if not isinstance(blocks, dict) or not all(isinstance(v, dict) for v in blocks.values()):
        raise ValueError("the blocks are not an object")
    if blocks:
        layout["blocks"] = blocks
    return layout, req["css"]


def _write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def store(layout: dict, css: str, web: Path = WEB, history: Path = HISTORY) -> str:
    """Writes both files and returns the folder that holds the ones they replace."""
    kept = history / time.strftime("%Y-%m-%d_%H-%M-%S")
    n = 1
    while kept.exists():
        n += 1
        kept = history / (time.strftime("%Y-%m-%d_%H-%M-%S") + f"_{n}")
    kept.mkdir(parents=True)
    for name in ("layoutdata.js", "custom.css"):
        if (web / name).is_file():
            (kept / name).write_bytes((web / name).read_bytes())
    # "</" cannot close a script and the two line separators cannot break one
    data = json.dumps(layout, ensure_ascii=False, indent=1).replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    _write(web / "layoutdata.js", HEAD + data + ";\n")
    _write(web / "custom.css", css.rstrip() + "\n")
    return str(kept)


def send_file(handler, name: str) -> None:
    if name not in FILES:
        handler._json(404, {"error": {"message": "not found"}})
        return
    body = (HERE / name).read_bytes()
    handler.send_response(200)
    handler.send_header("Content-Type", FILES[name])
    handler.send_header("Cache-Control", "no-cache")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def save(handler) -> None:
    try:
        layout, css = checked(json.loads(handler._body(MAX) or b"{}"))
        kept = store(layout, css)
    except (ValueError, OSError) as e:
        handler._json(400, {"error": {"message": str(e)}})
        return
    handler._json(200, {"saved": True, "before": kept, "where": str(WEB)})
