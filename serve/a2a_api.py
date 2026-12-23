"""Settings > Network > Agents (A2A): which networks may talk to TaDaMoo's A2A server and which TaDaMoo's A2A client may call, and the keys of the programs that call.

Routes (the settings page; the writes only from this PC, like the network settings):

  GET  /api/a2a              {"server": policy, "client": policy, "sets": {name: set}, "clients": [{"name", "created", "set"|"inline", "auth"}], "interface", "card", "skills", "you"}
  POST /api/a2a              {"side": "server"|"client", "enabled", "same_machine", "internal", "tailscale", "everyone", "allowed": ["192.168.1.20", "10.0.0.0/24"], and for the server
                             "require_key": true|false, "anonymous": {"set": "<name>"}} -> the same as GET
  POST /api/a2a/keys         {"name", "set": "<name>" | "inline": {set}} -> {"made": {"name", "key"}} and the same as GET: a key for a program, shown now only; the name's earlier key stops working
  POST /api/a2a/keys/auth    {"name", "set" | "inline"}: another authorization for a key, which stays the same key
  POST /api/a2a/keys/delete  {"name"} -> the same as GET
  POST /api/a2a/sets         {"name", "skills": [...], "level": "read_only"|"default"|"auto", "questions": "return"|"decide"}: a set in the list, made or changed for every key that uses it
  POST /api/a2a/sets/delete  {"name"}: a set no key uses

A policy is five things allowed or not, each by itself: this machine, the home or office network, the Tailscale network, any address, and a list of addresses or ranges
(tadamoo/netscope.py). They are kept in `a2a.json` and read on every request, so a change applies at once; with any address allowed, what a caller may do is the key's set.
A set (serve/a2a_server.py) is what a key may do: the capabilities it may name, the level the agent works at and whether a question goes back to the caller. The keys are in
a2a-clients.json as hashes."""
from __future__ import annotations

import json
import os
from typing import Any, Dict

from serve import a2a_server, userdata
from tadamoo import netscope


class A2ASettingsError(ValueError):
    pass


def view(host: str, client_address: str) -> Dict[str, Any]:
    raw = netscope.read_settings()
    base = "http://" + (host if host else "127.0.0.1:7232")
    clients = []
    for row in a2a_server.KEYS.names():
        auth = a2a_server.KEYS.auth(row["name"])
        clients.append({**row, "auth": auth.as_dict() if auth else None})
    return {"server": {**netscope.policy_from(raw, "server").as_dict(), **a2a_server.key_rules()}, "client": netscope.policy_from(raw, "client").as_dict(),
            "sets": a2a_server.sets(), "clients": clients, "interface": base + a2a_server.PREFIX, "card": base + a2a_server.CARD_PATH,
            "skills": list(a2a_server.SKILL_IDS), "levels": list(a2a_server.LEVELS), "questions": list(a2a_server.QUESTIONS),
            "you": {"address": client_address, "scopes": sorted(netscope.scopes_of(client_address))}}


def save(req: Any) -> None:
    allowed_keys = {"side", "enabled", "same_machine", "internal", "tailscale", "everyone", "allowed", "require_key", "anonymous"}
    if not isinstance(req, dict) or not set(req) <= allowed_keys or req.get("side") not in netscope.SIDES:
        raise A2ASettingsError('send {"side": "server" or "client", and what to change}')
    row: Dict[str, Any] = {}
    for key in ("enabled", "same_machine", "internal", "tailscale", "everyone"):
        if key in req:
            if not isinstance(req[key], bool):
                raise A2ASettingsError(f"{key} is true or false")
            row[key] = req[key]
    if ("require_key" in req or "anonymous" in req) and req["side"] != "server":
        raise A2ASettingsError("a key is asked for by the server only")
    if "require_key" in req:
        if not isinstance(req["require_key"], bool):
            raise A2ASettingsError("require_key is true or false")
        row["require_key"] = req["require_key"]
    if "anonymous" in req:
        try:
            row["anonymous"] = a2a_server.clean_auth(req["anonymous"])
        except ValueError as e:
            raise A2ASettingsError(str(e)) from None
    if "allowed" in req:
        if not isinstance(req["allowed"], list):
            raise A2ASettingsError("allowed is a list of addresses or ranges")
        try:
            row["allowed"] = netscope.parse_networks(req["allowed"])
        except ValueError as e:
            raise A2ASettingsError(str(e)) from None
    data = netscope.read_settings()
    current = data.get(req["side"]) if isinstance(data.get(req["side"]), dict) else {}
    data[req["side"]] = {**netscope.policy_from(data, req["side"]).as_dict(), **({k: v for k, v in current.items() if k in ("require_key", "anonymous")}), **current, **row}
    data[req["side"]]["allowed"] = list(data[req["side"]].get("allowed") or [])
    a2a_server.settings_write(data)


def _auth_of(req: Dict[str, Any]) -> Any:
    given = [k for k in ("set", "inline") if k in req]
    return {given[0]: req[given[0]]} if len(given) == 1 else (None if not given else {"both": 1})


def create_key(req: Any) -> Dict[str, str]:
    if not isinstance(req, dict) or not set(req) <= {"name", "set", "inline", "key"} or not isinstance(req.get("name"), str) or ("key" in req and not isinstance(req["key"], str)):
        raise A2ASettingsError('send {"name": "...", "set": "<a set of the list>"} or {"name", "inline": {...}}, and "key" to give the one the person chose')
    try:
        return {"name": req["name"], "key": a2a_server.KEYS.create(req["name"], _auth_of({k: v for k, v in req.items() if k != "key"}), req.get("key"))}
    except ValueError as e:
        raise A2ASettingsError(str(e)) from None


def key_auth(req: Any) -> None:
    if not isinstance(req, dict) or not set(req) <= {"name", "set", "inline"} or not isinstance(req.get("name"), str) or not (set(req) & {"set", "inline"}):
        raise A2ASettingsError('send {"name": "...", "set": "<a set of the list>"} or {"name", "inline": {...}}')
    try:
        a2a_server.KEYS.set_auth(req["name"], _auth_of(req))
    except ValueError as e:
        raise A2ASettingsError(str(e)) from None


def save_set(req: Any) -> None:
    if not isinstance(req, dict) or not set(req) <= {"name", "skills", "level", "questions"} or not isinstance(req.get("name"), str):
        raise A2ASettingsError('send {"name", "skills", "level", "questions"}')
    try:
        a2a_server.save_set(req["name"], {k: v for k, v in req.items() if k != "name"})
    except ValueError as e:
        raise A2ASettingsError(str(e)) from None


def delete_set(req: Any) -> None:
    if not isinstance(req, dict) or set(req) != {"name"} or not isinstance(req["name"], str):
        raise A2ASettingsError('send {"name": "..."}')
    try:
        a2a_server.delete_set(req["name"])
    except ValueError as e:
        raise A2ASettingsError(str(e)) from None


def delete_key(req: Any) -> None:
    if not isinstance(req, dict) or set(req) != {"name"} or not isinstance(req["name"], str):
        raise A2ASettingsError('send {"name": "..."}')
    if not a2a_server.KEYS.revoke(req["name"]):
        raise A2ASettingsError("no such client")
