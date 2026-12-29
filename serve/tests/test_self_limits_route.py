"""GET and POST /api/self-limits and POST /api/self-limits/decide: the switch of the limits the model reports and their list, changed from this PC only.
POST /api/self-limits/study and /api/self-limits/proposal, GET /api/self-limits/proposal: the study of a limit and the person's answer to its proposal."""
import json
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from serve import handler, userdata
from serve.engine.mock import MockEngine
from serve.frontend import ChatTemplate
from serve.handler import serve
from serve.service import Service
from serve.util.text import ByteTokenizer
from tadamoo import selflimits

ROOT = Path(__file__).resolve().parents[2]


class SelfLimitsRoute(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tok = ByteTokenizer()
        cls.svc = Service(MockEngine(tok, "</think>\n\nok", max_context=32768), tok, ChatTemplate.from_file(ROOT / "serve" / "chat_template.jinja"))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.patch = mock.patch.object(userdata, "path", lambda *parts: Path(cls.tmp.name).joinpath(*parts))
        cls.patch.start()
        cls.httpd = serve(cls.svc, port=0)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.patch.stop()
        cls.tmp.cleanup()

    def call(self, method, payload=None, path="/api/self-limits"):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(self.base + path, data=data, headers={"Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_1_it_is_on_by_default_and_the_choice_to_turn_it_off_is_kept_in_its_own_folder(self):
        self.assertEqual(self.call("GET"), (200, {"on": True, "limits": [], "copy": False, "sync": {}}))      # no self-development copy is set up here
        self.assertEqual(self.call("POST", {"on": False}), (200, {"on": False}))
        self.assertFalse(self.call("GET")[1]["on"])
        self.assertTrue((Path(self.tmp.name) / selflimits.DIR / selflimits.SWITCH).is_file())
        self.assertFalse(selflimits.prefs(Path(self.tmp.name) / selflimits.DIR).read())                # the file a conversation reads: off for the next one too
        self.assertEqual(self.call("POST", {"on": True}), (200, {"on": True}))
        for bad in ({"on": "yes"}, {}, {"on": 1}):
            status, body = self.call("POST", bad)
            self.assertEqual((status, body["error"]["type"]), (400, "self-limits"))

    def test_2_what_a_conversation_reported_is_listed_and_the_person_takes_it_off(self):
        limits = selflimits.Limits(Path(self.tmp.name) / selflimits.DIR)
        key = limits.report("missing", "Add a contact to the phone book", "phonebook_add", "write the file from the shell")["key"]
        limits.report("missing", "Add a contact", "phonebook_add")
        rows = self.call("GET")[1]["limits"]
        self.assertEqual([(r["key"], r["times"], r["state"], r["alternative"]) for r in rows], [(key, 2, "open", "write the file from the shell")])
        limits.decide(key, "other")                                                                    # what the person chose in the Chat
        self.assertEqual(self.call("GET")[1]["limits"][0]["state"], "other")
        status, body = self.call("POST", {"key": key, "state": "dismissed"}, "/api/self-limits/decide")
        self.assertEqual((status, body["limits"][0]["state"]), (200, "dismissed"))
        self.assertEqual(self.call("POST", {"key": "missing.nothing", "state": "dismissed"}, "/api/self-limits/decide")[0], 404)
        for bad in ({"key": key}, {"key": key, "state": "study"}, {"key": key, "state": "other"}, {"state": "open"}):      # the choice is made in the Chat
            self.assertEqual(self.call("POST", bad, "/api/self-limits/decide")[0], 400)
        self.assertEqual(self.call("POST", {"key": key, "state": "open"}, "/api/self-limits/decide")[1]["limits"][0]["state"], "open")

    def test_3_a_connection_from_away_cannot_change_them(self):
        with mock.patch.object(handler.settings, "is_loopback", lambda address: False):
            self.assertEqual(self.call("POST", {"on": False})[0], 403)
            self.assertEqual(self.call("POST", {"key": "x", "state": "dismissed"}, "/api/self-limits/decide")[0], 403)
            self.assertEqual(self.call("POST", {"key": "x"}, "/api/self-limits/study")[0], 403)
            self.assertEqual(self.call("POST", {"key": "x", "decision": "accept"}, "/api/self-limits/proposal")[0], 403)
            self.assertEqual(self.call("POST", {"action": "sync"}, "/api/self-limits/copy")[0], 403)

    def test_3b_the_copy_route_says_when_no_copy_is_set_up_and_when_nothing_waits(self):
        self.assertEqual(self.call("POST", {"action": "sync"}, "/api/self-limits/copy")[0], 404)        # no self-development copy here
        self.assertEqual(self.call("POST", {"action": "answer", "choices": {}}, "/api/self-limits/copy")[0], 404)
        self.assertEqual(self.call("POST", {"action": "push"}, "/api/self-limits/copy")[0], 400)

    def test_4_a_study_is_started_its_proposal_is_read_and_the_person_accepts_or_refuses_it(self):
        from serve.self_study import Studies
        folder, src = Path(self.tmp.name) / selflimits.DIR, Path(self.tmp.name) / "sources"
        (src / "tadamoo" / "tools").mkdir(parents=True)
        (src / "tests").mkdir()
        proposal = {"title": "greet", "analysis": "there is no greeting", "plan": "add it", "tests": ["pytest tests/test_greet.py"], "risks": [],
                    "capability": {"name": "greet", "what": "Greets the person.", "when": "the person asks to be greeted", "tools": ["greet"]}, "changes": [
            {"path": "tadamoo/tools/greet.py", "kind": "new", "explanation": "the tool", "content": "NAME = 'greet'\n\n\ndef greet():\n    return 'hello'\n"},
            {"path": "tests/test_greet.py", "kind": "new", "explanation": "its test", "content": "import importlib.util, pathlib\n\n\ndef test_greet():\n    assert True\n"}]}

        class Model:
            def __init__(self, *replies):
                self.replies = list(replies)

            def chat_completion(self, messages, **kw):
                return self.replies.pop(0)
        author = {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "propose", "arguments": json.dumps(proposal)}}]}}]}
        judge = {"choices": [{"message": {"role": "assistant", "content": json.dumps({"verdict": "approve", "summary": "it greets", "problems": [], "risks": [], "risk_class": 1})}}]}
        models = {"self_author": Model(author), "self_judge": Model(judge)}
        key = selflimits.Limits(folder).report("missing", "Greet the person", "greet", "write it by hand")["key"]
        with mock.patch.object(handler, "_STUDIES", Studies(folder, lambda function: models[function], lambda function: function, root=src)):
            self.assertEqual(self.call("POST", {"key": "missing.nothing"}, "/api/self-limits/study")[0], 404)
            self.assertEqual(self.call("POST", {}, "/api/self-limits/study")[0], 400)
            self.assertEqual(self.call("GET", path="/api/self-limits/proposal?key=" + key)[0], 404)                # nothing proposed yet
            self.assertEqual(self.call("POST", {"key": key, "decision": "accept"}, "/api/self-limits/proposal")[0], 404)
            status, body = self.call("POST", {"key": key}, "/api/self-limits/study")
            row = next(r for r in body["limits"] if r["key"] == key)
            self.assertEqual((status, row["state"]), (200, "study"))                                                # starting a study asks for the development
            for _ in range(300):
                row = next(r for r in self.call("GET")[1]["limits"] if r["key"] == key)
                if row["state"] == "proposed":
                    break
                time.sleep(0.1)
            self.assertEqual((row["state"], row["study"]["state"], row["proposal"]["title"], row["proposal"]["verdict"], row["proposal"]["tests_passed"]), ("proposed", "ready", "greet", "approve", True))
            status, whole = self.call("GET", path="/api/self-limits/proposal?key=" + key)
            self.assertEqual((status, whole["proposal"]["analysis"], whole["judge"]["summary"], whole["models"]), (200, "there is no greeting", "it greets", {"author": "self_author", "judge": "self_judge"}))
            self.assertIn("+def greet():", whole["proposal"]["changes"][0]["diff"])
            self.assertEqual((whole["proposal"]["capability"]["id"], whole["proposal"]["changes"][-1]["path"]), ("greet", "tadamoo/selfmade_register.py"))      # what the harness will know
            self.assertEqual(self.call("POST", {"key": key, "decision": "install"}, "/api/self-limits/proposal")[0], 400)
            status, body = self.call("POST", {"key": key, "decision": "accept"}, "/api/self-limits/proposal")
            self.assertEqual((status, next(r for r in body["limits"] if r["key"] == key)["state"]), (200, "accepted"))
            self.assertFalse((src / "tadamoo" / "tools" / "greet.py").exists())                                     # a yes installs nothing
            status, body = self.call("POST", {"key": key, "decision": "refuse"}, "/api/self-limits/proposal")
            self.assertEqual(next(r for r in body["limits"] if r["key"] == key)["state"], "other")


if __name__ == "__main__":
    unittest.main()
