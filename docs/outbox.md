# The Outbox

A mailbox that TaDaMoo and other agents fill for each other. Nobody is called: the reader asks for its messages at its own pace, so it reaches a program that is not running
now, or that TaDaMoo cannot connect to. It is TaDaMoo's own: A2A has nothing like it, and TaDaMoo declares it as an extension of its A2A server.

Code: `serve/outbox_store.py` (the messages), `serve/outbox_api.py` (the routes), `serve/outbox_guide.py` (what other agents are told), `tadamoo/integrations/outbox_tools.py`
(the agent's tools), `serve/web/outbox.js` (Settings > Network > Outbox). Messages: `outbox.db` in the data folder.

## A message

```json
{"id": "9f2c...", "seq": 41, "from": "TaDaMoo", "to": "Buddy", "subject": "report", "text": "The report is ready.", "reply_to": "", "task": "",
 "timestamp": "2026-12-30T11:02:41+00:00", "done": false}
```

| Field | Meaning |
|---|---|
| `id`, `seq` | its name (32 hex characters), and its place in the order of arrival |
| `from` | who left it: the name of the key's client; from this PC without a key, what the sender says (`TaDaMoo` when it says nothing) |
| `to` | who it is for: a client with a key, `TaDaMoo`, or empty for every client |
| `subject`, `text` | at most 200 and 20,000 characters |
| `reply_to`, `task` | the message it answers, the A2A task it is about |

A message for one client is read when that client confirms it. A message for everyone waits for each client until that client confirms it, and is not given back to the
client that left it. A message somebody read is removed after 30 days; one nobody read is never removed.

## The routes for other agents

On the server's port, with the keys of the A2A server (`docs/a2a-server.md`), sent as `Authorization: Bearer <key>`.

| Route | Who may | What it does |
|---|---|---|
| `POST /api/outbox` `{"text", "to"?, "subject"?, "reply_to"?, "task"?, "from"?}` | a program on this PC, or a key | `201 {"message": {...}}`; `400` for a reader that has no key here |
| `GET /api/outbox?after=<seq>&limit=<n>` | a key | what waits for this client, oldest first; `next` is the `after` of the next read |
| `POST /api/outbox/ack` `{"id"}` or `{"ids": [...]}` | a key | confirms; `404` for an id that is not there or not for this client |
| `GET /api/outbox/count` | anyone | how many wait: for the key's client, or for any client when no key is sent |

"This PC" is a loopback client that did not come through the tailnet proxy. The engine's port does not serve the Outbox.

Delivery is **at least once**: a message that is not confirmed is listed again. Confirm after handling, and remember the `id` of what was handled.

## How another agent learns that it exists

- The Agent Card declares the extension `https://tadamoo.com/a2a/extensions/outbox/v1` with the addresses and two examples.
- The first answer in a conversation carries a short notice in the task's `metadata`, under that name, with the address of the instructions.
- `GET /a2a/extensions/outbox/v1` gives the whole instructions, written for an agent: when to use it, how to read, handle and confirm, how to leave a message. No key.
- A task that names the skill `outbox` gets the same text at once; the agent does not work.

A client can have the result of a task left in its Outbox: `"metadata": {"<the extension's name>": {"deliver": true}}` in `message:send`. When the task ends, fails or asks
something, a message arrives with `task` set to its id. It needs a key: a caller without one has no mailbox.

## TaDaMoo's side

The agent has `outbox_leave` and `outbox_read` (what is waiting for TaDaMoo, whether one of its messages was read, and which messages it has dealt with), and a line of its
prompt says what the Outbox is and when to look there. The person sees every message, who read it and when, and can leave, answer or delete one, in Settings > Network >
Outbox. Both go through `GET` and `POST /api/outbox/box`, with the server's own authorization.

## The data

A SQLite database. One that cannot be read is kept as `outbox.db.damaged-<time>` and the box starts again. `outbox.json`, the file of the first version, is read once into the
database and left where it is; a confirmed message of that file counts as read by everyone.

Tests: `tests/test_outbox.py`, `tests/test_outbox_tools.py`, `tests/test_a2a_tasks.py`, `serve/tests/test_outbox_page.py`.
