"""The API of Settings > Memories > Learned capabilities: the switch, the options, the kinds of request seen with their card, the
verdict the person chooses, forgetting one kind and clearing everything."""
import json

import pytest

from serve.learned_api import LearnedApi, LearnedError
from tadamoo.learned import kinds
from tadamoo.learned.capture import file_trace
from tadamoo.learned.store import DEFAULTS


def call_trace(number, turns=3, ts=1_800_000_000.0):
    def step(n, name, arguments, result):
        return {"n": n, "call_id": f"call_{n}", "name": name, "arguments": arguments, "result": json.dumps(result), "json": result, "status": "completed",
                "decision": "executed", "effect": "irreversible", "outward": False, "tool": "sig", "turn": n, "untrusted": False}
    request = f"chiama il {number} per la conferma"
    return {"id": f"trc_{number}", "ts": ts, "request": request, "signature": kinds.signature(request), "result": "done", "turns": turns, "tokens": 800,
            "reasoning_chars": 200, "written_chars": 40, "seconds": 9.0, "state": {}, "settled": False,
            "steps": [step(1, "phone_call", {"number": number, "purpose": "conferma"}, {"call_id": "c" + number[-3:], "status": "calling"}),
                      step(2, "phone_close", {"call_id": "c" + number[-3:]}, {"status": "ended", "transcript": "ok"})]}


@pytest.fixture
def api(tmp_path):
    made = LearnedApi(tmp_path / "learned")
    made.library.clock = lambda: 1_800_000_100.0
    return made


SIGNATURE = kinds.signature("chiama il 3331234567 per la conferma")


def test_a_new_library_is_off_and_empty_and_reading_it_writes_nothing(api, tmp_path):
    seen = api.overview()
    assert seen["settings"] == {k: DEFAULTS[k] for k in ("enabled", "traces_needed", "min_saved_turns", "max_params", "max_open_params", "max_dispersion")}
    assert seen["settings"]["enabled"] is False and seen["ranges"]["traces_needed"] == [2, 5]
    assert (seen["taught"], seen["not_taught"], seen["kinds"], seen["pieces"]) == (0, {}, [], [])
    assert not (tmp_path / "learned").exists()


def test_the_switch_and_the_options_are_set_and_a_bad_value_changes_nothing(api):
    assert api.post("settings", {"enabled": True})["settings"]["enabled"] is True
    assert api.post("settings", {"traces_needed": 2, "max_params": 6})["settings"]["traces_needed"] == 2
    for bad in ({"traces_needed": 9}, {"enabled": "yes"}, {"min_saved_turns": 1.5}, {}, {"trace_days": 3}):
        with pytest.raises(LearnedError):
            api.post("settings", bad)
    assert api.overview()["settings"] == {**{k: DEFAULTS[k] for k in api.overview()["settings"]}, "enabled": True, "traces_needed": 2, "max_params": 6}
    with pytest.raises(LearnedError):
        api.post("erase_disk", {})


def test_a_kind_of_request_is_shown_with_its_numbers_its_verdict_and_why(api):
    api.post("settings", {"enabled": True})
    for i, number in enumerate(("3331234567", "3479876543")):
        file_trace(api.library, call_trace(number, ts=1_800_000_000.0 + i))
    file_trace(api.library, {**call_trace("3205551234"), "result": "stalled"})
    seen = api.overview()
    assert (seen["taught"], seen["not_taught"]) == (2, {"not_done": 1})
    only = seen["kinds"][0]
    assert (only["signature"], only["count"], only["traces"], only["verdict"], only["reason"], only["forced"]) == (SIGNATURE, 2, 2, "direct", "", False)
    assert only["request"].startswith("chiama il 347") and only["measures"]["turns"] == 3 and only["measures"]["saved_direct"] == 2
    assert only["measures"]["tools"] == ["phone_call", "phone_close"] and only["measures"]["irreversible"] is True and "reasoning_tokens" not in only["measures"]


def test_the_person_sets_the_verdict_and_gives_it_back(api):
    api.post("settings", {"enabled": True})
    file_trace(api.library, call_trace("3331234567"))
    chosen = api.post("verdict", {"signature": SIGNATURE, "verdict": "offer"})["kinds"][0]
    assert (chosen["verdict"], chosen["forced"], chosen["computed"], chosen["traces"]) == ("offer", True, "direct", 1)
    refused = api.post("verdict", {"signature": SIGNATURE, "verdict": "no"})["kinds"][0]
    assert (refused["verdict"], refused["traces"], refused["count"]) == ("no", 0, 1)                    # not to be learned: its steps go, its numbers stay
    back = api.post("verdict", {"signature": SIGNATURE, "verdict": ""})["kinds"][0]
    assert (back["verdict"], back["forced"]) == ("direct", False)
    for bad in ({"signature": SIGNATURE, "verdict": "wait"}, {"signature": "never seen", "verdict": "no"}, {"verdict": "no"}):
        with pytest.raises(LearnedError):
            api.post("verdict", bad)


