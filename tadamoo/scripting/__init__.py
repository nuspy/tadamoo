"""Code Mode: the model writes one short Python script that chains the conversation's tools, and only the script's result comes back to it.

`run_script(code)` runs the code in a process of its own with the personal skills' protocol (tadamoo/personal_skills/runner.py): every
tool the conversation has is a Python function of the script (`search_web(query=...)`, `read_file(path=...)`, an MCP server's tools,
memories, skills, plans), and each call goes through the agent's own gate (`AgentLoop.call_from_script`: permissions at the level of the
conversation that runs the script, the Rule of Two, hooks, mods, checkpoint, audit), as if the model had made it. What a call returns stays
inside the script: the model reads only `result(value)`, or what the script printed. The functions are written from the tool registry at
each run, so a tool added or removed since the conversation began is already there or gone (`call(name, **arguments)` reaches any tool by
name, `tools_list(query)` lists them with their signatures).

The script itself may not write files, open connections or start programs: an audit hook refuses them, so every effect goes through a tool
and so through the gate. It is containment, not isolation, as for run_code. The script's text is kept in the workspace, in
`.tadamoo/run/<id>/script.py`. See docs/plans/code_mode/ for the reasons and the measurements."""
from __future__ import annotations

import json
import keyword
import re
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

TOOL_NAME = "run_script"
_PY_TYPES = {"string": "str", "integer": "int", "number": "float", "boolean": "bool", "array": "list", "object": "dict"}
_NOT_IN_SCRIPTS = (TOOL_NAME,)

DESCRIPTION = (
    "Runs a short Python script that chains your tools, and returns only its result. Use it when several tool calls follow one another "
    "mechanically (search, then open the pages, then keep the lines that matter, then save) or when you would loop over many items: the "
    "intermediate results stay inside the script and do not fill your context. Every tool is a Python function with keyword arguments "
    "(read_file(path='a.txt'), search_web(query='...')); it returns the tool's answer as text and raises ToolError when the tool is refused "
    "or fails. call(name, **arguments) calls any tool by name; tools_list(query='') lists the functions with their signatures; "
    "tool_help(name='...') gives one tool's description and Python signature. End with result(value) to say what comes back to you; "
    "without it, what the script printed comes back. The script cannot write files, open connections or start programs by itself: do "
    "those through tools (write_file, run_code). Each call is checked like your own calls, at the permission level of this conversation."
)
PARAMETERS = {"type": "object", "properties": {
    "code": {"type": "string", "description": "The Python code. Call the tools as functions with keyword arguments; finish with result(...)."},
    "timeout": {"type": "integer", "description": "Seconds after which the script is ended. Leave it out for no limit."},
}, "required": ["code"]}


def py_name(name: str) -> str:
    """A tool's name as a Python identifier."""
    ident = re.sub(r"\W", "_", name)
    if not ident or ident[0].isdigit() or keyword.iskeyword(ident):
        ident = "_" + ident
    return ident


def _py_type(schema: Dict[str, Any]) -> str:
    if isinstance(schema.get("enum"), list) and schema["enum"]:
        return "Literal[" + ", ".join(json.dumps(v, ensure_ascii=False) for v in schema["enum"][:12]) + "]"
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), None)
    return _PY_TYPES.get(kind, "Any")


def _plain_params(parameters: Dict[str, Any]) -> Optional[Tuple[List[str], List[str]]]:
    """(required, optional) parameter names when all of them can be Python parameters, else None."""
    props = parameters.get("properties") or {}
    names = list(props)
    if any(not n.isidentifier() or keyword.iskeyword(n) for n in names):
        return None
    required = [n for n in parameters.get("required") or [] if n in props]
    return required, [n for n in names if n not in required]


def first_sentence(text: str) -> str:
    text = " ".join(str(text or "").split())
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    return (m.group(1) if m else text)[:300]


def python_signature(tool: Any) -> str:
    """`name(a: str, b: int = None) -> str`, from the tool's JSON schema; `name(**arguments) -> str` when a parameter is no Python name."""
    params = tool.parameters or {}
    split = _plain_params(params)
    if split is None:
        return f"{py_name(tool.name)}(**arguments) -> str"
    required, optional = split
    props = params.get("properties") or {}
    parts = [f"{n}: {_py_type(props[n])}" for n in required] + [f"{n}: {_py_type(props[n])} = None" for n in optional]
    return f"{py_name(tool.name)}({', '.join(parts)}) -> str"


