# The job of a request

Every request a conversation works on is a job, from its first step to the end of the turn. `tadamoo/job/record.py` keeps what the
harness saw happen and closes the job once, with one result and its reason. It calls no model: it reads the agent's own events and
what the final check ([harness.md](harness.md), "work until done") gives back each time the agent says it is done.

## Results

| result | when | shown |
|---|---|---|
| `verified` | the answer is final, the switch is on, the final check ran and found nothing, and no measured fact is against it | "Verified" |
| `answered` | a plain answer: no tool ran, nothing sent the agent back, nothing was measured | nothing |
| `unverified` | the work is done and no check says it is right; the reason says which: the check is off, did not run, cannot say whether it ran, or was never asked | "Done, not verified: ..." |
| `incomplete` | something asked for is known not to be met: the run ended on a budget, a loop, a failed gate or a cut call; the answer was cut by the output limit; a long text stopped early or is outside its stated length ([job-length.md](job-length.md)); the final check still found something after the agent was sent back | "Not finished: ..." |
| `waiting` | the turn ended on a question to the person | the question |
| `stopped` | the person pressed Stop | "stopped" |
| `failed` | the model call failed and the turn ended on it | the error |
| `interrupted` | the process ended while the job ran | "Interrupted" |

**A check that did not run never reads as passed.** `verified` needs the person's switch on, the check's own switch on among the
technical session's uses, and a check that ran and said yes. `tadamoo.completion.NotChecked` (an empty finding with a `reason`: no
session, no time, a reply without a verdict) is a check that did not run, and so is a check that was never asked.
What was measured and is right (a long text inside its stated length) is said in the reason whatever else was not checked.

## What is recorded

`Job`: the turn, the origin (`person`, `cron`, `plan`, ...), the request (20,000 characters at most), the tool calls that ran, failed
and wrote files, how many times the agent was sent back to work and by what (the final check, the checklist, the project's checks, a
stop hook), what the final check said the last time, the facts against a finished job (`problems`) and those found right (`measured`).

## Where it shows and where it is kept

- The `done` event of a turn carries `job: {result, reason}`; a `job_record` event before it carries the counts (`calls`, `failed`,
  `writes`, `passes`, `sent_back`, `check`, `seconds`). The Agent and Chat page shows one line under the answer for `verified`,
  `unverified` and `incomplete` (not for the last when an error already says why), and for `interrupted`.
- The audit log has one `job_record` line per request.
- The conversation keeps its last 50 jobs with its history (`jobs`), and the jobs that are running (`jobs_running`). On a restart a
  job that was running comes back as `interrupted`, with a `job_record` event: it is never read as done.

## A failure that keeps coming back

The watch on the course of a request (`tadamoo/course.py`) tells the agent once when the same tool fails the same way or calls fail in
a row. If the failure returns, `tadamoo/job/unblock.py` asks for one explicit look before the person is asked: a call of its own, that
reads only the request, the problem as the watch counted it and the last six calls that failed with the start of what they returned,
and nothing of the conversation. It fills a form: the cause, why the same way keeps failing, one other way, its first step, and how
to tell that it worked. The agent receives it as a note (`course_check` event, kind `diagnosis`), marked as advice and not as an order
of the person's.

Plain code decides whether the answer is used: it is dropped when it names no other way or no first step (the form's way of saying
that only the person can unblock it), and when the first step shares most of its words with one of the failed calls. A failed or
refused look changes nothing: the card to the person comes as it did. The look is made once for a failure; if the failure returns
after it, the card comes.

It is asked of the conversation's own model, in a call of its own, at the thinking level of `fx_course_diagnosis` (the quick jobs of
the technical session never think); it is switched with the use `course_diagnosis` (on by default, `timeout_s` 60). Tests: `tests/test_job_unblock.py`.

## A question that does not need the person

While "work until done" is on, a question the agent wants to put to the person is first looked at (`tadamoo/job/answer.py`): a call
of its own reads what the person wrote in this request (and their earlier messages the agent keeps) and the questions, and says for
each where its answer is. `person_words`: the person already said it, with their exact words quoted. `own_work`: a fact the agent can
read with its tools, with the first step to read it. `person_only`: everything else.

Plain code decides what is used:

- A yes-or-no confirmation, a secret, a question that names other people, a booking or a resource, and a question whose words or
  options are about a permission, money, a secret, sending or publishing, installing, or something that cannot be undone are never
  shown to the look and always go to the person.
- A quote must be in the person's words as they wrote them (case, quote marks and spaces aside), of three words or more, and share a
  word with the question, its options or the answer. An answer to a choice must be one of the labels offered.
- A card is settled only when every question on it is. A question settled once and asked again goes to the person. A request gets
  three looks; the harness's own cards (the course watch, intake, the long text) and the steps of the Target Loop get none.

Two places use it. `ask_user`: the tool returns the answers with their source in place of the person's, the turn does not end, and
the call does not count against the agent's asks. An answer whose last line ends with a question mark: a hidden note gives the
answer and the agent works again. Each settled question is said in the chat with its source (`question_settled` event: `source`,
`question`, `answer`, `quote`), is written to the audit log, and counts in the job as one time the agent was sent back.

It is the use `question_answer` of the technical session (on by default, `timeout_s` 30) and the function `fx_question_answer`.
Like the final check it needs the session: without one no look is made, so it never takes the conversation's own slot.
Tests: `tests/test_job_answer.py`.

## Limits

The record observes; it does not send the agent back by itself. The final check, the project's checks, the checklist nudge and the stop
hooks still decide that in `AgentLoop._before_end`, each with its own count. The reasons are English sentences of the harness. A task
of the Target Loop has no final check of its own, so its job is `unverified`: the loop's judge is what verifies it.

Tests: `tests/test_job_record.py`, `serve/tests/test_job_page.py`.

## The sources of the answer

Before the final check asks whether the request is met, `tadamoo/job/evidence.py` compares the answer, and the files the agent wrote, with what
the agent really read in this request. Every time of day, web address and phone number must be in a tool's result; a file the agent wrote is not a
source. One that is in none goes back to the agent, by name: look it up, or say that it is an estimate. A line that already says it is uncertain
is left alone. This needs no model. The project's checks, the open items of the list and these are sent together, in one note.
