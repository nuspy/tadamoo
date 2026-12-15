"""The sample of a voice to clone, on TaDaMoo's side: the upload relayed to the voice service unread (this PC only), the removal a voice may ask through
the proxy with its body checked, and the routes in the handler. No server or voice service is started."""
import unittest
from pathlib import Path
from unittest import mock

from serve import voice_clone_sample, voice_proxy

ROOT = Path(__file__).resolve().parents[2]
HANDLER = (ROOT / "serve" / "handler.py").read_text(encoding="utf-8")


class Handler:
    remote_listener = False

    def __init__(self, ip="127.0.0.1"):
        self.client_address, self.sent, self.discarded = (ip, 0), None, False

    def _discard_body(self):
        self.discarded = True

    def _json(self, status, body):
        self.sent = (status, body)


class RelayTest(unittest.TestCase):
    def test_the_file_goes_to_the_service_as_it_comes_and_only_from_this_pc(self):
        seen = []
        with mock.patch.object(voice_clone_sample.voice_avatar, "relay_upload", lambda h, cap, up: seen.append((cap, up))):
            voice_clone_sample.post(Handler())
            remote = Handler(ip="192.168.1.5")
            voice_clone_sample.post(remote)
            self.assertEqual(remote.sent[0], 403)
            self.assertTrue(remote.discarded)
            listening = Handler()
            listening.remote_listener = True
            voice_clone_sample.post(listening)
            self.assertEqual(listening.sent[0], 403)
        self.assertEqual(seen, [(voice_clone_sample.SAMPLE_MAX, "/voices/clone/upload")])

    def test_the_limit_is_the_services_own(self):
        speech = (ROOT / "voice" / "speech_routes.py").read_text(encoding="utf-8")
        self.assertIn(f"SAMPLE_MAX = {voice_clone_sample.SAMPLE_MAX >> 20} << 20", speech)


class ProxyTest(unittest.TestCase):
    def check(self, method, path, body):
        return voice_proxy.ROUTES[(method, path)](body)

    def test_the_list_takes_no_body_and_the_removal_takes_a_plain_name(self):
        self.assertIsNone(self.check("GET", "/voices/cloned", None))
        self.assertEqual(self.check("POST", "/voices/cloned/delete", {"name": "Ada Lovelace"}), {"name": "Ada Lovelace"})
        for bad in ({}, {"name": ""}, {"name": "../x"}, {"name": "a/b"}, {"name": "x" * 65}, {"name": 3}, {"name": "A", "extra": 1}, [], "A"):
            with self.assertRaises(voice_proxy.Refused, msg=str(bad)):
                self.check("POST", "/voices/cloned/delete", bad)

    def test_the_proxy_does_not_carry_the_upload_itself(self):
        self.assertNotIn(("POST", "/voices/clone/upload"), voice_proxy.ROUTES)        # a file goes through the relay, not as JSON


class HandlerTest(unittest.TestCase):
    def test_the_route_is_served_from_this_pc(self):
        self.assertIn("if path == voice_clone_sample.PATH:", HANDLER)
        self.assertIn("voice_clone_sample.post(self)", HANDLER)


if __name__ == "__main__":
    unittest.main()
