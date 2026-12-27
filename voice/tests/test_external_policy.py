"""/external/*, /call, /hangup, /transport and /status through the policy, on the real Flask app with a transport router that places nothing."""
import json
import threading

import pytest

from callbridge import external_brain
from callbridge.call_policy import outgoing_greeting
from callbridge.control_server import create_app
from telephony_fakes import FakeRouter, bridge_stub, config

TOKEN = "t0ken"
AUTH = {"Authorization": "Bearer " + TOKEN}
AGENT = {**AUTH, "X-Call-Origin": "agent"}
ALARM = {**AUTH, "X-Call-Origin": "alarm"}
NUMBER = "+39 333 1234567"
GREETING = outgoing_greeting("Mario Rossi", "it", "Chiamo per un appuntamento.")


@pytest.fixture(autouse=True)
def _clean_sessions():
    external_brain._sessions.clear()
    yield
    external_brain._sessions.clear()


@pytest.fixture
def env(tmp_path):
    cfg = config(tmp_path, control_auth_token=TOKEN)
    router = FakeRouter()
    app = create_app(cfg, bridge=bridge_stub(), ptt=None)
    calls = app.config["CB_CALLS"]
    calls._router_factory = lambda: router
    return type("Env", (), {"cfg": cfg, "app": app, "client": app.test_client(), "router": router, "calls": calls, "tmp": tmp_path})


def audit(env):
    path = env.tmp / "call-audit.jsonl"
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def place(env, headers=AUTH, **body):
    body = {"number": NUMBER, "greeting": GREETING, **body}
    return env.client.post("/external/call", json=body, headers=headers)


def test_the_routes_need_the_token(env):
    assert env.client.post("/external/call", json={}).status_code == 401
    assert env.client.post("/call", json={}).status_code == 401
    assert env.client.get("/call/approvals").status_code == 401
    assert env.client.get("/call/audit").status_code == 401


# ---------------------------------------------------------------------------------------- a program's call: approval
def test_a_program_call_waits_for_the_person_then_goes(env):
    r = place(env)
    assert r.status_code == 202 and r.get_json()["code"] == "approval_required"
    rid = r.get_json()["approval_id"]
    assert env.router.placed == []
    listed = env.client.get("/call/approvals", headers=AUTH).get_json()
    assert listed["mode"] == "manual" and [p["id"] for p in listed["pending"]] == [rid]
    assert env.client.post(f"/call/approvals/{rid}/approve", headers=AUTH).get_json()["status"] == "approved"
    r = place(env, approval_id=rid)
    assert r.status_code == 200 and r.get_json()["status"] == "calling" and r.get_json()["transport"] == "gsm" and r.get_json()["call_id"]
    assert len(env.router.placed) == 1 and env.router.placed[0]["greeting"] == GREETING
    env.router.finish()
    assert place(env, approval_id=rid).get_json()["code"] == "approval_used"
    assert len(env.router.placed) == 1


def test_the_person_can_refuse_and_a_refused_call_is_never_placed(env):
    rid = place(env).get_json()["approval_id"]
    assert env.client.post(f"/call/approvals/{rid}/deny", headers=AUTH).status_code == 200
    r = place(env, approval_id=rid)
    assert r.status_code == 403 and r.get_json()["code"] == "approval_denied" and env.router.placed == []
    assert env.client.post(f"/call/approvals/{rid}/approve", headers=AUTH).status_code == 404
    assert env.client.post("/call/approvals/zzz/approve", headers=AUTH).status_code == 404
    assert env.client.post(f"/call/approvals/{rid}/maybe", headers=AUTH).status_code == 404


def test_the_agent_is_asked_by_its_harness_and_the_service_places_the_call(env):
    r = place(env, headers=AGENT)
    assert r.status_code == 200 and len(env.router.placed) == 1
    start = audit(env)[0]
    assert start["origin"] == "agent" and start["approval"] == "manual"


def test_auto_mode_places_a_program_call_at_once_and_still_discloses(env):
    env.cfg.outgoing_approval = "auto"
    assert place(env).status_code == 200
    assert audit(env)[0]["approval"] == "auto" and audit(env)[0]["origin"] == "program"
    env.router.finish()
    r = place(env, greeting="Buongiorno, chiamo per l'ordine.")
    assert r.status_code == 400 and r.get_json()["code"] == "no_disclosure"


# ---------------------------------------------------------------------------------------- the greeting, the numbers
def test_a_greeting_without_a_disclosure_marker_is_refused_while_the_setting_is_on(env):
    r = place(env, headers=AGENT, greeting="Buongiorno, chiamo per l'ordine.")
    assert r.status_code == 400 and r.get_json()["code"] == "no_disclosure" and env.router.placed == []
    assert place(env, headers=AGENT, greeting="").get_json()["code"] == "greeting_missing"


