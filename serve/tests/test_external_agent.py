"""Programs outside TaDaMoo on its own port: the agent answers them, one conversation per program, the final answer only (no GPU)."""
from __future__ import annotations

import json
import socket
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from serve import api_shapes, external_agent, handler  # noqa: E402
from serve.engine.mock import MockEngine  # noqa: E402
from serve.frontend import ChatTemplate  # noqa: E402
from serve.handler import serve  # noqa: E402
from serve.service import Service  # noqa: E402
from serve.util.text import ByteTokenizer  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


class FakeSessions:
    """The session manager as the agent bridge uses it: each message gets the events `script` gives for it."""

    def __init__(self, script=None):
        self.script = script or (lambda text: [{"event": "delta", "kind": "content", "text": "draft"},
                                               {"event": "agent", "data": {"type": "assistant", "content": "agent says " + text}},
                                               {"event": "done"}])
        self.records, self.events_of, self.sent, self.answers, self.created = {}, {}, [], [], []

    def create(self, workspace, mode="default", title="", **kw):
        sid = f"s{len(self.records) + 1}"
        self.records[sid] = {"id": sid, "state": "idle", "mode": mode, "title": title}
        self.events_of[sid] = []
        self.created.append((sid, mode, title))
        return {"id": sid}

    def for_program(self, sid):
        self.records[sid]["program"] = True

    def get(self, sid):
        return self.records[sid]

    def send(self, sid, text):
        self.sent.append((sid, text))
        for ev in self.script(text):
            self.events_of[sid].append({**ev, "seq": len(self.events_of[sid]) + 1})
        return {"session": self.records[sid]}

    def events(self, sid, after=0):
        items = [e for e in self.events_of[sid] if e["seq"] > after]
        return {"events": items, "next": len(self.events_of[sid]), "state": "idle"}

    def answer(self, sid, ask_id, value):
        self.answers.append((sid, ask_id, value))


