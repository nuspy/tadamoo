"""The summary of a compaction written in one call from the steps themselves, whatever the size of the technical session. Scripted clients,
no engine."""
from tadamoo import digest, side_uses
from tadamoo.compaction import Compaction
from tadamoo.context_patterns import PatternContext
from tadamoo.stack import SUMMARY_READ_CHARS, _summarizer
from tadamoo.context import TokenJuiceCompactor
from test_compaction import single_turn

NOTES = "Goal: carry on with the parser\nDecisions: keep the limit\nOpen items: run the tests"


class Session:
    """A client whose server has a technical session of `window` tokens (0: none); `local` says whether its route stays on this PC."""

    def __init__(self, window=30000, local=True):
        self.window, self.local, self.calls = window, local, []

    def stays_local(self):
        return self.local

    def side_context(self):
        return self.window

    def chat_completion(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        return {"choices": [{"message": {"role": "assistant", "content": NOTES}}]}


def long_turn(tmp_path, client, budget=80000):
    comp = Compaction(_summarizer(client))
    ctx = PatternContext(TokenJuiceCompactor(tmp_path / "art", display_dir=".art"), budget_tokens=budget, mask_at=0.7, keep_recent=3, compaction=comp)
    return ctx, comp, single_turn(steps=420, size=900)


def test_the_room_of_a_summary_is_what_its_technical_session_reads_whole_or_what_a_call_is_sent():
    answer = int(side_uses.param("compaction", "answer_tokens"))
    assert _summarizer(Session(30000)).room() == digest.part_chars(30000, answer)
    assert _summarizer(Session(48000)).room() == digest.part_chars(48000, answer)
    assert _summarizer(Session(0)).room() == SUMMARY_READ_CHARS                       # no session: an ordinary call
    assert _summarizer(Session(30000, local=False)).room() == SUMMARY_READ_CHARS      # a route outside this PC has no session


def test_with_a_technical_session_the_summary_is_one_call_that_reads_the_steps_themselves(tmp_path):
    client = Session(30000)
    ctx, comp, msgs = long_turn(tmp_path, client)
    out = ctx.prepare(msgs)
    assert any(m.get("summary") for m in out) and comp.reports[-1]["summary_by"] == "model"
    assert len(client.calls) == 1                                                     # not the notes of four parts and then a summary of the notes
    system, text = client.calls[0][0][0]["content"], client.calls[0][0][1]["content"]
    assert not digest.is_part(system) and "Steps to summarise, oldest first:" in text and "[assistant] step 4" in text
    assert len(text) <= digest.part_chars(30000, int(side_uses.param("compaction", "answer_tokens")))
    assert client.calls[0][1]["extra"].get("cache_slot") == "side"


def test_a_larger_session_reads_more_of_the_steps_in_its_one_call(tmp_path):
    small, large = Session(30000), Session(48000)
    for client in (small, large):
        ctx, comp, msgs = long_turn(tmp_path / str(client.window), client)
        ctx.prepare(msgs)
        assert len(client.calls) == 1
    assert len(large.calls[0][0][1]["content"]) > len(small.calls[0][0][1]["content"])


def test_without_a_session_the_summary_reads_what_it_read_before(tmp_path):
    client = Session(0)
    ctx, comp, msgs = long_turn(tmp_path, client)
    ctx.prepare(msgs)
    assert len(client.calls) == 1 and 80000 < len(client.calls[0][0][1]["content"]) <= 96000 + 8000
    assert "cache_slot" not in client.calls[0][1]["extra"]
