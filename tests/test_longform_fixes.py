"""Long texts: a control left on writes nothing for a message that asks for no text, a stated length that fits one reply is still held, a
part whose call failed is asked again, and the note of a stated length leaves the reading of the request to the model. Scripted models."""
import pytest

from tadamoo import agent_loop as al
from tadamoo import longform as lf
from tadamoo.client import TadamooError
from tadamoo.job import INCOMPLETE, length
from tadamoo.session import Session
from test_job_length import ShortSession
from test_longform import Model, outline, run, spec_for
from test_longform_flow import Script, flow, run as run_flow
from test_longform_session import Model as SessionModel, _quiet, long_file, say, session_with      # noqa: F401  (`_quiet` is a fixture)

ON = chr(10) * 2 + "[long answer: mode=write; size=fixed; words=27000; language=English]"       # the control, left on for the conversation
NOTE = chr(10) * 2 + "[long answer: mode=write; size=fixed; words=3000; language=English]"     # a length one reply holds


# -- a control left on -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,asks", [("thanks", False), ("ok grazie", False), ("perfetto, vai", False), ("yes", False),
                                       ("Write a report about the rivers of Europe", True), ("Capitolo 2", True), ("20000 parole", True),
                                       ("traduci in inglese", True), ("go on with the part about the Danube and its delta, please", True)])
def test_a_message_of_a_few_words_that_names_no_text_asks_for_none(text, asks):
    assert lf.asks_for_text(text) is asks


def test_a_control_left_on_writes_nothing_for_thanks(tmp_path):
    model = SessionModel(say("You are welcome."))
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", "thanks" + ON)
    done = ev.wait("done")
    assert done["stop_reason"] == al.FINAL and done["final"] == "You are welcome."
    assert ev.progress() == [] and model.calls == [] and len(model.agent_calls) == 1          # no estimate, plan or part: the model answered


def test_the_same_control_still_writes_the_text_a_request_asks_for(tmp_path):
    model = SessionModel(plan_chunks=3)
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", "Write a report about the rivers of Europe" + ON)
    done = ev.wait("done")
    assert done["stop_reason"] == al.FINAL and model.agent_calls == [] and len(model.of("part")) == 3


# -- a stated length that fits one reply -------------------------------------------------------------------------------------

def test_a_stated_length_that_fits_one_reply_is_written_by_the_harness_and_held(tmp_path):
    model = ShortSession(more="comply")
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", "Write a note about the rivers of Europe" + NOTE)
    done = ev.wait("done")
    assert done["stop_reason"] == al.FINAL and model.agent_calls == []                  # not left to the model's own reply
    closing = [p for p in ev.progress() if p.get("event") == "done"][-1]
    assert closing["of"] == 1 and closing["length"]["asked"] == 3000 and closing["length"]["respected"] is True
    assert len(model.of("part")) == 2 and "Write the whole part again, longer" in model.of("part")[1]["messages"][-1]["content"]


def test_a_stated_length_that_fits_one_reply_and_is_missed_is_not_final(tmp_path):
    session, ev, built = session_with(tmp_path, ShortSession(more="nothing"))
    session.send("m1", "Write a note about the rivers of Europe" + NOTE)
    done = ev.wait("done")
    assert done["stop_reason"] == INCOMPLETE and "3000 words asked" in done["error"]


def test_write_long_holds_a_stated_length_that_fits_one_reply(tmp_path):
    session, ev, built = session_with(tmp_path, ShortSession(more="comply"))
    out = str(built.agent.tools.execute("write_long", {"brief": "A note about the rivers of Europe", "words": 3000}))
    assert "Length respected:" in out and "3000 words asked" in out and "write it yourself" not in out
    assert length.check(long_file(tmp_path), length.target(3000)).respected
    session, ev, built = session_with(tmp_path / "b", SessionModel(estimate=300, plan_chunks=1))
    assert "write it yourself" in str(built.agent.tools.execute("write_long", {"brief": "A short note"}))      # no length stated: left to the model


