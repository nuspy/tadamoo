"""Switching the local engine's model: the sequence is code (calls wait, the old model stops, the new one loads and is checked, the open work goes on), a failed load
puts the old model back, a stopped harness ends it from the engine's state, and the tools ask the person and name only what to switch to."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tadamoo import awareness
import tadamoo.engine_switch_job as job
from tadamoo.engine_tools import open_tasks, register_engine_tools
from tadamoo.llm.engine_switch import EngineSwitcher, Journal, Plan, SwitchError
from tadamoo.llm.qwen_loader import QwenLoader
from tadamoo.llm.switch_gate import Gate, SwitchWait
from tadamoo.tools.registry import ToolRegistry

OLD, NEW, BAD = "E:/m/old.basalt", "E:/m/new.basalt", "E:/m/bad.basalt"


class Engine:
    """A server's loader endpoints that the test controls, with the order of the calls it got."""

    def __init__(self, loaded=OLD, in_flight=0, load_polls=2, fail=(), busy_unload=0, restart=None, busy_loads=0, phase="idle"):
        self.model, self.in_flight, self.load_polls, self.fail, self.busy_unload = loaded, in_flight, load_polls, set(fail), busy_unload
        self.restart, self.busy_loads, self.phase, self.down, self.sessions = restart, busy_loads, phase, 0, []     # restart: "restarting" or "saved"
        self.config_model = loaded
        self.loading, self.target, self.error, self.calls, self.values_loaded = False, None, None, [], {}
        self.on_unload, self.config = None, "C:/data/config.json"
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                raw = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path == "/api/loader/status":
                    if outer.down > 0:                                             # the server is starting again
                        outer.down -= 1
                        return self._send(503, {})
                    if outer.loading:
                        outer.load_polls -= 1
                        if outer.load_polls <= 0:
                            outer.loading = False
                            if outer.target in outer.fail:
                                outer.error = "out of memory"
                            else:
                                outer.model = outer.target
                    return self._send(200, {"loaded": outer.model is not None and not outer.loading, "loading": outer.loading,
                                            "phase": "failed" if outer.error else outer.phase, "error": outer.error})
                if self.path == "/api/loader":
                    return self._send(200, {"config": outer.config, "model_path": outer.model, "values": {"engine.kv": "int8", "server.model": outer.model},
                                            "fields": ["engine.kv", "server.context"]})
                if self.path == "/api/profiles":
                    return self._send(200, {"load": [{"name": "Translate", "values": {"server.context": 8192}, "model": NEW}, {"name": "Machine Default", "values": {"server.context": 65536}}],
                                            "default": "Machine Default"})
                if self.path.startswith("/api/models"):
                    return self._send(200, {"models": [{"name": "old", "path": OLD, "role": "model", "status": "ready", "quant": "NVFP4"},
                                                       {"name": "new", "path": NEW, "role": "model", "status": "ready", "quant": "Q8_0"},
                                                       {"name": "bad", "path": BAD, "role": "model", "status": "ready"},
                                                       {"name": "mmproj", "path": "E:/m/p.gguf", "role": "projector", "status": "ready"}]})
                if self.path == "/v1/models":
                    return self._send(200, {"data": [{"id": Path(outer.model).stem, "path": outer.model}] if outer.model and not outer.loading else []})
                if self.path == "/api/agent/sessions":
                    return self._send(200, {"sessions": outer.sessions})
                if self.path == "/v1/status":
                    return self._send(200, {"activity": {"in_flight": outer.in_flight}})
                self._send(404, {})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                outer.calls.append((self.path, body))
                if self.path == "/api/control/unload":
                    if outer.busy_unload > 0:
                        outer.busy_unload -= 1
                        return self._send(409, {"status": "busy"})
                    outer.model = None
                    if outer.on_unload:
                        outer.on_unload()
                    return self._send(200, {"status": "unloaded"})
                if self.path == "/api/loader/load":
                    if outer.busy_loads > 0:
                        outer.busy_loads -= 1
                        return self._send(409, {"error": {"code": "busy", "message": "a load or a calibration is already running"}})
                    outer.target, outer.values_loaded = body.get("model"), body.get("values")
                    if outer.restart and body.get("model") != outer.model_before():
                        outer.restart_state(body.get("model"))
                        if outer.restart == "restarting":
                            return self._send(202, {"status": "restarting"})
                        return self._send(200, {"status": "saved", "notes": ["model_on_restart"]})
                    outer.loading, outer.load_polls, outer.error = True, 2, None
                    return self._send(202, {"status": "reloading"})
                if self.path == "/api/admin/restart":
                    outer.down = 3
                    return self._send(200, {"status": "restarting"})
                if self.path.startswith("/api/agent/sessions/") and self.path.endswith("/send"):
                    return self._send(200, {})
                if self.path == "/v1/chat/completions":
                    return self._send(200, {"choices": [{"message": {"content": "ok"}}]})
                self._send(404, {})

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def model_before(self):
        return self.config_model

    def restart_state(self, target):
        """A different model: the server ends and starts again with it, loading nothing (a start that loads no model by itself)."""
        self.config_model, self.down, self.model, self.loading = target, 3, None, False

    def paths(self):
        return [c[0] for c in self.calls]

    def close(self):
        self.http.shutdown()


