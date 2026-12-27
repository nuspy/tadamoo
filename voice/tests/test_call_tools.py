"""The read-only tools of a call's direct brain: the calendar tool, what the brain is told about it, the loop that runs the tools the model asks for (on a stand-in
for TaDaMoo's API and on a loopback server that streams tool calls), and that the call service gives them to the direct brain only when the person chose them."""
import http.server
import json
import threading

import pytest

from callbridge import call_brain, call_service, call_tools
from callbridge.brains import DirectBrain
from callbridge.call_brain import Caller, make_brain, note_for
from callbridge.call_tools import CallTools
from callbridge.config import Config
from callbridge.tadamoo_api import TadamooApi
from fakes import FakeApi

EVENTS = [{"id": "g:1", "provider": "google", "title": "Dentist", "start": "2026-12-15T09:00:00+01:00", "end": "2026-12-15T10:00:00+01:00",
           "organizer": "boss@example.com", "meeting_url": "https://meet.example.com/secret"}]


# ---- the tool -------------------------------------------------------------------------------------------------------------------------------

def test_the_calendar_gives_title_start_and_end_and_nothing_else():
    seen = []
    tools = CallTools(Config(), ("calendar",), fetch=lambda days: (seen.append(days), EVENTS)[1])
    out = json.loads(tools.run("read_calendar", '{"days": 3}'))
    assert seen == [3]
    assert out["events"] == [{"title": "Dentist", "start": "2026-12-15T09:00:00+01:00", "end": "2026-12-15T10:00:00+01:00"}]      # no organizer, no meeting link


@pytest.mark.parametrize("given,days", [('{"days": 99}', 14), ('{"days": 0}', 1), ('{"days": "x"}', 7), ("", 7), ("not json", 7), ('{"days": true}', 7)])
def test_the_days_are_kept_in_range_and_a_bad_argument_is_the_default(given, days):
    seen = []
    CallTools(Config(), ("calendar",), fetch=lambda d: (seen.append(d), [])[1]).run("read_calendar", given)
    assert seen == [days]


def test_a_calendar_that_cannot_be_read_is_said_in_a_line_and_not_raised():
    def broken(days):
        raise OSError("the calendar answered 503")
    out = json.loads(CallTools(Config(), ("calendar",), fetch=broken).run("read_calendar", "{}"))
    assert out == {"error": "the calendar cannot be read now"}


def test_a_tool_that_was_not_chosen_or_does_not_exist_is_refused():
    assert "error" in json.loads(CallTools(Config(), (), fetch=lambda d: EVENTS).run("read_calendar", "{}"))
    assert "error" in json.loads(CallTools(Config(), ("calendar",), fetch=lambda d: EVENTS).run("run_shell", "{}"))
    assert CallTools(Config(), ("shell", "calendar")).names == ("calendar",)
    assert [s["function"]["name"] for s in CallTools(Config(), ("calendar",)).schemas()] == ["read_calendar"]


