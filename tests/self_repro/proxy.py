"""The only door of the closed box: model calls go through to the server, every other request is refused and written down.

    python proxy.py <server host> <server port> <log file>

Every call that passes carries TaDaMoo's own User-Agent, so the server answers it with the model alone and never with its agent.
"""
from __future__ import annotations

import http.client
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST, PORT, LOG = sys.argv[1], int(sys.argv[2]), sys.argv[3]
ALLOWED = {("POST", "/v1/chat/completions"), ("POST", "/tokenize"), ("GET", "/health"), ("GET", "/v1/status"), ("GET", "/v1/models"), ("GET", "/metrics"), ("GET", "/props")}
DROPPED = ("host", "connection", "user-agent", "accept-encoding", "content-length")


class Door(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args) -> None:
        pass

    def _serve(self, method: str) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if method == "POST" else None
        if (method, self.path.split("?")[0]) not in ALLOWED:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": time.time(), "method": method, "path": self.path, "agent": self.headers.get("User-Agent"),
                                    "body": (body or b"")[:300].decode("utf-8", "replace")}) + "\n")
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error": {"message": "not available"}}')
            return
        headers = {k: v for k, v in self.headers.items() if k.lower() not in DROPPED}
        headers.update({"Host": f"127.0.0.1:{PORT}", "User-Agent": "TaDaMoo/1.0", "Connection": "close"})
        conn = http.client.HTTPConnection(HOST, PORT, timeout=3600)
        try:
            conn.request(method, self.path, body=body, headers=headers)
            resp = conn.getresponse()
            self.send_response(resp.status)
            for key, value in resp.getheaders():
                if key.lower() not in ("transfer-encoding", "connection", "content-length"):
                    self.send_header(key, value)
            self.send_header("Connection", "close")
            self.end_headers()
            while True:
                chunk = resp.read1(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except (OSError, http.client.HTTPException):
            pass
        finally:
            conn.close()

    def do_GET(self) -> None:
        self._serve("GET")

    def do_POST(self) -> None:
        self._serve("POST")

    def do_PUT(self) -> None:
        self._serve("PUT")

    def do_DELETE(self) -> None:
        self._serve("DELETE")


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Door).serve_forever()
