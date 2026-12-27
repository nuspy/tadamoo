# A stated length is held

A request that states a length ("40,000 words", "120 pagine", `words` of `write_long`, the Long answer control with a number) sets a
target. `tadamoo/job/length.py` is the one place that says whether a text respects it: `target` (the number and its band, 0.8 to 1.25
times it, 0.97 to 1.03 when the request says exact), `check` (inside the band, under it, over it: words are counted, no model is
called), `part_target` (a part's share of the target) and `progress` (whether a round of additions moved a short part enough to ask
again). A length the harness estimated by itself is not a target and nothing here applies to it.

## While the text is written

`LongFlow` (`serve/longflow.py`) takes the target when the caller says the length was stated (`stated`), and the engine
(`LongAnswer._lengthen`, `tadamoo/longform.py`) holds every part to its share before the part is kept and delivered:

- a part under its share that is not the last gets more text after its end: the model reads the part it wrote and is asked for the
  words that are missing, as new text of the same part;
- the last part closes the text, so nothing goes after it: it is asked for again whole, longer;
- what comes back is checked by plain code (empty, a remark about the task, a repetition, a paragraph of an earlier part, another
  language, an open code fence) and left out when it is not good;
- a round is asked again only while it adds words (at least 50, and a twentieth of what was missing). A round that adds less ends the
  attempts for that part with a `length_stuck` warning: a model that does not write more is not asked forever.

Each round is a `length` event (`index`, `round`, `how`: `add` or `rewrite`, the numbers). The parts are delivered in order and as they
end, so what a client streamed is the text. What the model wrote in one go still decides the size of the parts left (`next_size`); the
words added afterwards are taken off what the later parts are asked to make up.

A stated length that fits one reply is held too: the harness writes the text in one part (`Session._long_job`, and `write_long` with
`words`) instead of leaving it to the model's own reply. A control left on for a whole conversation writes nothing for a message of a
few words that names no text and no length (`longform.asks_for_text`). A part whose call failed for a reason waiting can cure (the
provider unreachable, busy, loading, a server fault) is asked again after 2, 5, 15, 30 and 60 seconds (`retrying` events), and a Stop
ends the waiting; a request the provider will always refuse is not asked again.

## When the text ends

The closing `done` event carries `length`: `{status: met|short|long, respected, words, asked, band, missing, excess, said}`, measured
on the text as it is after the review. A text outside its band has `stopped: "length"`, `finish: "length"` and a `length_short` or
`length_long` warning with the sentence in `said`. A text over the band is reported and not cut.

- **The harness writes the text** (`Session._long_run`): a text that stopped before its end or is outside its band ends the request
  with `stop_reason: "incomplete"` (`tadamoo.job.INCOMPLETE`) and the reason in `error`, shown under the text; it is never `final`.
- **`write_long`**: the result the model reads says "Length respected" or "Length not respected" with the numbers, and for a text that
  is not, that it must not be presented as complete. When the model answers as if it were done all the same, the request still ends as
  `incomplete`, naming the file (`Session._long_outcome`). The same length written again and respected clears the earlier attempt.
- **The API** (`long_answer` of `/v1/chat/completions`): the last chunk has `finish_reason: "length"` and `long_answer.length`.

## What this does and does not guarantee

Guaranteed by the code: the count is made, on the final text; a text outside the band of a stated length is never reported as
finished; the attempts to lengthen it end. Not guaranteed: that the model writes the words. Then the result says how many are missing.

The request's job ([job.md](job.md)) carries the outcome: "Length respected ..." in its reason, or `incomplete` with the numbers.

Tests: `tests/test_job_length.py`, `tests/test_longform_fixes.py` (scripted models). Real-model behaviour (how often a part needs an addition, what it costs in
calls) is not measured.
