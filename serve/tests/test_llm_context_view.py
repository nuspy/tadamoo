"""The context each route works with, as the providers page shows it: a written value is never replaced, and the page says where a number comes from."""
import unittest
from unittest import mock

from serve.llm_api import LlmApi
from tadamoo.llm.profile import ASSUMED_WINDOW


class ContextOf(unittest.TestCase):
    def setUp(self):
        self.api = LlmApi.__new__(LlmApi)
        self.api.local_status = lambda: {"loaded": True, "model": "m", "context": 131072}

    def test_a_written_value_stays_whatever_it_is(self):
        for tokens in (8192, 131072, 1_000_000):
            self.assertEqual(self.api.context_of({"type": "qwen", "context_window": tokens}), {"tokens": tokens, "from": "stated"})

    def test_a_provider_that_says_none_gets_the_assumed_one(self):
        self.assertEqual(self.api.context_of({"type": "qwen"}), {"tokens": ASSUMED_WINDOW, "from": "assumed"})

    def test_what_the_provider_lists_counts_when_the_person_wrote_none(self):
        self.assertEqual(self.api.context_of({"type": "qwen", "context_declared": 262144}), {"tokens": 262144, "from": "listed"})
        self.assertEqual(self.api.context_of({"type": "qwen", "context_declared": 262144, "context_window": 300000}), {"tokens": 300000, "from": "stated", "declared": 262144})
        from tadamoo.llm.profile import route_profile
        self.assertEqual(route_profile({"context_declared": 262144}).context_window, 262144)
        self.assertEqual(route_profile({"context_declared": 262144, "context_window": 131072}).context_window, 131072)

    def test_the_local_engine_says_its_own(self):
        self.assertEqual(self.api.context_of(None), {"tokens": 131072, "from": "loaded"})
        self.api.local_status = lambda: {"loaded": False, "model": "", "context": 232000}
        self.assertEqual(self.api.context_of(None), {"tokens": 232000, "from": "profile"})

    def test_basalt_as_a_provider_says_the_one_of_its_load_profile(self):
        self.api.local_status = lambda: {"loaded": False, "model": "", "context": 0}
        with mock.patch("serve.profiles.get_load", return_value={"engine.max-context": 232000}):
            self.assertEqual(self.api.context_of({"type": "basalt", "profile": "Machine Default"}), {"tokens": 232000, "from": "profile"})

    def test_a_number_changed_after_the_load_does_not_count_until_the_next_one(self):
        with mock.patch("serve.profiles.get_load", return_value={"engine.max-context": 262000}):       # loaded with 131072, then edited
            self.assertEqual(self.api.context_of({"type": "basalt", "profile": "Machine Default"}), {"tokens": 131072, "from": "loaded"})
        from tadamoo.client import TadamooClient
        client = TadamooClient()
        client._get = lambda path, timeout: {"loaded": True, "context": {"native": 131072, "configured": 262000}}
        self.assertEqual(client.context_window(), 131072)                                              # what the harness plans by


class ContextOver(unittest.TestCase):
    def over(self, asked, longest):
        from serve import loader
        return loader.context_over({"engine.max-context": asked}, {"context_length": longest})

    def test_only_a_number_over_what_the_model_declares_is_marked(self):
        self.assertEqual(self.over(232000, 131072), {"asked": 232000, "longest": 131072})
        self.assertIsNone(self.over(232000, 262144))
        self.assertIsNone(self.over(232000, None))
        self.assertIsNone(self.over(None, 131072))

    def test_a_profile_over_the_model_says_so_in_its_summary_and_keeps_its_number(self):
        from serve import profiles
        out = profiles.summary({"engine.max-context": 300000}, {"context_length": 262144}, None)
        self.assertEqual(out["context_over"], {"asked": 300000, "longest": 262144})
        self.assertTrue(out["text"].startswith("300000"))

    def test_an_empty_context_is_the_longest_the_model_declares(self):
        from serve import loader, profiles
        from serve.engine.modelfile import declared_context
        facts = {"context_length": 262144}
        self.assertEqual(loader.with_model_context({}, facts)["engine.max-context"], 262144)
        self.assertEqual(loader.with_model_context({"engine.max-context": 8192}, facts)["engine.max-context"], 8192)
        self.assertTrue(profiles.summary({}, facts, None)["text"].startswith("256K"))
        self.assertEqual(declared_context({"gguf_kv": {"general.architecture": "a", "a.context_length": 1048576}}), 1048576)
        self.assertEqual(declared_context({"gguf_kv": {"general.architecture": "a"}}), 0)

    def test_with_no_number_from_anyone_nothing_is_loaded(self):
        from serve import loader
        from serve.engine.modelfile import no_context
        self.assertTrue(loader.context_missing({}, {"context_length": None}))
        self.assertFalse(loader.context_missing({"engine.max-context": 8192}, {"context_length": None}))
        self.assertFalse(loader.context_missing({}, {"context_length": 262144}))
        self.assertTrue(no_context(["--model", "m.basalt", "--kv", "nvfp4"]))
        self.assertFalse(no_context(["--model", "m.basalt", "--max-context", "8192"]))

    def test_the_longest_context_is_read_from_the_models_own_metadata(self):
        from serve import loader
        meta = {"gguf_kv": {"general.architecture": "qwen4exp", "qwen4exp.context_length": 262144}}
        self.assertEqual(loader._geometry(meta)["context_length"], 262144)


if __name__ == "__main__":
    unittest.main()
