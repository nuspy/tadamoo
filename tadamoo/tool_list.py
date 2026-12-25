"""Frequent tools whole, the others as a list: the model is given the definitions of the tools it uses often, and one line for each of the others.

A conversation's tool definitions are part of its prompt for as long as it lasts, compactions included. With this option on, only the starting set
is defined: the tools the person's own use shows as frequent (the counts kept here), and the few that find the others. Every other registered
tool is named in a block of the prompt with its first sentence. To use one, the model asks `tool_help` for its definition and calls `use_tool`
with its name and its arguments: the harness runs that call as a call of the tool itself, so its permission, its record, its time limit and its
result are the tool's own. The definitions never change during a conversation, so the prefix of the prompt stays the same.

Which tools are frequent is not decided here by hand: `Usage` counts every call a conversation runs, and the starting set is the most called
tools among those registered, each with the tools it is of no use without (TOGETHER). On a PC with no counts yet, ORDER gives the set."""
from __future__ import annotations

import atexit
import json
import threading
import time
from pathlib import Path
from typing import Any, Collection, Dict, List, Optional

from tadamoo.tools.registry import EffectClass

USE = "use_tool"
START = 25                                   # how many of the most used tools are defined whole
KEEP = ("tool_help", USE, "find_capability", "ask_user")       # always defined: they are how the others are found and asked about
# the order used while there are no counts: the tools most conversations call
ORDER = ("shell_command", "read_file", "run_code", "edit_file", "search_code", "write_file", "browse_url", "search_web", "analyze_image", "todo_write",
         "list_directory", "write_long", "read_document", "publish_output_file", "remember", "task_update", "call_capability", "job_log", "plan_get", "plan_mark",
         "knowledge_search", "browser_open", "browser_read", "spawn_subagent", "self_status")
# tools that are of use only together (what opens a page and what acts on it): when one is defined whole, so are the others of its set
TOGETHER = (("browser_open", "browser_read", "browser_click", "browser_fill", "browser_wait", "browser_type", "browser_press", "browser_select", "browser_upload", "browser_rows", "browser_scroll", "browser_sign_in", "browser_person"),
            ("darkweb_browser_open", "darkweb_browser_read", "darkweb_browser_click", "darkweb_browser_fill", "darkweb_browser_wait", "darkweb_browser_type", "darkweb_browser_press", "darkweb_browser_select",
             "darkweb_browser_sign_in"),
            ("computer_screenshot", "computer_ui_tree", "computer_click", "computer_rows", "computer_fill", "computer_type_text", "computer_key", "computer_scroll", "computer_wait",
             "computer_list_windows", "computer_focus_window"))
FLUSH_EVERY, FLUSH_S = 20, 60.0
SEED_DAYS = 45.0                             # how far back the audit ledgers are read when the tally is made the first time
LINE_CHARS = 140


class Usage:
    """How many times each tool was run, kept in one small file of the user data. A conversation adds its own calls in memory and writes them
    now and then; two conversations that write together can lose a few counts, which a ranking does not feel."""

    def __init__(self, path: "str | Path") -> None:
        self.path = Path(path)
        self._new: Dict[str, int] = {}
        self._lock = threading.Lock()
        self._last = time.time()
        atexit.register(self.flush)                 # the last calls of a conversation are counted when its process ends

    def seed(self, ledgers: "str | Path", days: float = SEED_DAYS) -> int:
        """Where no tally exists yet, counts the calls recorded in the audit ledgers of the last `days` (one `audit.jsonl` in each folder of
        `ledgers`), so the first starting set already follows the person's own use. Returns the calls counted; 0 when a tally is there."""
        if self.path.exists():
            return 0
        counts: Dict[str, int] = {}
        since = time.time() - days * 86400
        for ledger in Path(ledgers).glob("*/audit.jsonl"):
            try:
                with open(ledger, encoding="utf-8", errors="replace") as f:
                    for line in f:
                        if '"tool_executed"' not in line:
                            continue
                        try:
                            row = json.loads(line)
                        except ValueError:
                            continue
                        name = (row.get("details") or {}).get("tool")
                        if row.get("action") == "tool_executed" and isinstance(name, str) and (row.get("timestamp") or 0) >= since:
                            counts[name] = counts.get(name, 0) + 1
            except OSError:
                continue
        with self._lock:
            for name, n in counts.items():
                self._new[name] = self._new.get(name, 0) + n
        self.flush()
        return sum(counts.values())

    def counts(self) -> Dict[str, int]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        rows = data.get("counts") if isinstance(data, dict) else None
        return {str(k): int(v) for k, v in rows.items() if isinstance(v, (int, float))} if isinstance(rows, dict) else {}

    def add(self, name: str) -> None:
        with self._lock:
            self._new[name] = self._new.get(name, 0) + 1
            due = sum(self._new.values()) >= FLUSH_EVERY or time.time() - self._last >= FLUSH_S
        if due:
            self.flush()

    def flush(self) -> None:
        with self._lock:
            new, self._new, self._last = self._new, {}, time.time()
        if not new:
            return
        try:
            counts = self.counts()
            for name, n in new.items():
                counts[name] = counts.get(name, 0) + n
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps({"counts": counts, "updated": time.time()}, ensure_ascii=False, sort_keys=True), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass                                       # a tally that cannot be written is lost; the call it counted ran all the same