@pytest.fixture
def engine():
    e = Engine()
    yield e
    e.close()


def switcher(engine, tmp_path, gate=None, collect=None, events=None):
    return EngineSwitcher(QwenLoader(engine.url), Journal(tmp_path / "switch.json"), gate=gate or Gate(), collect=collect,
                          on_event=(events.append if events is not None else None), sleep=lambda s: None, poll_s=0)


def test_a_switch_runs_the_whole_sequence_and_ends_checked(engine, tmp_path):
    events = []
    sw = switcher(engine, tmp_path, collect=lambda: [{"kind": "task", "id": "t1", "title": "translate the report", "state": "running"}], events=events)
    rec = sw.run(Plan(model="new", profile="Translate", reason="a translation job"))
    assert [e["phase"] for e in events] == ["planned", "draining", "stopping", "loading", "verifying", "done"]
    assert engine.paths() == ["/api/control/unload", "/api/loader/load", "/v1/chat/completions"]          # stop, then load, then one request to prove it answers
    assert engine.calls[1][1] == {"model": NEW, "values": {"server.context": 8192}}                          # the profile's values and the model it resolved to
    assert engine.model == NEW and rec["phase"] == "done"
    assert "new.basalt" in rec["summary"] and rec["held"][0]["id"] == "t1"
    assert Journal(tmp_path / "switch.json").read()["phase"] == "done"


def test_calls_that_come_during_the_switch_wait_and_go_on(engine, tmp_path):
    gate = Gate()
    got = {}

    def caller():
        got["waited"] = gate.wait("chat")
        got["model"] = engine.model                               # what is loaded when the call goes on: the new one

    t = threading.Thread(target=caller)
    engine.on_unload = lambda: (t.start(), time.sleep(0.2))      # a call arrives when the old model has just stopped
    rec = switcher(engine, tmp_path, gate=gate).run(Plan(model="new"))
    t.join(5)
    assert got["waited"] > 0.1 and got["model"] == NEW
    assert [w["who"] for w in rec["waited"]] == ["chat"] and not gate.closed()


def test_a_request_still_running_is_waited_for_and_one_that_never_ends_stops_the_switch(engine, tmp_path):
    engine.in_flight = 1
    with pytest.raises(SwitchError, match="still being answered"):
        EngineSwitcher(QwenLoader(engine.url), Journal(tmp_path / "j.json"), gate=Gate(), sleep=lambda s: time.sleep(0.01), poll_s=0).run(Plan(model="new", drain_s=0.05))
    assert "/api/control/unload" not in engine.paths() and engine.model == OLD                 # nothing was stopped
    assert Journal(tmp_path / "j.json").read()["phase"] == "failed"


