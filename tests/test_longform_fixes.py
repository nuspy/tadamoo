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
