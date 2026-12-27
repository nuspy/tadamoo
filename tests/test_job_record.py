"""The record of a request's job (tadamoo/job/record.py): one result and its reason for every way a request ends, a check that did not run
never read as passed, and the record kept with the conversation and said to the page. Scripted models, no engine."""
import pytest

from tadamoo import agent_loop as al
from tadamoo import completion, persistence
from tadamoo.job import INCOMPLETE
from tadamoo.job.record import ANSWERED, FAILED, INTERRUPTED, STOPPED, UNVERIFIED, VERIFIED, WAITING, Job
from tadamoo.session import Session, SessionStore, Task
from tadamoo.stack import AgentConfig, build_agent
from test_agent_loop import call
from test_job_length import BOOK_RUN, ShortSession
from test_longform_session import Events, Model, _quiet, say, session_with      # noqa: F401  (`_quiet` is a fixture)


def worked(job, name="write_file", status="completed"):
    job.see({"type": "tool_end", "name": name, "status": status})
    return job


# -- the record -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("stop,result", [("cancelled", STOPPED), ("asked", WAITING), ("error", FAILED), ("budget", INCOMPLETE), ("max_turns", INCOMPLETE),
                                         ("loop", INCOMPLETE), ("gave_up", INCOMPLETE), ("verify_failed", INCOMPLETE), ("length", INCOMPLETE),
                                         ("empty", INCOMPLETE), ("degenerate", INCOMPLETE), ("incomplete", INCOMPLETE), ("", INCOMPLETE)])
def test_a_run_that_did_not_end_on_a_final_answer_is_never_done(stop, result):
    job = worked(Job("t1"))
    job.checked("")                                                      # even with a check that found nothing before the end
    assert job.close(stop, "why it ended").result == result and job.ended > 0
    assert job.result not in (VERIFIED, ANSWERED)


def test_a_plain_answer_with_no_work_is_answered_and_says_nothing_more():
    assert (Job("t1").close("final").result, Job("t1").close("final").reason) == (ANSWERED, "")
    assert Job("t1").close("final", switch_on=False).result == ANSWERED


def test_work_is_verified_only_by_a_check_that_ran_and_found_nothing():
    job = worked(Job("t1"))
    job.checked("")
    assert job.close("final").result == VERIFIED and job.shown()["check"] == "yes" and job.shown()["writes"] == 1


@pytest.mark.parametrize("why,kw,outcome,said", [
    ("the switch is off", {"switch_on": False}, "", "the final check is off"),
    ("the check could not be made", {}, type("NotChecked", (), {"reason": "timeout"})(), "the final check did not run: timeout"),
    ("the check cannot tell a yes from a skip", {"check_says_when_it_did_not_run": False}, "", "the final check does not say whether it ran"),
    ("the check was never asked", {}, None, "no final check was made")])
def test_a_check_that_did_not_run_never_reads_as_passed(why, kw, outcome, said):
    job = worked(Job("t1"))
    if not (outcome is None):
        job.checked(outcome)
    job.close("final", **kw)
    assert job.result == UNVERIFIED and job.reason == said, why


def test_the_final_checks_own_word_for_a_check_it_did_not_make_is_not_a_yes():
    skipped = completion.NotChecked("timeout")
    assert skipped == "" and isinstance(skipped, str)                    # it finds nothing, so the agent is not sent back
    job = worked(Job("t1"))
    job.checked(skipped)
    assert job.close("final").result == UNVERIFIED and job.reason == "the final check did not run: timeout"


def test_what_the_final_check_still_finds_makes_the_job_incomplete_and_a_later_yes_takes_it_back():
    job = worked(Job("t1"))
    job.checked("the README was not updated")
    job.see({"type": "completion_check", "round": 1, "of": 1})
    assert job.passes == 1 and job.sent_back == ["the final check"]
    again = Job.from_dict(job.as_dict())
    again.checked("the README was not updated")
    assert again.close("final").result == INCOMPLETE and again.reason == "the final check still found: the README was not updated"
    job.checked("")
    assert job.close("final").result == VERIFIED


@pytest.mark.parametrize("event,said", [
    ({"type": "answer_truncated", "final": True}, "the answer was cut by the output limit"),
    ({"type": "gate", "decision": "stop"}, "the project's checks still fail"),
    ({"type": "long_answer", "event": "done", "stopped": "length", "length": {"respected": False, "said": "Length not respected: 10 words"}}, "Length not respected: 10 words"),
    ({"type": "long_answer", "event": "done", "stopped": "short_segments"}, "a long text stopped before its end (short_segments)")])
def test_a_fact_the_harness_measured_is_against_a_finished_job_whatever_the_check_says(event, said):
    job = worked(Job("t1"))
    job.see(event)
    job.checked("")
    assert job.close("final").result == INCOMPLETE and said in job.reason