def starting_set(names: Collection[str], counts: Dict[str, int], keep: int = START) -> List[str]:
    """The tools defined whole: the `keep` most called among `names` (ORDER decides among those never counted), the ones that work together with
    them (TOGETHER), and KEEP."""
    rank = {name: i for i, name in enumerate(ORDER)}
    order = sorted(names, key=lambda n: (-counts.get(n, 0), rank.get(n, len(ORDER)), n))
    used = [n for n in order if n not in KEEP and (counts.get(n, 0) > 0 or n in rank)][:keep]
    chosen = set(used)
    for together in TOGETHER:
        if chosen.intersection(together):
            chosen.update(n for n in together if n in names)
    return sorted(chosen | {n for n in KEEP if n in names})


def first_sentence(text: str, limit: int = LINE_CHARS) -> str:
    first = " ".join((text or "").strip().split("\n")[0].split())
    cut = first.find(". ")
    first = first[:cut + 1] if 0 < cut <= limit else first
    return first if len(first) <= limit else first[:limit - 1].rstrip() + "…"


def block(registry: Any) -> str:
    """The lines of the prompt that name every tool not defined whole, by family (the word before the first underscore)."""
    listed = [registry.get(n) for n in registry.listed_names()]
    if not listed:
        return ""
    families: Dict[str, List[Any]] = {}
    for tool in listed:
        families.setdefault(tool.name.split("_")[0], []).append(tool)
    lines = [f"You also have these {len(listed)} tools. They are not among your tool definitions, to keep the prompt short: to use one, call `tool_help` with its name "
             f"(it gives the parameters), then `{USE}` with the name and the arguments. They are as much yours as the others: use them whenever they fit."]
    for family in sorted(families):
        for tool in families[family]:
            lines.append(f"- {tool.name}: {first_sentence(tool.description)}")
    return "\n".join(lines)


def unwrap(arguments: Any) -> "tuple[str, Any, str]":
    """(the tool's name, its arguments, an error) from the arguments of a `use_tool` call. The arguments of the tool may be an object or the JSON
    text of one; the sentence for the person given beside them goes with the tool's own arguments."""
    if not isinstance(arguments, dict) or not isinstance(arguments.get("name"), str) or not arguments["name"].strip():
        return "", {}, f"{USE} needs `name` (the tool to run) and `arguments` (that tool's arguments as one JSON object)."
    name, inner = arguments["name"].strip(), arguments.get("arguments")
    if inner in (None, ""):
        inner = {}
    if isinstance(inner, str):
        try:
            inner = json.loads(inner)
        except ValueError as exc:
            return name, {}, f"The `arguments` of {USE} are not a JSON object ({exc}). Write them as tool_help('{name}') describes."
    if not isinstance(inner, dict):
        return name, {}, f"The `arguments` of {USE} must be one JSON object: the arguments of '{name}'."
    extra = {k: v for k, v in arguments.items() if k not in ("name", "arguments") and k not in inner}      # the optional sentence for the person
    return name, {**inner, **extra}, ""


def register(registry: Any) -> None:
    """Adds `use_tool`. The agent loop reads its calls as calls of the tool they name (see `unwrap`), so this handler is never the one that runs."""
    def use_tool(name: str, arguments: Any = None) -> str:
        return f"'{name}' was not run: {USE} is read by the conversation itself. Call it as a tool call of your own, not from a script."

    registry.register(USE, "Runs one of your tools that is named in the list of the prompt and has no definition here. Ask tool_help for its parameters first, the first time.",
                      {"type": "object", "properties": {"name": {"type": "string", "description": "The tool's name, as the list writes it"},
                                                        "arguments": {"type": "string", "description": "The tool's arguments as one JSON object, as tool_help describes them; {} when it takes none"}},
                       "required": ["name", "arguments"]}, EffectClass.PURE, use_tool)


def apply(registry: Any, counts: Dict[str, int], keep: int = START) -> List[str]:
    """Keeps the starting set defined and turns every other registered tool into a line of the list; returns the tools that are listed.
    Called once, when every tool of the conversation is registered."""
    from tadamoo.cold_tools import add_tool_help
    add_tool_help(registry)
    register(registry)
    whole = set(starting_set(registry.names(), counts, keep))
    return registry.set_listed([n for n in registry.names() if n not in whole])


def apply_to(built: Any, usage: Optional[Usage] = None, keep: int = START) -> List[str]:
    """`apply` for a built conversation, and its prompt: the block that names the listed tools is pinned and the system message assembled again."""
    agent = built.agent
    listed = apply(agent.tools, usage.counts() if usage is not None else {}, keep)
    if not listed:
        return []
    built.builder.pin("tools", block(agent.tools))
    text = built.builder.assemble_system_message()
    agent.system_prompt = text
    if agent.messages and agent.messages[0].get("role") == "system":
        agent.messages[0]["content"] = text
    return listed