def test_one_kind_is_forgotten_and_everything_is_cleared_only_with_the_confirmation(api):
    api.post("settings", {"enabled": True})
    file_trace(api.library, call_trace("3331234567"))
    with pytest.raises(LearnedError):
        api.post("clear", {})
    assert len(api.overview()["kinds"]) == 1
    assert api.post("forget", {"signature": SIGNATURE})["kinds"] == []
    with pytest.raises(LearnedError):
        api.post("forget", {"signature": SIGNATURE})
    file_trace(api.library, call_trace("3479876543"))
    cleared = api.post("clear", {"confirm": True})
    assert (cleared["kinds"], cleared["taught"], cleared["settings"]["enabled"]) == ([], 0, True)


# -- the routes on the server itself ---------------------------------------------------------------------------

import copy
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from serve import handler
from serve.engine.mock import MockEngine
from serve.frontend import ChatTemplate
from serve.handler import serve
from serve.service import Service
from serve.util.text import ByteTokenizer
from tadamoo.agent_loop import AgentLoop
from tadamoo.learned.capture import for_agent
from tadamoo.tools import create_standard_tool_registry

ROOT = Path(__file__).resolve().parents[2]
REQUEST = "scrivi il verbale in verbale.txt e la copia in copia.txt"


class Scripted:
    def __init__(self, *steps):
        self.steps = list(steps)

    def chat_completion(self, messages, tools=None, **kwargs):
        return copy.deepcopy(self.steps.pop(0))


def _write(path, call_id):
    return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
        {"id": call_id, "type": "function", "function": {"name": "write_file", "arguments": json.dumps({"path": path, "content": "testo del verbale"})}}]}}]}


class Routes(unittest.TestCase):
    """The routes on this PC's own server, and a conversation that writes to the same folder the page reads."""

    @classmethod
    def setUpClass(cls):
        tok = ByteTokenizer()
        cls.svc = Service(MockEngine(tok, "</think>\n\nok", max_context=32768), tok, ChatTemplate.from_file(ROOT / "serve" / "chat_template.jinja"))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name) / "learned"
        cls.patch = mock.patch.object(handler, "_LEARNED", LearnedApi(cls.root))
        cls.patch.start()
        cls.httpd = serve(cls.svc, port=0)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.patch.stop()
        cls.tmp.cleanup()

    def call(self, method, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"} if method == "POST" else {}
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + path, data=data, headers=headers, method=method), timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def task(self):
        """One request done by a real agent loop whose library is the folder the page reads."""
        ws = Path(self.tmp.name) / "ws"
        ws.mkdir(exist_ok=True)
        registry, _ = create_standard_tool_registry(ws)
        agent = AgentLoop(client=Scripted(_write("verbale.txt", "call_1"), _write("copia.txt", "call_2"),
                                          {"choices": [{"message": {"role": "assistant", "content": "fatto"}}]}), tool_registry=registry)
        agent.capture = for_agent(agent, self.root, ws)
        agent.run(REQUEST)

    def test_the_switch_set_from_the_page_is_what_a_conversation_obeys(self):
        self.assertEqual(self.call("GET", "/api/learned")[1]["settings"]["enabled"], False)
        self.task()
        self.assertFalse(self.root.exists())                                             # off: a task leaves nothing
        status, seen = self.call("POST", "/api/learned/settings", {"enabled": True})
        self.assertEqual((status, seen["settings"]["enabled"]), (200, True))
        self.task()
        status, seen = self.call("GET", "/api/learned")
        self.assertEqual((status, seen["taught"], [k["signature"] for k in seen["kinds"]]), (200, 1, [kinds.signature(REQUEST)]))
        self.assertEqual((seen["kinds"][0]["traces"], seen["kinds"][0]["measures"]["tools"]), (1, ["write_file", "write_file"]))
        status, seen = self.call("POST", "/api/learned/verdict", {"signature": kinds.signature(REQUEST), "verdict": "no"})
        self.assertEqual((status, seen["kinds"][0]["verdict"], seen["kinds"][0]["traces"]), (200, "no", 0))
        self.task()                                                                      # the person said not to learn it: numbers only
        seen = self.call("GET", "/api/learned")[1]
        self.assertEqual((seen["kinds"][0]["count"], seen["kinds"][0]["traces"]), (2, 0))
        self.assertEqual(self.call("POST", "/api/learned/clear", {"confirm": True})[1]["kinds"], [])
        self.assertEqual(self.call("POST", "/api/learned/settings", {"enabled": False})[1]["settings"]["enabled"], False)

    def test_bad_requests_are_refused_with_a_sentence(self):
        status, body = self.call("POST", "/api/learned/settings", {"traces_needed": 40})
        self.assertEqual((status, body["error"]["type"]), (400, "learned"))
        self.assertIn("traces_needed", body["error"]["message"])
        self.assertEqual(self.call("POST", "/api/learned/clear", {})[0], 400)
        self.assertEqual(self.call("POST", "/api/learned/settings", [1, 2])[0], 400)
        self.assertEqual(self.call("POST", "/api/learned/nothing", {})[0], 400)

    def test_a_connection_from_away_is_refused(self):
        with mock.patch.object(handler.settings, "is_loopback", lambda address: False):
            self.assertEqual(self.call("GET", "/api/learned")[0], 403)
            self.assertEqual(self.call("POST", "/api/learned/settings", {"enabled": True})[0], 403)
        self.assertFalse(LearnedApi(self.root).overview()["settings"]["enabled"])
