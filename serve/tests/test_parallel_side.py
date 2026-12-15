"""The technical session's slot through the fake engine: the batch slot only its own calls use, and the conversation slots it leaves alone."""
import json
import threading
import time
import urllib.error
import urllib.request

from serve.tests import test_parallel


class ParallelSide(test_parallel.ParallelCase):
    def requests(self):
        return [x.split() for x in self.log.read_text().splitlines() if x.startswith(("GEN", "BGEN", "SGEN"))]

    def test_context_is_what_each_slot_holds(self):
        # the engine's context is the slots' own (the server divides --max-context): /slots, /props and /v1/models
        # say it, and the 400 for a prompt over it names it
        self.start(3, ready=1024)
        self.assertEqual([x["n_ctx"] for x in self.get("/slots")], [1024, 1024, 1024])
        self.assertEqual(self.get("/props")["default_generation_settings"]["n_ctx"], 1024)
        self.assertEqual(self.get("/v1/models")["data"][0]["meta"]["n_ctx"], 1024)
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.chat("long " * 1100)
        self.assertEqual(cm.exception.code, 400)
        self.assertIn("(1024)", cm.exception.read().decode())

    def test_the_engine_reports_the_side_slot_and_the_contexts(self):
        self.start(3, ready=4096, side=1024)
        self.assertEqual((self.engine.batch, self.engine.side_slot), (3, 2))
        self.assertEqual(self.engine.slot_ctx, (4096, 4096, 1024))
        rows = self.get("/slots")
        self.assertEqual([x["n_ctx"] for x in rows], [4096, 4096, 1024])
        self.assertEqual([x["side"] for x in rows], [False, False, True])
        props = self.get("/props")
        self.assertEqual(props["total_slots"], 2)                            # the conversations' slots
        self.assertEqual(props["side_slot"], {"slot": 2, "context": 1024})
        self.assertEqual(props["slot_contexts"], [4096, 4096, 1024])
        self.assertEqual(props["default_generation_settings"]["n_ctx"], 4096)
        model = self.get("/v1/models")["data"][0]
        self.assertEqual((model["meta"]["n_ctx"], model["meta"]["side_n_ctx"]), (4096, 1024))
        conc = self.get("/v1/status")["concurrency"]          # beside the scheduler's own counts (running, queued, ...)
        self.assertEqual({k: conc[k] for k in ("serving", "requested", "side_slot")},
                         {"serving": 2, "requested": 2, "side_slot": {"slot": 2, "context": 1024}})
        engine = self.get("/metrics")["engine"]
        self.assertEqual((engine["side_slot"], engine["side_context"], engine["slot_contexts"]), (2, 1024, "4096,4096,1024"))
        self.assertEqual(self.get("/metrics")["live"]["slots"]["conversations"], 2)

    def test_a_side_request_goes_to_the_side_slot_as_a_batch_request(self):
        self.start(3, ready=4096, side=1024)
        side = self.chat("sort this request", cache_slot="side")
        self.assertEqual(side["choices"][0]["message"]["content"], "ok, done.")
        self.assertEqual(side["cache_slot"], "side")
        self.assertEqual([r[:2] for r in self.requests()], [["BGEN", "2"]])
        plain = self.chat("an ordinary one")
        self.assertNotIn("cache_slot", plain)
        self.assertNotEqual(self.requests()[1][1], "2")                       # whatever slot (or solo) it took, not the side's
        main = self.chat("another one", cache_slot="main")
        self.assertEqual(main["cache_slot"], "main")
        self.assertNotIn(["BGEN", "2"], [r[:2] for r in self.requests()[1:]])

    def test_ordinary_requests_never_take_the_side_slot(self):
        self.start(3, ready=4096, side=1024)
        texts = ["first question LONGREPLY", "second question, longer", "a third one waits for a conversation slot"]
        out, errors = {}, []

        def go(t):
            try:
                out[t] = self.chat(t)["choices"][0]["message"]["content"]
            except Exception as e:   # noqa: BLE001 - reported below
                errors.append(e)
        threads = [threading.Thread(target=go, args=(t,)) for t in texts]
        for th in threads:
            th.start()
            time.sleep(0.05)
        for th in threads:
            th.join(30)
        self.assertEqual(errors, [])
        self.assertEqual(len(out), 3)
        batch = [r for r in self.requests() if r[0] == "BGEN"]
        self.assertTrue(batch)
        self.assertNotIn("2", [r[1] for r in batch], self.requests())        # three requests, two slots: the third waited
        self.assertFalse(any(self.engine.slot_busy))

    def test_a_busy_side_slot_queues_side_calls_without_taking_a_conversation_slot(self):
        self.start(3, ready=4096, side=1024)
        out, errors = [], []

        def go(i):
            try:
                out.append(self.chat(f"side call number {i} LONGREPLY", cache_slot="side")["cache_slot"])
            except Exception as e:   # noqa: BLE001 - reported below
                errors.append(e)
        threads = [threading.Thread(target=go, args=(i,)) for i in range(3)]
        seen = []
        for th in threads:
            th.start()
            time.sleep(0.05)
        deadline = time.time() + 30
        while any(th.is_alive() for th in threads) and time.time() < deadline:
            with self.engine.slot_cv:
                seen.append((list(self.engine.slot_busy), self.engine.side_queued))
            time.sleep(0.01)
        for th in threads:
            th.join(30)
        self.assertEqual(errors, [])
        self.assertEqual(out, ["side"] * 3)
        self.assertEqual([r[:2] for r in self.requests()], [["BGEN", "2"]] * 3)
        self.assertTrue(all(not busy[0] and not busy[1] for busy, _ in seen), "a side call held a conversation slot")
        self.assertTrue(any(queued > 0 for _, queued in seen), "no side call was seen waiting")
        active = [int(r[3]) for r in self.requests()]
        self.assertEqual(active, [0, 0, 0], active)                          # one at a time in the side slot
        self.assertEqual(self.engine.side_queued, 0)

    def test_an_over_long_side_prompt_falls_back_to_the_ordinary_slots(self):
        self.start(3, ready=4096, side=1024)
        reply = self.chat("long " * 400, cache_slot="side")                  # about 2000 tokens: over the side slot's 1024
        self.assertEqual(reply["choices"][0]["message"]["content"], "ok, done.")
        self.assertEqual(reply["cache_slot"], "main")
        self.assertNotIn("2", [r[1] for r in self.requests()])
        # an answer that cannot fit is the same (with the cap fitted to the room it would be clipped there instead), and a
        # request with room goes to the side slot afterwards
        self.svc.fit_max_tokens = False
        self.assertEqual(self.chat("short", max_tokens=2000, cache_slot="side")["cache_slot"], "main")
        self.assertEqual(self.chat("short", max_tokens=64, cache_slot="side")["cache_slot"], "side")

    def test_main_slots_keep_what_they_hold_while_side_calls_run(self):
        self.start(3, ready=4096, side=1024, slot_cache=True, slot0_solo=True, solo_any=True)
        self.chat("a conversation worth keeping")
        kept = list(self.engine.slot_held[:2])
        self.assertTrue(any(kept), kept)
        for i in range(3):
            self.chat(f"side call {i}", cache_slot="side")
        self.assertEqual(list(self.engine.slot_held[:2]), kept)
        self.assertTrue(self.engine.slot_held[2], "the side slot keeps its own last call")
        self.assertEqual(self.engine.slot_busy, [False, False, False])

    def test_a_side_call_beside_a_decoding_conversation_leaves_the_conversation_whole(self):
        self.start(3, ready=4096, side=1024)
        long_one = {}
        th = threading.Thread(target=lambda: long_one.update(self.chat("blocker LONGREPLY", max_tokens=200)))
        th.start()
        time.sleep(0.1)
        side = self.chat("quick triage", cache_slot="side")
        th.join(30)
        self.assertEqual(side["cache_slot"], "side")
        self.assertEqual(long_one["choices"][0]["message"]["content"], "ok, " + "la " * 15 + "done.")
        slots = [r[1] for r in self.requests() if r[0] == "BGEN"]
        self.assertIn("2", slots)
        self.assertIn(slots[0], ("0", "1"))

    def test_without_a_side_slot_the_key_is_served_by_the_ordinary_ones(self):
        self.start(2)
        reply = self.chat("quick", cache_slot="side")
        self.assertEqual(reply["cache_slot"], "main")
        self.assertEqual(reply["choices"][0]["message"]["content"], "ok, done.")
        self.assertIsNone(self.engine.side_slot)
        self.assertEqual(self.get("/v1/status")["concurrency"]["side_slot"], None)
        self.assertNotIn("side_slot", self.get("/props"))

    def test_the_key_is_checked_and_the_other_dialects_answer_it_too(self):
        self.start(3, ready=4096, side=1024)
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.chat("hi", cache_slot="elsewhere")
        self.assertEqual(cm.exception.code, 400)
        self.assertIn("cache_slot", cm.exception.read().decode())

        def post(path, body):
            req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode())
        msg = post("/v1/messages", {"model": "qwen3.8-flash-next", "max_tokens": 64, "cache_slot": "side",
                                    "messages": [{"role": "user", "content": "quick"}]})
        self.assertEqual(msg["cache_slot"], "side")
        resp = post("/v1/responses", {"model": "qwen3.8-flash-next", "input": "quick", "max_output_tokens": 64,
                                      "cache_slot": "side"})
        self.assertEqual(resp["cache_slot"], "side")
        self.assertEqual({tuple(r[:2]) for r in self.requests()}, {("BGEN", "2")})     # every run of both, in the side slot

    def test_a_lone_side_call_runs_solo_in_the_side_slot_when_the_engine_can(self):
        self.start(3, ready=4096, side=1024, slot0_solo=True, solo_any=True, slot_cache=True)
        self.assertEqual(self.chat("quick triage", cache_slot="side")["cache_slot"], "side")
        self.assertEqual([r[:2] for r in self.requests()], [["SGEN", "2"]])
        self.assertNotIn(["GEN", "None"], [r[:2] for r in self.requests()])    # never the solo session of the conversations
