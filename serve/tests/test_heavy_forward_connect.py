"""The provider in the cloud: its connection stays open between requests, and a connection that does not open (the TLS handshake timing out
included) is tried once more, while a request the provider received is never sent twice."""
import unittest

import requests

from serve import heavy_forward as hf


class FakeSession:
    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def post(self, url, **kw):
        self.calls.append((url, kw["timeout"]))
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


class ConnectToTheProvider(unittest.TestCase):
    BASE = "https://provider.example/v1"

    def use(self, session):
        hf._sessions[self.BASE] = session
        self.addCleanup(hf._sessions.pop, self.BASE, None)

    def test_the_connection_is_kept_between_requests(self):
        hf._sessions.pop("https://other.example/v1", None)
        a = hf._session("https://other.example/v1")
        self.addCleanup(hf._sessions.pop, "https://other.example/v1", None)
        self.assertIs(hf._session("https://other.example/v1"), a)

    def test_a_handshake_that_times_out_is_tried_once_more(self):
        s = FakeSession(requests.ReadTimeout(f"HTTPSConnectionPool(host='provider.example', port=443): Read timed out. (read timeout={hf.CONNECT_S})"),
                        "the answer")
        self.use(s)
        self.assertEqual(hf._post(self.BASE, {"messages": []}, "k"), "the answer")
        self.assertEqual([c[1] for c in s.calls], [(hf.CONNECT_S, hf.READ_S)] * 2)

    def test_a_connection_refused_is_tried_once_more_then_reported(self):
        refused = requests.ConnectionError("HTTPSConnectionPool(host='provider.example', port=443): Max retries exceeded (Caused by NewConnectionError)")
        s = FakeSession(refused, refused)
        self.use(s)
        with self.assertRaises(requests.ConnectionError):
            hf._post(self.BASE, {"messages": []}, "k")
        self.assertEqual(len(s.calls), 2)

    def test_an_answer_that_is_late_is_not_asked_again(self):
        s = FakeSession(requests.ReadTimeout(f"Read timed out. (read timeout={hf.READ_S})"), "never")
        self.use(s)
        with self.assertRaises(requests.ReadTimeout):
            hf._post(self.BASE, {"messages": []}, "k")
        self.assertEqual(len(s.calls), 1)                  # the provider may be writing it: a second request would be paid twice


if __name__ == "__main__":
    unittest.main()
