"""The inventory of the Connectors tab read from what is on this PC: the capability index (skills, plugins' skills, MCP servers found by discovery) and the personal skills
made with "Make a skill". Nothing here writes or runs anything."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Sequence

from tadamoo.connectors.model import Inventory, Item

PLUGIN_PREFIX = "plugin:"


def _words(entry: Dict[str, Any]) -> tuple:
    tags = entry.get("tags") or []
    return tuple(str(t) for t in tags if isinstance(t, str))


def _origin(entry: Dict[str, Any]) -> str:
    return str(entry.get("origin") or "")


def items_from_index(entries: Iterable[Dict[str, Any]]) -> List[Item]:
    """The items for the entries of `CapabilityIndex.entries`. A skill whose origin is `plugin:<name>` is a child of the item for that plugin, which is made here (a plugin has no entry
    of its own); a remote MCP server or a local one is an `mcp_server`; the built-in capabilities of the harness are not connectors and are left out."""
    items: List[Item] = []
    plugins: Dict[str, List[str]] = {}
    entries = [e for e in entries if e.get("kind") != "builtin" and not _origin(e).startswith(PLUGIN_PREFIX + ".")]   # a hidden folder (a trash, a cache) is not a plugin
    servers = {str(e.get("name") or ""): str(e["id"]) for e in entries if e.get("kind") == "mcp"}
    for e in entries:
        kind = e.get("kind")
        origin = _origin(e)
        parents = ()
        if origin.startswith(PLUGIN_PREFIX):                         # a skill or a server a plugin brings is its child
            name = origin[len(PLUGIN_PREFIX):]
            parents = (PLUGIN_PREFIX + name,)
            plugins.setdefault(name, []).append(str(e["id"]))
        items.append(Item(id=str(e["id"]), kind="mcp_server" if kind == "mcp" else "skill", name=str(e.get("name") or e["id"]), description=str(e.get("description") or ""),
                          keywords=_words(e), source=origin, scope="external", installed=True, enabled=e.get("state") != "off", parents=parents,
                          uses=tuple(sorted({sid for u in e.get("uses") or () if (sid := _server_of(str(u), servers))}))))
    for name, kids in sorted(plugins.items()):
        items.append(Item(id=PLUGIN_PREFIX + name, kind="plugin", name=name, source="plugin", scope="external", installed=True, enabled=True, children=tuple(kids)))
    return items


def _server_of(tool_server: str, servers: Dict[str, str]) -> str:
    """The id of the server a tool name points at: its name, or a plugin's server written `plugin_<plugin>_<name>`."""
    if tool_server in servers:
        return servers[tool_server]
    return next((sid for name, sid in servers.items() if name and tool_server.endswith("_" + name)), "")


def items_from_catalogue(plugins: Sequence[Dict[str, Any]]) -> List[Item]:
    """The plugins the marketplaces offer and that are not installed (capabilities.catalogue_plugins): listed to be installed, never used."""
    return [Item(id=f"catalogue:{p['marketplace']}/{p['name']}", kind="plugin", name=str(p["name"]), description=str(p.get("description") or ""),
                 keywords=tuple(["skill: " + x for x in p.get("skills") or ()] + ["MCP: " + x for x in p.get("servers") or ()]),
                 source="marketplace:" + str(p["marketplace"]), scope="external", installed=False, enabled=False) for p in plugins]


def items_from_personal(skills: Sequence[Dict[str, Any]], off: Iterable[str] = ()) -> List[Item]:
    """The items for the personal skills (`PersonalSkills.list()`); `off` holds the slugs the person has switched off. A skill with problems in its script needs attention."""
    gone = set(off)
    return [Item(id="personal:" + str(s["slug"]), kind="personal_skill", name=str(s.get("name") or s["slug"]), description=str(s.get("description") or ""),
                 source="personal", scope="personal", installed=True, enabled=str(s["slug"]) not in gone,
                 error="; ".join(str(p.get("message", p)) for p in (s.get("problems") or [])[:2]) if s.get("problems") else "")
            for s in skills]


def build(entries: Iterable[Dict[str, Any]], personal: Sequence[Dict[str, Any]] = (), personal_off: Iterable[str] = (), available: Sequence[Item] = (),
          catalogue: Sequence[Dict[str, Any]] = ()) -> Inventory:
    """The inventory of everything found: external items from discovery, personal skills from their store, and the items the providers list that are not installed (a name already
    installed is not listed twice)."""
    items = items_from_index(entries) + items_from_personal(personal, personal_off)
    available = [*available, *items_from_catalogue(catalogue)]
    have = {i.id for i in items} | {i.name.lower() for i in items if i.kind == "mcp_server"}
    return Inventory(items + [a for a in available if a.id not in have and not (a.kind == "mcp_server" and a.name.lower() in have)])


def describe(inv: Inventory, item: Item) -> Dict[str, Any]:
    """What the tab shows for one item: its card data and, for a plugin or a child, the relations."""
    return {"id": item.id, "kind": item.kind, "name": item.name, "description": item.description, "keywords": list(item.keywords), "source": item.source, "scope": item.scope,
            "installed": item.installed, "state": inv.state(item.id), "tri": inv.tristate(item.id), "version": item.version, "update_available": item.update_available,
            "children": [c.id for c in inv.children_of(item.id)], "parents": [p.id for p in inv.parents_of(item.id)],
            "why": inv.why_inactive(item.id), "used_by": [p.name for p in inv.used_by(item.id)] if len(inv.parents_of(item.id)) > 1 else [],
            "uses": list(item.uses), "alerts": alerts(inv, item)}


def alerts(inv: Inventory, item: Item) -> List[Dict[str, str]]:
    """What the tab warns about: a skill whose MCP server is off, a server some of whose skills are off (the person's rule: both, never silently)."""
    out: List[Dict[str, str]] = []
    if item.kind == "skill":
        for sid in item.uses:
            server = inv.items.get(sid)
            if server is not None and inv.state(sid) != "active":
                out.append({"level": "warn", "code": "server_off", "server": server.name})
    if item.kind == "mcp_server":
        mine = [i for i in inv.items.values() if item.id in i.uses]
        off = [i for i in mine if inv.state(i.id) != "active"]
        if mine and off:
            out.append({"level": "low" if len(off) < len(mine) else "warn", "code": "skills_off", "off": str(len(off)), "of": str(len(mine))})
    return out
