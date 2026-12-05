"""The telephony checks of tests/QUEUE_live_calls.md that need the voice service's own rules (items 6 to 10), run on the real Flask app with a transport router that places nothing:
no modem, no phone, no line. Items 1 to 4 run in tests/test_live_calls.py against a stand-in of callAPIcall, and item 5 (the agent asks before `phone_call`) in tests/test_session.py and in
the GPU suite with the real model."""
import json

import pytest

from callbridge.call_policy import has_disclosure
from test_external_policy import AGENT, AUTH, GREETING, NUMBER, audit, env, place, _clean_sessions  # noqa: F401  (the fixtures)


def rows(env_):
    return audit(env_)


# 6. A call by hand from the GUI on the GSM modem: the modem opens only with telephony on, the first sentence says it is an AI, the log has a start row and an end row with the number masked
def test_06_gsm_call_by_hand(env):
    env.cfg.call_transport = "off"
    assert env.client.post("/call", json={"number": NUMBER}, headers=AUTH).status_code == 409 and env.calls._router is None and env.router.placed == []
    env.cfg.call_transport = "gsm"
    r = env.client.post("/call", json={"number": NUMBER}, headers=AUTH)
    assert r.status_code == 200 and r.get_json()["transport"] == "gsm"
    assert has_disclosure(env.router.placed[0]["greeting"])
    env.client.post("/hangup", headers=AUTH)
    log = [x for x in rows(env) if x["event"] != "refused"]
    assert [x["event"] for x in log] == ["start", "end"] and log[0]["number"] == "***567" and log[1]["number"] == "***567"
    assert "333" not in (env.tmp / "call-audit.jsonl").read_text(encoding="utf-8") and log[0]["transport"] in ("", "gsm")


# 7. A call by hand on the Android phone (Bluetooth audio): the phone dials, the first sentence says it is an AI (said by the transport itself)
def test_07_android_call_by_hand(env):
    r = env.client.post("/call", json={"number": NUMBER, "transport": "android"}, headers=AUTH)
    assert r.status_code == 200 and env.router.placed[0]["force"] == "android"
    assert has_disclosure(env.router.placed[0]["greeting"])
    assert env.client.post("/call", json={"number": NUMBER, "transport": "satellite"}, headers=AUTH).status_code == 400


# 8. A program's call in `manual` and in `auto`: 202 with approval_id, approval, then one call; in auto it goes at once and the log says so
def test_08_program_call_manual_then_auto(env):
    r = place(env)
    assert r.status_code == 202 and r.get_json()["approval_id"]
    rid = r.get_json()["approval_id"]
    assert env.router.placed == []
    assert env.client.post(f"/call/approvals/{rid}/approve", headers=AUTH).status_code == 200
    assert place(env, approval_id=rid).status_code == 200 and len(env.router.placed) == 1
    assert place(env, approval_id=rid).status_code in (403, 409)                              # one approval, one call
    assert len(env.router.placed) == 1
    env.client.post("/hangup", headers=AUTH)
    env.cfg.outgoing_approval = "auto"
    assert place(env, headers=AGENT).status_code == 200 and len(env.router.placed) == 2
    assert [x["approval"] for x in rows(env) if x["event"] == "start"] == ["manual", "auto"]


# 9. Incoming auto-answer on: the AI answers with the disclosure sentence; off: the call stays ringing and the log writes `auto_answer_off`
def test_09_incoming_auto_answer(env):
    assert env.calls.incoming("+393331234567", "gsm") is None
    assert rows(env)[-1]["reason"] == "auto_answer_off" and rows(env)[-1]["number"] == "***567"
    env.cfg.incoming_auto_answer = True
    plan = env.calls.incoming("+393331234567", "gsm")
    assert plan is not None and has_disclosure(plan.opening)
    plan.brain.call_ended()
    assert rows(env)[-1]["event"] == "end"


# 10. Emergency numbers (only the refusal, no line touched): 112, 118, 113, 911 refused with 403 by /call and /external/call
@pytest.mark.parametrize("number", ["112", "118", "113", "911"])
def test_10_emergency_numbers_are_refused_everywhere(env, number):
    assert env.client.post("/call", json={"number": number}, headers=AUTH).status_code == 403
    assert place(env, number=number).status_code == 403
    assert place(env, headers=AGENT, number=number).status_code == 403
    assert env.router.placed == []
    refusals = [x for x in rows(env) if x["event"] == "refused"]
    assert refusals and all(x["reason"] == "emergency_number" for x in refusals)
