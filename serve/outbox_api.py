"""The Outbox: messages left for an agent that reads them when it wants, by asking (polling). Nothing has to be able to call the reader.

  POST /api/outbox         {"text", "from"?, "to"?, "subject"?, "reply_to"?, "task"?} -> leaves a message (from this PC, or with a key: the sender is then the key's client)
  GET  /api/outbox         what waits for the client of the key (Authorization: Bearer, an A2A client's key); ?after=<seq>, ?limit=<n>
  POST /api/outbox/ack     {"id"} or {"ids": [...]} -> the client has handled them
  GET  /api/outbox/count   only how many wait: for the key's client, or for any client when no key is sent
  GET  /api/outbox/box     the person's page and the agent's tools, on this PC: ?view=all (every message, newest first, ?before=<seq>), ?id=<id>, or what waits for TaDaMoo
  POST /api/outbox/box     {"action": "leave" | "confirm" | "delete", ...}: the same two

The messages are in serve/outbox_store.py. How an agent that does not know the Outbox learns it: serve/outbox_guide.py."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlsplit

from serve import a2a_server, netaddr, settings
from serve.outbox_store import HARNESS, SENDER_MAX, TEXT_MAX, ack, count, delete, deposit, get as message_of, newest, pending  # noqa: F401 - the store's own names

LIMIT_MAX = 200


def _bearer(handler) -> str:
    auth = handler.headers.get("Authorization", "")
    return auth[7:].strip() if auth.lower().startswith("bearer ") else ""


def _key_client(handler) -> Optional[str]:
    """The client whose A2A key the request carries, None when it carries none or a wrong one."""
    key = _bearer(handler)
    if not key:
        return None
    try:
        return a2a_server.KEYS.verify(key)
    except Exception:                                            # noqa: BLE001 - a file that cannot be read means no key
        return None


def _local(handler) -> bool:
    """This PC: the loopback client, and not through the tailnet's proxy (which adds X-Forwarded-Proto/Host)."""
    if not settings.is_loopback(handler.client_address[0]):
        return False
    fwd = netaddr.forwarded(handler.headers, handler.client_address[0])
    return not (fwd.get("proto") or fwd.get("host"))


def _error(handler, status: int, message: str, code: str = "") -> None:
    handler._json(status, {"error": {"code": status, "status": code or ("INVALID_ARGUMENT" if status < 500 else "INTERNAL"), "message": message}})


def names() -> List[str]:
    """Who a message can be for: the clients with a key, and TaDaMoo itself."""
    return [k["name"] for k in a2a_server.KEYS.names()] + [HARNESS]


def recipient(name: Any, tell: bool) -> str:
    """The reader's name as it is kept; empty for everyone. ValueError when there is none by that name (`tell`: and the names there are)."""
    wanted = str(name or "").strip()
    if not wanted:
        return ""
    found = next((n for n in names() if n.lower() == wanted.lower()), None)
    if found is None:
        raise ValueError(f"no agent called {wanted[:60]!r} has a key here" + (": there are " + ", ".join(names()) if tell else ""))
    return found


def _message(req: Dict[str, Any], sender: str, tell: bool) -> Dict[str, Any]:
    if not isinstance(req.get("text"), str) or not req["text"].strip():
        raise ValueError('send {"text": ...}, and if you want "to", "subject", "reply_to", "task"')
    for field in ("subject", "reply_to", "task"):
        if req.get(field) is not None and not isinstance(req[field], str):
            raise ValueError(f"{field} is text")
    if len(req["text"]) > TEXT_MAX:
        raise ValueError(f"the text is longer than {TEXT_MAX} characters")
    return deposit(sender, req["text"], recipient(req.get("to"), tell), req.get("subject") or "", req.get("reply_to") or "", req.get("task") or "")


def _request(handler, read_body) -> Optional[Dict[str, Any]]:
    """The JSON object of the request; None when it was refused (and answered)."""
    try:
        req = json.loads(read_body(1 << 17) or b"{}")
    except Exception as e:                                          # noqa: BLE001 - a body that cannot be read or parsed
        _error(handler, getattr(e, "status", 400), str(e) if hasattr(e, "status") else "the body is not JSON")
        return None
    if not isinstance(req, dict):
        _error(handler, 400, "send a JSON object")
        return None
    return req


