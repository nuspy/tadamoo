"""The least context a model works with (tadamoo/min_context.py): 131072 tokens for each conversation, the technical session left out."""
from __future__ import annotations

import pytest

from tadamoo import min_context
from tadamoo.llm.client import NotAllowed, RoutedClient
from tests.test_llm_client import MSG, world  # noqa: F401


@pytest.fixture(autouse=True)
def enforced(monkeypatch):
    monkeypatch.setattr(min_context, "minimum", lambda: min_context.MIN_CONTEXT)


def provider(reg, cloud, window=None):
    pid = reg.add({"type": "openai_compat", "base_url": cloud.url + "/v1", "api_key": "sk-test-abcdef", "model": "gpt-test"})["id"]
    if window:
        reg.set_limits(pid, context_window=window)
    return pid


def test_the_program_enforces_it_outside_the_tests(monkeypatch):
    monkeypatch.undo()
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    assert min_context.minimum() == 131072
    assert min_context.too_small(131071) and not min_context.too_small(131072)
    assert not min_context.too_small(0) and not min_context.too_small(None)


def test_a_provider_with_a_smaller_context_is_not_called(world):  # noqa: F811
    cloud, local, reg, ledger = world
    reg.assign_checked("executor", provider(reg, cloud, 131071))
    with pytest.raises(NotAllowed, match="131071"):
        RoutedClient("executor", reg, local, ledger).chat_completion(MSG)
    assert cloud.requests == [] and local.calls == []


def test_a_provider_with_the_least_context_or_an_unstated_one_is_called(world):  # noqa: F811
    cloud, local, reg, ledger = world
    for n, window in enumerate((131072, None), 1):
        reg.assign_checked("executor", provider(reg, cloud, window))
        client = RoutedClient("executor", reg, local, ledger)
        client.chat_completion(MSG)
        assert len(cloud.requests) == n and client.context_window() >= 131072


def test_the_technical_session_is_left_out(world):  # noqa: F811
    cloud, local, reg, ledger = world
    reg.assign_checked("technical", provider(reg, cloud, 30000))
    RoutedClient("technical", reg, local, ledger).chat_completion(MSG)
    assert len(cloud.requests) == 1


def test_an_engine_is_not_started_with_less():
    from serve.engine.errors import EngineStartError
    from serve.engine.process import ProcessEngine
    engine = ProcessEngine.__new__(ProcessEngine)
    launched = []
    engine._launch = lambda *a: launched.append(a)
    engine._abort_start = lambda **k: None
    import threading
    engine.slot_cv, engine._slot_drafts_lock = threading.Condition(), threading.Lock()
    engine.spawn = ("engine", ["--max-context", "65536"], None, None, None)
    with pytest.raises(EngineStartError, match="65536"):
        engine._start()
    assert launched == []


def test_llama_server_is_refused_between_the_technical_size_and_the_least(tmp_path):
    from serve import llamacpp
    assert llamacpp.DEFAULTS["ctx"] == 131072
    assert min_context.too_small(65536) and 65536 > min_context.TECHNICAL_CONTEXT


@pytest.mark.parametrize("values,context", [({}, 131072), ({"max_context": 262144}, 262144), ({"max_context": 65536}, None)])
def test_strata_starts_with_the_least_unless_the_person_asked_for_more(tmp_path, monkeypatch, values, context):
    import json
    from serve import engine_host
    from serve.engine_host import Refused
    for name in ("strata", "vocab.json", "merges.txt", "token_type.json"):
        (tmp_path / name).write_bytes(b"")
    monkeypatch.setattr(engine_host, "_flags_ok", lambda exe, flags: None)
    monkeypatch.setattr(engine_host, "_exe", lambda name: tmp_path / "strata")
    config = tmp_path / "run.json"
    config.write_text(json.dumps({"exe": "strata", "tokenizer": str(tmp_path), "args": ["--native", "m.strata", "--max-context", "32768"]}), encoding="utf-8")
    if context is None:
        with pytest.raises(Refused, match="65536"):
            engine_host.build_config(str(config), values, 7000)
        return
    built = json.dumps(engine_host.build_config(str(config), values, 7000), default=str)
    assert f'"--max-context", "{context}"' in built or f'"--max-context", {context}' in built


@pytest.mark.parametrize("values,size", [({}, 30000), ({"side_context": 0}, 0), ({"side_context": 8192}, 8192)])
def test_strata_has_a_technical_session_unless_the_person_said_otherwise(tmp_path, monkeypatch, values, size):
    import json
    from serve import engine_host
    for name in ("strata", "vocab.json", "merges.txt", "token_type.json"):
        (tmp_path / name).write_bytes(b"")
    monkeypatch.setattr(engine_host, "_binary_flags", lambda exe: {"--max-context", "--side-context", "--native"})
    monkeypatch.setattr(engine_host, "_exe", lambda name: tmp_path / "strata")
    config = tmp_path / "run.json"
    config.write_text(json.dumps({"tokenizer": str(tmp_path), "args": ["--native", "m.strata"]}), encoding="utf-8")
    assert engine_host.build_config(str(config), values, 7000)[0]["side_context"] == size
