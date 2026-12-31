"""The outbox (serve/outbox_api.py): what a message is, the routes and who may use them, and a file that is damaged (kept aside, not lost);
the A2A keys' file likewise."""
import http.server
import json
import threading
import urllib.error
import urllib.request

import pytest

from serve import a2a_server, outbox_api, outbox_store, userdata


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("TADAMOO_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("TADAMOO_CACHE", str(tmp_path / "cache"))
    return tmp_path / "data"


@pytest.fixture
def server(data):
    class H(http.server.BaseHTTPRequestHandler):
        engine_listener = False

        def log_message(self, *a):
            pass

        def _json(self, status, body):
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _body(self, limit):
            return self.rfile.read(int(self.headers.get("Content-Length") or 0))

        def do_POST(self):
            outbox_api.post(self, self.path.split("?")[0], self._body)

        def do_GET(self):
            (outbox_api.count_get if self.path.split("?")[0] == "/api/outbox/count" else outbox_api.get)(self)

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def call(base, method, path, body=None, key=None):
    req = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None, method=method)
    req.add_header("Content-Type", "application/json")
    if key:
        req.add_header("Authorization", "Bearer " + key)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_a_message_has_an_id_a_sender_a_time_and_is_not_done(data):
    m = outbox_api.deposit("backup", "The backup finished.")
    assert len(m["id"]) == 32 and m["from"] == "backup" and m["text"] == "The backup finished." and m["done"] is False and m["timestamp"].endswith("+00:00")
    assert [x["id"] for x in outbox_api.pending()] == [m["id"]] and outbox_api.count() == 1


def test_the_store_cuts_the_text_and_the_sender_whoever_calls(data):
    m = outbox_api.deposit("x" * 500, "y" * (outbox_api.TEXT_MAX + 50))
    assert len(m["from"]) == outbox_api.SENDER_MAX and len(m["text"]) == outbox_api.TEXT_MAX
    assert outbox_api.deposit("", "hello")["from"] == "TaDaMoo" and outbox_api.deposit("   ", "hello")["from"] == "TaDaMoo"


def test_a_confirmed_message_is_not_listed_again_and_an_unknown_id_is_refused(data):
    a, b = outbox_api.deposit("a", "one"), outbox_api.deposit("b", "two")
    assert outbox_api.ack(a["id"]) is True and outbox_api.ack("nope") is False
    assert [m["id"] for m in outbox_api.pending()] == [b["id"]] and outbox_api.count() == 1
    assert len(outbox_api.newest()) == 2 and outbox_api.message_of(a["id"])["done"]          # a confirmed message stays in the store


def test_messages_come_back_oldest_first(data):
    ids = [outbox_api.deposit("s", f"message {i}")["id"] for i in range(5)]
    assert [m["id"] for m in outbox_api.pending()] == ids


def test_a_store_that_cannot_be_read_is_kept_aside_not_lost(data):
    outbox_api.deposit("s", "the one that matters")
    path = userdata.path(outbox_store.DB_FILE)
    path.write_bytes(b"not a database" * 100)
    assert outbox_api.pending() == []
    aside = list(path.parent.glob(outbox_store.DB_FILE + ".damaged-*"))
    assert len(aside) == 1 and aside[0].read_bytes() == b"not a database" * 100
    outbox_api.deposit("s", "after")                                                         # the box goes on
    assert [m["text"] for m in outbox_api.pending()] == ["after"]