def test_an_answer_still_being_continued_and_a_text_written_again_and_right_are_not_problems():
    job = worked(Job("t1"))
    job.see({"type": "answer_truncated", "final": False})
    job.see({"type": "long_answer", "event": "done", "stopped": "length", "length": {"respected": False, "said": "Length not respected: 10 words"}})
    job.see({"type": "long_answer", "event": "done", "stopped": "", "length": {"respected": True, "said": "Length respected"}})
    job.checked("")
    assert job.problems == [] and job.close("final").result == VERIFIED


def test_a_length_that_was_measured_and_is_right_is_said_also_when_nothing_else_was_checked():
    job = Job("t1")
    job.see({"type": "long_answer", "event": "done", "stopped": "", "length": {"respected": True, "said": "Length respected: 27010 words, 27000 words asked (21600 to 33750 accepted)."}})
    assert job.close("final").result == UNVERIFIED
    assert job.reason == "Length respected: 27010 words, 27000 words asked (21600 to 33750 accepted). Beyond that, no final check was made"
    job = Job("t2")
    job.see({"type": "long_answer", "event": "done", "stopped": "", "length": {"respected": True, "said": "Length respected: 27010 words."}})
    job.checked("")
    assert job.close("final").result == VERIFIED and job.reason == "Length respected: 27010 words. the final check found nothing missing"
    job = Job("t3")
    job.see({"type": "long_answer", "event": "done", "stopped": ""})            # a long text with no stated length: nothing was measured
    assert job.close("final").result == ANSWERED


def test_what_sent_the_agent_back_is_counted_and_failed_calls_too():
    job = Job("t1")
    for event in ({"type": "todo_open", "count": 2}, {"type": "gate", "decision": "retry"}, {"type": "stop_denied", "final": False}, {"type": "stop_denied", "final": True}):
        job.see(event)
    worked(worked(job, "shell_command", "failed"), "read_file")
    assert job.passes == 3 and job.sent_back == ["the checklist", "the project's checks", "a stop hook"]
    assert (job.calls, job.failed, job.writes) == (2, 1, 0)


def test_a_job_cut_by_the_end_of_the_process_is_interrupted_and_a_record_is_read_back():
    job = worked(Job("t1", origin="cron", request="x" * 30000))
    assert len(job.request) == 20000
    back = Job.from_dict(job.as_dict())
    assert back is not None and back.calls == 1 and back.origin == "cron" and not back.result
    assert back.interrupt().result == INTERRUPTED and Job.from_dict({}) is None and Job.from_dict({"turn": "t", "calls": "many", "nope": 1}) is not None


# -- in a conversation ---------------------------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _switch_back():
    yield
    persistence.configure(None)


def conversation(tmp_path, model, check=None):
    """A session whose final check is `check` (what it gives back each time the agent says it is done) in place of the model's, with the
    person's switch on; without `check` the switch is as a stack with no choice file leaves it: off."""
    ws = tmp_path / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    built = build_agent(AgentConfig(workspace=str(ws), data_dir=str(tmp_path / "data"), use_memory=False, use_checkpoints=False, permission_mode="auto", max_turns=8),
                        client=model)
    if check is not None:
        built.agent.completion, built.agent.objective = check, None
        persistence.configure(lambda: True)
    events = Events()
    session = Session(built, SessionStore(tmp_path / "hist", redact=built.agent.secrets.mask_secrets), events, session_id="s1", sleep=lambda s: None)
    return session, events, built


WRITE = call("write_file", {"path": "a.txt", "content": "uno"})


def test_a_plain_answer_ends_as_answered_in_the_done_event_and_in_an_event_of_its_own(tmp_path):
    session, ev, built = conversation(tmp_path, Model(say("Ciao.")))
    session.send("m1", "ciao")
    done = ev.wait("done")
    job = ev.wait("job_record")
    assert done["job"] == {"result": ANSWERED, "reason": ""} and job["turn"] == done["turn"] and job["calls"] == 0 and job["origin"] == "person"
    assert ev.kinds().index("job_record") < ev.kinds().index("done")
    assert session.jobs[-1]["result"] == ANSWERED and session.jobs[-1]["request"] == "ciao"


def test_work_the_final_check_passed_is_verified_only_when_the_check_says_when_it_did_not_run(tmp_path, monkeypatch):
    session, ev, built = conversation(tmp_path, Model(WRITE, say("Fatto.")), check=lambda *a, **k: "")
    session.send("m1", "crea a.txt con uno")
    assert ev.wait("done")["job"]["result"] == (VERIFIED if hasattr(completion, "NotChecked") else UNVERIFIED)
    monkeypatch.setattr(completion, "NotChecked", type("NotChecked", (), {}), raising=False)        # a check that says when it did not run
    session, ev, built = conversation(tmp_path / "b", Model(WRITE, say("Fatto.")), check=lambda *a, **k: "")
    session.send("m1", "crea a.txt con uno")
    done = ev.wait("done")
    assert done["job"] == {"result": VERIFIED, "reason": "the final check found nothing missing"} and ev.wait("job_record")["writes"] == 1


