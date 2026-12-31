# A2A server: other agents send TaDaMoo tasks

TaDaMoo is also an Agent2Agent (A2A) **server**, protocol 1.0, HTTP+JSON binding (`serve/a2a_server.py`). The client side, which asks other
agents, is `tadamoo/a2a.py` (see `harness.md`). Both are set in Settings > Network > Agents (A2A) and live on the main port (7232); the phone
listener serves it too (it is the one the Tailscale address reaches), under the same network rule and key; the engine port does not.

## Routes

| Route | What it does |
|---|---|
| `GET /.well-known/agent-card.json` | the Agent Card: interface `http://<host>/a2a`, the 8 skills, Bearer security; no key |
| `POST /a2a/message:send` | `{"message": {"role": "ROLE_USER", "messageId", "contextId"?, "taskId"?, "parts": [...]}, "configuration": {"blocking"?}}` |
| `GET /a2a/tasks/{id}` | the task as it stands; `artifacts` when completed |
| `POST /a2a/tasks/{id}:cancel` | stops the agent (409 when the task has ended) |
| `GET /a2a/files/{task}/{file}` | a file the agent made for the task, with the same key |

`message:send` answers at once with the task in `TASK_STATE_WORKING` (or `COMPLETED` when it was quick); `blocking: true` waits for the end.
A `contextId` is one conversation of the agent for that client; a message with the `taskId` of a task in `TASK_STATE_INPUT_REQUIRED` answers its
question. Parts are `{"text"}` or `{"data"}`; the data part may carry `skill` (or `capacita`), one of `media.immagine`, `media.video`, `media.audio`,
`browser`, `desktop`, `codice`, `ricerca`, `api`, and parameters. Both reach the agent as what the calling program sent, never as orders of the person.
Artifacts are the agent's answer as text and each file it saved as a `url` part. Not done: streaming, push notifications, an extended card; the tasks
live in memory (the files stay in the output store). The keys file (`a2a-clients.json`) is written whole through a temporary file; one that cannot be
parsed is kept as `a2a-clients.json.damaged-<time>` and the log says so (no key then works until new ones are made).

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