# -- a part whose call failed --------------------------------------------------------------------------------------------------

PART = 400


def failing(at, error, times=1):
    """A model whose call number `at` fails `times` times with `error`, then answers."""
    left = [times]

    def script(n, messages):
        if n >= at and left[0] > 0:
            left[0] -= 1
            raise error
        return Model.reply(messages), "stop"
    return Model(script)


def write(model, waits=(0.0, 0.0, 0.0)):
    la = lf.LongAnswer(model, spec_for(outline=outline(PART, PART, PART), target_words=3 * PART), clock=iter(range(10 ** 6)).__next__)
    la.waits = waits
    return la, [e for e in la.run() if e is not None]


def test_a_part_whose_call_failed_for_a_reason_waiting_can_cure_is_asked_again():
    model = failing(2, TadamooError(503, "the provider is overloaded"), times=2)
    la, events = write(model)
    done = events[-1]
    assert done["event"] == "done" and done["stopped"] == "" and done["segments"] == done["of"] == len(la.parts) >= 2
    tries = [e for e in events if e["event"] == "retrying"]
    assert [(e["index"], e["attempt"]) for e in tries] == [(2, 1), (2, 2)] and "overloaded" in tries[0]["error"]
    assert len(model.calls) == done["of"] + 2


def test_a_provider_that_cannot_be_reached_is_asked_again_too():
    la, events = write(failing(1, TadamooError(0, "cannot reach the server")))
    assert events[-1]["segments"] == events[-1]["of"] and events[-1]["stopped"] == "" and len([e for e in events if e["event"] == "retrying"]) == 1


def test_a_request_the_provider_will_always_refuse_is_not_asked_again():
    model = failing(2, TadamooError(401, "invalid api key"), times=9)
    with pytest.raises(TadamooError, match="invalid api key"):
        write(model)
    assert len(model.calls) == 2


def test_the_tries_end_and_the_failure_is_the_providers_own():
    model = failing(2, TadamooError(503, "down"), times=9)
    with pytest.raises(TadamooError, match="down"):
        write(model, waits=(0.0, 0.0))
    assert len(model.calls) == 1 + 3                                    # the part, and one more call for each wait


def test_a_stop_ends_the_waiting():
    model = failing(2, TadamooError(503, "down"), times=9)
    la = lf.LongAnswer(model, spec_for(outline=outline(PART, PART, PART), target_words=3 * PART), clock=iter(range(10 ** 6)).__next__)
    la.waits = (30.0,)
    seen = []
    for e in la.run():
        if e is not None:
            seen.append(e)
            if e["event"] == "retrying":
                la.cancel.set()
    assert seen[-1]["event"] == "done" and seen[-1]["stopped"] == "cancelled" and len(la.parts) == 1


def test_a_short_technical_call_that_fails_is_not_waited_for():
    class Down(Script):
        def _estimate(self, messages, last):
            raise TadamooError(503, "down")
    model = Down()
    f = flow(model, hint_words=27000)
    events, done = run_flow(f)
    assert len(model.of("estimate")) == 1 and not [e for e in events if e["event"] == "retrying"]
    assert [e for e in events if e["event"] == "estimate"][0]["source"] == "rule" and done["segments"] == 3


# -- the note of a stated length -----------------------------------------------------------------------------------------------

def test_the_note_of_a_stated_length_does_not_apply_to_a_number_that_measures_something_else(tmp_path):
    assert "this note does not apply" in Session.LONG_TEXT["en"]["stated"] and "questa nota non vale" in Session.LONG_TEXT["it"]["stated"]
    model = SessionModel(say("- one\n- two"))
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", "Sum up in five bullet points the attached report of 30,000 words.")
    done = ev.wait("done")
    note = next(str(m["content"]) for m in built.agent.messages if m.get("note") and "write_long" in str(m.get("content")))
    assert "the size of something to read, check, fix or sum up" in note
    assert done["final"] == "- one\n- two" and ev.progress() == []                    # the model read the request and wrote no long text
