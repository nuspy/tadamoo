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