def test_with_the_setting_off_the_callers_greeting_is_used_and_the_row_says_off(env):
    env.cfg.ai_disclosure_on_start = False
    env.cfg.outgoing_approval = "auto"
    assert place(env, greeting="Buongiorno, chiamo per l'ordine.").status_code == 200
    assert env.router.placed[0]["greeting"] == "Buongiorno, chiamo per l'ordine." and audit(env)[0]["disclosure"] == "off"


def test_bad_numbers_are_refused(env):
    for number, status, code in (("abc", 400, "invalid_number"), ("", 400, "number_missing")):
        r = place(env, headers=AGENT, number=number)
        assert (r.status_code, r.get_json()["code"]) == (status, code), number
    assert env.router.placed == []


def test_an_emergency_number_is_placed_at_once_for_every_origin_and_the_alarm_calls_its_list(env):
    for headers in (AGENT, AUTH, ALARM):
        external_brain._sessions.clear()
        assert place(env, headers=headers, number="112").status_code == 200
        env.calls.hangup()
    assert [r["approval"] for r in audit(env) if r["event"] == "start"] == ["auto", "auto", "auto"]
    assert [r["origin"] for r in audit(env) if r["event"] == "start"] == ["agent", "program", "alarm"]
    env.cfg.call_alarm_numbers = ["+36 30 123 4567"]
    external_brain._sessions.clear()
    assert place(env, headers=ALARM, number="+36301234567").status_code == 200
    assert audit(env)[-2]["origin"] == "alarm" and audit(env)[-2]["approval"] == "auto"


def test_one_external_call_at_a_time(env):
    assert place(env, headers=AGENT).status_code == 200
    r = place(env, headers=AGENT, number="+39 333 7654321")
    assert r.status_code == 409 and len(env.router.placed) == 1


def test_a_failed_placement_is_one_attempt_and_leaves_no_live_session(env):
    env.router.result = "error"
    r = place(env, headers=AGENT)
    assert r.status_code == 502 and len(env.router.placed) == 1 and external_brain.active_session() is None
    env.router.result = "calling"
    assert place(env, headers=AGENT).status_code == 200 and len(env.router.placed) == 2        # the caller decided to try again, not the service


# ---------------------------------------------------------------------------------------- the conversation routes
def test_say_heard_transcript_state_and_hangup_work_through_the_policy(env):
    cid = place(env, headers=AGENT).get_json()["call_id"]
    brain = env.router.brain
    assert env.client.post(f"/external/{cid}/say", json={"text": "Siete aperti?"}, headers=AUTH).get_json()["status"] == "queued"
    out = []
    t = threading.Thread(target=lambda: out.extend(brain.respond_stream("Pronto, dica.", "remote")))
    t.start()
    t.join(5)
    assert out == ["Siete aperti?"]
    heard = env.client.get(f"/external/{cid}/heard?after=-1&timeout_s=1", headers=AUTH).get_json()
    assert heard["text"] == "Pronto, dica." and heard["index"] >= 0
    assert env.client.get(f"/external/{cid}/heard?after=5&timeout_s=0.1", headers=AUTH).get_json()["text"] is None
    tr = env.client.get(f"/external/{cid}/transcript", headers=AUTH).get_json()["transcript"]
    assert [x["text"] for x in tr if x["speaker"] == "callee"] == ["Pronto, dica."]
    state = env.client.get(f"/external/{cid}/state", headers=AUTH).get_json()
    assert state["status"] == "active" and state["transport"] == "gsm" and "transcript" not in state
    ended = env.client.post(f"/external/{cid}/hangup", headers=AUTH).get_json()
    assert ended["status"] == "ended" and env.router.hangups == 1
    assert env.client.post(f"/external/{cid}/say", json={"text": "x"}, headers=AUTH).status_code == 409
    assert env.client.post(f"/external/{cid}/hangup", headers=AUTH).get_json()["status"] == "ended"      # idempotent
    assert env.client.get("/external/nope/state", headers=AUTH).status_code == 404
    assert audit(env)[-1]["event"] == "end" and audit(env)[-1]["outcome"] == "hung_up"


def test_the_transcript_never_enters_the_audit(env):
    cid = place(env, headers=AGENT).get_json()["call_id"]
    env.router.brain._inner.reply_wait_s = 0.01
    list(env.router.brain.respond_stream("la parola d'ordine e' ciliegia"))
    env.client.post(f"/external/{cid}/hangup", headers=AUTH)
    assert "ciliegia" not in (env.tmp / "call-audit.jsonl").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------------------- a call by hand, transport, status