def module_source(registry: Any) -> str:
    """The functions of the script, one per tool of the registry now, plus call, result, tools_list."""
    lines: List[str] = []
    listing: List[Tuple[str, str, str]] = []
    seen = set()
    for name in registry.names():
        if name in _NOT_IN_SCRIPTS:
            continue
        tool = registry.get(name)
        ident = py_name(name)
        if tool is None or ident in seen or ident in ("call", "result", "tools_list", "ToolError", "main"):
            continue
        seen.add(ident)
        listing.append((name, python_signature(tool), first_sentence(tool.description)))
        split = _plain_params(tool.parameters or {})
        if split is None:
            lines.append(f"def {ident}(**arguments):\n    return _tool({name!r}, **arguments)\n")
            continue
        required, optional = split
        sig = ", ".join(required + [f"{n}=None" for n in optional])
        pairs = ", ".join(f"{n!r}: {n}" for n in required + optional)
        lines.append(f"def {ident}({sig}):\n    return _tool({name!r}, **{{k: v for k, v in {{{pairs}}}.items() if v is not None}})\n")
    catalogue = json.dumps(listing, ensure_ascii=False)
    return f'''from tadamoo_skill import tool as _tool, ToolError
from typing import Any, Literal

_RESULT = []
_CATALOGUE = {catalogue}


def result(value):
    """What comes back to the model: the last value given."""
    _RESULT[:] = [value]


def call(name, **arguments):
    """Calls any tool by name, including one added after the conversation began."""
    return _tool(name, **arguments)


def tools_list(query=""):
    """The functions whose name or description has these words: one line each, with the signature."""
    words = [w.lower() for w in str(query).split()]
    rows = [f"{{sig}}  # {{doc}}" for name, sig, doc in _CATALOGUE if all(w in (name + " " + doc).lower() for w in words)]
    return "\\n".join(rows)


''' + "\n".join(lines)


GUARD = '''import os as _os
import sys as _sys
_WRITE_FLAGS = _os.O_WRONLY | _os.O_RDWR | _os.O_APPEND | _os.O_CREAT | _os.O_TRUNC
_REFUSED = ("socket.", "subprocess.", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.startfile", "os.fork", "os.kill",
            "os.remove", "os.unlink", "os.rename", "os.replace", "os.rmdir", "os.mkdir", "os.chmod", "os.truncate", "os.link", "os.symlink",
            "shutil.", "ctypes.", "winreg.", "_winapi.", "webbrowser.", "urllib.Request")


def _guard(event, args):
    if event == "open":
        mode = args[1] if len(args) > 1 else None
        flags = args[2] if len(args) > 2 else 0
        if (isinstance(mode, str) and any(c in mode for c in "wax+")) or (mode is None and isinstance(flags, int) and flags & _WRITE_FLAGS):
            raise PermissionError("a script cannot write files by itself: use the write_file or edit_file tool")
    elif event.startswith(_REFUSED):
        raise PermissionError(f"a script cannot do this by itself ({event}): use a tool (run_code, write_file, browse_url)")


_sys.dont_write_bytecode = True
_sys.addaudithook(_guard)
'''


def script_source(code: str, registry: Any) -> str:
    """The whole file the runner executes: the guard, the functions, and the model's code run inside main."""
    return (GUARD + "\n" + module_source(registry) + f"""

_CODE = {code!r}


def main(params):
    scope = {{k: v for k, v in globals().items() if not k.startswith("__")}}
    exec(compile(_CODE, "script.py", "exec"), scope)
    return _RESULT[0] if _RESULT else None
""")


def run_text(result: Any, calls: List[Dict[str, Any]], seconds: float) -> str:
    """What the model reads: the result (or what was printed), or the error, and one line on the calls made."""
    names: Dict[str, int] = {}
    for c in calls:
        names[c["name"]] = names.get(c["name"], 0) + 1
    tail = f"\n[script: {len(calls)} tool calls" + (" (" + ", ".join(f"{n} ×{k}" for n, k in names.items()) + ")" if names else "") + f", {seconds:.1f} s]"
    if result.ok:
        body = result.output or result.printed or "The script finished with no result."
        if result.output and result.printed:
            body += "\n\nPrinted:\n" + result.printed
        return body + tail
    printed = f"\n\nPrinted before it stopped:\n{result.printed}" if result.printed else ""
    if result.error == "stopped":
        return "The script was stopped." + printed + tail
    return f"The script stopped: {result.error}" + printed + tail


def register(registry: Any, agent_ref: Callable[[], Any], workspace: Path) -> None:
    """Adds run_script to `registry`; `agent_ref()` gives the AgentLoop that answers the script's calls (made after the registry)."""
    from tadamoo.personal_skills.runner import Handlers, run
    from tadamoo.tools.registry import EffectClass

    def run_script(code: str, timeout: Optional[int] = None) -> str:
        agent = agent_ref()
        if agent is None:
            return "run_script is not ready in this conversation."
        sid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        folder = Path(workspace) / ".tadamoo" / "run" / sid
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "code.py").write_text(code, encoding="utf-8")
        script = folder / "script.py"
        script.write_text(script_source(code, registry), encoding="utf-8")
        parent = agent.current_call() if hasattr(agent, "current_call") else ""
        outside = [False]
        checkpointed = [False]

        def tool(name: str, arguments: Dict[str, Any]) -> Tuple[bool, str]:
            ok, text, from_outside = agent.call_from_script(name, arguments, parent, checkpointed, sid)
            outside[0] = outside[0] or from_outside
            return ok, text

        def refused(*_a: Any) -> str:
            raise RuntimeError("not available in run_script: ask the person in your own answer")

        started = time.monotonic()
        res = run(script, {}, Handlers(tool, refused, refused), getattr(agent, "cancel", None), float(timeout) if timeout else None,
                  Path(workspace) if Path(workspace).is_dir() else None)
        text = run_text(res, res.calls, time.monotonic() - started)
        if hasattr(agent, "record_script"):
            agent.record_script(sid, code, res, len(text))
        return agent.fence_script_result(text) if outside[0] and hasattr(agent, "fence_script_result") else text

    registry.register(TOOL_NAME, DESCRIPTION, PARAMETERS, EffectClass.PURE, run_script)
    registry.set_timeout(TOOL_NAME, None)
