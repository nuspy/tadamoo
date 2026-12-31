"""TaDaMoo as an A2A server (serve/a2a_server.py): the card, the key of each client, a task that is sent, polled, answered when the agent asks, cancelled, and its
files. A small HTTP server stands in for the handler and a scripted agent for the sessions; tadamoo/a2a.py, the client, is used against it."""
import http.server
import json
import os
import tempfile
import threading
import time
import urllib.error
import urllib.request

import pytest

from serve import a2a_server as a2a, external_agent, userdata
from tadamoo.a2a import A2AClient, ask_agent
from tadamoo.attachments import OutputStore


class Sessions:
    """A scripted agent: the prompt decides what it does."""

    def __init__(self, outputs):
        self.outputs_dir, self.prompts, self.cancelled, self._n, self._state = outputs, [], [], 0, {}

    def get(self, sid):
        return {"id": sid, "state": "idle"}

    def create(self, workspace, mode="default", title=""):
        self._n += 1
        sid = f"s{self._n}"
        self._state[sid] = {"events": [], "answered": False}
        return {"id": sid}

    def for_program(self, sid):
        pass

    def send(self, sid, prompt):
        self.prompts.append(prompt)
        ev = self._state[sid]["events"]
        if "SLOW" in prompt:
            return
        if "ASK" in prompt and "ANSWERED" not in prompt:
            ev.append({"event": "ask", "mode": "question", "question": "Which size?"})
            return
        if "FILE" in prompt:
            OutputStore(self.outputs_dir).save(sid, "picture.png", b"\x89PNG-bytes")
        if "BOOM" in prompt:
            ev.append({"event": "blocked", "reason": "the model is not loaded"})
            return
        ev.append({"event": "agent", "data": {"type": "assistant", "content": "done: " + prompt[-40:]}})
        ev.append({"event": "done"})

    def events(self, sid, cursor):
        ev = self._state[sid]["events"]
        return {"events": ev[cursor:], "next": len(ev)}

    def cancel(self, sid):
        self.cancelled.append(sid)

    def forget_unconfirmed(self, sid):
        self.forgotten = getattr(self, "forgotten", []) + [sid]


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("TADAMOO_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("TADAMOO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(external_agent, "POLL_S", 0.02)
    a2a.TASKS._by_id.clear()
    a2a.STOPPING.clear()
    sessions = Sessions(tmp_path / "outputs")

    class H(http.server.BaseHTTPRequestHandler):
        remote_listener = False
        engine_listener = False

        def log_message(self, *a):
            pass

        def _json(self, status, body, headers=None):
            data = json.dumps(body).encode()
            self.send_response(status)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self, limit=None):
            return self.rfile.read(int(self.headers.get("Content-Length", 0)))

        def _go(self, method):
            a2a.handle(self, method, self.path.split("?")[0], lambda: sessions, self._body)

        def do_GET(self):
            self._go("GET")

        def do_POST(self):
            self._go("POST")

        def do_DELETE(self):
            self._go("DELETE")

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    class S:
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        agent = sessions
        key = a2a.KEYS.create("TaDaJuu")

        def call(self, method, path, body=None, key="own", more=None):
            headers = {"Content-Type": "application/json", **(more or {})}
            token = self.key if key == "own" else key
            if token:
                headers["Authorization"] = "Bearer " + token
            req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(), method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    raw = r.read()
                    return r.status, (json.loads(raw) if r.headers.get("Content-Type", "").startswith("application/json") else raw)
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"{}")

        def send(self, text, extra=None, **message):
            parts = [{"text": text}] + ([{"data": extra}] if extra else [])
            return self.call("POST", "/a2a/message:send", {"message": {"role": "ROLE_USER", "messageId": "m1", "parts": parts, **message},
                                                          **({"configuration": {"blocking": True}} if message.pop("blocking", False) else {})})

        def wait_as(self, task_id, key, states=("TASK_STATE_COMPLETED", "TASK_STATE_FAILED", "TASK_STATE_CANCELED")):
            for _ in range(200):
                body = self.call("GET", f"/a2a/tasks/{task_id}", key=key)[1]
                if body["status"]["state"] in states:
                    return body
                time.sleep(0.05)
            raise AssertionError("the task did not end")

        def wait(self, task_id, states=("TASK_STATE_COMPLETED", "TASK_STATE_FAILED", "TASK_STATE_CANCELED", "TASK_STATE_INPUT_REQUIRED")):
            for _ in range(200):
                status, body = self.call("GET", f"/a2a/tasks/{task_id}")
                if body["status"]["state"] in states:
                    return body
                time.sleep(0.05)
            raise AssertionError("the task did not end")

    yield S()
    httpd.shutdown()