def test_an_unload_that_finds_a_request_is_tried_again(engine, tmp_path):
    engine.busy_unload = 2
    switcher(engine, tmp_path).run(Plan(model="new"))
    assert engine.paths().count("/api/control/unload") == 3 and engine.model == NEW


def test_a_load_that_fails_puts_the_old_model_back(engine, tmp_path):
    engine.fail = {BAD}
    events = []
    gate = Gate()
    with pytest.raises(SwitchError, match="did not happen") as exc:
        switcher(engine, tmp_path, gate=gate, events=events).run(Plan(model="bad"))
    assert "old.basalt is loaded again" in str(exc.value)
    assert engine.model == OLD and [c[1].get("model") for c in engine.calls if c[0] == "/api/loader/load"] == [BAD, OLD]
    assert engine.calls[-1][1]["values"] == {"engine.kv": "int8", "server.context": None}       # the settings it had: the file's, and a field it lacks unset again
    assert events[-1]["phase"] == "rolled_back" and Journal(tmp_path / "switch.json").read()["phase"] == "rolled_back" and not gate.closed()


def test_an_unknown_model_or_profile_is_refused_before_anything_stops(engine, tmp_path):
    with pytest.raises(SwitchError, match="no model called 'nope'.*old"):
        switcher(engine, tmp_path).run(Plan(model="nope"))
    with pytest.raises(SwitchError, match="no load profile called 'x'.*Translate"):
        switcher(engine, tmp_path).run(Plan(profile="x"))
    with pytest.raises(SwitchError, match="name a model"):
        switcher(engine, tmp_path).run(Plan())
    assert engine.calls == [] and engine.model == OLD


def test_a_server_that_cannot_load_is_refused_before_the_old_model_stops(engine, tmp_path):
    engine.config = None
    with pytest.raises(SwitchError, match="without a config file.*nothing was stopped"):
        switcher(engine, tmp_path).run(Plan(model="new"))
    assert "/api/control/unload" not in engine.paths() and engine.model == OLD


def test_only_one_switch_at_a_time(engine, tmp_path):
    sw = switcher(engine, tmp_path)
    sw._lock.acquire()
    with pytest.raises(SwitchError, match="already running"):
        sw.run(Plan(model="new"))


def test_a_profile_alone_reloads_the_loaded_model_with_the_profile(engine, tmp_path):
    rec = switcher(engine, tmp_path).run(Plan(profile="Machine Default"))
    assert engine.calls[1][1] == {"model": OLD, "values": {"server.context": 65536}} and rec["phase"] == "done"


def stale(journal, **rec):
    """A journal as a process that died in the middle left it: a running phase and a heartbeat long gone."""
    journal.write({"id": "sw-old", "phase": "loading", "plan": {"model": "new"}, "steps": [], "started": time.time(), **rec})
    raw = journal.read()
    raw["beat"] = time.time() - 3600
    journal.path.write_text(json.dumps(raw), encoding="utf-8")


def test_a_process_that_died_in_the_middle_is_finished_from_the_engines_state(engine, tmp_path):
    journal = Journal(tmp_path / "switch.json")
    stale(journal, previous={"model": OLD, "values": {"engine.kv": "int8"}, "loaded": True}, target={"model": NEW, "values": {}, "label": "new.basalt"})
    engine.model = None                                                                                  # the old model was stopped, nothing was loaded yet
    rec = EngineSwitcher(QwenLoader(engine.url), journal, gate=Gate(), sleep=lambda s: None, poll_s=0).recover()
    assert rec["phase"] == "done" and engine.model == NEW and journal.read()["phase"] == "done"
    engine2 = Engine(loaded=NEW)
    try:
        stale(journal, phase="verifying", previous={"model": OLD, "values": {}, "loaded": True}, target={"model": NEW, "values": {}, "label": "new.basalt"})
        rec = EngineSwitcher(QwenLoader(engine2.url), journal, gate=Gate(), sleep=lambda s: None, poll_s=0).recover()
        assert rec["phase"] == "done" and engine2.calls == []                                            # it was loaded already: nothing is loaded again
    finally:
        engine2.close()


