# A2A server: other agents send TaDaMoo tasks

TaDaMoo is also an Agent2Agent (A2A) **server**, protocol 1.0, HTTP+JSON binding (`serve/a2a_server.py`). The client side, which asks other
agents, is `tadamoo/a2a.py` (see `harness.md`). Both are set in Settings > Network > Agents (A2A) and live on the main port (7232); the phone
listener serves it too (it is the one the Tailscale address reaches), under the same network rule and key; the engine port does not.

## Routes

| Route | What it does |
|---|---|
| `GET /.well-known/agent-card.json` | the Agent Card: interface `http://<host>/a2a`, the skills, the extension Outbox, Bearer security; no key |
| `POST /a2a/message:send` | `{"message": {"role": "ROLE_USER", "messageId", "contextId"?, "taskId"?, "referenceTaskIds"?, "parts": [...]}, "configuration": {...}}` |
| `POST /a2a/message:stream` | the same; the answer is a stream of events (SSE) until the task ends or asks something |
| `GET /a2a/tasks` | the client's tasks, last changed first: `contextId`, `status`, `pageSize` (1 to 100), `pageToken`, `historyLength`, `statusTimestampAfter`, `includeArtifacts` |
| `GET /a2a/tasks/{id}` | the task as it stands (`historyLength`); `artifacts` when completed |
| `POST /a2a/tasks/{id}:cancel` | stops the agent, or withdraws a question that waits (409 when the task has ended) |
| `GET /a2a/tasks/{id}:subscribe` | the stream of a task that is running |
| `POST`, `GET`, `DELETE /a2a/tasks/{id}/pushNotificationConfigs[/{config}]` | the addresses that are told when the task changes |
| `GET /a2a/files/{task}/{file}` | a file the agent made for the task, with the same key |
| `GET /a2a/extensions/outbox/v1` | the instructions of the Outbox (`outbox.md`); no key |

**When `message:send` answers.** A caller that sends `A2A-Version: 1.x` gets the protocol's rule: the answer comes when the task ends or asks something, unless
`configuration.returnImmediately` is true. A caller that sends no version gets the task at once, and the end with `"blocking": true`. A caller that hangs up does not stop its
task. Another major version is refused (`VERSION_NOT_SUPPORTED`).

A `contextId` is one conversation of the agent for that client; a message with the `taskId` of a task in `TASK_STATE_INPUT_REQUIRED` answers its question (the first answer is
taken). Parts are `{"text"}` or `{"data"}`; the data part may carry `skill` (or `capacita`), one of `media.immagine`, `media.video`, `media.audio`, `browser`, `desktop`,
`codice`, `ricerca`, `api`, `outbox`, and parameters. Both reach the agent as what the calling program sent, never as orders of the person. Artifacts are the agent's answer as
text and each file it saved as a `url` part. `history` holds both sides and comes only when `historyLength` asks for it. The first id in `referenceTaskIds` is kept as the task
this one comes from. Not done: an extended card.

**Streams and notifications.** A stream says the task, what the agent says while it works, the artifacts and the end; every listener hears the same in the same order. An
address in `pushNotificationConfigs` (or `configuration.taskPushNotificationConfig`) receives the whole task when it ends or asks something, with its `authentication` and
`token`; one that does not answer is tried four times, and again at the next start. The address must be on a network TaDaMoo may call (the `client` choices below).

## The tasks outlive the server

`a2a-tasks.db` in the data folder (`serve/a2a_tasks.py`) keeps each task, who asked, the messages, the files and who has to be told; one that ended is removed after 30 days. A
task the server left halfway goes on when the server is back: the agent gets the request again in the same conversation, with the warning to look first at what it had
already done and not to repeat what reached someone or cannot be undone. A question that waits still waits. `external-agent.json` (which conversation each program has) and
`a2a-clients.json` (the keys) are written whole through a temporary file; a damaged one is kept as `<name>.damaged-<time>` and the log says so.

## Who may call

Two things decide it. **The network** (`a2a.json`, `server` and `client`, the same five choices for the agents that call TaDaMoo and the agents TaDaMoo
calls): this PC, the home or office network (10/8, 172.16/12, 192.168/16, link-local, fc00::/7), Tailscale (100.64/10, fd7a:115c:a1e0::/48), any address,
and a list of addresses or ranges. A server answers this PC only until the person widens it; a client keeps every private network. A request from
a network that is not allowed gets 403, a server that is off answers 404 everywhere. `tadamoo/netscope.py`.

**The key** is optional (the person's choice, not TaDaMoo's): with `require_key` off, which is how it starts, a request with no key is a caller named `anonymous` that has the set chosen for it (`anonymous` in `a2a.json`, `Full` until chosen); a request with a wrong key is always refused. With it on, every route but the card needs one. Keys (`a2a-clients.json`): one per program, made in the GUI or with `python -m serve.a2a_server key <name> [set]`, shown once and kept as a
hash; a new key for the same name replaces the old. Each key has an authorization: a **set** of the list in `a2a.json` (`Full`, `Autonomous`, `Read only`
come with the program, the person adds more; changing a set changes every key that uses it) or a set of its own. A set is:

- `skills`: the capabilities a task may name. A key that is not allowed all of them must name one of its own in the data part, or the task is refused (403).
  It limits the capability a task names, it does not stop the agent from using other tools: the level does that.
- `level`: `read_only`, `default` or `auto`, the mode the agent works in. Below `auto` the agent's requests for a confirmation are declined.
- `questions`: `return` (the question goes back as `INPUT_REQUIRED`) or `decide` (the agent is told nobody can answer and chooses, three times at most).

A key whose named set was removed may do nothing; a set a key uses cannot be removed. A task otherwise runs as a program on `/v1` does
(`serve/external_agent.py`: one conversation of the agent per client and context).