def test_the_card_is_public_complete_and_read_by_our_own_client(server):
    status, card = server.call("GET", "/.well-known/agent-card.json", key=None)
    assert status == 200 and card["name"] == "TaDaMoo"
    assert card["supportedInterfaces"][0]["protocolBinding"] == "HTTP+JSON" and card["supportedInterfaces"][0]["url"].endswith("/a2a")
    assert [s["id"] for s in card["skills"]] == ["media.immagine", "media.video", "media.audio", "browser", "desktop", "codice", "ricerca", "api", "outbox"]
    client = A2AClient(server.base, token=server.key)
    assert client.discover()["name"] == "TaDaMoo"


def test_every_route_but_the_card_needs_a_key_of_a_client_when_the_server_asks_for_one(server):
    _setting("server", require_key=True)
    assert server.call("POST", "/a2a/message:send", {"message": {}}, key=None)[0] == 401
    assert server.call("POST", "/a2a/message:send", {"message": {}}, key="a2a_wrong")[0] == 401
    assert server.call("GET", "/a2a/tasks/" + "0" * 32, key=None)[0] == 401
    assert server.call("GET", "/a2a/files/" + "0" * 32 + "/" + "0" * 12, key=None)[0] == 401


def test_a_task_is_sent_working_then_polled_to_its_end_with_the_answer(server):
    status, body = server.send("Say hello", context="x") if False else server.send("Say hello", contextId="ctx-1")
    task = body["task"]
    assert status == 200 and task["contextId"] == "ctx-1" and task["status"]["state"] in ("TASK_STATE_WORKING", "TASK_STATE_COMPLETED")
    final = server.wait(task["id"])
    assert final["status"]["state"] == "TASK_STATE_COMPLETED"
    assert final["artifacts"][0]["parts"][0]["text"].startswith("done: ")


def test_blocking_waits_for_the_end(server):
    status, body = server.call("POST", "/a2a/message:send", {"message": {"role": "ROLE_USER", "messageId": "m", "parts": [{"text": "hi"}]},
                                                             "configuration": {"blocking": True}})
    assert status == 200 and body["task"]["status"]["state"] == "TASK_STATE_COMPLETED"


def test_the_skill_and_the_parameters_reach_the_agent_as_what_the_program_sent(server):
    _status, body = server.send("Make a picture", {"skill": "media.immagine", "capacita": "media.immagine", "prompt": "a red fox", "larghezza": 512})
    server.wait(body["task"]["id"])
    sent = server.agent.prompts[-1]
    assert sent.startswith("[The calling program names the capability: media.immagine]")
    assert "Make a picture" in sent and '"prompt": "a red fox"' in sent and '"larghezza": 512' in sent and "capacita" not in sent
    _s, body = server.send("Other", {"skill": "not.a.skill"})
    server.wait(body["task"]["id"])
    assert "names the capability" not in server.agent.prompts[-1]


def test_the_muse_aliases_name_the_media_skills(server):
    for alias, id_ in (("muse.immagine", "media.immagine"), ("muse.video", "media.video"), ("muse.audio", "media.audio")):
        _s, body = server.send("Make one", {"skill": alias, "capacita": alias, "prompt": "a red fox"})
        server.wait(body["task"]["id"])
        assert server.agent.prompts[-1].startswith(f"[The calling program names the capability: {id_}]")
    card = server.call("GET", "/.well-known/agent-card.json", key=None)[1]
    skills = {s["id"]: s for s in card["skills"]}
    assert skills["media.immagine"]["aliases"] == ["muse.immagine"]
    assert skills["media.video"]["aliases"] == ["muse.video"]
    assert skills["media.audio"]["aliases"] == ["muse.audio"]
    assert "aliases" not in skills["browser"]


def test_a_context_is_one_conversation_and_a_new_context_is_another(server):
    for text, ctx in (("one", "c1"), ("two", "c1"), ("three", "c2")):
        server.wait(server.send(text, contextId=ctx)[1]["task"]["id"])
    assert server.agent._n == 2


