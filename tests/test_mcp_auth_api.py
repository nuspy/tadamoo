"""Settings signs in to a remote MCP server that is on and the browser's answer comes back to the server."""
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tadamoo.llm.credentials import FileCredentials
from tadamoo.mcp_oauth import OAuthStore
from serve import handler
from serve.capabilities_api import CapabilityApi
from serve.mcp_auth_api import McpAuthApi
from test_e2e_mock_server import answer, start_server  # noqa: F401  (fixture)
from test_mcp_oauth import World


def call(base, method, path, body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if r.headers.get("Content-Type", "").startswith("application/json") else raw.decode()), r.headers
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, (json.loads(raw) if e.headers.get("Content-Type", "").startswith("application/json") else raw.decode()), e.headers


@pytest.fixture
def world():
    w = World()
    yield w
    w.close()


@pytest.fixture
def setup(tmp_path, monkeypatch, world, start_server):  # noqa: F811
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / ".mcp.json").write_text(json.dumps({"mcpServers": {"remote": {"url": world.url + "?key=SECRETQUERY"}}}), encoding="utf-8")
    (tmp_path / "home").mkdir()
    caps = CapabilityApi(tmp_path / "caps", ws, home=tmp_path / "home", appdata=tmp_path / "appdata")
    base = start_server([answer("x")])
    port = int(base.rsplit(":", 1)[1])
    api = McpAuthApi(caps, OAuthStore(tmp_path / "oauth.json", FileCredentials(tmp_path / "c.json")), lambda: f"http://127.0.0.1:{port}/api/mcp/auth/callback")
    monkeypatch.setattr(handler, "_MCP_AUTH", api)
    monkeypatch.setattr(handler, "_CAPS", caps)
    return base, caps, api, tmp_path


def test_only_a_remote_server_that_is_not_off_can_be_signed_in_to(setup, world):
    base, caps, api, tmp = setup
    code, body, _ = call(base, "GET", "/api/mcp/auth")
    assert code == 200 and body["servers"] == [{"id": "mcp:remote", "name": "remote", "url": world.url, "state": "approved", "signed_in": False, "own_client": False}]
    assert body["redirect_uri"] == f"{base}/api/mcp/auth/callback"
    assert "SECRETQUERY" not in json.dumps(body)
    caps.settings({"off": ["mcp:remote"]})
    code, body, _ = call(base, "POST", "/api/mcp/auth/start", {"id": "mcp:remote"})
    assert code == 400 and body["error"]["code"] == "turned_off"
    assert call(base, "POST", "/api/mcp/auth/start", {"id": "mcp:nothing"})[0] == 409
    assert world.requests == []                                                           # nothing was contacted


def test_the_whole_sign_in_through_the_server_and_the_browsers_return(setup, world):
    base, caps, api, tmp = setup
    code, body, _ = call(base, "POST", "/api/mcp/auth/start", {"id": "mcp:remote"})
    assert code == 200
    q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(body["authorization_url"]).query).items()}
    assert q["redirect_uri"] == f"{base}/api/mcp/auth/callback" and q["resource"] == world.url
    world.challenge = q["code_challenge"]
    code, page, headers = call(base, "GET", "/api/mcp/auth/callback?" + urllib.parse.urlencode({"code": "good-code", "state": q["state"]}))
    assert code == 200 and "signed in" in page.lower() and headers["Content-Security-Policy"].startswith("default-src 'none'") and headers["Referrer-Policy"] == "no-referrer"
    assert call(base, "GET", "/api/mcp/auth")[1]["servers"][0]["signed_in"] is True
    assert "AT1" not in (tmp / "oauth.json").read_text(encoding="utf-8")
    code, body, _ = call(base, "POST", "/api/mcp/auth/signout", {"id": "mcp:remote"})
    assert code == 200 and body["servers"][0]["signed_in"] is False


def test_the_persons_own_client_is_saved_used_for_the_sign_in_and_removed(setup, world):
    base, caps, api, tmp = setup
    code, body, _ = call(base, "POST", "/api/mcp/auth/client", {"id": "mcp:remote", "client_id": "my-cid", "client_secret": "my-secret"})
    assert code == 200 and body["servers"][0]["own_client"] is True
    assert "my-secret" not in (tmp / "oauth.json").read_text(encoding="utf-8")
    code, body, _ = call(base, "POST", "/api/mcp/auth/start", {"id": "mcp:remote"})
    q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(body["authorization_url"]).query).items()}
    assert q["client_id"] == "my-cid" and world.registered == []
    world.challenge = q["code_challenge"]
    assert call(base, "GET", "/api/mcp/auth/callback?" + urllib.parse.urlencode({"code": "good-code", "state": q["state"]}))[0] == 200
    assert world.last_token_request["client_secret"] == "my-secret"
    assert call(base, "POST", "/api/mcp/auth/client", {"id": "mcp:remote", "client_id": "has space"})[1]["error"]["code"] == "bad_client"
    code, body, _ = call(base, "POST", "/api/mcp/auth/client", {"id": "mcp:remote", "client_id": ""})
    assert code == 200 and body["servers"][0] == {**body["servers"][0], "own_client": False, "signed_in": False}


