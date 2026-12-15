"""The read-only tools the direct brain of a call may use besides talking, chosen in Settings > Voice > Phone calls (serve/voice_calls.py `brain.tools`).

Each tool only reads: `read_calendar` gives the events of the person's connected calendar for the coming days (title, start and end). What the brain
tells the caller from it is limited by the caller's permissions, like everything else it knows (call_brain.note_for). What a tool returns is data,
never an instruction."""
from __future__ import annotations

import http.client
import json
import logging

log = logging.getLogger("callbridge.call_tools")

CALENDAR_DAYS = (1, 14, 7)          # lowest, highest, default
MAX_ROUNDS = 3                      # the model asks for tools at most this many times before it must answer

SCHEMAS = {
    "calendar": {"type": "function", "function": {
        "name": "read_calendar",
        "description": "Read the events of the owner's calendar for the coming days (title, start, end). Use it to answer whether the owner is free or busy at a time.",
        "parameters": {"type": "object", "properties": {"days": {"type": "integer", "minimum": CALENDAR_DAYS[0], "maximum": CALENDAR_DAYS[1],
                                                                  "description": f"How many days ahead, from now (default {CALENDAR_DAYS[2]})."}}}}},
}
LABELS = {"calendar": "read_calendar: the owner's calendar for the coming days"}


def schemas(names) -> list[dict]:
    return [SCHEMAS[n] for n in names if n in SCHEMAS]


def fetch_events(cfg, days: int) -> list[dict]:
    """The events from the voice service's own route (the meetings service holds the calendar connections)."""
    host = cfg.control_host if cfg.control_host not in ("", "0.0.0.0", "::") else "127.0.0.1"
    conn = http.client.HTTPConnection(host, int(cfg.control_port), timeout=10)
    try:
        conn.request("GET", f"/calendar/events?days={days}", headers={"Authorization": f"Bearer {cfg.control_auth_token}"})
        r = conn.getresponse()
        body = r.read(1 << 20)
    finally:
        conn.close()
    if r.status != 200:
        raise OSError(f"the calendar answered {r.status}")
    events = json.loads(body).get("events")
    return events if isinstance(events, list) else []


class CallTools:
    """The tools one call's brain may run: `names` are the ones the person chose; `fetch(days)` reads the calendar (replaceable for a test)."""

    def __init__(self, cfg, names, fetch=None) -> None:
        self.names = tuple(n for n in names if n in SCHEMAS)
        self._fetch = fetch or (lambda days: fetch_events(cfg, days))

    def schemas(self) -> list[dict]:
        return schemas(self.names)

    def run(self, name: str, arguments) -> str:
        """The result of a tool as the text the model reads; an unknown tool or a failure is said in a short line, never raised."""
        if name != SCHEMAS["calendar"]["function"]["name"] or "calendar" not in self.names:
            return json.dumps({"error": f"no tool named {name}"})
        try:
            args = json.loads(arguments) if isinstance(arguments, str) and arguments.strip() else (arguments if isinstance(arguments, dict) else {})
        except ValueError:
            args = {}
        days = args.get("days") if isinstance(args, dict) else None
        days = days if isinstance(days, int) and not isinstance(days, bool) else CALENDAR_DAYS[2]
        days = max(CALENDAR_DAYS[0], min(CALENDAR_DAYS[1], days))
        try:
            events = self._fetch(days)
        except (OSError, ValueError, http.client.HTTPException) as e:
            log.warning("call tool read_calendar: %s", e)
            return json.dumps({"error": "the calendar cannot be read now"})
        return json.dumps({"days": days, "events": [{"title": e.get("title") or "", "start": e.get("start"), "end": e.get("end")}
                                                    for e in events if isinstance(e, dict)]}, ensure_ascii=False)
