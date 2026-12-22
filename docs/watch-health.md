# Watch health: the watch's data for the agent

The `watch-health` plugin (`skills/plugins/watch-health`) lets the agent read what the person's Galaxy Watch and Watch_ECG measured and concluded: heart rate, steps, ECG and HRV reports,
events. It is a plugin because it is a program (four tools, loaded only when one is called) and a skill (how to speak about the data), and both travel together. It is not an MCP server:
nothing has to run beside the harness, and no port is opened.

## How the data arrives

```
watch ──Wearable channel──▶ phone ──HTTP, over Tailscale, the phone's key──▶ the server (the port it already listens on)
                                                POST /api/health/ingest ──▶ <user data>/health/<kind>.jsonl ◀── the plugin's tools read
```

- The sender is the phone: the TaDaMoo watch link (readings of the watch) or the Watch_ECG companion (its reports). The PC accepts a request with a valid key, as for every other route
  (`serve/handler.py`, `_health_post`).
- `POST /api/health/ingest` takes `{"source": "watch" | "watch_ecg", "records": [{"kind", "at", "id"?, "data"}]}`: `at` is milliseconds since 1970, `kind` a short lowercase name,
  `data` a JSON object. It answers `{stored, duplicate, rejected: [{index, reason}]}`. A record with the same source, kind, time and id is kept once, so a client may send again what it
  is not sure arrived. `GET /api/health` lists what is kept.
- The files are plain text in the user data folder (like the conversations), appended and never rewritten. They are not encrypted by TaDaMoo. Nothing expires.
- ACP is not on this path: it talks over stdio to a process on the same machine, so it does not cross the network between the phone and the PC.

## Kinds

The PC does not fix them: it keeps what it is sent. The ones the senders use: `vitals` (`hr`, `steps`, `spo2`, `temp_c`), `ecg_report` (rhythm, intervals, quality, confidence,
limitations), `hrv` (`rmssd`, `sdnn`, `pnn50`), `event` (what was flagged).

## The tools

`health_overview` (kinds, counts, age of the last), `health_now` (the newest record of each kind), `health_recent(kind, hours, limit)`, `health_stats(kind, field, hours)` (min, mean, median,
max). Every record is shown with its age. The skill (`skills/watch-health/SKILL.md`) says how to speak of it: a measurement apart from a conclusion, never a diagnosis, 112 first for chest pain,
fainting or sudden breathlessness.

## Code and tests

`serve/health_store.py`, `serve/tests/test_health_store.py`, `serve/tests/test_api_health.py`, `tests/test_watch_health_plugin.py`.
