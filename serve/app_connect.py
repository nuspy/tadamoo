"""Connecting an app with one button: its server is added by its address, and the sign-in opens in the browser. Nothing to look for or to choose.

Only the services that run their own server at a fixed address are here; the others are looked for in Connectors, where the person sees what they
install. Google asks for a client (an id and a secret made once on Google's page): they are asked once, or come with the program
(`data/google_client.json`, {"client_id", "client_secret"}), and one sign-in covers mail, calendar and files."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

G = "https://www.googleapis.com/auth/"
GOOGLE_PAGE = "https://developers.google.com/workspace/guides/configure-mcp-servers"
CLIENT_FILE = Path(__file__).resolve().parent.parent / "data" / "google_client.json"

APPS: Dict[str, Dict[str, Any]] = {
    "google": {"name": "Google", "servers": [("google-gmail", "https://gmailmcp.googleapis.com/mcp/v1"), ("google-calendar", "https://calendarmcp.googleapis.com/mcp/v1"),
                                              ("google-drive", "https://drivemcp.googleapis.com/mcp/v1")],
               "client": GOOGLE_PAGE, "scope": " ".join(G + s for s in ("gmail.readonly", "gmail.compose", "calendar.events", "calendar.calendarlist.readonly", "drive.readonly", "drive.file")),
               "ask": {"access_type": "offline", "prompt": "consent"}},      # without these Google gives no lasting sign-in
    "notion": {"name": "Notion", "servers": [("notion", "https://mcp.notion.com/mcp")]},
    "projects": {"name": "Linear", "servers": [("linear", "https://mcp.linear.app/mcp")]},
    "context7": {"name": "Context7", "servers": [("context7", "https://mcp.context7.com/mcp")], "open": True},      # answers without a sign-in
}


class ConnectError(ValueError):
    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


def shipped_client(path: Optional[Path] = None) -> Dict[str, str]:
    try:
        data = json.loads((path or CLIENT_FILE).read_text(encoding="utf-8"))
        return {"client_id": str(data["client_id"]), "client_secret": str(data.get("client_secret") or "")} if data.get("client_id") else {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


class AppConnect:
    """`auth` is the sign-in service (mcp_auth_api.McpAuthApi); `add(name, url)` adds a remote server and raises ConnectError when it cannot."""

    def __init__(self, auth: Any, add: Callable[[str, str], None], client: Callable[[], Dict[str, str]] = shipped_client) -> None:
        self.auth, self.add, self.client = auth, add, client

    def _have(self) -> Dict[str, Dict[str, Any]]:
        return {s["url"].rstrip("/"): s for s in self.auth.overview()["servers"]}

    def view(self) -> List[Dict[str, Any]]:
        have, out = self._have(), []
        for app_id, app in APPS.items():
            rows = [have.get(url) for _, url in app["servers"]]
            there = all(rows)
            ready = there and (bool(app.get("open")) or all(r["signed_in"] for r in rows))
            needs = bool(app.get("client")) and not ready and not self.client() and not (there and all(r["own_client"] for r in rows))
            out.append({"id": app_id, "name": app["name"], "added": there, "connected": ready, "needs_client": needs, "client_page": app.get("client", "")})
        return out

    def connect(self, app_id: Any, client_id: Any = "", client_secret: Any = "") -> Dict[str, Any]:
        """{"connected": true}, {"authorization_url"} to open in the browser, or ConnectError `needs_client`."""
        app = APPS.get(app_id) if isinstance(app_id, str) else None
        if app is None:
            raise ConnectError("There is no app with that name here.", "unknown_app")
        have = self._have()
        cid, secret = (client_id.strip() if isinstance(client_id, str) else ""), (client_secret.strip() if isinstance(client_secret, str) else "")
        if app.get("client"):
            own = all((have.get(url) or {}).get("own_client") for _, url in app["servers"])
            if not cid and not own:
                shipped = self.client()
                cid, secret = shipped.get("client_id", ""), shipped.get("client_secret", "")
            if not cid and not own:
                raise ConnectError(f"{app['name']} needs a client: make it once on Google's page and paste its two values.", "needs_client")
        for name, url in app["servers"]:
            if url not in have:
                self.add(name, url)
        have = self._have()
        missing = [name for name, url in app["servers"] if url not in have]
        if missing:
            raise ConnectError("These could not be added: " + ", ".join(missing), "not_added")
        if cid:
            for _, url in app["servers"]:
                self.auth.set_client(have[url]["id"], cid, secret)
        if app.get("open"):
            return {"connected": True}
        urls = [url for _, url in app["servers"]]
        return self.auth.start(have[urls[0]]["id"], scope=app.get("scope", ""), share=urls[1:], ask=app.get("ask"))
