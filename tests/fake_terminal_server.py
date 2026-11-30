"""A small stand-in for the TaDaMoo server for the checks of the terminal module (tests/terminal_slash_check.ps1): one conversation that works for a few seconds when it is sent a message,
says what it did as events, tells how it routed a message that came meanwhile, and colours an answer with the real renderer (tadamoo/cli_render.py).

`GET /_log` gives what it was sent, in order."""
from __future__ import annotations

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tadamoo import cli_render                      # noqa: E402

WORK_S = 3.0


class State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.scheduled: list = []                   # (due time, event) not yet happened
        self.happened: list = []                    # the events that did, numbered in the order they happened
        self.sent: list = []
        self.cancelled = 0
        self.busy_until = 0.0
        self.seq = 0
        self.fail_events = 0                        # the next requests for events are answered with a server error
        self.sessions: list = []                    # the rows of the list of conversations, set by /_sessions
        self.histories: dict = {}                   # id -> the messages of a conversation, set by /_history
        self.created: list = []                     # the bodies of the requests that made a conversation
        self.deleted: list = []

    def push(self, event: dict, after: float = 0.0) -> None:
        with self.lock:
            self.scheduled.append((time.monotonic() + after, event))

    def due(self, after: int) -> list:
        now = time.monotonic()
        with self.lock:
            for item in sorted((s for s in self.scheduled if s[0] <= now), key=lambda s: s[0]):
                self.scheduled.remove(item)
                self.seq += 1
                self.happened.append({**item[1], "seq": self.seq})
            return [e for e in self.happened if e["seq"] > after]


STATE = State()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def _json(self, code: int, body) -> None:
        raw = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path == "/_log":
            return self._json(200, {"sent": STATE.sent, "cancelled": STATE.cancelled, "created": STATE.created, "deleted": STATE.deleted})
        if url.path == "/api/agent/sessions":
            return self._json(200, {"sessions": STATE.sessions})
        if url.path.endswith("/history"):
            sid = url.path.split("/")[-2]
            kept = STATE.histories.get(sid) or {}
            return self._json(200, {"messages": kept.get("messages", []), "turns": len(kept.get("messages", [])) // 2, "session": {"id": sid, "title": kept.get("title", "")}})
        if url.path.endswith("/events"):
            after = int((parse_qs(url.query).get("after") or ["0"])[0])
            if STATE.fail_events > 0:
                STATE.fail_events -= 1
                return self._json(503, {"error": {"message": "busy"}})
            return self._json(200, {"events": STATE.due(after), "state": "busy" if time.monotonic() < STATE.busy_until else "idle"})
        if url.path == "/api/agent/commands":
            return self._json(200, {"lang": "it", "commands": [{"name": "help", "alias": [], "args": "", "kind": "help", "text": "Elenca"}], "skills": []})
        self._json(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:
        url = urlsplit(self.path)
        body = self._body()
        if url.path == "/api/agent/sessions":
            STATE.created.append(body)
            return self._json(200, {"session": {"id": "s1", "title": "bold-fox" if body.get("origin") == "terminal" else ""}})
        if url.path == "/_sessions":
            STATE.sessions = body.get("sessions") or []
            return self._json(200, {})
        if url.path == "/_history":
            STATE.histories[body["id"]] = {"messages": body.get("messages") or [], "title": body.get("title", "")}
            return self._json(200, {})
        if url.path.endswith("/delete"):
            STATE.deleted.append(url.path.split("/")[-2])
            return self._json(200, {})
        if url.path == "/api/cli/render":
            return self._json(200, {"ansi": cli_render.render(body.get("text"), body.get("width"), body.get("accent") or cli_render.DEFAULT_ACCENT)})
        if url.path.endswith("/send"):
            first = not STATE.sent
            STATE.sent.append(body.get("text"))
            if first:
                STATE.busy_until = time.monotonic() + WORK_S
                STATE.push({"event": "agent", "data": {"type": "tool_start", "name": "read_file", "arguments": {"path": "a.txt"}}}, 0.4)
                STATE.push({"event": "agent", "data": {"type": "tool_start", "name": "write_file", "arguments": {"path": "b.txt"}}}, 0.8)
                STATE.push({"event": "agent", "data": {"type": "assistant", "content": "# Fatto\n\nHo scritto **b.txt** con:\n\n- una riga\n- due righe\n\n```python\nprint('ciao')\n```"}}, 2.6)
            else:
                STATE.push({"event": "routed", "turn": "t2", "how": "queue", "why": "judge", "position": 1})
                STATE.busy_until += 1.0
            return self._json(200, {"turn": "t%d" % len(STATE.sent)})
        if url.path == "/_again":                   # a new turn from a clean log, whose first requests for events fail `fail_events` times
            STATE.sent = []
            STATE.cancelled = 0
            STATE.fail_events = int(body.get("fail_events") or 0)
            return self._json(200, {})
        if url.path.endswith("/cancel"):
            STATE.cancelled += 1
            STATE.busy_until = 0
            return self._json(200, {})
        self._json(200, {})


def serve(port: int = 0) -> ThreadingHTTPServer:
    global STATE
    STATE = State()
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


if __name__ == "__main__":
    s = serve(int(sys.argv[1]) if len(sys.argv) > 1 else 0)
    print(s.server_address[1], flush=True)
    threading.Event().wait()