class Bridge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patches = [mock.patch.object(external_agent.userdata, "path", lambda name: Path(self.tmp.name) / name),
                   mock.patch.object(external_agent, "PROGRAMS", external_agent._Programs()),
                   mock.patch.object(external_agent, "POLL_S", 0.0)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_the_conversation_of_each_request_shape(self):
        chat = {"messages": [{"role": "system", "content": "be brief"}, {"role": "user", "content": "one"},
                             {"role": "assistant", "content": "1"}, {"role": "user", "content": [{"type": "text", "text": "two"}]}]}
        turns = external_agent.turns_of("/v1/chat/completions", chat)
        self.assertEqual([t["role"] for t in turns], ["system", "user", "assistant", "user"])
        self.assertTrue(external_agent.prompt_for(turns, True).endswith("Its message:\ntwo"))
        self.assertIn("[assistant] 1", external_agent.prompt_for(turns, True))
        self.assertNotIn("[assistant] 1", external_agent.prompt_for(turns, False))      # the conversation already holds it
        msgs = external_agent.turns_of("/v1/messages", {"system": "sys", "messages": [{"role": "user", "content": "hi"}]})
        self.assertEqual(msgs[0], {"role": "system", "text": "sys"})
        self.assertEqual(external_agent.turns_of("/v1/responses", {"input": "q"}), [{"role": "user", "text": "q"}])
        self.assertEqual(external_agent.turns_of("/v1/completions", {"prompt": ["p"]}), [{"role": "user", "text": "p"}])
        with self.assertRaises(ValueError):
            external_agent.prompt_for([{"role": "system", "text": "x"}], True)

    def test_one_conversation_per_program_in_the_automatic_mode(self):
        fake = FakeSessions()
        self.assertEqual(external_agent.run(fake, "prog", "hello", lambda: None), "agent says hello")
        self.assertEqual(external_agent.run(fake, "prog", "again", lambda: None), "agent says again")
        self.assertEqual(external_agent.run(fake, "", "alone", lambda: None), "agent says alone")
        self.assertEqual([(c[1]) for c in fake.created], ["auto", "auto"])
        self.assertEqual([s for s, _ in fake.sent], ["s1", "s1", "s2"])
        self.assertTrue(fake.records["s1"]["program"])

    def test_confirmations_are_given_and_questions_are_the_answer(self):
        fake = FakeSessions(lambda text: [{"event": "ask", "mode": "confirm", "id": "a1", "question": "run it?"},
                                          {"event": "agent", "data": {"type": "assistant", "content": "ran"}}, {"event": "done"}])
        self.assertEqual(external_agent.run(fake, "p", "go", lambda: None), "ran")
        self.assertEqual(fake.answers, [("s1", "a1", "confirm")])
        fake = FakeSessions(lambda text: [{"event": "ask", "mode": "choice", "id": "a2", "question": "which file?"}])
        self.assertEqual(external_agent.run(fake, "p2", "go", lambda: None), "which file?")
        fake = FakeSessions(lambda text: [{"event": "blocked", "detail": "no model"}])
        with self.assertRaises(RuntimeError):
            external_agent.run(fake, "p3", "go", lambda: None)

    def test_what_is_internal(self):
        self.assertTrue(api_shapes.is_internal({"User-Agent": "TaDaMoo/1.0"}))
        self.assertTrue(api_shapes.is_internal({"X-Tadamoo-Function": "voice"}))
        self.assertFalse(api_shapes.is_internal({"User-Agent": "claude-cli/1.0", "x-api-key": "k"}))

    def test_the_program_is_named_by_header_or_user(self):
        self.assertEqual(external_agent.program_of({"X-Session-Id": "h"}, {"user": "u"}), "h")
        self.assertEqual(external_agent.program_of({}, {"user": "u"}), "u")
        self.assertEqual(external_agent.program_of({}, {"metadata": {"user_id": "m"}}), "m")
        self.assertEqual(external_agent.program_of({}, {}), "")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Ports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.fake = FakeSessions()
        cls.patches = [mock.patch.object(handler, "_SESSIONS", cls.fake),
                       mock.patch.object(external_agent.userdata, "path", lambda name: Path(cls.tmp.name) / name),
                       mock.patch.object(external_agent, "POLL_S", 0.0)]
        for p in cls.patches:
            p.start()
        tok = ByteTokenizer()
        cls.svc = Service(MockEngine(tok, "</think>\n\nmodel says ok", max_context=4096), tok,
                          ChatTemplate.from_file(ROOT / "serve/chat_template.jinja"))
        cls.svc.engine_port = free_port()
        cls.httpd = serve(cls.svc, port=0)
        cls.main = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.engine = f"http://127.0.0.1:{cls.svc.engine_port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        for p in cls.patches:
            p.stop()
        cls.tmp.cleanup()

    def ask(self, url, body=None, headers=None):
        req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "some-program", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read().decode()
                return r.status, json.loads(raw) if r.headers.get("Content-Type", "").startswith("application/json") else raw
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_a_program_gets_the_agent_on_tadamoos_port(self):
        msgs = [{"role": "user", "content": "hi"}]
        status, body = self.ask(self.main + "/v1/chat/completions", {"messages": msgs, "user": "editor"})
        self.assertEqual(status, 200)
        self.assertEqual(body["choices"][0]["message"]["content"], "agent says hi")
        status, body = self.ask(self.main + "/v1/messages", {"max_tokens": 9, "messages": msgs}, {"X-Session-Id": "claude-like"})
        self.assertEqual((status, body["content"][0]["text"]), (200, "agent says hi"))
        status, body = self.ask(self.main + "/v1/responses", {"input": "hi"})
        self.assertEqual((status, body["output_text"]), (200, "agent says hi"))
        status, body = self.ask(self.main + "/v1/models")
        self.assertEqual(body["data"][0]["id"], external_agent.MODEL)

    def test_a_streamed_answer_is_the_final_one(self):
        status, body = self.ask(self.main + "/v1/chat/completions", {"messages": [{"role": "user", "content": "s"}], "stream": True})
        self.assertEqual(status, 200)
        pieces = [json.loads(line[5:])["choices"][0]["delta"].get("content", "")
                  for line in body.splitlines() if line.startswith("data:") and "[DONE]" not in line and '"choices": []' not in line]
        self.assertEqual("".join(pieces), "agent says s")

    def test_tadamoos_own_pieces_and_the_engine_port_get_the_model(self):
        msgs = [{"role": "user", "content": "hi"}]
        status, body = self.ask(self.main + "/v1/chat/completions", {"messages": msgs}, {"User-Agent": "TaDaMoo/1.0"})
        self.assertEqual(body["choices"][0]["message"]["content"], "model says ok")
        status, body = self.ask(self.engine + "/v1/chat/completions", {"messages": msgs})
        self.assertEqual(body["choices"][0]["message"]["content"], "model says ok")


if __name__ == "__main__":
    unittest.main()