def post(handler, path: str, read_body) -> None:
    """POST /api/outbox and POST /api/outbox/ack."""
    if getattr(handler, "engine_listener", False):
        return _error(handler, 404, "not found", "NOT_FOUND")
    client = _key_client(handler)
    if path == "/api/outbox/ack":
        if client is None:
            return _error(handler, 401, "a key is needed (Authorization: Bearer)", "UNAUTHENTICATED")
        req = _request(handler, read_body)
        if req is None:
            return None
        ids = req.get("ids") if "ids" in req else [req.get("id")]
        if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or not i.strip() for i in ids):
            return _error(handler, 400, 'send {"id": "..."} or {"ids": ["...", "..."]}')
        missing = [i for i in ids if not ack(i.strip(), client)]
        if missing:
            return _error(handler, 404, "no such message for you: " + ", ".join(m[:40] for m in missing[:5]), "NOT_FOUND")
        return handler._json(200, {"acked": True})
    if path == "/api/outbox":
        if client is None and not _local(handler):
            return _error(handler, 403, "a message is left from the PC the server runs on, or with a key", "PERMISSION_DENIED")
        req = _request(handler, read_body)
        if req is None:
            return None
        try:
            return handler._json(201, {"message": _message(req, client or str(req.get("from") or ""), client is None)})
        except ValueError as e:
            return _error(handler, 400, str(e))
    _error(handler, 404, "not found", "NOT_FOUND")


def _number(query: Dict[str, List[str]], name: str, default: int) -> int:
    raw = (query.get(name) or [""])[0]
    if not raw:
        return default
    if not raw.isdigit():
        raise ValueError(f"{name} is a whole number")
    return int(raw)


def _query(handler) -> Dict[str, List[str]]:
    return parse_qs(urlsplit(str(getattr(handler, "path", ""))).query)


def get(handler) -> None:
    """GET /api/outbox: what waits for the client of the key. `next` is the `after` of the next read."""
    if getattr(handler, "engine_listener", False):
        return _error(handler, 404, "not found", "NOT_FOUND")
    client = _key_client(handler)
    if client is None:
        return _error(handler, 401, "a key is needed (Authorization: Bearer)", "UNAUTHENTICATED")
    try:
        query = _query(handler)
        after, limit = _number(query, "after", 0), _number(query, "limit", 0)
    except ValueError as e:
        return _error(handler, 400, str(e))
    found = pending(client, after, limit or None)
    return handler._json(200, {"messages": found, "next": found[-1]["seq"] if found else after})


def count_get(handler) -> None:
    """GET /api/outbox/count: only the number, for a polling hook; it needs no key."""
    if getattr(handler, "engine_listener", False):
        return _error(handler, 404, "not found", "NOT_FOUND")
    return handler._json(200, {"pending": count(_key_client(handler))})


# -- the person's page and the agent's tools: the caller is this PC, and already allowed (serve/handler.py) ------------------------

def box(query: Dict[str, List[str]]) -> Dict[str, Any]:
    wanted = (query.get("id") or [""])[0]
    if wanted:
        found = message_of(wanted)
        if found is None:
            raise KeyError(wanted)
        return {"message": found}
    if (query.get("view") or [""])[0] == "all":
        rows = newest(min(_number(query, "limit", 100), LIMIT_MAX) or 100, _number(query, "before", 0))
        return {"messages": rows, "names": names(), "pending": count(), "for_me": count(HARNESS)}
    return {"messages": pending(HARNESS, 0, min(_number(query, "limit", 20), LIMIT_MAX) or 20), "names": names()}


def box_post(req: Any) -> Dict[str, Any]:
    if not isinstance(req, dict) or req.get("action") not in ("leave", "confirm", "delete"):
        raise ValueError('send {"action": "leave", "confirm" or "delete", ...}')
    if req["action"] == "leave":
        return {"message": _message(req, HARNESS, True)}
    if not isinstance(req.get("id"), str) or not (ack(req["id"], HARNESS) if req["action"] == "confirm" else delete(req["id"])):
        raise KeyError(str(req.get("id") or ""))
    return {req["action"]: req["id"]}