def test_a_switch_that_is_still_running_is_not_taken_over(engine, tmp_path):
    journal = Journal(tmp_path / "switch.json")
    journal.write({"id": "sw-1", "phase": "loading", "plan": {}, "steps": []})                          # a fresh heartbeat
    assert EngineSwitcher(QwenLoader(engine.url), journal, gate=Gate()).recover() is None
    journal.write({"phase": "done"})
    assert EngineSwitcher(QwenLoader(engine.url), journal, gate=Gate()).recover() is None


def test_a_different_model_restarts_the_server_and_the_switch_goes_on_through_it(engine, tmp_path):
    engine.restart = "restarting"
    engine.sessions = [{"id": "s-work", "state": "busy"}, {"id": "s-idle", "state": "idle"}, {"id": "s-ask", "state": "asking"}]
    rec = EngineSwitcher(QwenLoader(engine.url), Journal(tmp_path / "switch.json"), gate=Gate(), collect=lambda: job.sessions_working(QwenLoader(engine.url)),
                         sleep=lambda s: None, poll_s=0).run(Plan(model="new", session="s-ask"))
    posts = [c[0] for c in engine.calls]
    assert posts.count("/api/loader/load") == 2                                                          # once, and again when the server came back with no model
    assert rec["restarted"] and engine.model == NEW and rec["phase"] == "done"
    sent = {c[0].split("/")[4]: c[1]["text"] for c in engine.calls if c[0].endswith("/send")}
    assert set(sent) == {"s-work", "s-ask"}                                                              # the idle one was not working, the asking one was
    assert "switch you asked for is done" in sent["s-ask"] and "cut off" in sent["s-work"]


def test_a_server_that_saved_the_model_for_its_next_start_is_asked_to_restart(engine, tmp_path):
    engine.restart = "saved"
    rec = switcher(engine, tmp_path).run(Plan(model="new"))
    assert "/api/admin/restart" in engine.paths() and engine.model == NEW and rec["restarted"]


def test_a_reload_inside_the_server_does_not_message_the_conversations(engine, tmp_path):
    engine.sessions = [{"id": "s-work", "state": "busy"}]
    switcher(engine, tmp_path, collect=lambda: job.sessions_working(QwenLoader(engine.url))).run(Plan(profile="Machine Default"))
    assert not [c for c in engine.calls if c[0].endswith("/send")]                                       # their calls waited at the gate: they were never stopped


def test_a_load_that_finds_the_loader_busy_is_asked_again(engine, tmp_path):
    engine.busy_loads = 2
    switcher(engine, tmp_path).run(Plan(model="new"))
    assert [c[0] for c in engine.calls].count("/api/loader/load") == 3 and engine.model == NEW


def test_a_switch_does_not_start_while_the_loader_runs_a_job(tmp_path):
    e = Engine(phase="calibrating")
    try:
        with pytest.raises(SwitchError, match="Loader is busy"):
            switcher(e, tmp_path).run(Plan(model="new"))
        assert e.calls == [] and e.model == OLD
    finally:
        e.close()


def test_the_gate_is_closed_for_other_processes_by_the_journal_alone(tmp_path):
    journal = Journal(tmp_path / "switch.json")
    other_process = Gate(path=journal.path, poll_s=0.02)                                                  # this process never closed it
    assert not other_process.closed()
    journal.write({"id": "sw-1", "phase": "loading", "target": {"label": "new.basalt"}})
    assert other_process.closed()
    waited = []
    t = threading.Thread(target=lambda: waited.append(other_process.wait("chat", limit=5)))
    t.start()
    time.sleep(0.2)
    assert not waited
    journal.write({"id": "sw-1", "phase": "done"})
    t.join(5)
    assert waited and waited[0] >= 0.15 and not other_process.closed()


def test_a_journal_whose_process_died_does_not_hold_the_gate_for_ever(tmp_path):
    journal = Journal(tmp_path / "switch.json")
    stale(journal, target={"label": "new.basalt"})
    assert not Gate(path=journal.path).closed()