def test_a_check_that_could_not_be_made_leaves_the_work_unverified_with_the_reason(tmp_path):
    skipped = type("NotChecked", (), {"reason": "timeout", "__bool__": lambda self: False})()
    session, ev, built = conversation(tmp_path, Model(WRITE, say("Fatto.")), check=lambda *a, **k: skipped)
    session.send("m1", "crea a.txt con uno")
    done = ev.wait("done")
    assert done["stop_reason"] == al.FINAL and done["job"] == {"result": UNVERIFIED, "reason": "the final check did not run: timeout"}


def test_what_the_check_still_finds_after_the_agent_was_sent_back_ends_the_job_as_incomplete(tmp_path):
    session, ev, built = conversation(tmp_path, Model(WRITE, say("Fatto."), say("Fatto, davvero.")), check=lambda *a, **k: "b.txt was not created")
    session.send("m1", "crea a.txt e b.txt")
    done = ev.wait("done")
    job = ev.wait("job_record")
    assert done["job"]["result"] == INCOMPLETE and done["job"]["reason"] == "the final check still found: b.txt was not created"
    assert job["passes"] == 1 and job["sent_back"] == ["the final check"] and job["check"] == "found"


def test_with_the_checks_own_switch_off_work_is_unverified_though_the_check_gives_back_nothing(tmp_path):
    from tadamoo import side_uses
    session, ev, built = conversation(tmp_path, Model(WRITE, say("Fatto.")), check=lambda *a, **k: "")
    side_uses.save("completion_check", on=False)                       # the use switched off in the technical session's settings
    try:
        session.send("m1", "crea a.txt con uno")
        assert ev.wait("done")["job"] == {"result": UNVERIFIED, "reason": "the final check is off"}
    finally:
        side_uses.save("completion_check", on=True)


def test_a_request_the_final_check_was_never_asked_about_is_not_verified(tmp_path):
    asked = []
    session, ev, built = conversation(tmp_path, Model(WRITE, say("Fatto.")), check=lambda *a, **k: asked.append(1) or "")
    original = built.agent._before_end
    built.agent._before_end = lambda content: setattr(built.agent, "_completion_closed", True) or original(content)     # as for a message that asks for nothing
    session.send("m1", "crea a.txt con uno")
    done = ev.wait("done")
    assert asked == [] and done["job"] == {"result": UNVERIFIED, "reason": "no final check was made"}


def test_with_the_switch_off_work_is_unverified_and_says_so(tmp_path):
    session, ev, built = conversation(tmp_path, Model(WRITE, say("Fatto.")))
    session.send("m1", "crea a.txt con uno")
    assert ev.wait("done")["job"] == {"result": UNVERIFIED, "reason": "the final check is off"}


def test_a_long_text_outside_its_length_is_the_jobs_reason_and_one_inside_it_says_the_numbers(tmp_path):
    session, ev, built = session_with(tmp_path, ShortSession(more="nothing"))
    session.send("m1", BOOK_RUN)
    done = ev.wait("done")
    assert done["job"]["result"] == INCOMPLETE and "Length not respected" in done["job"]["reason"]
    session, ev, built = session_with(tmp_path / "b", ShortSession(more="comply"))
    session.send("m1", BOOK_RUN)
    done = ev.wait("done")
    assert done["stop_reason"] == al.FINAL and done["job"]["result"] == UNVERIFIED
    assert done["job"]["reason"].startswith("Length respected:") and "27000 words asked" in done["job"]["reason"] and done["job"]["reason"].endswith("the final check is off")


def test_a_job_that_was_running_when_the_process_ended_comes_back_interrupted_never_done(tmp_path):
    session, ev, built = conversation(tmp_path, Model(say("Ciao.")))
    session.send("m1", "ciao")
    ev.wait("done")
    session.tasks["t9"] = Task("t9", "build the site", session.agent, job=worked(Job("t9", request="build the site")))
    session._save()
    later, ev2, _ = conversation(tmp_path, Model())
    later.restore()
    assert [j["result"] for j in later.jobs] == [ANSWERED, INTERRUPTED] and later.jobs[-1]["request"] == "build the site" and later.jobs[-1]["calls"] == 1
    told = ev2.wait("job_record")
    assert told["turn"] == "t9" and told["result"] == INTERRUPTED
