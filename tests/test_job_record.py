"""The record of a request's job (tadamoo/job/record.py): one result and its reason for every way a request ends, and a check that did not
run never read as passed. No model."""
import pytest

from tadamoo.job import INCOMPLETE
from tadamoo.job.record import ANSWERED, FAILED, INTERRUPTED, STOPPED, UNVERIFIED, VERIFIED, WAITING, Job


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