def test_the_gate_holds_the_loaders_own_ensure_too(engine, monkeypatch):
    from tadamoo.llm import qwen_loader
    gate = Gate()
    monkeypatch.setattr(qwen_loader, "GATE", gate)
    gate.close("test")
    done = []
    t = threading.Thread(target=lambda: done.append(QwenLoader(engine.url).ensure()))
    t.start()
    time.sleep(0.2)
    assert not done and gate.waiting()                           # a call to bring up the local model waits: it does not load the Machine Default under the switch
    gate.open()
    t.join(5)
    assert done == ["loaded"]


def test_a_wait_that_never_ends_gives_up_with_a_reason():
    gate = Gate()
    gate.close("switching to x")
    with pytest.raises(SwitchWait, match="switching to x"):
        gate.wait("chat", limit=0.05)


def tools(engine, tmp_path, ask=None):
    reg = ToolRegistry()
    sw = switcher(engine, tmp_path)
    t = register_engine_tools(reg, sw, engine.url, "key-1", lambda: [{"kind": "task", "id": "t1", "title": "x", "state": "running"}], lambda: "s-me")
    t.started = []
    t.spawn = lambda endpoint, journal, rec_id, key: t.started.append((endpoint, journal, rec_id, key))
    return reg, t


def call(reg, name, **args):
    return reg._tools[name].handler(**args)


def test_the_model_only_names_what_to_switch_to_and_nobody_is_asked(engine, tmp_path):
    reg, t = tools(engine, tmp_path)
    assert not hasattr(t, "ask")                                                                         # the switch is for when the person is away: no question exists
    out = call(reg, "switch_local_model", model="new", reason="a translation job")
    (endpoint, journal_path, rec_id, key), = t.started                                                   # the process that makes the switch is started with the plan in the journal
    rec = Journal(journal_path).read()
    assert (endpoint, key, rec["id"], rec["phase"]) == (engine.url, "key-1", rec_id, "planned")
    assert rec["plan"]["model"] == "new" and rec["plan"]["session"] == "s-me" and rec["held"][0]["id"] == "t1"
    assert Gate(path=journal_path).closed() and "Do nothing else in this turn" in out and engine.calls == []   # nothing was stopped by the tool itself


def test_the_process_that_makes_the_switch_runs_it_from_the_journal(engine, tmp_path):
    reg, t = tools(engine, tmp_path)
    call(reg, "switch_local_model", model="new")
    (endpoint, journal_path, rec_id, key), = t.started
    assert job.main(["--endpoint", endpoint, "--journal", journal_path, "--id", rec_id]) == 0
    rec = Journal(journal_path).read()
    assert rec["phase"] == "done" and rec["id"] == rec_id and engine.model == NEW
    assert not Gate(path=journal_path).closed()


def test_a_second_switch_is_not_started_over_a_running_one(engine, tmp_path):
    reg, t = tools(engine, tmp_path)
    call(reg, "switch_local_model", model="new")
    assert "already running" in call(reg, "switch_local_model", model="old") and len(t.started) == 1


def test_naming_nothing_changes_nothing(engine, tmp_path):
    reg, t = tools(engine, tmp_path)
    assert "Name the model" in call(reg, "switch_local_model") and engine.calls == [] and not t.started


def test_local_models_lists_what_there_is(engine, tmp_path):
    reg, _ = tools(engine, tmp_path)
    out = call(reg, "local_models")
    assert "old.basalt" in out and "new (Q8_0)" in out and "Translate [E:/m/new.basalt]" in out and "mmproj" not in out


def test_the_harness_tells_the_model_about_it_only_when_the_tool_is_there():
    assert "switch_local_model" in awareness.engine_line(["switch_local_model", "local_models"])
    assert awareness.engine_line(["read_file"]) == ""


def test_the_open_tasks_are_what_a_switch_writes_down():
    class Board:
        def view(self):
            return [{"id": "a", "title": "t", "state": "running", "x": 1}]
    assert open_tasks(Board())() == [{"kind": "task", "id": "a", "title": "t", "state": "running"}]
