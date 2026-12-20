"""The connectors tools: the agent sees, compares, installs, removes and turns on or off the connectors of TaDaMoo (skills, MCP servers, MCP apps
and plugins: the Connectors tab), through the server's own routes, so the tab and the agent act on one inventory.

A capability that a connector gives is better taken from the connector than written into TaDaMoo's code: it is updated by changing the
connector when the outside program changes, and nothing of TaDaMoo is touched. So these tools come before `self_report_limit`: the model looks
among what is installed, then among what the providers list, then online (`find_online_capability`), reads what the candidates do, puts the
comparison to the person, and installs what they choose. Installing, removing and switching change the person's setup: they are asked for like
any other change, by the permission level of the conversation."""
from __future__ import annotations

import urllib.parse
from typing import Any, Dict, List, Optional

from ._http import ServiceError, request_json
from tadamoo import control_secret
from tadamoo.tools.registry import EffectClass

LISTED_MAX = 25
TEXT = 220
STATES = ("not_installed", "error", "needs_config", "disabled", "inactive", "active")
KINDS = ("skill", "personal_skill", "mcp_server", "mcp_app", "plugin")


class ConnectorsClient:
    def __init__(self, endpoint: str, api_key: Optional[str] = None, timeout: float = 60.0) -> None:
        self.endpoint, self.api_key, self.timeout = endpoint.rstrip("/"), api_key, timeout

    def call(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Any:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        headers.update(control_secret.header_for(self.endpoint))
        return request_json(method, self.endpoint + path, payload, headers, self.timeout)


def _line(item: Dict[str, Any]) -> str:
    said = " ".join(str(item.get("description") or "").split())
    extra = [str(item.get("state") or "")] + (["update available"] if item.get("update_available") else []) + ([f"v{item['version']}"] if item.get("version") else [])
    return f"{item.get('id')} [{item.get('kind')}; {', '.join(x for x in extra if x)}] {item.get('name')}: {said[:TEXT]}" + (f" (from {item['source']})" if item.get("source") else "")


def register_connector_tools(registry: Any, client: ConnectorsClient) -> None:
    def failed(exc: Exception) -> str:
        return f"The connectors could not be reached or refused: {str(exc)[:300]}"

    def connectors_list(query: str = "", kind: str = "", state: str = "", installed: str = "installed") -> str:
        if kind and kind not in KINDS:
            return "kind: one of " + ", ".join(KINDS)
        if state and state not in STATES:
            return "state: one of " + ", ".join(STATES)
        try:
            data = client.call("GET", "/api/connectors?" + urllib.parse.urlencode({k: v for k, v in (("q", query), ("kind", kind), ("state", state)) if v}))
        except (ServiceError, OSError) as exc:
            return failed(exc)
        rows: List[Dict[str, Any]] = (data.get("available") if installed == "available" else data.get("installed") if installed != "both" else
                                      (data.get("installed") or []) + (data.get("available") or [])) or []
        if not rows:
            return ("Nothing matches among " + ("what the providers list" if installed == "available" else "what is installed") + ". "
                    + ("Look among what the providers list with installed='available', or online with find_online_capability." if installed != "available" else
                       "Look online with find_online_capability."))
        more = f"\n... and {len(rows) - LISTED_MAX} more: narrow the search with `query`." if len(rows) > LISTED_MAX else ""
        return "\n".join(_line(r) for r in rows[:LISTED_MAX]) + more

    def connector_info(id: str) -> str:
        try:
            it = client.call("GET", "/api/connectors/item?" + urllib.parse.urlencode({"id": id}))
        except (ServiceError, OSError) as exc:
            return failed(exc)
        lines = [_line(it)]
        if it.get("why"):
            lines.append("Not active because: " + str(it["why"]))
        if it.get("keywords"):
            lines.append("Keywords: " + ", ".join(it["keywords"][:20]))
        if it.get("tree"):
            lines.append("It holds:")
            lines += ["  " + _line(child) for child in it["tree"][:LISTED_MAX]]
        if it.get("uses"):
            lines.append("It needs: " + ", ".join(it["uses"]))
        if it.get("used_by"):
            lines.append("Used by: " + ", ".join(it["used_by"]))
        for alert in it.get("alerts") or []:
            lines.append("Warning: " + ", ".join(f"{k}={v}" for k, v in alert.items()))
        removal = it.get("removal") or {}
        if it.get("installed") and removal.get("removed"):
            lines.append("Removing it would remove: " + ", ".join(removal["removed"]) + (" and keep: " + ", ".join(removal["kept"]) if removal.get("kept") else ""))
        return "\n".join(lines)

    def connector_install(id: str) -> str:
        try:
            done = client.call("POST", "/api/connectors/install", {"id": id})
        except (ServiceError, OSError) as exc:
            return failed(exc)
        record = (done or {}).get("installed") or {}
        return (f"Installed {record.get('name') or id}. It is usable in conversations started from now on (find_capability, load_capability, call_capability); "
                "say so to the person, and what it needs to be configured if connector_info says so.")

    def connector_uninstall(id: str) -> str:
        try:
            client.call("POST", "/api/connectors/uninstall", {"id": id})
        except (ServiceError, OSError) as exc:
            return failed(exc)
        return f"Removed {id}: its folder and its record are gone."

    def connector_enable(id: str, on: bool = True) -> str:
        try:
            overview = client.call("GET", "/api/capabilities")
            ids = {e.get("id") for e in overview.get("entries") or []}
            if id not in ids:
                return f"'{id}' is not an entry that is switched from here (it is not installed, or it is a personal skill or a plugin): the person switches it in the Connectors tab."
            off = set((overview.get("settings") or {}).get("off") or [])
            off.discard(id) if on else off.add(id)
            client.call("POST", "/api/capabilities/settings", {"off": sorted(off)})
        except (ServiceError, OSError) as exc:
            return failed(exc)
        return f"{id} is now {'on' if on else 'off'}; conversations started from now on see the change."

    def connector_updates() -> str:
        try:
            data = client.call("POST", "/api/connectors/updates", {})
        except (ServiceError, OSError) as exc:
            return failed(exc)
        newer = [r for r in (data.get("updates") or []) if isinstance(r, dict)]
        silent = [str(e.get("id") or "") for e in (data.get("errors") or []) if isinstance(e, dict)]
        tail = ("\nDid not answer: " + ", ".join(silent[:10])) if silent else ""
        if not newer:
            return "No installed connector has a newer version at its source." + tail
        return "\n".join(f"{r.get('id')} ({r.get('name') or ''}): {r.get('from')} -> {r.get('to')}" for r in newer[:LISTED_MAX]) + tail

    text = {"type": "string"}
    obj = lambda props, req: {"type": "object", "properties": props, "required": req}      # noqa: E731
    registry.register("connectors_list", "Lists the connectors of TaDaMoo: skills, MCP servers, MCP apps and plugins, with their state. installed='installed' (default) is what is on this PC; "
                      "'available' is what the providers set in the Connectors tab offer to install; 'both' is the two. Use it to see what there is before you say a capability is missing, "
                      "and to find what the person asks to install, remove or switch.",
                      obj({"query": {"type": "string", "description": "Words to look for in names and descriptions"}, "kind": {"type": "string", "enum": ["", *KINDS]},
                           "state": {"type": "string", "enum": ["", *STATES]}, "installed": {"type": "string", "enum": ["installed", "available", "both"]}}, []),
                      EffectClass.PURE, connectors_list, untrusted=True)
    registry.register("connector_info", "What one connector is (by the id connectors_list gives): what it does, where it comes from, its state and why, what it holds and needs, "
                      "and what removing it would take away. Read it for each candidate before you compare them for the person; read their pages with browse_url for the rest.",
                      obj({"id": text}, ["id"]), EffectClass.PURE, connector_info, untrusted=True)
    registry.register("connector_install", "Installs a connector a provider lists (an id from connectors_list with installed='available'). Do it when the person chose that one, after "
                      "you told them what it does and what the others do. For something no provider lists, use find_online_capability.",
                      obj({"id": text}, ["id"]), EffectClass.IRREVERSIBLE, connector_install, outward=True)
    registry.register("connector_uninstall", "Removes a connector TaDaMoo installed (by id). Say first what else goes with it (connector_info). One that was not installed from here is left alone.",
                      obj({"id": text}, ["id"]), EffectClass.IRREVERSIBLE, connector_uninstall)
    registry.register("connector_enable", "Turns an installed connector on or off without removing it (by id).",
                      obj({"id": text, "on": {"type": "boolean", "description": "true to turn it on, false to turn it off"}}, ["id", "on"]), EffectClass.REVERSIBLE, connector_enable)
    registry.register("connector_updates", "Says which installed connectors have a newer version at their source.", obj({}, []), EffectClass.PURE, connector_updates, untrusted=True, outward=True)


PROMPT_LINE = ("- Connectors come before code. When something the person asks needs a capability you do not have, look for a connector first (a skill, an MCP server, a plugin): "
               "`connectors_list` for what is installed, then with installed='available' for what the providers offer, then `find_online_capability`. Read what the candidates do "
               "(`connector_info`, their pages with `browse_url`), tell the person how they compare (what each does, who makes it, how alive it is, what it asks for) and install "
               "the one they choose. A connector is kept up to date by changing the connector, without touching TaDaMoo. Report a limit of TaDaMoo itself (`self_report_limit`) "
               "only when no connector fits, or when the need is inside TaDaMoo (its own pages, data or settings).")