def test_the_calendar_is_read_from_the_voice_services_own_route_with_its_token():
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            body = json.dumps({"events": EVENTS}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        cfg = Config(control_host="0.0.0.0", control_port=httpd.server_address[1], control_auth_token="tok")
        assert call_tools.fetch_events(cfg, 5) == EVENTS
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert seen == [("/calendar/events?days=5", "Bearer tok")]


# ---- what the brain is told -----------------------------------------------------------------------------------------------------------------

def test_the_note_names_the_tools_and_keeps_the_permissions_as_the_limit():
    caller = Caller("+1", True, False, "Anna", granted=("share the calendar",))
    text = note_for(caller, read_tools=("calendar",))
    assert "read_calendar" in text and "limited by the permissions above" in text and "no tools" not in text
    assert "no tools" in note_for(caller)
    assert "read_calendar" in note_for(Caller("+2", True, True, "Owner"), read_tools=("calendar",))
    assert "no tools in this call, only conversation" in note_for(Caller("+2", True, True, "Owner"))


class Inner:
    def __init__(self, mode):
        self.mode = mode


def test_the_agent_has_all_its_tools_so_the_note_lists_no_read_tools_for_it():
    owner = Caller("+2", True, True, "Owner")
    agent = make_brain(Config(brain_mode="harness", brain_tools=("calendar",)), owner, [], lambda: Inner("direct"), lambda: Inner("harness"))
    agent.voice_heard({"contact": {"is_self": True}, "confident": True})                    # the voice is the owner's too
    assert agent._inner.mode == "harness" and "read_calendar" not in agent.note
    direct = make_brain(Config(brain_mode="harness", brain_tools=("calendar",)), Caller("+3", True, False, "Anna"), [], lambda: Inner("direct"), lambda: Inner("harness"))
    assert direct._inner.mode == "direct" and "read_calendar" in direct.note
    assert "read_calendar" not in make_brain(Config(), Caller("+3"), [], lambda: Inner("direct"), lambda: Inner("harness")).note


def test_the_call_service_gives_the_direct_brain_the_tools_only_when_they_were_chosen():
    plain = call_service.CallService(Config(), None, policy=object())._direct_brain()
    assert plain.tools is None
    chosen = call_service.CallService(Config(call_overrides={"brain_tools": ("calendar",)}), None, policy=object())._direct_brain()
    assert isinstance(chosen.tools, CallTools) and chosen.tools.names == ("calendar",)
    assert call_brain.identify("", store=type("S", (), {"match_phone": lambda self, n: None})()).known is False


# ---- the loop ---------------------------------------------------------------------------------------------------------------------------------

class ToolApi(FakeApi):
    """TaDaMoo's API for a brain with tools: each request answers with the next scripted turn, a list of ("text", piece) and ("tool_calls", [...])."""

    def __init__(self, turns):
        super().__init__()
        self.turns = list(turns)
        self.requests = []

    def chat_events(self, messages, max_tokens=400, timeout=120.0, temperature=None, extra=None):
        self.requests.append((messages, extra))
        yield from self.turns.pop(0)


def ask_for_calendar(call_id="c1"):
    return ("tool_calls", [{"id": call_id, "name": "read_calendar", "arguments": '{"days": 2}'}])


def tool_brain(api, fetch=lambda days: EVENTS):
    brain = DirectBrain(Config(default_lang="en"), api)
    brain.tools = CallTools(Config(), ("calendar",), fetch=fetch)
    return brain


def test_the_model_asks_for_the_calendar_gets_it_and_answers_from_it():
    api = ToolApi([[ask_for_calendar()], [("text", "He is at the dentist at nine.")]])
    brain = tool_brain(api)
    assert "".join(brain.respond_stream("is he free tomorrow morning?", "remote")) == "He is at the dentist at nine."
    first, second = api.requests
    assert first[1]["tools"][0]["function"]["name"] == "read_calendar"
    assert [m["role"] for m in second[0][-2:]] == ["assistant", "tool"]
    assert second[0][-2]["tool_calls"][0]["function"] == {"name": "read_calendar", "arguments": '{"days": 2}'}
    assert second[0][-1]["tool_call_id"] == "c1" and "Dentist" in second[0][-1]["content"] and "secret" not in second[0][-1]["content"]


def test_what_was_said_before_the_tool_is_spoken_and_the_history_keeps_the_words_only():
    api = ToolApi([[("text", "Let me look. "), ask_for_calendar()], [("text", "He is free.")]])
    brain = tool_brain(api)
    assert "".join(brain.respond_stream("free?", "remote")) == "Let me look. He is free."
    assert brain._history[-2:] == [{"role": "user", "content": "free?"}, {"role": "assistant", "content": "Let me look. He is free."}]


def test_a_model_that_keeps_asking_is_stopped_and_the_last_request_has_no_tools():
    api = ToolApi([[ask_for_calendar(f"c{i}")] for i in range(call_tools.MAX_ROUNDS)] + [[("text", "I cannot tell.")]])
    brain = tool_brain(api)
    assert "".join(brain.respond_stream("free?", "remote")) == "I cannot tell."
    assert len(api.requests) == call_tools.MAX_ROUNDS + 1
    assert all("tools" in extra for _, extra in api.requests[:-1]) and "tools" not in api.requests[-1][1]


def test_a_brain_without_tools_talks_through_the_plain_stream():
    api = FakeApi()
    api.pieces = ["Hello there. "]
    brain = DirectBrain(Config(default_lang="en"), api)
    assert "".join(brain.respond_stream("hi", "remote")) == "Hello there. "
    assert "tools" not in api.extra


def test_a_calendar_that_fails_still_lets_the_model_answer():
    def broken(days):
        raise OSError("down")
    api = ToolApi([[ask_for_calendar()], [("text", "I cannot see the calendar now.")]])
    brain = tool_brain(api, broken)
    assert "".join(brain.respond_stream("free?", "remote")) == "I cannot see the calendar now."
    assert "cannot be read" in api.requests[1][0][-1]["content"]


# ---- the client that streams tool calls -------------------------------------------------------------------------------------------------------

def chunk(delta):
    return b"data: " + json.dumps({"choices": [{"delta": delta}]}).encode() + b"\n\n"


@pytest.fixture
def stream_server():
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for part in (chunk({"content": "One moment. "}),
                         chunk({"tool_calls": [{"index": 0, "id": "c9", "function": {"name": "read_cal", "arguments": ""}}]}),
                         chunk({"tool_calls": [{"index": 0, "function": {"name": "endar", "arguments": '{"days"'}}]}),
                         chunk({"tool_calls": [{"index": 0, "function": {"arguments": ": 2}"}}]}),
                         b"data: [DONE]\n\n"):
                self.wfile.write(part)
            self.wfile.flush()

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1], seen
    httpd.shutdown()
    httpd.server_close()


def test_the_stream_gives_the_text_then_the_tool_calls_put_together(stream_server):
    port, seen = stream_server
    api = TadamooApi(f"http://127.0.0.1:{port}")
    events = list(api.chat_events([{"role": "user", "content": "hi"}], extra={"tools": call_tools.schemas(("calendar",))}))
    assert events == [("text", "One moment. "), ("tool_calls", [{"id": "c9", "name": "read_calendar", "arguments": '{"days": 2}'}])]
    assert seen[0]["tools"][0]["function"]["name"] == "read_calendar"
    assert list(api.chat_stream([{"role": "user", "content": "hi"}])) == ["One moment. "]               # the plain stream is the text alone