def test_the_file_of_the_first_version_is_read_once_and_kept(data):
    path = userdata.path(outbox_store.OLD_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    old = [{"id": "a" * 32, "from": "x", "text": "read", "timestamp": "2026-12-01T10:00:00+00:00", "done": True},
           {"id": "b" * 32, "from": "y", "text": "not read", "timestamp": "2026-12-02T10:00:00+00:00", "done": False}]
    path.write_text(json.dumps(old))
    assert [(m["id"], m["from"], m["timestamp"]) for m in outbox_api.pending()] == [("b" * 32, "y", "2026-12-02T10:00:00+00:00")]
    assert outbox_api.ack("b" * 32) and outbox_api.pending() == [] and json.loads(path.read_text()) == old


def test_a_first_version_file_that_is_damaged_is_kept_aside(data):
    path = userdata.path(outbox_store.OLD_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[{"id": ')
    assert outbox_api.pending() == [] and len(list(path.parent.glob(outbox_store.OLD_FILE + ".damaged-*"))) == 1


def test_a_message_reaches_the_one_it_is_for_and_one_for_all_waits_for_each(data):
    mine, every = outbox_api.deposit("TaDaMoo", "for you", to="Buddy", subject="  a\n subject "), outbox_api.deposit("TaDaMoo", "for all")
    assert mine["subject"] == "a subject"
    assert [m["id"] for m in outbox_api.pending("buddy")] == [mine["id"], every["id"]] and [m["id"] for m in outbox_api.pending("MUSE")] == [every["id"]]
    assert not outbox_api.ack(mine["id"], "MUSE")
    assert outbox_api.ack(every["id"], "buddy") and [m["id"] for m in outbox_api.pending("MUSE")] == [every["id"]]
    assert [r["reader"] for r in outbox_api.message_of(every["id"])["read_by"]] == ["buddy"]
    own = outbox_api.deposit("MUSE", "from me to all")
    assert own["id"] not in [m["id"] for m in outbox_api.pending("muse")]                     # not given back to who wrote it


def test_what_is_for_the_harness_does_not_count_for_the_clients(data):
    outbox_api.deposit("buddy", "for you", to="TaDaMoo")
    assert outbox_api.count() == 0 and outbox_api.count("TaDaMoo") == 1


def test_a_read_message_goes_after_thirty_days_and_an_unread_one_never(data, monkeypatch):
    read, unread = outbox_api.deposit("s", "read"), outbox_api.deposit("s", "unread")
    outbox_api.ack(read["id"])
    now = outbox_store.time.time()
    monkeypatch.setattr(outbox_store.time, "time", lambda: now + 29 * 86400)
    outbox_api.deposit("s", "x")
    assert outbox_api.message_of(read["id"])
    monkeypatch.setattr(outbox_store.time, "time", lambda: now + 31 * 86400)
    outbox_api.deposit("s", "y")
    assert outbox_api.message_of(read["id"]) is None and outbox_api.message_of(unread["id"])


def test_a_client_reads_only_what_is_new_at_most_so_many_and_confirms_many(server, data):
    key = a2a_server.KEYS.create("buddy")
    for i in range(5):
        outbox_api.deposit("TaDaMoo", f"m{i}", to="buddy")
    first = call(server, "GET", "/api/outbox?limit=2", key=key)[1]
    assert [m["text"] for m in first["messages"]] == ["m0", "m1"]
    then = call(server, "GET", f"/api/outbox?after={first['next']}", key=key)[1]
    assert [m["text"] for m in then["messages"]] == ["m2", "m3", "m4"]
    assert call(server, "GET", f"/api/outbox?after={then['next']}", key=key)[1] == {"messages": [], "next": then["next"]}
    assert call(server, "POST", "/api/outbox/ack", {"ids": [m["id"] for m in first["messages"]]}, key=key)[0] == 200
    assert call(server, "GET", "/api/outbox/count", key=key)[1] == {"pending": 3} and call(server, "GET", "/api/outbox?limit=x", key=key)[0] == 400


def test_a_message_names_a_reader_that_exists(server, data):
    a2a_server.KEYS.create("buddy")
    status, out = call(server, "POST", "/api/outbox", {"text": "x", "to": "nobody"})
    assert status == 400 and "buddy" in out["error"]["message"]
    assert call(server, "POST", "/api/outbox", {"text": "x", "to": "BUDDY"})[1]["message"]["to"] == "buddy"
    status, out = call(server, "POST", "/api/outbox", {"text": "x", "to": "nobody"}, key=a2a_server.KEYS.create("other"))
    assert status == 400 and "buddy" not in out["error"]["message"]


def test_the_page_and_the_tools_see_leave_confirm_and_delete(data):
    a2a_server.KEYS.create("buddy")
    left = outbox_api.box_post({"action": "leave", "text": "hello", "to": "buddy"})["message"]
    mine = outbox_api.deposit("buddy", "for you", to="TaDaMoo")
    shown = outbox_api.box({"view": ["all"]})
    assert [m["id"] for m in shown["messages"]] == [mine["id"], left["id"]] and shown["names"] == ["buddy", "TaDaMoo"] and (shown["pending"], shown["for_me"]) == (1, 1)
    assert [m["id"] for m in outbox_api.box({})["messages"]] == [mine["id"]]
    outbox_api.box_post({"action": "confirm", "id": mine["id"]})
    assert outbox_api.box({"id": [mine["id"]]})["message"]["read_by"][0]["reader"] == "TaDaMoo"
    outbox_api.box_post({"action": "delete", "id": left["id"]})
    with pytest.raises(KeyError):
        outbox_api.box({"id": [left["id"]]})
    with pytest.raises(ValueError):
        outbox_api.box_post({"action": "burn"})


def test_a_deposit_from_this_pc_needs_no_key_and_a_read_does(server, data):
    status, body = call(server, "POST", "/api/outbox", {"from": "script", "text": "hello"})
    assert status == 201 and body["message"]["from"] == "script"
    assert call(server, "GET", "/api/outbox")[0] == 401
    assert call(server, "GET", "/api/outbox", key="wrong-key-wrong-key")[0] == 401
    key = a2a_server.KEYS.create("buddy")
    status, body = call(server, "GET", "/api/outbox", key=key)
    assert status == 200 and [m["text"] for m in body["messages"]] == ["hello"]
    assert call(server, "GET", "/api/outbox/count") == (200, {"pending": 1})                # the count needs no key


def test_a_confirmation_needs_a_key_and_an_id_that_is_there(server, data):
    key = a2a_server.KEYS.create("buddy")
    mid = call(server, "POST", "/api/outbox", {"text": "one"})[1]["message"]["id"]
    assert call(server, "POST", "/api/outbox/ack", {"id": mid})[0] == 401
    assert call(server, "POST", "/api/outbox/ack", {"id": "nope"}, key=key)[0] == 404
    assert call(server, "POST", "/api/outbox/ack", {"nothing": 1}, key=key)[0] == 400
    assert call(server, "POST", "/api/outbox/ack", {"id": mid}, key=key) == (200, {"acked": True})
    assert call(server, "GET", "/api/outbox", key=key)[1]["messages"] == [] and call(server, "GET", "/api/outbox/count")[1] == {"pending": 0}


def test_a_deposit_wants_text_and_a_json_object(server, data):
    assert call(server, "POST", "/api/outbox", {"from": "x"})[0] == 400
    assert call(server, "POST", "/api/outbox", {"text": "   "})[0] == 400
    assert call(server, "POST", "/api/outbox", {"text": 12})[0] == 400
    assert call(server, "POST", "/api/outbox", ["a"])[0] == 400
    assert call(server, "POST", "/api/elsewhere", {"text": "x"})[0] == 404


def test_a_deposit_from_another_address_needs_a_key(server, data, monkeypatch):
    monkeypatch.setattr(outbox_api, "_local", lambda handler: False)
    assert call(server, "POST", "/api/outbox", {"text": "from outside"})[0] == 403
    key = a2a_server.KEYS.create("buddy")
    assert call(server, "POST", "/api/outbox", {"text": "from outside"}, key=key)[0] == 201


def test_the_engine_port_does_not_serve_the_outbox(data):
    class E:
        engine_listener = True
        out = None

        def _json(self, status, body):
            self.out = (status, body)

    for route in (outbox_api.get, outbox_api.count_get):
        e = E()
        route(e)
        assert e.out[0] == 404


def test_the_a2a_keys_are_written_whole_and_a_damaged_file_is_kept_aside(data):
    key = a2a_server.KEYS.create("buddy")
    assert a2a_server.KEYS.verify(key) == "buddy"
    path = userdata.path(a2a_server.KEYS_FILE)
    assert not path.with_suffix(".tmp").exists()
    raw = path.read_bytes()
    path.write_bytes(raw[:-12])
    assert a2a_server.KEYS.verify(key) is None
    aside = list(path.parent.glob(a2a_server.KEYS_FILE + ".damaged-*"))
    assert len(aside) == 1 and aside[0].read_bytes() == raw[:-12]
    assert a2a_server.KEYS.names() == []
    other = a2a_server.KEYS.create("buddy")
    assert a2a_server.KEYS.verify(other) == "buddy"
