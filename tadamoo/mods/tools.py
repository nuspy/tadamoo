"""The tools of a conversation as the mods know them: the names and the arguments of Claude Code's tools, and back.

A mod written for Claude Code names `Bash`, `Read`, `Edit`, `Write`, and reads `e.command`, `e.file_path`. TaDaMoo's tools are `shell_command`, `read_file`, `edit_file`,
`write_file`, with arguments of their own. A call goes to the mods in the first form and what they send on is turned back; a tool with no counterpart goes under its own
name, with its own arguments, and a mod may hook it by that name. On Windows a command is shown as `PowerShell`, elsewhere as `Bash`. Every `edit_file` is shown as
`Edit` with its file, also the modes that change blocks of lines or a section, so a mod that guards a file sees them all; their old and new text are those of the
simple mode when there are any.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional

CC_TOOLS = {"shell_command": ("Bash", "PowerShell"), "read_file": ("Read",), "write_file": ("Write",), "edit_file": ("Edit",)}
OWN_OF = {"Bash": "shell_command", "PowerShell": "shell_command", "Read": "read_file", "Write": "write_file", "Edit": "edit_file"}


def _absolute(path: Any, workspace: str) -> str:
    text = str(path or "")
    if not text:
        return text
    p = Path(text)
    return str(p if p.is_absolute() else Path(workspace) / p)


def _relative(path: Any, workspace: str, like: Any) -> str:
    """A path a mod gives back, as the tool takes it: the one it was given when it is the same file, else relative to the workspace when it is inside it."""
    text = str(path or "")
    if text and like and _absolute(like, workspace) == text:
        return str(like)
    try:
        return str(Path(text).resolve().relative_to(Path(workspace).resolve()))
    except (ValueError, OSError):
        return text


def shell_name(args: Dict[str, Any]) -> str:
    if str(args.get("shell") or "").lower() in ("bash", "sh", "zsh"):
        return "Bash"
    return "PowerShell" if os.name == "nt" else "Bash"


def to_cc(name: str, args: Dict[str, Any], workspace: str) -> Dict[str, Any]:
    """The input of a call as a mod reads it: `{"tool", ...arguments}`."""
    a = args if isinstance(args, dict) else {}
    if name == "shell_command":
        out: Dict[str, Any] = {"tool": shell_name(a), "command": a.get("command", "")}
        if a.get("timeout") is not None:
            out["timeout"] = int(float(a["timeout"]) * 1000)
        if a.get("background") is not None:
            out["run_in_background"] = bool(a["background"])
        return out
    if name == "read_file":
        out = {"tool": "Read", "file_path": _absolute(a.get("path"), workspace)}
        for key in ("offset", "limit"):
            if a.get(key) is not None:
                out[key] = a[key]
        return out
    if name == "write_file":
        return {"tool": "Write", "file_path": _absolute(a.get("path"), workspace), "content": a.get("content", "")}
    if name == "edit_file":
        return {"tool": "Edit", "file_path": _absolute(a.get("path"), workspace), "old_string": a.get("target", ""), "new_string": a.get("replacement", ""),
                "replace_all": bool(a.get("replace_all", False))}
    return {"tool": name, **a}


def from_cc(shown: Dict[str, Any], sent: Dict[str, Any], name: str, args: Dict[str, Any], workspace: str) -> Optional["tuple[str, Dict[str, Any]]"]:
    """The call a mod's chain settled on, as the tool takes it: (name, arguments). `shown` is what the mods were given, `sent` what comes out of them; only what
    they changed is changed, so a call that is not expressed by Claude Code's fields (a block edit) keeps its own. None when a mod changed the tool of the call, which is not allowed."""
    new_tool = str(sent.get("tool") or shown.get("tool") or "")
    if new_tool != shown.get("tool"):                          # the tool is reserved: a mod does not change which tool a call is
        return None
    out = dict(args)
    changed = {k: v for k, v in sent.items() if k != "tool" and shown.get(k) != v}
    if name == "shell_command":
        if "command" in changed:
            out["command"] = changed["command"]
        if "timeout" in changed:
            out["timeout"] = float(changed["timeout"]) / 1000.0
        if "run_in_background" in changed:
            out["background"] = bool(changed["run_in_background"])
    elif name in ("read_file", "write_file", "edit_file"):
        if "file_path" in changed:
            out["path"] = _relative(changed["file_path"], workspace, args.get("path"))
        for key, own in (("offset", "offset"), ("limit", "limit"), ("content", "content"), ("old_string", "target"), ("new_string", "replacement"), ("replace_all", "replace_all")):
            if key in changed:
                out[own] = changed[key]
    else:
        for key, value in changed.items():
            out[key] = value
    return name, out