def test_a_question_of_the_agent_is_input_required_and_the_next_message_answers_it(server):
    _s, body = server.send("ASK me")
    asked = server.wait(body["task"]["id"])
    assert asked["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
    assert asked["status"]["message"]["parts"][0]["text"] == "Which size?"
    status, again = server.send("ANSWERED: large", taskId=asked["id"])
    assert status == 200 and again["task"]["id"] == asked["id"]
    assert server.wait(asked["id"])["status"]["state"] == "TASK_STATE_COMPLETED"
    assert server.send("anything", taskId=asked["id"])[0] == 409                                 # it is not waiting any more


def test_a_task_is_cancelled_and_the_agent_is_stopped(server):
    _s, body = server.send("SLOW work")
    tid = body["task"]["id"]
    status, out = server.call("POST", f"/a2a/tasks/{tid}:cancel", {})
    assert status == 200 and out["status"]["state"] == "TASK_STATE_CANCELED" and server.agent.cancelled
    assert server.call("POST", f"/a2a/tasks/{tid}:cancel", {})[0] == 409


def test_a_failure_of_the_agent_is_a_failed_task_with_its_reason(server):
    _s, body = server.send("BOOM")
    final = server.wait(body["task"]["id"])
    assert final["status"]["state"] == "TASK_STATE_FAILED" and "not loaded" in final["status"]["message"]["parts"][0]["text"]


def test_a_task_is_seen_only_by_the_client_that_made_it(server):
    other = a2a.KEYS.create("Other")
    tid = server.wait(server.send("hello")[1]["task"]["id"])["id"]
    assert server.call("GET", f"/a2a/tasks/{tid}", key=other)[0] == 404
    assert server.call("POST", f"/a2a/tasks/{tid}:cancel", {}, key=other)[0] == 404


def test_the_files_the_agent_made_are_artifacts_with_an_address_the_key_opens(server):
    _s, body = server.send("FILE please")
    final = server.wait(body["task"]["id"])
    part = final["artifacts"][1]["parts"][0]
    assert part["filename"] == "picture.png" and part["mediaType"] == "image/png" and part["url"].startswith(server.base + "/a2a/files/")
    path = part["url"][len(server.base):]
    status, data = server.call("GET", path)
    assert status == 200 and data == b"\x89PNG-bytes"
    assert server.call("GET", path, key=None)[0] == 404                                           # a caller with no key is another client
    _setting("server", require_key=True)
    assert server.call("GET", path, key=None)[0] == 401
    assert server.call("GET", path, key=a2a.KEYS.create("Other"))[0] == 404


def test_a_bad_message_is_refused_before_the_agent_hears_of_it(server):
    before = len(server.agent.prompts)
    send = lambda m: server.call("POST", "/a2a/message:send", m)[0]
    assert send({}) == 400 and send({"message": {"parts": []}}) == 400 and send({"message": {"parts": [{"text": " "}]}}) == 400
    assert send({"message": {"role": "ROLE_AGENT", "parts": [{"text": "x"}]}}) == 400
    assert send({"message": {"parts": [{"file": {}}]}}) == 400
    assert send({"message": {"parts": [{"text": "x" * (a2a.TEXT_MAX + 1)}]}}) == 413
    assert send({"message": {"contextId": "a b", "parts": [{"text": "x"}]}}) == 400
    assert send({"message": {"taskId": "0" * 32, "parts": [{"text": "x"}]}}) == 404
    assert len(server.agent.prompts) == before


def test_keys_are_kept_as_hashes_and_a_new_key_replaces_the_old_and_a_revoked_one_stops(server):
    key = server.key
    stored = userdata.path(a2a.KEYS_FILE).read_text(encoding="utf-8")
    assert key not in stored and "TaDaJuu" in stored
    assert a2a.KEYS.verify(key) == "TaDaJuu"
    new = a2a.KEYS.create("TaDaJuu")
    assert a2a.KEYS.verify(key) is None and a2a.KEYS.verify(new) == "TaDaJuu"
    assert a2a.KEYS.revoke("TaDaJuu") and a2a.KEYS.verify(new) is None and not a2a.KEYS.revoke("TaDaJuu")
    with pytest.raises(ValueError):
        a2a.KEYS.create("../x")


def test_our_own_client_sends_and_reads_the_result_end_to_end(server):
    out = ask_agent(server.base, "Say hello", token=server.key, wait_s=30)
    assert out["state"] == "TASK_STATE_COMPLETED" and out["text"].startswith("done: ") and out["agent"] == "TaDaMoo"


def test_the_engine_port_does_not_serve_it_and_the_phones_listener_does_under_the_network_rule(server, monkeypatch):
    class Fake:
        remote_listener = False
        engine_listener = False
        headers = {"Host": "100.110.144.5:7232"}
        client_address = ("100.103.162.55", 5000)
        sent = None

        def _json(self, status, body):
            self.sent = status

    engine = Fake()
    engine.engine_listener = True
    a2a.handle(engine, "GET", a2a.CARD_PATH, lambda: None, lambda n: b"")
    assert engine.sent == 404
    phones = Fake()
    phones.remote_listener = True
    _setting("server", enabled=True, tailscale=False)
    a2a.handle(phones, "GET", a2a.CARD_PATH, lambda: None, lambda n: b"")
    assert phones.sent == 403, "another PC of the tailnet is refused until the person allows Tailscale"
    phones = Fake()
    phones.remote_listener = True
    _setting("server", enabled=True, tailscale=True)
    a2a.handle(phones, "GET", a2a.CARD_PATH, lambda: None, lambda n: b"")
    assert phones.sent == 200


# ---- who may call and what a key may do

def netscope_settings():
    from tadamoo import netscope
    return netscope.read_settings()


def _setting(side, **row):
    data = netscope_settings()
    data[side] = {**data.get(side, {}), **row}
    a2a.settings_write(data)


class _From:
    """The same request as if it came from another address."""
    remote_listener = engine_listener = False
    headers = {"Host": "127.0.0.1:7232"}

    def __init__(self, ip):
        self.client_address = (ip, 1)
        self.status = None

    def _json(self, status, body):
        self.status = status


def _code(ip):
    h = _From(ip)
    a2a.handle(h, "GET", a2a.CARD_PATH, lambda: None, lambda n: b"")
    return h.status


def test_the_server_answers_only_the_networks_that_are_allowed_and_not_at_all_when_it_is_off(server):
    assert server.call("GET", "/.well-known/agent-card.json", key=None)[0] == 200               # this machine, the default
    assert _code("203.0.113.9") == 403 and _code("192.168.1.5") == 403 and _code("100.84.1.2") == 403
    _setting("server", internal=True)
    assert _code("192.168.1.5") == 200 and _code("100.84.1.2") == 403 and _code("203.0.113.9") == 403
    _setting("server", tailscale=True, allowed=["203.0.113.0/24"])
    assert _code("100.84.1.2") == 200 and _code("203.0.113.9") == 200 and _code("198.51.100.1") == 403
    _setting("server", everyone=True, require_key=True)
    assert _code("198.51.100.1") == 200                                                          # open to all: the key decides
    assert server.call("POST", "/a2a/message:send", {"message": {}}, key=None)[0] == 401
    _setting("server", enabled=False)
    assert _code("127.0.0.1") == 404 and server.call("GET", "/.well-known/agent-card.json", key=None)[0] == 404


def test_the_client_calls_only_the_networks_it_is_allowed(monkeypatch, tmp_path):
    from tadamoo import netscope
    monkeypatch.setenv("TADAMOO_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(netscope.socket, "getaddrinfo", lambda host, port: [(0, 0, 0, "", ("93.184.216.34", 0))])
    with pytest.raises(netscope.OutsideNetwork):
        netscope.require_allowed("https://agent.example.com/a2a")
    netscope.require_allowed("http://127.0.0.1:8770/a2a")                                         # this machine, the default
    netscope.require_allowed("http://192.168.1.20:8770")                                           # and the home network, as it always was
    _setting("client", everyone=True)
    netscope.require_allowed("https://agent.example.com/a2a")
    _setting("client", everyone=False, enabled=False)
    with pytest.raises(netscope.OutsideNetwork):
        netscope.require_allowed("http://127.0.0.1:8770/a2a")


def test_a_key_has_a_set_from_the_list_or_its_own_and_the_default_list_comes_with_the_program(server):
    assert set(a2a.sets()) == {"Full", "Autonomous", "Read only"}
    assert a2a.KEYS.auth("TaDaJuu").name == "Full" and a2a.KEYS.auth("TaDaJuu").level == "auto"
    a2a.KEYS.create("Own", {"inline": {"skills": ["ricerca"], "level": "read_only", "questions": "decide"}})
    own = a2a.KEYS.auth("Own")
    assert (own.name, own.skills, own.level, own.questions) == ("", ("ricerca",), "read_only", "decide")
    for bad in ({"set": "Nope"}, {"inline": {"skills": []}}, {"inline": {"level": "root"}}, {"inline": {"x": 1}}, {"set": "Full", "inline": {}}, "Full"):
        with pytest.raises(ValueError):
            a2a.KEYS.create("Bad", bad)
    assert a2a.KEYS.auth("Bad") is None


def test_a_set_is_edited_for_every_key_that_uses_it_and_one_in_use_cannot_be_deleted(server):
    a2a.save_set("Researcher", {"skills": ["ricerca", "browser"], "level": "default", "questions": "return"})
    a2a.KEYS.create("Reader", {"set": "Researcher"})
    assert a2a.KEYS.auth("Reader").skills == ("browser", "ricerca")
    a2a.save_set("Researcher", {"skills": ["ricerca"], "level": "read_only"})
    assert a2a.KEYS.auth("Reader").skills == ("ricerca",) and a2a.KEYS.auth("Reader").level == "read_only"
    with pytest.raises(ValueError):
        a2a.delete_set("Researcher")
    a2a.KEYS.set_auth("Reader", {"set": "Full"})
    a2a.delete_set("Researcher")
    assert "Researcher" not in a2a.sets() and a2a.KEYS.auth("Reader").name == "Full"
    with pytest.raises(ValueError):
        a2a.KEYS.set_auth("Nobody", {"set": "Full"})


def test_a_key_whose_set_is_gone_may_do_nothing(server):
    a2a.save_set("Temp", {"skills": ["codice"]})
    key = a2a.KEYS.create("Temp key", {"set": "Temp"})
    data = netscope_settings()
    data["sets"].pop("Temp")
    a2a.settings_write(data)
    assert a2a.KEYS.auth("Temp key") is None
    assert server.call("POST", "/a2a/message:send", {"message": {"parts": [{"text": "x"}]}}, key=key)[0] == 403


def test_a_key_limited_to_some_skills_must_name_one_of_them(server):
    key = a2a.KEYS.create("Narrow", {"inline": {"skills": ["ricerca"], "level": "auto"}})
    send = lambda parts: server.call("POST", "/a2a/message:send", {"message": {"role": "ROLE_USER", "parts": parts}}, key=key)
    assert send([{"text": "look up"}])[0] == 403
    assert send([{"text": "look up"}, {"data": {"skill": "browser"}}])[0] == 403
    assert send([{"text": "look up"}, {"data": {"skill": "not.a.skill"}}])[0] == 403
    status, body = send([{"text": "look up"}, {"data": {"skill": "ricerca"}}])
    assert status == 200 and body["task"]["id"]


def _wait_for(server, key, task_id):
    for _ in range(200):
        state = server.call("GET", f"/a2a/tasks/{task_id}", key=key)[1]["status"]["state"]
        if state != "TASK_STATE_WORKING":
            return state
        time.sleep(0.05)
    raise AssertionError("the task did not end")


def test_the_level_of_a_key_is_the_mode_the_agent_works_in_and_a_confirmation_is_declined_below_auto(server):
    modes, answers = [], []
    real_create, real_send = server.agent.create, server.agent.send

    def create(workspace, mode="default", title=""):
        modes.append(mode)
        return real_create(workspace, mode=mode, title=title)

    def send(sid, prompt):
        real_send(sid, prompt)
        server.agent._state[sid]["events"].insert(0, {"event": "ask", "mode": "confirm", "id": "a1", "options": [{"value": "confirm"}, {"value": "cancel"}]})
    server.agent.create, server.agent.send = create, send
    server.agent.answer = lambda sid, ask, value: answers.append(value)
    for name, level in (("Reader", "read_only"), ("Doer", "auto")):
        key = a2a.KEYS.create(name, {"inline": {"skills": list(a2a.SKILL_IDS), "level": level}})
        _s, body = server.call("POST", "/a2a/message:send", {"message": {"role": "ROLE_USER", "parts": [{"text": "act"}]}}, key=key)
        _wait_for(server, key, body["task"]["id"])
    assert modes == ["read_only", "auto"] and answers == ["cancel", "confirm"]


def test_a_key_that_decides_alone_never_returns_a_question(server):
    key = a2a.KEYS.create("Auto", {"set": "Autonomous"})
    _s, body = server.call("POST", "/a2a/message:send", {"message": {"role": "ROLE_USER", "parts": [{"text": "ASK me"}]}}, key=key)
    assert _wait_for(server, key, body["task"]["id"]) == "TASK_STATE_COMPLETED"
    assert any("Choose the most reasonable option" in p for p in server.agent.prompts)


# ---- the key is optional

def test_with_no_key_asked_a_caller_without_one_is_anonymous_with_the_set_chosen_for_it_and_a_wrong_key_is_still_refused(server):
    assert a2a.key_rules() == {"require_key": False, "anonymous": {"set": "Full"}}
    status, body = server.send("hello", key=None) if False else server.call("POST", "/a2a/message:send", {"message": {"role": "ROLE_USER", "parts": [{"text": "hello"}]}}, key=None)
    assert status == 200 and server.wait_as(body["task"]["id"], None)["status"]["state"] == "TASK_STATE_COMPLETED"
    assert server.call("POST", "/a2a/message:send", {"message": {"parts": [{"text": "x"}]}}, key="a2a_wrong")[0] == 401
    assert server.call("GET", f"/a2a/tasks/{body['task']['id']}", key=None)[0] == 200


def test_the_anonymous_caller_has_its_own_tasks_and_the_set_the_person_chose_for_it(server):
    _setting("server", anonymous={"set": "Read only"})
    assert a2a.anonymous_auth().level == "read_only"
    _s, mine = server.call("POST", "/a2a/message:send", {"message": {"role": "ROLE_USER", "parts": [{"text": "hi"}]}}, key=None)
    assert server.call("GET", f"/a2a/tasks/{mine['task']['id']}", key=server.key)[0] == 404         # a key's client does not see the anonymous caller's tasks
    _setting("server", anonymous={"set": "Nope"})
    assert a2a.key_rules()["anonymous"] == {"set": "Full"}                                          # a bad choice in the file gives the default
    a2a.save_set("Spare", {"skills": ["api"]})                                                       # the list is now the person's own
    data = netscope_settings()
    data["sets"].pop("Full")
    a2a.settings_write(data)
    assert server.call("POST", "/a2a/message:send", {"message": {"parts": [{"text": "x"}]}}, key=None)[0] == 403
    with pytest.raises(ValueError):
        a2a.KEYS.create("anonymous")


def test_a_key_the_person_chose_is_kept_as_a_hash_and_works_and_a_weak_form_is_refused(server):
    key = "tdm--ak-123546798"
    assert a2a.KEYS.create("pluto-mini", {"set": "Read only"}, key) == key
    assert a2a.KEYS.verify(key) == "pluto-mini"
    for bad in ("short", "has space in it 123456", "x" * 201):
        try:
            a2a.KEYS.create("other", None, bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_the_token_of_an_a2a_agent_comes_from_the_vault_only_for_the_address_the_entry_names(tmp_path, monkeypatch):
    from tadamoo.tools.extra import a2a_token
    from tadamoo.vault import Vault
    vault = Vault(tmp_path / "vault")
    vault.put("pluto_mini", kind="login", label="TaDaMoo on Pluto-Mini", fields={"username": "Pluto-Mini", "password": "a2a_secret_value_123"}, hosts=["100.103.162.55"])
    entry = {"url": "http://100.103.162.55:7232", "token_vault": "pluto_mini.password"}
    assert a2a_token(entry, tmp_path / "vault") == "a2a_secret_value_123"
    other = {"url": "http://100.9.9.9:7232", "token_vault": "pluto_mini.password"}
    try:
        a2a_token(other, tmp_path / "vault")
    except ValueError as e:
        assert "100.9.9.9" in str(e)
    else:
        raise AssertionError("the entry names one address: another is refused")
    monkeypatch.setenv("TOKEN_VAR", "from-env")
    assert a2a_token({"url": "http://x", "token_env": "TOKEN_VAR"}) == "from-env"
