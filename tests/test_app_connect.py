"""The apps connected with one button (serve/app_connect.py)."""
import pytest

from serve.app_connect import APPS, AppConnect, ConnectError, shipped_client


class Auth:
    def __init__(self):
        self.servers, self.clients, self.started = [], [], None

    def overview(self):
        return {"servers": self.servers}

    def set_client(self, entry_id, cid, secret):
        self.clients.append((entry_id, cid, secret))
        next(s for s in self.servers if s["id"] == entry_id)["own_client"] = True

    def start(self, entry_id, scope="", share=None, ask=None):
        self.started = (entry_id, scope, share, ask)
        return {"authorization_url": "https://sign.in"}


def made(client=None):
    auth = Auth()
    add = lambda name, url: auth.servers.append({"id": "mcp:" + name, "url": url, "signed_in": False, "own_client": False})      # noqa: E731
    return AppConnect(auth, add, lambda: client or {}), auth


def test_google_asks_for_its_client_once_and_one_sign_in_covers_the_three():
    apps, auth = made()
    with pytest.raises(ConnectError) as e:
        apps.connect("google")
    assert e.value.code == "needs_client" and auth.servers == []                 # nothing is added before the client is there
    assert apps.connect("google", " id ", "secret") == {"authorization_url": "https://sign.in"}
    assert [c[1:] for c in auth.clients] == [("id", "secret")] * 3
    entry, scope, share, ask = auth.started
    assert entry == "mcp:google-gmail" and len(share) == 2 and "gmail.readonly" in scope and "drive.file" in scope and ask["access_type"] == "offline"
    assert "https://mail.google.com/" not in scope                               # never the permission to delete mail for good
    apps.connect("google")                                                        # again, with the client already there
    assert len(auth.servers) == 3 and len(auth.clients) == 3


def test_a_client_that_comes_with_the_program_makes_google_one_press():
    apps, auth = made({"client_id": "ours", "client_secret": "s"})
    assert next(a for a in apps.view() if a["id"] == "google")["needs_client"] is False
    assert "authorization_url" in apps.connect("google") and auth.clients[0][1] == "ours"


def test_the_others_need_nothing_and_context7_not_even_a_sign_in():
    apps, auth = made()
    assert apps.connect("context7") == {"connected": True} and auth.started is None
    assert "authorization_url" in apps.connect("notion")
    state = {a["id"]: a for a in apps.view()}
    assert state["context7"]["connected"] and state["notion"]["added"] and not state["notion"]["connected"]
    next(s for s in auth.servers if s["id"] == "mcp:notion")["signed_in"] = True
    assert {a["id"]: a for a in apps.view()}["notion"]["connected"]


def test_an_unknown_app_and_one_that_cannot_be_added_say_so():
    apps, auth = made()
    with pytest.raises(ConnectError):
        apps.connect("nothing")
    with pytest.raises(ConnectError) as e:
        AppConnect(auth, lambda name, url: None, dict).connect("notion")
    assert e.value.code == "not_added"


def test_every_address_is_https_and_a_missing_client_file_is_none(tmp_path):
    assert all(url.startswith("https://") for app in APPS.values() for _, url in app["servers"])
    assert shipped_client(tmp_path / "none.json") == {}