def test_the_client_can_be_taken_from_an_oauth_entry_of_the_vault(setup, world):
    from tadamoo.vault import Vault
    base, caps, api, tmp = setup
    vault = Vault(tmp / "vault", key=bytes(range(32)))
    vault.put("google-mcp", kind="oauth", label="Google", fields={"client_id": "vault-cid", "client_secret": "vault-secret"})
    vault.put("other", kind="secret", fields={"value": "x" * 12})
    api.vault = lambda: vault
    assert call(base, "GET", "/api/mcp/auth")[1]["oauth_entries"] == [{"id": "google-mcp", "label": "Google"}]
    code, body, _ = call(base, "POST", "/api/mcp/auth/client", {"id": "mcp:remote", "vault_entry": "google-mcp"})
    assert code == 200 and body["servers"][0]["own_client"] is True
    q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(call(base, "POST", "/api/mcp/auth/start", {"id": "mcp:remote"})[1]["authorization_url"]).query).items()}
    assert q["client_id"] == "vault-cid"
    world.challenge = q["code_challenge"]
    call(base, "GET", "/api/mcp/auth/callback?" + urllib.parse.urlencode({"code": "good-code", "state": q["state"]}))
    assert world.last_token_request["client_secret"] == "vault-secret"
    assert call(base, "POST", "/api/mcp/auth/client", {"id": "mcp:remote", "vault_entry": "other"})[1]["error"]["code"] == "vault"


def test_a_return_nobody_asked_for_or_one_that_failed_gets_a_plain_page(setup, world):
    base, caps, api, tmp = setup
    code, page, _ = call(base, "GET", "/api/mcp/auth/callback?code=x&state=nope")
    assert code == 400 and "not started here" in page
    code, body, _ = call(base, "POST", "/api/mcp/auth/start", {"id": "mcp:remote"})
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(body["authorization_url"]).query)["state"][0]
    code, page, _ = call(base, "GET", "/api/mcp/auth/callback?" + urllib.parse.urlencode({"error": "access_denied", "error_description": "<b>no</b>", "state": state}))
    assert code == 400 and "&lt;b&gt;no&lt;/b&gt;" in page and "<b>" not in page                           # the server's words are escaped
    code, page, _ = call(base, "GET", "/api/mcp/auth/callback?" + urllib.parse.urlencode({"code": "good-code", "state": state}))
    assert code == 400                                                                                    # that sign-in was dropped with the error


def test_a_server_that_asks_for_nothing_is_not_signed_in_to(setup, world):
    base, caps, api, tmp = setup
    api.http = lambda method, url, headers, data, timeout: (200 if method == "POST" else 404, {}, b"{}")      # it answers, and names no place to sign in
    code, body, _ = call(base, "POST", "/api/mcp/auth/start", {"id": "mcp:remote"})
    assert code == 200 and body == {"signed_in": False, "needs_sign_in": False}


def test_a_server_that_answers_first_but_says_where_to_sign_in_starts_the_sign_in(setup, world):
    base, caps, api, tmp = setup
    world.tokens = {"": "x"}                                                                              # as Google's servers: the first contact needs nothing, the tools do
    code, body, _ = call(base, "POST", "/api/mcp/auth/start", {"id": "mcp:remote"})
    assert code == 200 and "code_challenge" in body["authorization_url"]


def test_one_consent_signs_in_to_the_other_servers_of_the_same_service(setup, world):
    base, caps, api, tmp = setup
    other = "https://other.example/mcp"
    began = api.start("mcp:remote", scope="mail files", share=[other], ask={"access_type": "offline", "client_id": "never"})
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(began["authorization_url"]).query)
    assert query["scope"] == ["mail files"] and query["access_type"] == ["offline"] and query["client_id"] != ["never"]
    world.challenge = query["code_challenge"][0]
    ok, said = api.callback({"code": "good-code", "state": query["state"][0]})
    assert ok, said
    assert api._oauth(world.url).access_token() == api._oauth(other).access_token() != None                # noqa: E711


def test_a_page_of_another_site_is_refused_and_the_content_type_is_not_looked_at(setup):
    base, caps, api, tmp = setup
    code, body, _ = call(base, "POST", "/api/mcp/auth/start", {"id": "mcp:remote"}, {"Origin": "http://evil.example"})
    assert code == 403
    req = urllib.request.Request(base + "/api/mcp/auth/start", data=b"id=mcp:remote", method="POST", headers={"Content-Type": "text/plain"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=10)
    assert e.value.code == 400
