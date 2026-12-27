"""Signing in to the remote MCP servers the person approved: Settings starts it, the browser comes back here with the code. For a server whose
authorization server does not register clients by itself, the person first gives the client they created there (id and secret).

Only a remote server the person approved can be signed in to (approving is looking at its address); signing in contacts that address and
the authorization server it names, and only when the person presses the button. The tokens go to the credential store; the harness reads
them from there when it calls the server.
"""
from __future__ import annotations

import html
import json
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from tadamoo.mcp_oauth import Http, McpOAuth, OAuthError, OAuthStore, default_http
from tadamoo.vault import VaultError
from serve.capabilities_api import CapabilityApi


class McpAuthError(ValueError):
    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


class McpAuthApi:
    def __init__(self, capabilities: CapabilityApi, store: OAuthStore, redirect_uri: Callable[[], str], http: Optional[Http] = None,
                 vault: Optional[Callable[[], Any]] = None) -> None:
        self.capabilities, self.store, self.redirect_uri, self.http = capabilities, store, redirect_uri, http or default_http
        self.vault = vault                                                  # the person's vault, where an OAuth client can be picked from
        self._by_state: Dict[str, McpOAuth] = {}
        self._shared: Dict[str, List[str]] = {}                              # state -> the other servers the same consent is for
        self._lock = threading.Lock()

    def _oauth(self, url: str) -> McpOAuth:
        return McpOAuth(url, self.store, self.redirect_uri(), http=self.http)

    def _server(self, entry_id: Any) -> Dict[str, Any]:
        for s in self.capabilities.index.remote_servers():
            if s["id"] == entry_id:
                if s["state"] == "off":
                    raise McpAuthError("This server is turned off: turn it on in Settings, under Capabilities.", "turned_off")
                return s
        raise McpAuthError("That server is not there any more: look again.", "gone")

    def overview(self) -> Dict[str, Any]:
        out = []
        for s in self.capabilities.index.remote_servers():
            try:
                oauth = self._oauth(s["url"])
                signed, own = oauth.signed_in(), oauth.own_client()
            except OAuthError:
                signed = own = False
            out.append({**s, "signed_in": signed, "own_client": own})
        return {"servers": out, "redirect_uri": self.redirect_uri(), "oauth_entries": self._oauth_entries()}

    def _oauth_entries(self) -> List[Dict[str, str]]:
        """The vault entries that hold a client id (names and labels only), for the Client form to offer."""
        if self.vault is None:
            return []
        try:
            return [{"id": e["id"], "label": e["label"]} for e in self.vault().entries() if "client_id" in e["fields"]]
        except VaultError:
            return []

    def set_client(self, entry_id: Any, client_id: Any, client_secret: Any, vault_entry: Any = None) -> Dict[str, Any]:
        """The client the person created at the server's authorization server, typed or taken from a vault entry (its client_id and
        client_secret, copied now); an empty id removes it. The sign-in starts over."""
        server = self._server(entry_id)
        cid = client_id.strip() if isinstance(client_id, str) else ""
        secret = client_secret.strip() if isinstance(client_secret, str) else ""
        if isinstance(vault_entry, str) and vault_entry:
            if self.vault is None:
                raise McpAuthError("There is no vault here.", "no_vault")
            try:
                vault = self.vault()
                cid = vault.reveal(vault_entry, "client_id")
                secret = vault.reveal(vault_entry, "client_secret") if "client_secret" in vault.describe(vault_entry)["fields"] else ""
            except VaultError as e:
                raise McpAuthError(f"The vault entry cannot be used: {e}", "vault") from None
        if len(cid) > 512 or len(secret) > 512 or any(c.isspace() for c in cid + secret):
            raise McpAuthError("A client id and a secret are one word each, 512 characters at most.", "bad_client")
        try:
            self._oauth(server["url"])                                     # the address must be one a sign-in can use
        except OAuthError as e:
            raise McpAuthError(str(e), "oauth") from None
        self.store.set_client(server["url"], cid, secret)
        return self.overview()

    def start(self, entry_id: Any, scope: str = "", share: Optional[List[str]] = None, ask: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """The address to open in the browser, or {"signed_in": true} when the server needs nothing more from the person. A server may answer the
        first contact without a sign-in and ask for it only when a tool is called (Google's do): when it says where to sign in, the sign-in starts."""
        server = self._server(entry_id)
        try:
            oauth = self._oauth(server["url"])
            status, headers, _body = self.http("POST", server["url"], {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
                                               json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                                                   "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "TaDaMoo", "version": "0"}}}).encode("utf-8"), 15.0)
            if status != 401:
                if oauth.signed_in() and not scope:
                    return {"signed_in": True, "needs_sign_in": False}
                try:
                    oauth.discover()
                except OAuthError:
                    return {"signed_in": oauth.signed_in(), "needs_sign_in": False}
            began = oauth.begin(headers.get("www-authenticate", "") if status == 401 else "", scope=scope, ask=ask)
        except OAuthError as e:
            raise McpAuthError(str(e), "oauth") from None
        with self._lock:
            self._by_state[began["state"]] = oauth
            self._shared[began["state"]] = list(share or [])
            while len(self._by_state) > 16:
                self._shared.pop(next(iter(self._by_state)), None)
                self._by_state.pop(next(iter(self._by_state)))
        return {"authorization_url": began["authorization_url"]}

    def callback(self, query: Dict[str, str]) -> Tuple[bool, str]:
        """What the browser brings back: (worked, a sentence for the person)."""
        state = query.get("state", "")
        if query.get("error"):
            with self._lock:
                self._by_state.pop(state, None)
            return False, "The server did not let you in: " + str(query.get("error_description") or query["error"])[:200]
        with self._lock:
            oauth, shared = self._by_state.pop(state, None), self._shared.pop(state, [])
        if oauth is None:
            return False, "That sign-in was not started here, or it took too long. Start it again from Settings."
        try:
            oauth.complete(query.get("code", ""), state)
            for resource in shared:
                oauth.share_with(resource)
        except OAuthError as e:
            return False, str(e)
        return True, "You are signed in. You can close this tab and go back to TaDaMoo."

    def sign_out(self, entry_id: Any) -> Dict[str, Any]:
        server = self._server(entry_id)
        try:
            self._oauth(server["url"]).sign_out()
        except OAuthError as e:
            raise McpAuthError(str(e), "oauth") from None
        return self.overview()


def result_page(ok: bool, message: str) -> bytes:
    title = "Signed in" if ok else "Sign-in did not work"
    return (f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{html.escape(title)}</title><style>body{{font:18px/1.5 system-ui,sans-serif;margin:0;display:grid;place-items:center;min-height:100vh;"
            f"background:#0E1114;color:#E9ECEE}}main{{max-width:34rem;padding:24px}}h1{{font-size:24px}}</style></head><body><main><h1>{html.escape(title)}</h1>"
            f"<p>{html.escape(message)}</p></main></body></html>").encode("utf-8")
