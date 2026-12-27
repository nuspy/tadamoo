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

**A check that did not run never reads as passed.** `verified` needs a check that ran and said yes. A final check whose answer cannot
tell a yes from a check it did not make (`tadamoo.completion` without `NotChecked`) never gives `verified`: the work is `unverified`.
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

## Limits

The record observes; it does not send the agent back by itself. The final check, the project's checks, the checklist nudge and the stop
hooks still decide that in `AgentLoop._before_end`, each with its own count. The reasons are English sentences of the harness.

Tests: `tests/test_job_record.py`, `serve/tests/test_job_page.py`.
