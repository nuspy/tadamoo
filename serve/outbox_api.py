"""L'outbox: messaggi che TaDaMoo lascia per Buddy, che li legge con polling in uscita.

  POST /api/outbox       {"from": ..., "text": ...} -> deposita un messaggio (da questa PC o con una chiave valida)
  GET  /api/outbox       i messaggi non ancora confermati (Authorization: Bearer, una chiave dei client A2A)
  POST /api/outbox/ack   {"id": "..."} -> marca un messaggio come letto (Bearer)

I messaggi stanno in `outbox.json` nella cartella dati di TaDaMoo e sopravvivono a un riavvio del server.
Ogni messaggio: id univoco, from, text, timestamp (ISO 8601), done.
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from serve import a2a_server, netaddr, settings, userdata

OUTBOX_FILE = "outbox.json"
TEXT_MAX = 20_000
SENDER_MAX = 60
_lock = threading.Lock()


def _path() -> Path:
    return userdata.path(OUTBOX_FILE)


def _read() -> List[Dict[str, Any]]:
    """The messages. A file that cannot be read as a list is not lost: it is kept aside (userdata.set_aside_damaged) and the box starts again."""
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except OSError:                                              # not there, or held for a moment by a writer: nothing is moved
        return []
    except ValueError:
        userdata.set_aside_damaged(_path())
        return []
    if not isinstance(data, list):
        userdata.set_aside_damaged(_path())
        return []
    return [m for m in data if isinstance(m, dict)]


def _write(messages: List[Dict[str, Any]]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(messages, ensure_ascii=False, indent=1), encoding="utf-8")
    userdata.replace_file(tmp, path)


def deposit(sender: str, text: str) -> Dict[str, Any]:
    """Un messaggio nuovo, non ancora letto."""
    message = {
        "id": uuid.uuid4().hex,
        "from": (sender or "TaDaMoo").strip()[:SENDER_MAX] or "TaDaMoo",
        "text": text[:TEXT_MAX],
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "done": False,
    }
    with _lock:
        messages = _read()
        messages.append(message)
        _write(messages)
    return message


def pending() -> List[Dict[str, Any]]:
    """I messaggi non ancora confermati, in ordine di arrivo."""
    return [m for m in _read() if not m.get("done")]


def count() -> int:
    """Quanti messaggi non ancora confermati: per un polling senza contenuto."""
    return sum(1 for m in _read() if not m.get("done"))


def ack(message_id: str) -> bool:
    """Marca un messaggio come letto; False quando non c'è."""
    with _lock:
        messages = _read()
        for m in messages:
            if m.get("id") == message_id:
                m["done"] = True
                _write(messages)
                return True
    return False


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


def post(handler, path: str, read_body) -> None:
    """POST /api/outbox (a deposit, from this PC or with a key) and POST /api/outbox/ack (a key)."""
    if getattr(handler, "engine_listener", False):
        return _error(handler, 404, "not found", "NOT_FOUND")
    if path == "/api/outbox/ack":
        if _key_client(handler) is None:
            return _error(handler, 401, "a key is needed (Authorization: Bearer)", "UNAUTHENTICATED")
        try:
            req = json.loads(read_body(1 << 16) or b"{}")
        except Exception as e:                                          # noqa: BLE001 - a body that cannot be read or parsed
            return _error(handler, getattr(e, "status", 400), str(e) if hasattr(e, "status") else "the body is not JSON")
        if not isinstance(req, dict) or not isinstance(req.get("id"), str) or not req["id"].strip():
            return _error(handler, 400, 'send {"id": "..."}')
        if not ack(req["id"].strip()):
            return _error(handler, 404, "no such message", "NOT_FOUND")
        return handler._json(200, {"acked": True})
    if path == "/api/outbox":
        if not (_local(handler) or _key_client(handler) is not None):
            return _error(handler, 403, "a message is deposited from the PC the server runs on, or with a key", "PERMISSION_DENIED")
        try:
            req = json.loads(read_body(1 << 16) or b"{}")
        except Exception as e:                                          # noqa: BLE001
            return _error(handler, getattr(e, "status", 400), str(e) if hasattr(e, "status") else "the body is not JSON")
        if not isinstance(req, dict) or not isinstance(req.get("text"), str) or not req["text"].strip():
            return _error(handler, 400, 'send {"from": ..., "text": ...}')
        return handler._json(201, {"message": deposit(str(req.get("from") or ""), req["text"])})
    _error(handler, 404, "not found", "NOT_FOUND")


def get(handler) -> None:
    """GET /api/outbox: the messages not yet confirmed."""
    if getattr(handler, "engine_listener", False):
        return _error(handler, 404, "not found", "NOT_FOUND")
    if _key_client(handler) is None:
        return _error(handler, 401, "a key is needed (Authorization: Bearer)", "UNAUTHENTICATED")
    return handler._json(200, {"messages": pending()})


def count_get(handler) -> None:
    """GET /api/outbox/count: solo il numero di messaggi non confermati, per un hook di polling senza credenziali."""
    if getattr(handler, "engine_listener", False):
        return _error(handler, 404, "not found", "NOT_FOUND")
    return handler._json(200, {"pending": count()})
