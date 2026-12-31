"""The tools added to the standard registry: run_code, spawn_subagent, delegate_to_acp_agent, ask_a2a_agent and find_online_capability.

`register_extra_tools` is the one place `tadamoo.stack` calls. `run_code` and `spawn_subagent` are always offered unless the
configuration lists the tools it wants (`extra_tools`). The other two exist only for agents the person wrote down in a file
in the user data folder, so the model can name an agent but never an address or a command:

* `acp_agents.json`: {"agents": {"name": {"command": ["program", "arg"], "env": ["VARIABLE_TO_PASS"], "description": "..."}}}
* `a2a_agents.json`: {"agents": {"name": {"url": "https://...", "token_env": "VARIABLE_WITH_A_BEARER_TOKEN", "description": "..."}}}

`find_online_capability` exists when the capability index does (tadamoo/discovery); the conversation puts its question to the person
through `registry.capability_ask`.

An ACP agent starts with a clean environment plus the variables listed in `env`; its permission requests are put to the
person through the same permission manager as the harness's own tools.
"""
from __future__ import annotations

import json
import os
import re
import threading
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Dict, List, Optional

from tadamoo.tools.registry import EffectClass

ALL = ("run_code", "spawn_subagent", "delegate_to_acp_agent", "ask_a2a_agent", "find_online_capability", "tailscale_join")
TASK_MAX = 8000


def _get(config: Any, name: str, default: Any = None) -> Any:
    if isinstance(config, dict):
        return config.get(name, default)
    return getattr(config, name, default)


def agents_dir(config: Any = None) -> Path:
    given = _get(config, "external_agents_dir")
    if given:
        return Path(given)
    try:
        from serve.userdata import user_data_dir
        return user_data_dir()
    except Exception:                      # the harness also runs without the server package
        return Path.home() / ".tadamoo"


