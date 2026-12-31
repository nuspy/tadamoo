"""Every call of the loaded model has a name in the usage log, a provider is shown with the name it has now, and the model can say which model it is."""
from types import SimpleNamespace as NS

import pytest

from serve.service_tadamoo import ServiceTadamoo
from tadamoo import awareness
from tadamoo.llm.usage import UsageLog


@pytest.mark.parametrize("ctx, sampling, name", [
    ({"function": "voice", "session": "s"}, {"side_use": "triage"}, "voice"),
    ({"session": "s", "request": "r"}, {"side_use": "completion_check"}, "completion_check"),
    ({"session": "s", "request": "r"}, None, "executor"),
    ({"request": "r"}, {}, "harness"),
    ({}, None, "external")])
def test_a_call_is_named_for_what_it_was(ctx, sampling, name):
    assert ServiceTadamoo._call_function(NS(request_ctx=NS(**ctx)), sampling) == name


def test_a_provider_that_changed_its_name_is_shown_with_the_new_one(tmp_path):
    clock = [1000.0]
    log = UsageLog(tmp_path / "usage.jsonl", clock=lambda: clock[0])
    log.record("lmstudio", "LM Studio", "a", "chat", 10, 1)
    clock[0] += 5
    log.record("lmstudio", "Qwen (subscription)", "a", "chat", 10, 1)
    clock[0] += 5
    seen = log.report()
    assert [(p["name"], p["calls"]) for p in seen["providers"]] == [("Qwen (subscription)", 2)] and seen["models"][0]["name"] == "Qwen (subscription)"


def test_the_status_names_the_model_that_answers():
    class Registry:
        def load(self): return {}

        def _find(self, data, pid): return {"name": "Z.AI", "model": "glm-5.4"} if pid == "zai" else None
    local = NS(served_model=lambda: "Muse")
    assert awareness.answering_model(local) == "Muse"
    assert awareness.answering_model(NS(last_provider=None, local=local, registry=Registry())) == "Muse"
    assert awareness.answering_model(NS(last_provider="zai", local=local, registry=Registry())) == "glm-5.4 (Z.AI)"
    assert awareness.answering_model(None) == ""


def test_every_name_has_a_label_in_both_languages():
    from pathlib import Path
    from tadamoo.llm.functions import FUNCTIONS
    text = (Path(__file__).resolve().parents[1] / "serve" / "web" / "i18n.js").read_text(encoding="utf-8")
    for name in [*FUNCTIONS, "harness", "none"]:
        assert text.count(f'"us.fn.{name}":') == 2, name
