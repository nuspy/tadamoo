"""Where a quick job runs: this PC's technical session, the provider of the function `technical`, or nowhere; and the provider the person forces."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tadamoo import side, side_uses
from tadamoo.llm import technical
from tadamoo.llm.client import RoutedClient
from tadamoo.llm.credentials import FileCredentials
from tadamoo.llm.store import Ledger, SecureRegistry
from tadamoo.stack import _summarizer
from test_llm_client import Cloud, MSG

SESSION_USES = [u.id for u in side_uses.USES if u.needs_session]


class Here:
    """The loaded model, with a technical session of `window` tokens."""

    def __init__(self, window=0):
        self.window, self.calls = window, []

    def side_context(self):
        return self.window

    def chat_completion(self, **kw):
        self.calls.append(kw)
        return {"choices": [{"message": {"content": "here"}, "finish_reason": "stop"}], "usage": {}}


@pytest.fixture
def world(tmp_path):
    """Two outside providers, `big` for the conversations and `small` for the quick jobs, and a maker of clients."""
    side_uses.set_external(False)
    reg = SecureRegistry(tmp_path / "p.json", credentials=FileCredentials(tmp_path / "c.json"))
    reg.local_hosts = ()                                                     # the two test servers count as outside this PC
    clouds = [Cloud(), Cloud()]
    big, small = [reg.add({"type": "openai_compat", "name": n, "base_url": c.url + "/v1", "api_key": "k" * 12, "model": n})["id"] for n, c in zip(("big", "small"), clouds)]
    here = Here()
    yield type("World", (), {"reg": reg, "big": big, "small": small, "here": here, "clouds": dict(zip((big, small), clouds)),
                             "client": staticmethod(lambda f: RoutedClient(f, reg, here, Ledger(tmp_path / "u.json"), level="none" if f == "technical" else "inherit"))})
    side_uses.set_external(False)
    for c in clouds:
        c.close()


def test_with_a_cloud_conversation_every_job_that_needs_the_session_runs_on_the_primary_or_on_the_assigned_provider(world):
    world.reg.set_primary(world.big)
    for use in SESSION_USES:
        for function in ("executor", "memory", "technical", "planner"):
            assert technical.place(world.reg, function, use, False) == world.big, (function, use)
    world.reg.assign_checked("technical", world.small)
    for use in SESSION_USES:
        assert technical.place(world.reg, "executor", use, False) == world.small
    client = world.client("executor")
    extra = side.side_extra_for(client, "completion_check", 400, 100)
    out = client.chat_completion(MSG, extra=extra, max_tokens=50)
    assert out["choices"] and [len(world.clouds[p].requests) for p in (world.big, world.small)] == [0, 1] and world.here.calls == []
    sent = world.clouds[world.small].requests[0]["body"]
    assert sent["model"] == "small" and "cache_slot" not in sent and "side_use" not in sent and len(sent["messages"]) == len(MSG)
    client.chat_completion(MSG)                                               # the conversation's own calls stay on its provider
    assert len(world.clouds[world.big].requests) == 1


def test_a_conversation_on_this_pc_keeps_its_own_session_until_the_provider_is_forced(world):
    world.here.window = 9000
    world.reg.assign_checked("technical", world.small)
    for function in ("executor", "technical", "triage"):
        client = world.client(function)
        assert client.side_context("judge") == 9000 and not client.side_leaves_pc("judge")
        client.chat_completion(MSG, extra=side.side_extra(client, "judge"))
    assert len(world.here.calls) == 3 and all(c["extra"]["cache_slot"] == "side" for c in world.here.calls)
    world.reg.force_technical(True)
    every = [u.id for u in side_uses.USES]
    assert {technical.place(world.reg, f, u, True) for f in ("executor", "technical", "triage", "compaction", "voice") for u in every} == {world.small}
    client = world.client("executor")
    client.chat_completion(MSG, extra=side.side_extra(client, "judge"))
    assert client.side_leaves_pc("judge") and len(world.clouds[world.small].requests) == 1 and len(world.here.calls) == 3
    world.reg.force_technical(False)
    assert technical.place(world.reg, "executor", "judge", True) == technical.HERE


def test_the_forced_choice_is_of_one_provider_and_needs_one(world):
    world.reg.assign_checked("technical", None)
    with pytest.raises(ValueError):
        world.reg.force_technical(True)                                       # on the local engine there is nothing to force
    world.reg.assign_checked("technical", world.small)
    world.reg.force_technical(True)
    assert technical.forced(world.reg)
    world.reg.assign_checked("technical", world.big)                          # another provider was never forced
    assert not technical.forced(world.reg) and technical.place(world.reg, "executor", "judge", True) == technical.HERE


def test_without_a_session_here_the_text_of_a_conversation_on_this_pc_leaves_it_only_when_allowed(world):
    world.reg.assign_checked("technical", world.small)
    client = world.client("executor")
    assert client.side_context("completion_check") == 0 and side.side_extra(client, "completion_check") == {}
    side_uses.set_external(True)
    assert client.side_context("completion_check") == side_uses.EXTERNAL_WINDOW


def test_a_function_with_a_provider_of_its_own_keeps_the_jobs_that_need_no_session_and_a_judge_follows_its_conversation(world):
    world.reg.set_primary(world.big)
    world.reg.assign_checked("technical", world.small)
    assert technical.place(world.reg, "compaction", "compaction", False) == world.small          # it follows the Primary model: the technical provider does it
    world.reg.assign_checked("compaction", world.big)
    assert technical.place(world.reg, "compaction", "compaction", False) == technical.ORDINARY   # the person chose who writes the summaries
    assert technical.place(world.reg, "triage", "triage", False) == world.small                  # a judge has no provider: its conversation is outside already
    assert technical.place(world.reg, "voice", "voice_reply", False, "voice") == technical.ORDINARY      # an answer to the person, not a quick job
    assert technical.place(world.reg, "technical", "interruption", False, "voice") == world.small


def test_the_technical_function_on_the_local_engine_serves_a_cloud_conversation_from_this_pcs_session(world):
    world.reg.set_primary(world.big)
    world.reg.assign_checked("technical", None)
    world.here.window = 9000
    client = world.client("executor")
    client.chat_completion(MSG, extra=side.side_extra(client, "completion_check", only=True))
    assert world.here.calls[0]["extra"] == {"cache_slot": "side_only", "side_use": "completion_check"} and world.clouds[world.big].requests == []


def test_a_forced_provider_writes_the_summary_of_a_conversation_on_this_pc(world):
    world.reg.assign_checked("technical", world.small)
    world.reg.force_technical(True)
    _summarizer(world.client("compaction"))("Summarise.", "some older steps")
    assert len(world.clouds[world.small].requests) == 1 and world.here.calls == []
