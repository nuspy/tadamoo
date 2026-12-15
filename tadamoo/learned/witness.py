"""Proof that a task worked, found by code in the result of the call that ended it. What the model wrote at the end never counts.

One check per family of tools. A tool with no check here can be a step on the way but cannot end a trace: no measure means it is not
known, so nothing is learned from it."""
from __future__ import annotations

from typing import Any, Dict, Optional

FILE_TOOLS = frozenset(("write_file", "edit_file", "docx_create", "docx_edit", "xlsx_create", "xlsx_edit", "pptx_create", "pptx_edit", "pdf_edit",
                        "write_output_file", "publish_output_file"))
ENDED = {"phone_close": ("ended", "hung_up"), "phone_hangup": ("ended", "hung_up")}       # the call that ends a phone call, and the states that mean it was held
OK_STATES = frozenset(("ok", "done", "completed", "complete", "success", "succeeded", "sent", "created", "delivered", "ended"))
ID_KEYS = ("id", "call_id", "task_id", "job_id", "message_id", "event_id", "order_id")


def _file(step: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    seen = step.get("file")
    if isinstance(seen, dict) and seen.get("exists") and seen.get("fresh") and int(seen.get("size") or 0) > 0:
        return {"kind": "file", "path": str((step.get("arguments") or {}).get("path") or ""), "size": int(seen["size"])}
    return None


def _ended(step: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    data, states = step.get("json"), ENDED[step["name"]]
    call_id = (step.get("arguments") or {}).get("call_id")
    if isinstance(data, dict) and data.get("status") in states and call_id and str(data.get("transcript") or "").strip():
        return {"kind": "id_state", "id": str(call_id), "state": str(data["status"])}
    return None


def _declared(step: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A tool of an MCP server whose result is structured: an identifier and a final state that means it worked."""
    data = step.get("json")
    if not isinstance(data, dict):
        return None
    ident = next((data[k] for k in ID_KEYS if data.get(k) not in (None, "")), None)
    state = str(data.get("status") or data.get("state") or "").lower()
    if ident is not None and state in OK_STATES:
        return {"kind": "id_state", "id": str(ident), "state": state}
    return None


def _http(step: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    data = step.get("json")
    code = data.get("status_code") if isinstance(data, dict) else None
    if isinstance(code, int) and not isinstance(code, bool) and 200 <= code < 300:
        return {"kind": "http", "status": code}
    return None


def proof(step: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """What proves that this call did what it was for, or None. `step` is a step of a trace (tadamoo/learned/trace.py)."""
    if not step or step.get("status") != "completed" or step.get("decision") != "executed":
        return None
    name = str(step.get("name") or "")
    if name in FILE_TOOLS:
        return _file(step)
    if name in ENDED:
        return _ended(step)
    if step.get("mcp"):
        return _declared(step) or _http(step)
    return None
