"""What protocol 1.0 asks of a server, and what outlives a restart (serve/a2a_server.py, serve/a2a_tasks.py): the wait, the list, the history, the stream, the addresses that
are told, the result left in the Outbox, a task that goes on when the server is back."""
import http.server
import json
import threading
import time
import urllib.request

import pytest

from serve import a2a_server as a2a, a2a_tasks, external_agent, outbox_guide, outbox_store
from test_a2a_server import server  # noqa: F401 - the fixture

V1 = {"A2A-Version": "1.0"}


def body(text, configuration=None, metadata=None, **message):
    return {"message": {"role": "ROLE_USER", "messageId": "m1", "parts": [{"text": text}], **message}, **({"configuration": configuration} if configuration else {}),
            **({"metadata": metadata} if metadata else {})}


def until(test, what, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = test()
        if found:
            return found
        time.sleep(0.02)
    raise AssertionError("never: " + what)


def say(server, sid, *events):
    server.agent._state[sid]["events"].extend(events)


ANSWER = ({"event": "agent", "data": {"type": "assistant", "content": "the end"}}, {"event": "done"})


def test_a_caller_of_version_1_waits_for_the_end_unless_it_asks_not_to(server):  # noqa: F811
    status, out = server.call("POST", "/a2a/message:send", body("hello"), more=V1)
    assert status == 200 and out["task"]["status"]["state"] == "TASK_STATE_COMPLETED"
    t = time.monotonic()
    status, out = server.call("POST", "/a2a/message:send", body("SLOW", {"returnImmediately": True}), more=V1)
    assert out["task"]["status"]["state"] == "TASK_STATE_WORKING" and time.monotonic() - t < 1
    status, out = server.call("POST", "/a2a/message:send", body("ASK me"), more=V1)
    assert out["task"]["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"


def test_a_caller_that_hangs_up_does_not_stop_the_task(server):  # noqa: F811
    req = urllib.request.Request(server.base + "/a2a/message:send", json.dumps(body("SLOW", contextId="c")).encode(), {**V1, "Authorization": "Bearer " + server.key})
    with pytest.raises(OSError):
        urllib.request.urlopen(req, timeout=0.5)
    task = server.call("GET", "/a2a/tasks")[1]["tasks"][0]
    assert task["status"]["state"] == "TASK_STATE_WORKING"
    say(server, "s1", *ANSWER)
    assert server.wait(task["id"])["artifacts"][0]["parts"][0]["text"] == "the end"


def test_another_version_of_the_protocol_is_refused_by_name(server):  # noqa: F811
    status, out = server.call("POST", "/a2a/message:send", body("hello"), more={"A2A-Version": "0.3"})
    assert status == 400 and out["error"]["details"][0]["reason"] == "VERSION_NOT_SUPPORTED"
    assert server.call("GET", "/a2a/tasks?A2A-Version=1.0")[0] == 200


def test_the_tasks_are_listed_by_page_context_state_and_time(server):  # noqa: F811
    for n in range(5):
        server.call("POST", "/a2a/message:send", body(f"n{n}", contextId="a" if n < 3 else "b"), more=V1)
    first = server.call("GET", "/a2a/tasks?pageSize=2")[1]
    assert first["totalSize"] == 5 and first["pageSize"] == 2 and len(first["tasks"]) == 2 and "artifacts" not in first["tasks"][0]
    seen, token = [t["id"] for t in first["tasks"]], first["nextPageToken"]
    while token:
        page = server.call("GET", f"/a2a/tasks?pageSize=2&pageToken={token}")[1]
        seen, token = seen + [t["id"] for t in page["tasks"]], page["nextPageToken"]
    assert len(seen) == len(set(seen)) == 5
    assert server.call("GET", "/a2a/tasks?contextId=b&includeArtifacts=true")[1]["tasks"][0]["artifacts"]
    assert server.call("GET", "/a2a/tasks?contextId=b")[1]["totalSize"] == 2
    assert server.call("GET", "/a2a/tasks?status=TASK_STATE_WORKING")[1]["tasks"] == []
    assert server.call("GET", "/a2a/tasks?statusTimestampAfter=2100-01-01T00:00:00Z")[1]["totalSize"] == 0
    assert server.call("GET", "/a2a/tasks", key=a2a.KEYS.create("Other"))[1]["tasks"] == []
    for bad in ("pageSize=0", "pageSize=101", "pageToken=x", "statusTimestampAfter=yesterday"):
        assert server.call("GET", "/a2a/tasks?" + bad)[0] == 400


def test_the_history_holds_both_sides_and_comes_only_when_asked(server):  # noqa: F811
    task = server.call("POST", "/a2a/message:send", body("ASK me"), more=V1)[1]["task"]
    assert "history" not in task
    server.call("POST", "/a2a/message:send", body("ANSWERED: large", taskId=task["id"]), more=V1)
    whole = server.call("GET", f"/a2a/tasks/{task['id']}?historyLength=10")[1]["history"]
    assert [(m["role"], m["parts"][0]["text"][:12]) for m in whole] == [("ROLE_USER", "ASK me"), ("ROLE_AGENT", "Which size?"), ("ROLE_USER", "ANSWERED: la"), ("ROLE_AGENT", "done: ANSWER")]
    assert len(server.call("GET", f"/a2a/tasks/{task['id']}?historyLength=1")[1]["history"]) == 1
    assert "history" not in server.call("GET", f"/a2a/tasks/{task['id']}?historyLength=0")[1]


def test_a_task_keeps_the_one_it_comes_from(server):  # noqa: F811
    one = server.call("POST", "/a2a/message:send", body("one"), more=V1)[1]["task"]["id"]
    two = server.call("POST", "/a2a/message:send", body("two", referenceTaskIds=[one]), more=V1)[1]["task"]
    assert two["metadata"]["referenceTaskId"] == one


def stream(server, method, path, sent=None):
    req = urllib.request.Request(server.base + path, None if sent is None else json.dumps(sent).encode(), {**V1, "Authorization": "Bearer " + server.key}, method=method)
    with urllib.request.urlopen(req, timeout=20) as r:
        assert r.headers["Content-Type"] == "text/event-stream"
        for line in r:
            if line.startswith(b"data: "):
                yield json.loads(line[6:])


def test_a_stream_says_the_task_what_the_agent_says_the_result_and_the_end(server):  # noqa: F811
    events = stream(server, "POST", "/a2a/message:stream", body("SLOW"))
    first = next(events)
    assert first["task"]["status"]["state"] == "TASK_STATE_WORKING"
    sid = until(lambda: next(iter(server.agent._state), None), "the conversation")
    second = stream(server, "GET", f"/a2a/tasks/{first['task']['id']}:subscribe")
    assert next(second)["task"]["id"] == first["task"]["id"]
    say(server, sid, {"event": "agent", "data": {"type": "assistant", "content": "I look at it"}}, *ANSWER)
    rest = list(events)
    assert [next(iter(e)) for e in rest] == ["statusUpdate", "artifactUpdate", "statusUpdate"]
    assert rest[0]["statusUpdate"]["status"]["message"]["parts"][0]["text"] == "I look at it"
    assert rest[1]["artifactUpdate"]["artifact"]["parts"][0]["text"] == "the end" and rest[2]["statusUpdate"]["status"]["state"] == "TASK_STATE_COMPLETED"
    assert list(second) == rest                                                               # every listener hears the same, in the same order
    assert server.call("GET", f"/a2a/tasks/{first['task']['id']}:subscribe")[0] == 400        # it has ended


@pytest.fixture
def hook():
    got = []

    class H(http.server.BaseHTTPRequestHandler):
        refuse = 0

        def log_message(self, *a):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if H.refuse:
                H.refuse -= 1
                self.send_error(503)
                return
            got.append((dict(self.headers), data))
            self.send_response(204)
            self.end_headers()

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield type("Hook", (), {"url": f"http://127.0.0.1:{httpd.server_address[1]}/told", "got": got, "handler": H})
    httpd.shutdown()


def test_an_address_is_told_when_the_task_ends_and_again_when_it_did_not_answer(server, hook, monkeypatch):  # noqa: F811
    monkeypatch.setattr(a2a, "PUSH_WAITS_S", (0.0, 0.05))
    hook.handler.refuse = 1
    cfg = {"returnImmediately": True, "taskPushNotificationConfig": {"url": hook.url, "token": "tok", "authentication": {"scheme": "Bearer", "credentials": "abc"}}}
    tid = server.call("POST", "/a2a/message:send", body("hello", cfg), more=V1)[1]["task"]["id"]
    headers, sent = until(lambda: hook.got, "told")[0]
    assert headers["Authorization"] == "Bearer abc" and headers["X-A2A-Notification-Token"] == "tok"
    assert sent["task"]["id"] == tid and sent["task"]["status"]["state"] == "TASK_STATE_COMPLETED" and sent["task"]["artifacts"][0]["parts"][0]["url" if 0 else "text"]
    until(lambda: a2a_tasks.load(tid)["callbacks"][0]["told"], "written down")
    a2a.resume(lambda: server.agent)
    time.sleep(0.2)
    assert len(hook.got) == 1                                                                  # told once


def test_the_addresses_of_a_task_are_made_read_listed_and_removed(server, hook):  # noqa: F811
    tid = server.call("POST", "/a2a/message:send", body("SLOW", {"returnImmediately": True}), more=V1)[1]["task"]["id"]
    path = f"/a2a/tasks/{tid}/pushNotificationConfigs"
    status, made = server.call("POST", path, {"url": hook.url})
    assert status == 200 and made["taskId"] == tid and made["url"] == hook.url
    assert server.call("GET", path + "/" + made["id"])[1] == made and server.call("GET", path)[1]["configs"] == [made]
    assert server.call("DELETE", path + "/" + made["id"])[0] == 200 and server.call("GET", path)[1]["configs"] == []
    assert server.call("GET", path + "/" + made["id"])[0] == 404 and server.call("POST", path, {"url": "file:///x"})[0] == 400


def test_a_question_that_waits_can_be_cancelled(server):  # noqa: F811
    tid = server.call("POST", "/a2a/message:send", body("ASK me"), more=V1)[1]["task"]["id"]
    assert server.call("POST", f"/a2a/tasks/{tid}:cancel", {})[1]["status"]["state"] == "TASK_STATE_CANCELED"
    assert server.call("POST", f"/a2a/tasks/{tid}:cancel", {})[1]["error"]["details"][0]["reason"] == "TASK_NOT_CANCELABLE"


# -- the server goes away and comes back ----------------------------------------------------------------------------------------

def _back(server):  # noqa: F811
    """The server stops as serve/handler.py does, and another one starts over the same data."""
    a2a.shutdown()
    until(lambda: not any(t.name.startswith("a2a-") and t.is_alive() for t in threading.enumerate()), "the old work stopped")
    a2a.TASKS._by_id.clear()
    a2a.STOPPING.clear()


def test_a_task_goes_on_after_the_server_is_back_in_the_same_conversation_and_is_told_to_look_at_what_it_did(server):  # noqa: F811
    tid = server.call("POST", "/a2a/message:send", body("SLOW: make the report", {"returnImmediately": True}, contextId="c"), more=V1)[1]["task"]["id"]
    until(lambda: server.agent.prompts, "sent")
    _back(server)
    assert a2a_tasks.load(tid)["state"] == "TASK_STATE_WORKING"
    assert server.call("GET", f"/a2a/tasks/{tid}")[1]["status"]["state"] == "TASK_STATE_WORKING"      # read before it is taken up
    assert a2a.resume(lambda: server.agent) == 1
    until(lambda: len(server.agent.prompts) == 2, "sent again")
    again = server.agent.prompts[1]
    assert "The server stopped while you were working" in again and "Do not do again" in again and again.endswith("SLOW: make the report")
    assert server.agent._n == 1 and server.agent.forgotten == ["s1"]
    say(server, "s1", *ANSWER)
    assert server.wait(tid)["artifacts"][0]["parts"][0]["text"] == "the end"
    assert a2a.resume(lambda: server.agent) == 0


def test_a_question_and_a_result_are_there_after_the_server_is_back(server):  # noqa: F811
    asked = server.call("POST", "/a2a/message:send", body("ASK me", contextId="q"), more=V1)[1]["task"]["id"]
    done = server.call("POST", "/a2a/message:send", body("hello", contextId="d"), more=V1)[1]["task"]
    _back(server)
    a2a.resume(lambda: server.agent)
    kept = server.call("GET", f"/a2a/tasks/{done['id']}")[1]
    assert kept["status"] == done["status"] and kept["artifacts"] == done["artifacts"]
    out = server.call("POST", "/a2a/message:send", body("ANSWERED: large", taskId=asked), more=V1)[1]["task"]
    assert out["id"] == asked and out["status"]["state"] == "TASK_STATE_COMPLETED"


def test_two_answers_to_one_question_the_first_is_taken(server):  # noqa: F811
    tid = server.call("POST", "/a2a/message:send", body("ASK me"), more=V1)[1]["task"]["id"]
    codes = []
    sends = [threading.Thread(target=lambda: codes.append(server.call("POST", "/a2a/message:send", body("ANSWERED", taskId=tid))[0])) for _ in range(4)]
    [t.start() for t in sends], [t.join() for t in sends]
    assert sorted(codes) == [200, 409, 409, 409]


def test_old_tasks_go_and_waiting_ones_stay(server, monkeypatch):  # noqa: F811
    done = server.call("POST", "/a2a/message:send", body("hello"), more=V1)[1]["task"]["id"]
    asked = server.call("POST", "/a2a/message:send", body("ASK me"), more=V1)[1]["task"]["id"]
    monkeypatch.setattr(a2a_tasks, "KEEP_DAYS", -1)
    assert a2a_tasks.purge(a2a.ENDED) >= 1                 # other tests of the run may have left theirs
    assert a2a_tasks.load(done) is None and a2a_tasks.history(done) == [] and a2a_tasks.load(asked)


def test_the_programs_file_is_written_whole_and_a_damaged_one_is_kept_aside(server):  # noqa: F811
    from serve import userdata
    external_agent.PROGRAMS.put("a", "s1")
    path = userdata.path(external_agent.STATE_FILE)
    path.write_text("{cut", encoding="utf-8")
    assert external_agent.PROGRAMS.get("a") is None and list(path.parent.glob(path.name + ".damaged-*"))


# -- the Outbox, explained and used ---------------------------------------------------------------------------------------------

def test_the_card_declares_the_outbox_with_its_instructions_and_examples(server):  # noqa: F811
    card = server.call("GET", "/.well-known/agent-card.json", key=None)[1]
    assert card["capabilities"]["streaming"] is True and card["capabilities"]["pushNotifications"] is True
    ext = card["capabilities"]["extensions"][0]
    assert ext["uri"] == outbox_guide.URI and ext["required"] is False and len(ext["params"]["examples"]) == 2
    a2a.netscope  # the instructions are open to whoever may call, key or not
    status, text = server.call("GET", ext["params"]["instructions"][len(server.base):], key=None)
    text = text.decode()
    assert status == 200 and "/api/outbox/ack" in text and server.base in text and '"deliver": true' in text and "{base}" not in text and "{{" not in text


def test_the_first_answer_in_a_conversation_says_the_outbox_exists_and_the_next_does_not(server):  # noqa: F811
    first = server.call("POST", "/a2a/message:send", body("one", contextId="c"), more=V1)[1]["task"]
    assert first["metadata"][outbox_guide.URI]["instructions"].endswith(outbox_guide.PATH)
    assert "metadata" not in server.call("POST", "/a2a/message:send", body("two", contextId="c"), more=V1)[1]["task"]


def test_the_outbox_skill_answers_with_the_instructions_without_the_agent(server):  # noqa: F811
    limited = a2a.KEYS.create("limited", {"inline": {"skills": ["browser"], "level": "auto", "questions": "return"}})
    sent = {"message": {"role": "ROLE_USER", "parts": [{"data": {"skill": "outbox"}}]}}
    out = server.call("POST", "/a2a/message:send", sent, key=limited, more=V1)[1]["task"]
    assert out["status"]["state"] == "TASK_STATE_COMPLETED" and out["artifacts"][0]["parts"][0]["text"].startswith("# TaDaMoo's Outbox")
    assert server.agent.prompts == []


def test_the_result_is_left_in_the_outbox_of_the_client_that_asked(server):  # noqa: F811
    want = {outbox_guide.URI: {"deliver": True}}
    assert server.call("POST", "/a2a/message:send", body("hello", metadata=want), key=None)[0] == 400       # a caller without a key has no box
    tid = server.call("POST", "/a2a/message:send", body("FILE please", metadata=want), more=V1)[1]["task"]["id"]
    m = until(lambda: outbox_store.pending("TaDaJuu"), "left")[0]
    assert m["task"] == tid and m["subject"] == "task completed" and m["text"].startswith("done: ") and f"/a2a/files/{tid}/" in m["text"]
    server.call("POST", "/a2a/message:send", body("ASK me", metadata=want), more=V1)
    assert until(lambda: outbox_store.pending("TaDaJuu")[1:], "the question")[0]["text"] == "Which size?"
    assert outbox_store.pending("Other") == []


def test_the_extension_in_use_is_said_in_the_answer(server):  # noqa: F811
    req = urllib.request.Request(server.base + "/a2a/tasks", headers={**V1, "A2A-Extensions": outbox_guide.URI + ", other", "Authorization": "Bearer " + server.key})
    with urllib.request.urlopen(req, timeout=10) as r:
        assert r.headers["A2A-Extensions"] == outbox_guide.URI


# -- our own client and tool against our own server -----------------------------------------------------------------------------

@pytest.fixture
def tool(server, tmp_path, monkeypatch):  # noqa: F811
    from tadamoo import a2a as client
    from tadamoo.tools.extra import register_extra_tools
    from tadamoo.tools import create_standard_tool_registry
    monkeypatch.setattr(client, "POLL_S", 0.05)
    ws, agents = tmp_path / "ws", tmp_path / "agents"
    ws.mkdir(), agents.mkdir()
    monkeypatch.setenv("PEER_TOKEN", server.key)
    (agents / "a2a_agents.json").write_text(json.dumps({"agents": {"peer": {"url": server.base, "token_env": "PEER_TOKEN"}}}))
    registry, _ = create_standard_tool_registry(ws)
    register_extra_tools(registry, {"external_agents_dir": str(agents)}, workspace=ws)
    return lambda **args: registry.execute("ask_a2a_agent", {"agent": "peer", **args})


def test_the_tool_leaves_a_long_task_and_takes_it_up_again_after_the_other_side_restarted(server, tool):  # noqa: F811
    out = tool(message="SLOW work", timeout=0)
    assert out["state"] == "TASK_STATE_WORKING" and "check" in out["next"]
    until(lambda: server.agent.prompts, "sent")
    _back(server)
    a2a.resume(lambda: server.agent)
    until(lambda: len(server.agent.prompts) == 2, "sent again")
    say(server, "s1", *ANSWER)
    done = tool(action="check", task_id=out["task_id"], timeout=10)
    assert done["state"] == "TASK_STATE_COMPLETED" and done["text"] == "the end" and "next" not in done


def test_the_tool_answers_a_question_and_goes_on_in_the_same_conversation(server, tool):  # noqa: F811
    asked = tool(message="ASK me")
    assert asked["state"] == "TASK_STATE_INPUT_REQUIRED" and asked["text"] == "Which size?" and "Answer" in asked["next"]
    done = tool(message="ANSWERED: large", task_id=asked["task_id"])
    assert done["state"] == "TASK_STATE_COMPLETED" and done["task_id"] == asked["task_id"]
    tool(message="and now", context_id=done["context_id"])
    assert server.agent._n == 1


def test_the_tool_saves_the_files_of_a_result_in_the_workspace(server, tool, tmp_path):  # noqa: F811
    from pathlib import Path
    for n in (1, 2):
        got = tool(message="FILE please")["files"]
        assert len(got) == 1 and Path(got[0]["path"]).read_bytes() == b"\x89PNG-bytes" and Path(got[0]["path"]).is_relative_to((tmp_path / "ws" / "from-agents" / "peer").resolve())
    assert Path(got[0]["path"]).name == "picture-2.png"


def test_the_tool_cancels_a_task_and_says_what_is_missing(server, tool):  # noqa: F811
    tid = tool(message="SLOW work", timeout=0)["task_id"]
    assert tool(action="cancel", task_id=tid)["state"] == "TASK_STATE_CANCELED"
    assert "task_id" in tool(action="check") and "Give the task" in tool() and "TASK_NOT_FOUND" in tool(action="check", task_id="0" * 32)