def read_agents(directory: Path, filename: str, required: str) -> Dict[str, Dict[str, Any]]:
    """The agents listed in a file; an entry without its `required` field is left out. A missing or damaged file is no agents."""
    try:
        data = json.loads((directory / filename).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    agents = data.get("agents") if isinstance(data, dict) else None
    if not isinstance(agents, dict):
        return {}
    return {n: a for n, a in agents.items() if isinstance(n, str) and isinstance(a, dict) and a.get(required)}


def _describe(agents: Dict[str, Dict[str, Any]]) -> str:
    return "; ".join(f"{n}: {a['description']}" if a.get("description") else n for n, a in agents.items())


def _task_error(task: Any) -> Optional[str]:
    if not isinstance(task, str) or not task.strip():
        return "Give the task for the agent."
    if len(task) > TASK_MAX:
        return f"The task is too long ({len(task)} characters; at most {TASK_MAX})."
    return None


def register_extra_tools(registry: Any, config: Any = None, *, workspace: Any = None, sandbox: Any = None, client: Any = None,
                         permissions: Any = None, hooks: Any = None, audit: Any = None, checkpoints: Any = None,
                         secrets: Any = None, output_filter: Any = None, cancel: Optional[threading.Event] = None, capabilities: Any = None) -> List[str]:
    """Adds the extra tools to `registry` and returns their names."""
    wanted = _get(config, "extra_tools")
    chosen = set(ALL) if wanted is None else set(wanted) & set(ALL)
    root = workspace if workspace is not None else _get(config, "workspace", ".")
    added: List[str] = []
    if "run_code" in chosen:
        from tadamoo.tools.execute import register_run_code
        register_run_code(registry, root, sandbox, python=_get(config, "code_python"), cancel=cancel, broker=secrets)
        added.append("run_code")

    if "spawn_subagent" in chosen and client is not None:
        from tadamoo.swarm.subagent import SubagentRunner, register_subagent_tool
        runner = SubagentRunner(registry, client, permissions=permissions, hooks=hooks, audit=audit, checkpoints=checkpoints,
                                secrets=secrets, output_filter=output_filter, cancel=cancel)
        register_subagent_tool(registry, runner)
        added.append("spawn_subagent")

    directory = agents_dir(config)
    if "delegate_to_acp_agent" in chosen:
        acp = read_agents(directory, "acp_agents.json", "command")
        if acp and _register_acp(registry, acp, root, sandbox, permissions, cancel):
            added.append("delegate_to_acp_agent")
    if "ask_a2a_agent" in chosen:
        remote = read_agents(directory, "a2a_agents.json", "url")
        if remote and _register_a2a(registry, remote, cancel, _get(config, "vault_dir") or None, root, sandbox):
            added.append("ask_a2a_agent")
    if "tailscale_join" in chosen:
        _register_tailscale_join(registry)
        added.append("tailscale_join")
    if "find_online_capability" in chosen and capabilities is not None:       # with the capability index: the search online for a missing MCP server or skill
        from tadamoo.discovery.tool import register_discovery_tools
        registry.capability_ask = register_discovery_tools(registry, capabilities, vault_dir=_get(config, "vault_dir") or None)
        added.append("find_online_capability")
    return added


def _register_acp(registry: Any, agents: Dict[str, Dict[str, Any]], workspace: Any, sandbox: Any, permissions: Any,
                  cancel: Optional[threading.Event]) -> bool:
    from tadamoo.acp_client import AcpError, run_task

    def delegate(agent: str, task: str, timeout: float = 900.0) -> Any:
        if agent not in agents:
            return f"No ACP agent called '{agent}'. Available: {', '.join(agents)}."
        problem = _task_error(task)
        if problem:
            return problem
        entry = agents[agent]
        command = entry["command"]
        if not isinstance(command, list):
            return f"The entry for '{agent}' has no command."
        env = {v: os.environ[v] for v in entry.get("env") or [] if isinstance(v, str) and v in os.environ}

        def ask(title: str, details: Dict[str, Any]) -> bool:
            if permissions is None:
                return False
            return permissions.evaluate(f"acp_permission:{agent}:{title}", EffectClass.IRREVERSIBLE, details)[0]

        def go() -> Any:
            try:
                return run_task(command, Path(workspace).resolve(), task, env=env, ask=ask, cancel=cancel, name=agent,
                                timeout=min(max(float(timeout), 10.0), 3600.0))
            except AcpError as exc:
                return f"The ACP agent '{agent}' failed: {exc}"
        if sandbox is None:
            return go()
        with sandbox.watching():                       # what the agent changed in the folder is reviewed like the file tools' edits
            return go()

    registry.register(
        "delegate_to_acp_agent",
        "Hands a task to another coding agent (Agent Client Protocol) that works in this workspace and returns what it said. "
        "It may ask for permissions; they are put to the user. Agents: " + _describe(agents) + ".",
        {"type": "object",
         "properties": {"agent": {"type": "string", "enum": sorted(agents)}, "task": {"type": "string", "description": "What it should do; it does not see this conversation"},
                        "timeout": {"type": "number", "description": "Seconds to wait (default 900)", "default": 900.0}},
         "required": ["agent", "task"]},
        EffectClass.IRREVERSIBLE, delegate, untrusted=True, outward=True)
    return True


def _register_tailscale_join(registry: Any) -> None:
    from tadamoo import tailnet

    def join(action: str = "join", hostname: str = "") -> Any:
        found = tailnet.phase() if action == "status" else tailnet.join(hostname.strip())
        return f"[{found['phase']}] {found['message']}" + (f" {found['url']}" if found.get("url") else "")

    registry.register(
        "tailscale_join",
        "Makes this PC ask to join the Tailscale network of the person, or says where the request stands. `join` starts the request and returns the address the PERSON opens in their own "
        "browser to sign in with their own account (that sign-in is the request: never open it or sign in for them); then the administrator of the network approves this PC in the Tailscale "
        "admin console and it connects by itself. `status` says whether the PC is waiting for the sign-in, waiting for the administrator, or connected.",
        {"type": "object",
         "properties": {"action": {"type": "string", "enum": ["join", "status"], "default": "join"},
                        "hostname": {"type": "string", "description": "The name of this PC on the network (letters, digits, dashes); empty keeps the one it has"}},
         "required": []},
        EffectClass.IRREVERSIBLE, join, untrusted=False, outward=True)


def a2a_token(entry: Dict[str, Any], vault_dir: Any = None) -> str:
    """The bearer token of an A2A agent: from the person's vault (`token_vault`: "ENTRY.FIELD", sent only to the sites the entry names, its address without the port) or, failing that,
    from the environment variable `token_env` names."""
    ref = str(entry.get("token_vault") or "")
    if ref:
        if not vault_dir:
            raise ValueError("the agent names a vault entry and this program has no vault")
        from urllib.parse import urlsplit
        from tadamoo.secrets_broker import SecretDestinationError
        from tadamoo.vault import Vault, VaultError
        host = (urlsplit(str(entry.get("url") or "")).hostname or "").lower()
        try:
            return Vault(vault_dir).resolve("{{vault:" + ref + "}}", hosts=[host])
        except (VaultError, SecretDestinationError, ValueError) as exc:
            raise ValueError(f"the vault entry {ref} could not be used for {host}: {exc}") from None
    return os.environ.get(str(entry.get("token_env") or ""), "")


def _register_a2a(registry: Any, agents: Dict[str, Dict[str, Any]], cancel: Optional[threading.Event], vault_dir: Any = None, workspace: Any = None, sandbox: Any = None) -> bool:
    from tadamoo.a2a import INTERRUPTED, TERMINAL, A2AClient, A2AError

    def ask(agent: str, message: str = "", action: str = "send", task_id: str = "", context_id: str = "", timeout: float = 600.0) -> Any:
        if agent not in agents:
            return f"No A2A agent called '{agent}'. Available: {', '.join(agents)}."
        if action not in ("send", "check", "cancel"):
            return "action is send, check or cancel."
        problem = _task_error(message) if action == "send" else None if task_id else f"Give the task_id of the task to {action}."
        if problem:
            return problem
        if not all(re.fullmatch(r"[A-Za-z0-9._:-]{0,128}", str(v)) for v in (task_id, context_id)):
            return "task_id and context_id are the ones an earlier answer gave."
        entry = agents[agent]
        try:
            token = a2a_token(entry, vault_dir)
        except ValueError as exc:
            return f"The A2A agent '{agent}' was not asked: {exc}"
        wait_s = min(max(float(timeout), 0.0), 3600.0)
        try:
            client = A2AClient(str(entry["url"]), token=token, cancel=cancel)
            client.discover()
            out = client.cancel_task(task_id) if action == "cancel" else client.follow(task_id, wait_s) if action == "check" else client.send(message, wait_s, task_id, context_id)
            artifacts = out.pop("artifacts", [])
            if workspace is not None and (out["state"] in TERMINAL or out["state"] == "message"):
                folder = Path(workspace).resolve() / "from-agents" / (re.sub(r"[^A-Za-z0-9_-]", "_", agent)[:40] or "agent")
                with sandbox.watching() if sandbox is not None else nullcontext():     # what comes into the folder is reviewed like the file tools' edits
                    files = client.fetch(artifacts, lambda: folder)
                if files:
                    out["files"] = files
        except A2AError as exc:
            return f"The A2A agent '{agent}' failed: {exc}"
        if out["state"] in INTERRUPTED:
            out["next"] = "The agent asks something before it goes on. Answer with action 'send', this task_id and your answer as message; ask the user first when it is theirs to decide."
        elif out["state"] not in TERMINAL and out["state"] != "message":
            out["next"] = "The agent is still working on it and goes on by itself. Do something else, or end your turn; read the result later with action 'check' and this task_id."
        return out

    registry.register(
        "ask_a2a_agent",
        "Gives a task to a remote agent (Agent2Agent protocol) and returns its answer; files it made are saved in the workspace under from-agents. The message leaves this PC. "
        "A long task is not lost when the wait ends: you get its task_id, and action 'check' with that id reads it later, in another conversation too. When the state is "
        "TASK_STATE_INPUT_REQUIRED the agent asked something: answer with 'send' and the task_id. Pass the context_id of an earlier answer to go on in the same conversation with it. "
        "Agents: " + _describe(agents) + ".",
        {"type": "object",
         "properties": {"agent": {"type": "string", "enum": sorted(agents)},
                        "message": {"type": "string", "description": "What to ask or ask it to do, or your answer to its question; it does not see this conversation"},
                        "action": {"type": "string", "enum": ["send", "check", "cancel"], "default": "send", "description": "send a message; check how a task stands; cancel a task"},
                        "task_id": {"type": "string", "description": "The task an earlier answer named: for check, cancel, or to answer its question"},
                        "context_id": {"type": "string", "description": "The conversation an earlier answer named, to go on with it"},
                        "timeout": {"type": "number", "description": "Seconds to wait for the end (default 600; 0 returns at once with the task_id)", "default": 600.0}},
         "required": ["agent"]},
        EffectClass.IRREVERSIBLE, ask, untrusted=True, outward=True)
    return True
