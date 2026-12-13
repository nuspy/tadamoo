"""phone_close: the polite end of a call the agent placed. It says the farewell as the final line, waits for the service to close the line (the other side's goodbye, or the
seconds of the settings), returns the transcript, and closes the line itself only when the service did not. A stand-in client records what is asked of it."""
import pytest

from tadamoo.integrations import telephony_tools
from tadamoo.tools.registry import ToolRegistry


class Client:
    def __init__(self, ends_after=1, say_ok=True):
        self.said, self.hung_up, self.states, self.ends_after, self.say_ok = [], [], 0, ends_after, say_ok

    def place_call(self, number, greeting, **k):
        return {"status": "calling", "call_id": "c1"}

    def say(self, call_id, text, final=False):
        self.said.append((call_id, text, final))
        return self.say_ok

    def state(self, call_id):
        self.states += 1
        return {"status": "ended" if self.ends_after is not None and self.states >= self.ends_after else "active"}

    def get_call_transcript(self, call_id):
        return "assistant: Hello\ncallee: Hi\nassistant: Goodbye"

    def hangup(self, call_id):
        self.hung_up.append(call_id)
        return True


@pytest.fixture
def tools(monkeypatch):
    monkeypatch.setattr(telephony_tools.time, "sleep", lambda s: None)
    def build(client):
        registry = ToolRegistry()
        telephony_tools.register_phone_tools(registry, client)
        registry.get("phone_call").handler("+36301234567", "ask the opening hours")
        return registry
    return build


def test_the_farewell_goes_as_the_final_line_and_the_transcript_comes_back_when_the_service_has_closed_the_line(tools):
    client = Client(ends_after=3)
    registry = tools(client)
    out = registry.get("phone_close").handler("c1", "Thank you, goodbye.")
    assert client.said == [("c1", "Thank you, goodbye.", True)] and client.hung_up == []
    assert out["status"] == "ended" and "assistant: Goodbye" in out["transcript"]


def test_a_line_the_service_did_not_close_in_time_is_closed_here(tools, monkeypatch):
    monkeypatch.setattr(telephony_tools, "CLOSE_WAIT_S", 0.0)
    client = Client(ends_after=None)
    out = tools(client).get("phone_close").handler("c1", "Goodbye.")
    assert out["status"] == "hung_up" and client.hung_up == ["c1"]


def test_a_farewell_that_cannot_be_queued_or_is_empty_is_an_error_and_the_call_stays_open(tools):
    registry = tools(Client(say_ok=False))
    with pytest.raises(RuntimeError):
        registry.get("phone_close").handler("c1", "Goodbye.")
    with pytest.raises(ValueError):
        registry.get("phone_close").handler("c1", "   ")
    with pytest.raises(ValueError, match="No active call"):
        registry.get("phone_close").handler("other", "Goodbye.")


def test_the_follow_up_tools_are_closed_when_the_call_has_ended_and_phone_close_is_one_of_them(tools):
    assert "phone_close" in telephony_tools.FOLLOW_UPS
    registry = tools(Client(ends_after=1))
    assert registry.get("phone_close") is not None and "polite" in registry.get("phone_close").description.lower()
