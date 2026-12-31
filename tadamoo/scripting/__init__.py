"""Code Mode: the model writes one short Python script that chains the conversation's tools, and only the script's result comes back to it.

`run_script(code)` runs the code in a process of its own with the personal skills' protocol (tadamoo/personal_skills/runner.py): every
tool the conversation has is a Python function of the script (`search_web(query=...)`, `read_file(path=...)`), and each call goes through
the agent's own gate (`AgentLoop.call_from_script`: permissions at the level of the conversation that runs the script, the Rule of Two,
hooks, mods, checkpoint, audit), as if the model had made it. What a call returns stays inside the script: the model reads only
`result(value)`, or what the script printed.

One interface for every source, as groups of functions over the existing tools (`SPACES`, `PREFIXES`): `notes` (this project's notes),
`projects` (the other projects' notes), `me` (the notes about the person), `past` (earlier conversations), `sessions`, `skills`, `caps`
(skills, plugins and MCP servers of the capability index), `mcp.<server>.<tool>(...)`, `plans`, `tasks`, `cron`, `jobs`, `browser`.
The functions are written from the tool registry at each run, and the capability index is read again when it changed on disk, so what was
installed or removed since the conversation began is already there or gone, while the model's own tool list never changes.

The script is free Python, like run_code: run_script is an irreversible action for the permission layer, so the levels that ask before
running code ask once for the script; its tool calls are still checked one by one. When the person keeps code contained
(tadamoo/exec_level.py) an audit hook refuses what would write files, open connections or start programs, so every effect goes through a
tool. `ai(prompt, **inputs)` asks the conversation's model where language has to be understood. The script's text is kept in the
workspace, in `.tadamoo/run/<id>/code.py`. See docs/code-mode.md."""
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
_RESERVED = ("call", "result", "tools_list", "ToolError", "main", "ai", "mcp")

# group -> function -> (tool, fixed arguments); the first tool of a tuple of names that the conversation has is used
SPACES: Dict[str, Dict[str, Tuple[Tuple[str, ...], Dict[str, Any]]]] = {
    "notes": {"search": (("recall",), {}), "add": (("remember",), {}), "forget": (("forget",), {})},
    "projects": {"list": (("project_notes",), {}), "notes": (("project_notes",), {})},
    "me": {"recall": (("recall_about_user",), {})},
    "diary": {"read": (("read_diary",), {})},
    "past": {"search": (("search_past",), {}), "open": (("open_past",), {})},
    "skills": {"find": (("find_capability",), {"kind": "skill"}), "load": (("load_skill", "load_capability"), {}), "create": (("create_skill",), {})},
    "caps": {"find": (("find_capability",), {}), "load": (("load_capability",), {})},
}
# tool name prefix -> group: plan_get is plans.get
PREFIXES = {"plan": "plans", "task": "tasks", "session": "sessions", "cron": "cron", "job": "jobs", "browser": "browser", "computer": "computer",
            "phone": "phone", "wiki": "wiki"}

