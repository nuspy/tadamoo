"""The health routes over the real server: a phone with the key sends records, they are kept in the user data folder, and a request without the key keeps nothing."""
import json
import tempfile
import time
from pathlib import Path
from unittest import mock

from serve import handler, health_store
from serve.tests.test_api_plans import PlansApiBase

KEY = "test-health-key-0001"


class HealthApiTest(PlansApiBase):
    api_key = KEY

    def setUp(self):
        self.data = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(handler.userdata, "user_data_dir", lambda: Path(self.data.name))
        self.patch.start()
        health_store.forget()
        self.svc.api_key = KEY

    def tearDown(self):
        self.patch.stop()
        health_store.forget()
        self.data.cleanup()

    def auth(self):
        return {"Authorization": f"Bearer {KEY}"}

    def body(self, n=2):
        now = int(time.time() * 1000)
        return {"source": "watch", "records": [{"kind": "vitals", "at": now - i * 1000, "data": {"hr": 60 + i}} for i in range(n)]}

    def test_records_sent_with_the_key_are_kept_and_counted_by_the_overview(self):
        code, res = self.call("POST", "/api/health/ingest", self.body(), headers=self.auth())
        self.assertEqual((code, res["stored"], res["rejected"]), (200, 2, []))
        lines = (Path(self.data.name) / "health" / "vitals.jsonl").read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0])["source"], "watch")
        code, res = self.call("GET", "/api/health", headers=self.auth())
        self.assertEqual((code, res["kinds"]["vitals"]["records"]), (200, 2))

    def test_the_same_request_sent_again_keeps_nothing_twice(self):
        body = self.body()
        self.call("POST", "/api/health/ingest", body, headers=self.auth())
        code, res = self.call("POST", "/api/health/ingest", body, headers=self.auth())
        self.assertEqual((code, res["stored"], res["duplicate"]), (200, 0, 2))

    def test_a_request_without_the_key_keeps_nothing(self):
        code, _ = self.call("POST", "/api/health/ingest", self.body())
        self.assertEqual(code, 401)
        self.assertEqual(self.call("GET", "/api/health")[0], 401)
        self.assertFalse((Path(self.data.name) / "health").exists())

    def test_a_request_that_is_not_well_formed_is_a_400_with_the_reason(self):
        code, res = self.call("POST", "/api/health/ingest", {"source": "Bad", "records": []}, headers=self.auth())
        self.assertEqual(code, 400)
        self.assertIn("source", res["error"]["message"])
