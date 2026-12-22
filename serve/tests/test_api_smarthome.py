"""Settings > Smart Home and the alerts of the camera watch, against the real server (scripted mock engine) with a throw-away user data folder:
the settings document, a password that never comes back, the notice and the question in the list of what waits, the answer read by the program that asked."""
import os
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

from serve import handler, smarthome_api
from serve.tests.test_api_plans import PlansApiBase

URL = "rtsp://192.168.50.236:554/live/ch0"


class SmartHomeApiTest(PlansApiBase):
    def setUp(self):
        self.data = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"TADAMOO_DATA": self.data.name})
        self.env.start()
        handler._ACTIONS = None
        self.start = mock.patch.object(smarthome_api, "start", lambda d: False)
        self.start.start()

    def tearDown(self):
        self.start.stop()
        self.env.stop()
        self.data.cleanup()

    def test_the_settings_are_saved_and_the_password_never_comes_back(self):
        code, body = self.call("GET", "/api/smarthome")
        self.assertEqual((code, body["settings"]["cameras"], body["status"]["running"]), (200, [], False))
        code, body = self.call("POST", "/api/smarthome", {"cameras": [{"id": "c1", "name": "Ingresso", "url": URL, "user": "u", "password": "segreta"}],
                                                          "alarm": {"emergency_call": {"enabled": True, "address": "Nagymező utca 18", "number": "112"}}})
        self.assertEqual(code, 200)
        cam = body["settings"]["cameras"][0]
        self.assertEqual((cam["name"], cam["has_password"], "password" in cam), ("Ingresso", True, False))
        self.assertTrue(body["settings"]["alarm"]["emergency_call"]["enabled"])
        self.assertNotIn("segreta", str(self.call("GET", "/api/smarthome")[1]))
        code, body = self.call("POST", "/api/smarthome", {"cameras": [{"id": "c1", "name": "Ingresso 2", "url": URL, "user": "u"}]})
        saved = (Path(self.data.name) / "smarthome.json").read_text(encoding="utf-8")
        self.assertIn("segreta", saved)                                                       # a password that was not sent is kept
        self.assertEqual(body["settings"]["cameras"][0]["name"], "Ingresso 2")

    def test_the_switch_changes_only_the_watch_and_the_alarm(self):
        self.call("POST", "/api/smarthome", {"cameras": [{"id": "c1", "url": URL}], "alarm": {"person_seconds": 7}})
        code, body = self.call("POST", "/api/smarthome/switch", {"armed": True})
        self.assertEqual(code, 200)
        self.assertEqual((body["settings"]["alarm"]["armed"], body["settings"]["watch"]["on"], body["settings"]["alarm"]["person_seconds"], len(body["settings"]["cameras"])),
                         (True, True, 7, 1))
        body = self.call("POST", "/api/smarthome/switch", {"watch_on": False, "armed": False})[1]
        self.assertEqual((body["settings"]["alarm"]["armed"], body["settings"]["watch"]["on"]), (False, False))
        self.assertEqual(self.call("POST", "/api/smarthome/switch", {"armed": "yes"})[0], 400)

    def test_a_save_that_is_not_an_object_is_refused(self):
        self.assertEqual(self.call("POST", "/api/smarthome", raw=b"[1]")[0], 400)

    def test_a_camera_test_with_a_bad_address_is_refused(self):
        self.assertEqual(self.call("POST", "/api/smarthome/camera-test", {"url": "http://nope"})[0], 400)

    def test_a_notice_is_listed_and_removed_with_its_one_answer(self):
        code, alert = self.call("POST", "/api/alerts", {"title": "Allarme: persone in casa", "text": "Ingresso", "kind": "info"})
        self.assertEqual(code, 200)
        rows = {a["id"]: a for a in self.call("GET", "/api/actions")[1]["actions"]}
        row = rows[f"alert:{alert['id']}"]
        self.assertEqual((row["title"], row["source"], [o["value"] for o in row["options"]]), ("Allarme: persone in casa", "alert", ["dismiss"]))
        quoted = urllib.parse.quote(row["id"], safe="")
        self.assertEqual(self.call("POST", f"/api/actions/{quoted}/answer", {"value": "dismiss"})[0], 200)
        self.assertNotIn(row["id"], {a["id"] for a in self.call("GET", "/api/actions")[1]["actions"]})
        self.assertEqual(self.call("POST", f"/api/actions/{quoted}/answer", {"value": "dismiss"})[0], 409)

    def test_a_question_waits_for_the_answer_and_the_asker_reads_it(self):
        options = [{"value": "yes", "label": "Sì, chiama"}, {"value": "no", "label": "No"}]
        _, alert = self.call("POST", "/api/alerts", {"title": "Chiamo il 112?", "kind": "confirm", "options": options})
        self.assertEqual(self.call("GET", f"/api/alerts/{alert['id']}")[1]["answer"], "")
        quoted = urllib.parse.quote(f"alert:{alert['id']}", safe="")
        self.assertEqual(self.call("POST", f"/api/actions/{quoted}/answer", {"value": "maybe"})[0], 400)
        self.assertEqual(self.call("POST", f"/api/actions/{quoted}/answer", {"value": "yes"})[0], 200)
        self.assertEqual(self.call("GET", f"/api/alerts/{alert['id']}")[1]["answer"], "yes")

    def test_a_question_needs_two_options_and_a_notice_a_title(self):
        self.assertEqual(self.call("POST", "/api/alerts", {"title": "x", "kind": "confirm", "options": [{"value": "a"}]})[0], 400)
        self.assertEqual(self.call("POST", "/api/alerts", {"title": "", "kind": "info"})[0], 400)
        self.assertEqual(self.call("GET", "/api/alerts/nothere")[0], 404)


if __name__ == "__main__":
    unittest.main()
