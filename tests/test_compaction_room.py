"""The summary of a compaction written in one call from the steps themselves, whatever the size of the technical session, and compactions
that follow one another as fast as the conversation grows said out loud. Scripted clients, no engine."""
import logging

from tadamoo import digest, side_uses
from tadamoo.compaction import REPEAT_COUNT, Compaction
from tadamoo.context_patterns import PatternContext
from tadamoo.stack import SUMMARY_READ_CHARS, _summarizer
from tadamoo.context import TokenJuiceCompactor
from test_compaction import Writer, make, single_turn, step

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


def crowd(ctx, comp, msgs, rounds, tools=0, size=700):
    """Grows the conversation one step for each model call until it has been compacted `rounds` more times. `tools` are the tokens the server
    counts besides the messages (the tool list): what is always there, whatever is folded."""
    n, target = 1000, comp.count + rounds
    while comp.count < target:
        ctx.note_usage(msgs, ctx.estimate_tokens(msgs) + tools, 0)
        msgs = ctx.prepare(msgs + step(n, size))
        n += 1
    return msgs


def test_compactions_that_leave_no_room_are_said_once_with_the_numbers(tmp_path, caplog):
    ctx, comp = make(tmp_path, Writer(), budget=4000)
    comp.threshold = 0.85
    with caplog.at_level(logging.WARNING, logger="tadamoo.compaction"):
        msgs = ctx.prepare(single_turn())
        assert comp.repeating is None
        crowd(ctx, comp, msgs, REPEAT_COUNT + 1, tools=1900)          # a tool list that takes half of a window set too small
    assert comp.count >= REPEAT_COUNT and comp.repeating is not None
    said = comp.repeating
    assert said["compactions"] >= REPEAT_COUNT and said["budget_tokens"] == 4000 and said["start_tokens"] == comp.start_tokens(ctx)
    assert said["tokens_after"] + 0.1 * 4000 >= said["start_tokens"]                 # the next one starts as soon as the conversation grows by the gap
    assert comp.reports[-1]["repeating"] == said and comp.status()["repeating"] == said
    lines = [r.getMessage() for r in caplog.records if r.name == "tadamoo.compaction"]
    assert len(lines) == 1 and "budget 4000 tokens" in lines[0] and "check the context window set for this model" in lines[0]


def test_compactions_that_leave_room_are_not_a_window_without_room(tmp_path, caplog):
    ctx, comp = make(tmp_path, Writer(), budget=4000)
    with caplog.at_level(logging.WARNING, logger="tadamoo.compaction"):
        msgs = ctx.prepare(single_turn())
        crowd(ctx, comp, msgs, REPEAT_COUNT + 1)
    assert comp.count >= REPEAT_COUNT and comp.repeating is None and "repeating" not in comp.reports[-1] and "repeating" not in comp.status()
    assert not [r for r in caplog.records if r.name == "tadamoo.compaction"]


def test_a_compaction_the_person_asked_for_is_not_counted(tmp_path):
    ctx, comp = make(tmp_path, Writer(), budget=4000)
    msgs = single_turn()
    for _ in range(REPEAT_COUNT + 1):
        out = comp.apply(ctx, msgs, reason="manual")
        msgs = (out.messages if out is not None else msgs) + sum((step(2000 + i, 600) for i in range(6)), [])
    assert comp.repeating is None


def test_dense_text_is_measured_and_a_compaction_frees_most_of_the_context(tmp_path):
    """Web pages hold more tokens for each character than prose: the server's count says how many, so the newest part keeps its share."""
    ctx, comp = make(tmp_path, Writer(), budget=131072)
    comp.threshold, dense, tools = 0.95, 2.2, 20000
    real = lambda ms: int((ctx.estimate_tokens(ms) * ctx.chars_per_token + tools) / dense)
    msgs, n = single_turn(), 1000
    while not comp.count:
        before = real(msgs)
        ctx.note_usage(msgs, before, 0, tools)
        msgs = ctx.prepare(msgs + step(n, 6000))
        n += 1
    assert abs(ctx.chars_per_token - dense) < 0.05
    assert 0.90 * 131072 < before < 0.96 * 131072
    assert real(msgs) < 0.45 * 131072