def test_a_call_by_hand_needs_no_approval_but_opens_with_the_disclosure(env):
    r = env.client.post("/call", json={"number": NUMBER, "greeting": "Buongiorno, sono qui."}, headers=AUTH)
    assert r.status_code == 200 and r.get_json()["transport"] == "gsm"
    sent = env.router.placed[0]["greeting"]
    assert "intelligenza artificiale" in sent and sent.endswith("Buongiorno, sono qui.")
    assert audit(env)[0]["origin"] == "user" and audit(env)[0]["approval"] == "not_needed"
    assert env.client.post("/call", json={"number": NUMBER}, headers=AUTH).status_code == 409           # one call at a time


def test_a_call_by_hand_refuses_a_bad_number_and_places_an_emergency_one(env):
    assert env.client.post("/call", json={"number": "x;ATH"}, headers=AUTH).status_code == 400
    assert env.client.post("/call", json={}, headers=AUTH).status_code == 400
    assert env.router.placed == []
    assert env.client.post("/call", json={"number": "112"}, headers=AUTH).status_code == 200
    assert [x["number"] for x in env.router.placed] == ["112"]


def test_with_telephony_off_nothing_is_placed_and_no_device_is_touched(env):
    env.cfg.call_transport = "off"
    assert env.client.post("/call", json={"number": NUMBER}, headers=AUTH).status_code == 409
    assert place(env, headers=AGENT).status_code == 409
    assert env.client.get("/transport", headers=AUTH).get_json() == {"selected": None, "mode": "off"}
    assert env.client.post("/hangup", headers=AUTH).get_json() == {"status": "ok"}
    assert env.calls._router is None


def test_transport_and_hangup_by_hand(env):
    assert env.client.get("/transport?refresh=1", headers=AUTH).get_json()["selected"] == "gsm"
    env.client.post("/call", json={"number": NUMBER}, headers=AUTH)
    assert env.client.post("/hangup", headers=AUTH).get_json() == {"status": "ok"} and env.router.hangups == 1


def test_the_audit_route_returns_masked_rows(env):
    env.client.post("/call", json={"number": NUMBER}, headers=AUTH)
    rows = env.client.get("/call/audit?limit=5", headers=AUTH).get_json()["rows"]
    assert rows and rows[0]["number"] == "***567" and NUMBER not in json.dumps(rows)


def test_the_call_log_routes_need_the_token_and_say_when_there_is_no_log(env):
    assert env.client.get("/call/log").status_code == 401
    assert env.client.post("/call/log/open", json={"id": "x"}).status_code == 401
    assert env.client.get("/call/log", headers=AUTH).get_json() == {"rows": [], "enabled": False}
    assert env.client.post("/call/log/open", json={"id": "x"}, headers=AUTH).status_code == 404


def test_the_call_log_lists_the_calls_and_opens_one_with_its_transcript(env):
    from callbridge.call_log import CallLog
    log = CallLog(str(env.tmp / "calls.jsonl"))
    log.add({"id": "a1", "started": 5, "number": "+36301234567", "subject": "orario", "summary": "chiesto l'orario",
             "transcript": [{"who": "them", "text": "che ore sono", "at": 1.0}]})
    env.calls.calls_log = log
    listed = env.client.get("/call/log?limit=10", headers=AUTH).get_json()
    assert listed["enabled"] is True and [r["id"] for r in listed["rows"]] == ["a1"] and "transcript" not in listed["rows"][0]
    opened = env.client.post("/call/log/open", json={"id": "a1"}, headers=AUTH).get_json()
    assert opened["transcript"][0]["text"] == "che ore sono"
    assert env.client.post("/call/log/open", json={"id": "nope"}, headers=AUTH).status_code == 404
    assert env.client.post("/call/log/open", json={}, headers=AUTH).status_code == 404


def test_the_call_log_is_searched_and_a_call_is_deleted_through_the_service(env):
    from callbridge.call_log import CallLog
    log = CallLog(str(env.tmp / "calls2.jsonl"))
    log.add({"id": "a1", "started": 5, "number": "+36301234567", "transcript": [{"who": "them", "text": "vado a Milano", "at": 1.0}]})
    log.add({"id": "b2", "started": 6, "number": "+36301234568", "transcript": [{"who": "them", "text": "no grazie", "at": 1.0}]})
    env.calls.calls_log = log
    found = env.client.post("/call/log/search", json={"q": "milano"}, headers=AUTH).get_json()
    assert [r["id"] for r in found["rows"]] == ["a1"] and found["rows"][0]["heard"] == "vado a Milano"
    assert env.client.post("/call/log/search", json={"q": "milano"}).status_code == 401
    assert env.client.post("/call/log/delete", json={"id": "a1"}).status_code == 401
    assert env.client.post("/call/log/delete", json={"id": "a1"}, headers=AUTH).get_json() == {"deleted": "a1"}
    assert [r["id"] for r in env.client.get("/call/log", headers=AUTH).get_json()["rows"]] == ["b2"]
    assert env.client.post("/call/log/delete", json={"id": "a1"}, headers=AUTH).status_code == 404


