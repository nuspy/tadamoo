"""The telephony checks of tests/QUEUE_live_calls.md. By default they run against an in-process stand-in of the callAPIcall service (tests/fake_services.py): the client, the greeting with its
AI disclosure and the hang-up are the real ones, no line is touched and nothing dials. With TADAMOO_LIVE_CALLS=1 (and TADAMOO_LIVE_CALL_NUMBER, CALLAPICALL_TOKEN) the same tests go to the real
service and ring the owner's own number; that needs the owner's explicit go."""
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_services import FakeCallAPICall
from tadamoo.integrations.call_api_client import CallAPICallClient, build_greeting, has_ai_disclosure

LIVE = os.environ.get("TADAMOO_LIVE_CALLS") == "1"
FAKE_NUMBER = "+39 0166 123456"


@pytest.fixture
def fake():
    if LIVE:
        yield None
        return
    f = FakeCallAPICall()
    yield f
    f.close()


@pytest.fixture
def client(fake):
    return CallAPICallClient.from_environment() if LIVE else CallAPICallClient(fake.url, token=fake.token)


@pytest.fixture
def number():
    if not LIVE:
        return FAKE_NUMBER
    value = os.environ.get("TADAMOO_LIVE_CALL_NUMBER")
    if not value:
        pytest.skip("TADAMOO_LIVE_CALL_NUMBER is not set")
    return value


def _place(client, number, purpose):
    greeting = build_greeting("il proprietario di questo telefono", purpose)
    assert has_ai_disclosure(greeting)
    res = client.place_call(number, greeting)
    assert res.get("status") == "calling", res
    return res["call_id"]


def test_service_reachable_and_authenticated(client, fake):
    assert client.is_available()
    assert client.state("_probe") is None  # unknown id: reachable, no call involved
    if fake:
        assert fake.placed == []
        wrong = CallAPICallClient(fake.url, token="not-the-token")
        assert wrong.state("_probe") is None and wrong.place_call(FAKE_NUMBER, build_greeting("x", "y")).get("status") != "calling"
        assert fake.placed == []


def test_single_call_with_ai_disclosure_and_hangup(client, number, fake):
    call_id = _place(client, number, "Questa è una chiamata di prova del sistema TaDaMoo.")
    try:
        if LIVE:
            time.sleep(5)
        assert "assistant:" in (client.get_call_transcript(call_id) or "")
    finally:
        assert client.hangup(call_id)
    assert client.state(call_id)["status"] == "ended"
    if fake:
        assert len(fake.placed) == 1 and has_ai_disclosure(fake.placed[0]["greeting"])


def test_say_and_hear_roundtrip(client, number, fake):
    call_id = _place(client, number, "Verifico il collegamento audio.")
    try:
        assert client.say(call_id, "Riesci a sentirmi?")
        heard = client.heard(call_id, after=-1, timeout_s=30)
        assert heard is not None and "index" in heard
    finally:
        client.hangup(call_id)
    if fake:
        assert fake.said == ["Riesci a sentirmi?"]


def test_hangup_is_idempotent(client, number, fake):
    call_id = _place(client, number, "Prova di chiusura.")
    assert client.hangup(call_id)
    assert client.hangup(call_id)
    assert client.state(call_id)["status"] == "ended"
    if fake:
        assert len(fake.placed) == 1                       # the second hang-up did not call again