DESCRIPTION = (
    "Runs a short Python script that chains your tools, and returns only its result. Use it when several tool calls follow one another "
    "mechanically (search, then open the pages, then keep the lines that matter, then save) or when you would loop over many items: the "
    "intermediate results stay inside the script and do not fill your context. Every tool is a Python function (read_file(path='a.txt'), "
    "search_web(query='...')); it returns the tool's answer as text and raises ToolError when the tool is refused or fails. The sources are also "
    "groups: notes.search(query) for this project's notes, projects.list() and projects.notes(project, query) for the other projects, "
    "me.recall(query) for the notes about the person, past.search(query) and past.open(...) for earlier conversations, sessions.list(), "
    "skills.find(query) and skills.load(name), caps.find(query) and caps.call(id, tool, **arguments) for skills, plugins and MCP servers, "
    "mcp.<server>.<tool>(**arguments), plans.list(), tasks.list(). ai(prompt, **inputs) asks the model where text has to be understood "
    "(the prompt may use {name} for each input). call(name, **arguments) calls any tool by name; tools_list(query='') lists every function with "
    "its signature; tool_help(name='...') gives one tool's description. End with result(value) to say what comes back to you; without it, what "
    "the script printed comes back. Each tool call is checked like your own calls, at the permission level of this conversation."
)
PARAMETERS = {"type": "object", "properties": {
    "code": {"type": "string", "description": "The Python code. Call the tools as functions; finish with result(...)."},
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


def _signature(shown: str, tool: Any, fixed: Optional[Dict[str, Any]] = None) -> str:
    params = tool.parameters or {}
    split = _plain_params(params)
    if split is None:
        return f"{shown}(**arguments) -> str"
    required, optional = split
    props = params.get("properties") or {}
    fixed = fixed or {}
    parts = [f"{n}: {_py_type(props[n])}" for n in required if n not in fixed] + [f"{n}: {_py_type(props[n])} = None" for n in optional if n not in fixed]
    return f"{shown}({', '.join(parts)}) -> str"


def python_signature(tool: Any) -> str:
    """`name(a: str, b: int = None) -> str`, from the tool's JSON schema; `name(**arguments) -> str` when a parameter is no Python name."""
    return _signature(py_name(tool.name), tool)


def _order(tool: Any, fixed: Dict[str, Any]) -> List[str]:
    """The parameter names a positional argument fills, in order."""
    split = _plain_params(tool.parameters or {})
    return [n for n in (split[0] + split[1] if split else []) if n not in fixed]


def spaces_of(registry: Any) -> Dict[str, Dict[str, Tuple[str, Dict[str, Any], List[str]]]]:
    """The groups this conversation has: group -> function -> (tool, fixed arguments, positional order); a function whose tool is missing is left out."""
    out: Dict[str, Dict[str, Tuple[str, Dict[str, Any], List[str]]]] = {}
    for space, members in SPACES.items():
        for attr, (names, fixed) in members.items():
            name = next((n for n in names if registry.get(n) is not None), None)
            if name is not None:
                out.setdefault(space, {})[attr] = (name, dict(fixed), _order(registry.get(name), fixed))
    for name in registry.names():
        prefix, _, rest = name.partition("_")
        if rest and prefix in PREFIXES and rest.isidentifier() and not keyword.iskeyword(rest):
            out.setdefault(PREFIXES[prefix], {}).setdefault(rest, (name, {}, _order(registry.get(name), {})))
    return out


def module_source(registry: Any) -> str:
    """The functions of the script, one per tool of the registry now, the groups, mcp, and call, result, tools_list."""
    lines: List[str] = []
    listing: List[Tuple[str, str, str]] = []
    seen = set()
    for name in registry.names():
        if name in _NOT_IN_SCRIPTS:
            continue
        tool = registry.get(name)
        ident = py_name(name)
        if tool is None or ident in seen or ident in _RESERVED or ident in SPACES or ident in PREFIXES.values():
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
    spaces = spaces_of(registry)
    for space, members in sorted(spaces.items()):
        for attr, (name, fixed, _) in sorted(members.items()):
            listing.append((f"{space}.{attr} {name}", _signature(f"{space}.{attr}", registry.get(name), fixed), first_sentence(registry.get(name).description)))
    have = set(registry.names())
    if have & {"call_capability", "read_capability"}:
        listing.append(("caps.call call_capability", "caps.call(id: str, tool: str, **arguments) -> str", "Calls a tool of an MCP server of the capability index."))
        listing.append(("caps.read read_capability", "caps.read(id: str, tool: str, **arguments) -> str", "Calls a read-only tool of an MCP server of the capability index."))
    if have & {"call_capability", "mcp_call"} or any("__" in n for n in have):
        listing.append(("mcp", "mcp.<server>.<tool>(**arguments) -> str", "Calls a tool of an MCP server; mcp.find(query) finds servers and tools, mcp.<server>.tools(query='') lists one server's tools."))
    listing.append(("ai", "ai(prompt: str, cache: bool = True, **inputs) -> str", "Asks the conversation's model; the prompt may use {name} for each input."))
    catalogue = json.dumps(listing, ensure_ascii=False)
    return f'''from tadamoo_skill import tool as _tool, ai, ToolError
from typing import Any, Literal

_RESULT = []
_CATALOGUE = {catalogue}
_NAMES = set({json.dumps(sorted(have), ensure_ascii=False)})
_SPACES = {json.dumps(spaces, ensure_ascii=False)}


def result(value):
    """What comes back to the model: the last value given."""
    _RESULT[:] = [value]


def call(name, **arguments):
    """Calls any tool by name, including one added after the conversation began."""
    return _tool(name, **arguments)


def tools_list(query=""):
    """The functions whose name or description has these words: one line each, with the signature."""
    words = [w.lower() for w in str(query).split()]
    rows = [f"{{sig}}  # {{doc}}" for name, sig, doc in _CATALOGUE if all(w in (name + " " + sig + " " + doc).lower() for w in words)]
    return "\\n".join(rows)


class _Space:
    def __init__(self, name, members):
        self._name, self._members = name, members

    def __getattr__(self, attr):
        if attr.startswith("_"):
            raise AttributeError(attr)
        if attr not in self._members:
            raise AttributeError(f"{{self._name}}.{{attr}} does not exist in this conversation; {{self._name}} has: {{', '.join(sorted(self._members))}}")
        tool, fixed, order = self._members[attr]

        def function(*args, **arguments):
            if len(args) > len(order):
                raise TypeError(f"{{self._name}}.{{attr}} takes at most {{len(order)}} arguments without names ({{', '.join(order)}})")
            given = dict(zip(order, args))
            given.update({{k: v for k, v in arguments.items() if v is not None}})
            return _tool(tool, **{{**fixed, **given}})
        return function

    def __dir__(self):
        return sorted(self._members)

    def __repr__(self):
        return f"<{{self._name}}: {{', '.join(sorted(self._members))}}>"


class _Caps(_Space):
    def call(self, id, tool, **arguments):
        return _tool("call_capability", id=id, tool=tool, arguments=arguments)

    def read(self, id, tool, **arguments):
        return _tool("read_capability", id=id, tool=tool, arguments=arguments)


class _Server:
    def __init__(self, name):
        self._name = name

    def tools(self, query=""):
        if "read_capability" in _NAMES:
            return _tool("read_capability", id="mcp:" + self._name, query=query)
        if "mcp_search" in _NAMES:
            return _tool("mcp_search", query=(self._name + " " + query).strip())
        return "\\n".join(n.split("__", 1)[1] for n in sorted(_NAMES) if n.startswith(self._name + "__"))

    def __getattr__(self, tool):
        if tool.startswith("_"):
            raise AttributeError(tool)

        def function(**arguments):
            if self._name + "__" + tool in _NAMES:
                return _tool(self._name + "__" + tool, **arguments)
            if "mcp_call" in _NAMES:
                return _tool("mcp_call", server=self._name, tool=tool, arguments=arguments)
            if "call_capability" in _NAMES:
                return _tool("call_capability", id="mcp:" + self._name, tool=tool, arguments=arguments)
            raise ToolError(f"no MCP server '{{self._name}}' can be called in this conversation")
        return function


class _Mcp:
    def find(self, query):
        if "mcp_search" in _NAMES:
            return _tool("mcp_search", query=query)
        return _tool("find_capability", query=query, kind="mcp")

    def __getattr__(self, server):
        if server.startswith("_"):
            raise AttributeError(server)
        return _Server(server)

    def __getitem__(self, server):
        return _Server(server)


mcp = _Mcp()
for _space, _members in _SPACES.items():
    globals()[_space] = (_Caps if _space == "caps" else _Space)(_space, {{k: tuple(v) for k, v in _members.items()}})
if "caps" not in globals() and _NAMES & {{"call_capability", "read_capability"}}:
    caps = _Caps("caps", {{}})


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
            raise PermissionError("code is kept contained here: a script cannot write files by itself, use the write_file or edit_file tool")
    elif event.startswith(_REFUSED):
        raise PermissionError(f"code is kept contained here: a script cannot do this by itself ({event}), use a tool (run_code, write_file, browse_url)")


_sys.dont_write_bytecode = True
_sys.addaudithook(_guard)
'''


def script_source(code: str, registry: Any, contained: bool = False) -> str:
    """The whole file the runner executes: the guard when code is kept contained, the functions, and the model's code run inside main."""
    return ((GUARD + "\n") if contained else "") + module_source(registry) + f"""

_CODE = {code!r}


def main(params):
    scope = {{k: v for k, v in globals().items() if not k.startswith("__")}}
    exec(compile(_CODE, "script.py", "exec"), scope)
    return _RESULT[0] if _RESULT else None
"""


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


def asker(agent: Any) -> Callable[[str, Dict[str, Any], bool], str]:
    """`ai(prompt, inputs, cache)` for a script: one call of the conversation's model with a short instruction of its own; with `cache` the
    answer to the same prompt and inputs is kept for the rest of the conversation."""
    from tadamoo.client import extract_reasoning_and_content
    from tadamoo.personal_skills.hosting import AI_SYSTEM, fill
    kept: Dict[str, str] = getattr(agent, "_script_ai", None) or {}
    agent._script_ai = kept

    def ai(prompt: str, inputs: Dict[str, Any], cache: bool) -> str:
        text = fill(prompt, inputs)
        if cache and text in kept:
            return kept[text]
        if getattr(agent, "cancel", None) is not None and agent.cancel.is_set():
            raise RuntimeError("stopped")
        resp = agent.client.chat_completion(messages=[{"role": "system", "content": AI_SYSTEM}, {"role": "user", "content": text}], temperature=0.0, timeout=600.0)
        answer = extract_reasoning_and_content((resp.get("choices") or [{}])[0].get("message") or {})[1].strip()
        if hasattr(agent, "total_tokens"):
            agent.total_tokens += int((resp.get("usage") or {}).get("total_tokens") or 0)
        if cache:
            kept[text] = answer
        return answer
    return ai


def register(registry: Any, agent_ref: Callable[[], Any], workspace: Path) -> None:
    """Adds run_script to `registry`; `agent_ref()` gives the AgentLoop that answers the script's calls (made after the registry)."""
    from tadamoo import exec_level
    from tadamoo.personal_skills.runner import Handlers, run
    from tadamoo.tools.registry import EffectClass

    def run_script(code: str, timeout: Optional[int] = None) -> str:
        agent = agent_ref()
        if agent is None:
            return "run_script is not ready in this conversation."
        index = getattr(agent, "capabilities", None)
        if index is not None and hasattr(index, "follow"):
            index.follow()                                  # what was installed or removed since the conversation began
        sid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        folder = Path(workspace) / ".tadamoo" / "run" / sid
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "code.py").write_text(code, encoding="utf-8")
        script = folder / "script.py"
        script.write_text(script_source(code, registry, exec_level.contained()), encoding="utf-8")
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
        res = run(script, {}, Handlers(tool, asker(agent), refused), getattr(agent, "cancel", None), float(timeout) if timeout else None,
                  Path(workspace) if Path(workspace).is_dir() else None)
        text = run_text(res, res.calls, time.monotonic() - started)
        if hasattr(agent, "record_script"):
            agent.record_script(sid, code, res, len(text))
        return agent.fence_script_result(text) if outside[0] and hasattr(agent, "fence_script_result") else text

    registry.register(TOOL_NAME, DESCRIPTION, PARAMETERS, EffectClass.IRREVERSIBLE, run_script)
    registry.set_timeout(TOOL_NAME, None)