def test_the_phone_route_tells_the_phone_on_the_line_and_the_phones_to_choose_from(env):
    import callbridge.control_server as cs
    got = {"radio": "TaDaMoo", "connected": True, "address": "AA:BB:CC:DD:EE:01", "name": "Pixel", "chosen": "", "phones": [{"address": "AA:BB:CC:DD:EE:01", "name": "Pixel", "connected": True, "paired": True, "chosen": False}]}
    app = cs.create_app(env.cfg, bridge=type("B", (), {"phone_info": lambda self: got, "gate": None, "hangups": 0, "watchers": 0, "start_incoming_watcher": lambda self: None, "hangup": lambda self: {"status": "ok"}})(), ptt=None)
    assert app.test_client().get("/call/phone").status_code == 401
    assert app.test_client().get("/call/phone", headers=AUTH).get_json() == got


def test_the_summary_reports_the_telephony_settings_without_touching_a_device(env):
    s = env.calls.summary()
    assert s == {"transport": "auto", "outgoing_approval": "manual", "ai_disclosure_on_start": True, "incoming_auto_answer": False, "busy": False}
    assert env.calls._router is None


def test_the_service_starts_with_telephony_off_and_opens_nothing(tmp_path):
    from voice import service
    settings = tmp_path / "voice.json"
    settings.write_text(json.dumps({"models_dir": str(tmp_path / "m")}), encoding="utf-8")
    app, state = service.build_app(settings, TOKEN)
    assert state.config.call_transport == "off" and state.config.outgoing_approval == "manual"
    assert state.config.call_audit_file == str(tmp_path.resolve() / "call-audit.jsonl")
    got = app.test_client().get("/status", headers=AUTH).get_json()["telephony"]
    assert got["transport"] == "off" and got["incoming_auto_answer"] is False
    assert app.test_client().post("/call", json={"number": NUMBER}, headers=AUTH).status_code == 409
    assert state.calls._router is None


def test_no_pairing_token_is_written_in_the_code_and_the_service_takes_it_from_the_environment(tmp_path, monkeypatch):
    from callbridge.config import Config
    from voice import service
    assert Config().auth_token == ""
    monkeypatch.setenv(service.PHONE_TOKEN_ENV, "pairing-from-the-credential-store")
    settings = tmp_path / "voice.json"
    settings.write_text("{}", encoding="utf-8")
    _, state = service.build_app(settings, TOKEN)
    assert state.config.auth_token == "pairing-from-the-credential-store"
    monkeypatch.delenv(service.PHONE_TOKEN_ENV)
    _, state = service.build_app(settings, TOKEN)
    assert state.config.auth_token == ""


# ---------------------------------------------------------------------------------------- the agent's lines follow what the other side said
def _session():
    from callbridge import external_brain
    s = external_brain.ExternalCallSession("+36300000000", "Buongiorno, sono un assistente virtuale basato su intelligenza artificiale.")
    s.add("assistant", s.greeting)
    return s, external_brain.ExternalBrain(s, reply_wait_s=0.3)


def test_what_the_other_side_said_since_the_last_read_comes_as_one_text():
    s, _ = _session()
    s.add("callee", "vado a trovare i miei genitori")
    s.add("callee", "a Milano")
    ev, index = s.wait_heard(0, 0.1)
    assert ev["text"] == "vado a trovare i miei genitori a Milano" and index == 2
    assert s.wait_heard(index, 0.1) == (None, 2)


def test_a_stale_line_is_dropped_and_the_fresh_one_is_said():
    s, brain = _session()
    brain.greeting_pending = False
    s.say_q.put(("Risposta vecchia", False, -1))       # written having read nothing
    s.say_q.put(("Risposta nuova", False, 1))          # written having read up to the other side's words (event 1)
    assert "".join(p for p in brain.respond_stream("ho detto Milano") if isinstance(p, str)) == "Risposta nuova"
    assert [e["text"] for e in s.events if e["speaker"] == "assistant"][-1] == "Risposta nuova"


def test_the_dropped_line_comes_back_to_the_agent_with_what_it_missed():
    s, brain = _session()
    brain.greeting_pending = False
    s.say_q.put(("Risposta vecchia", False, -1))
    s.say_q.put(("Risposta nuova", False, 1))
    list(brain.respond_stream("ho detto Milano"))
    assert s.take_unsaid() == ["Risposta vecchia"] and s.take_unsaid() == []


def test_a_farewell_and_a_line_with_no_mark_are_always_said():
    s, brain = _session()
    brain.greeting_pending = False
    s.say_q.put("senza segno")
    assert "".join(brain.respond_stream("a")) == "senza segno"
    s.say_q.put(("Arrivederci", True))
    out = list(brain.respond_stream("b"))
    assert out[0] == "Arrivederci" and out[1] == {"end_call": True}
