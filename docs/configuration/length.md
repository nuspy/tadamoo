# The length of a reply a model writes

The reply length is the most tokens one reply of a model holds, the answer only (not the thinking), from one call of the model. A text longer than
it, times the words a token makes, is written in parts (see [long answers](../longform.md)). The harness may call the model many times for one
prompt, so the length of a prompt's output has no limit; this number is only what one call holds.

## Where the number comes from

Only the number written by hand counts:

- **For the loaded model**: Loader > Length of a reply, "Reply length set by hand (tokens)". It is kept in the model's record,
  `lengths/<hash of the model file's meta section>.json`, as `manual_limit_tokens`; empty or 0 clears it.
- **For a provider**: Settings > Providers, "Reply length" in the provider's form.
- **Neither written**: the general 10,000 tokens.

`GET /v1/status` returns `length.limit_tokens` (the number the model in use is read with; 0 when none is written), `length.manual_limit_tokens` and
the model's identity. The words a token makes are not part of a record: the language decides them, so they are set for each conversation in
Settings > Inference (60 when empty).

## What an old method measured

Earlier versions measured a length at the first load of a model: a text with no end, asked to go on until a cap of 30,000 tokens. It measured
what the harness can put together by asking again, not what one call writes, so nothing uses it any more: the measurement, its option
(`--measure-length`), its buttons and its numbers are gone from the code, the status and the Loader. Old records keep the numbers in their file
(`first_stop_tokens`, `natural_tokens`, `natural_words`, `reliable_tokens`, `reliable_words`, `observed_max_tokens`, and the same of each try); in the
record the server holds they carry a tripwire: any read of one writes who asked to `lengths/tripwire.log` and to the server's stderr, and raises
`TripwireError`. A new measure, of one call with a length asked for, will replace it.
