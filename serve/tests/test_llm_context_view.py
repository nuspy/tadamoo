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

    def test_the_local_engine_says_its_own(self):
        self.assertEqual(self.api.context_of(None), {"tokens": 131072, "from": "loaded"})
        self.api.local_status = lambda: {"loaded": False, "model": "", "context": 232000}
        self.assertEqual(self.api.context_of(None), {"tokens": 232000, "from": "profile"})

    def test_basalt_as_a_provider_says_the_one_of_its_load_profile(self):
        with mock.patch("serve.profiles.get_load", return_value={"engine.max-context": 232000}):
            self.assertEqual(self.api.context_of({"type": "basalt", "profile": "Machine Default"}), {"tokens": 232000, "from": "profile"})


class ContextOver(unittest.TestCase):
    def over(self, asked, longest):
        from serve import loader_api
        with mock.patch.object(loader_api, "facts_of", return_value={"context_length": longest}):
            return loader_api.context_over(None, {"engine.max-context": asked}, None)

    def test_only_a_model_that_declares_less_than_the_settings_is_asked_about(self):
        self.assertEqual(self.over(232000, 131072), {"asked": 232000, "longest": 131072})
        self.assertIsNone(self.over(232000, 262144))
        self.assertIsNone(self.over(232000, None))
        self.assertIsNone(self.over(None, 131072))

    def test_the_longest_context_is_read_from_the_models_own_metadata(self):
        from serve import loader
        meta = {"gguf_kv": {"general.architecture": "qwen4exp", "qwen4exp.context_length": 262144}}
        self.assertEqual(loader._geometry(meta)["context_length"], 262144)


if __name__ == "__main__":
    unittest.main()
