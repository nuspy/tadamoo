# The outbox

A mailbox that TaDaMoo fills and another agent or system empties. TaDaMoo leaves a message when it has something to say and nobody is
there to hear it (a long job ended, a question waits, a reminder came due). The reader asks for the messages by itself, at its own pace:
nothing is pushed, nothing connects into the reader. Written for Buddy first; any program that can make an HTTP request can use it.

Code: `serve/outbox_api.py`, routed in `serve/handler.py`. Messages: `outbox.json` in the data folder (`TADAMOO_DATA`, by default the
TaDaMoo folder of the user's application data).

## What a message is

```json
{"id": "9f2c...", "from": "TaDaMoo", "text": "The report is ready.", "timestamp": "2026-12-30T11:02:41+00:00", "done": false}
```

| Field | Meaning |
|---|---|
| `id` | 32 hex characters, unique, made by the server |
| `from` | who left it, at most 60 characters; `TaDaMoo` when the sender says nothing |
| `text` | the message, at most 20,000 characters (the rest is cut) |
| `timestamp` | UTC, ISO 8601, seconds |
| `done` | `false` until the reader confirms it |

A message lives in one of two states: unconfirmed (`done: false`) or confirmed. Only unconfirmed ones are ever listed.

## The four routes

All on the server's port (7232 by default) and, for the key, the same keys as the A2A server (`docs/a2a-server.md`: one key per client,
made in Settings > Network > Agents (A2A); the key travels as `Authorization: Bearer <key>`).

| Route | Who may | Answer |
|---|---|---|
| `POST /api/outbox` `{"from": "...", "text": "..."}` | a program on the PC the server runs on, or anyone with a key | `201 {"message": {...}}` |
| `GET /api/outbox` | a key | `200 {"messages": [...]}`, the unconfirmed ones, oldest first |
| `POST /api/outbox/ack` `{"id": "..."}` | a key | `200 {"acked": true}`; `404` for an id that is not there |
| `GET /api/outbox/count` | nobody needs a key | `200 {"pending": N}` |

Errors are `{"error": {"code", "status", "message"}}`: `400` for a body that is not what the route wants, `401` for a missing or wrong key
on a read or a confirmation, `403` for a deposit that is neither from this PC nor keyed, `404` on the engine's own port (the outbox is
not served there).

"From this PC" means a loopback client that did not come through the tailnet proxy (a request carrying `X-Forwarded-Proto` or
`X-Forwarded-Host` is treated as remote, even when it arrives on the loopback address).

## How a reader uses it

The cheap loop: ask `count`; when it is not zero, list; handle each message; confirm each one.

```
curl http://127.0.0.1:7232/api/outbox/count
curl -H "Authorization: Bearer $KEY" http://127.0.0.1:7232/api/outbox
curl -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" -d '{"id":"9f2c..."}' http://127.0.0.1:7232/api/outbox/ack
```

A message that is listed but not confirmed is listed again at the next read. So the delivery is **at least once**: a reader that handles a
message and dies before confirming sees it again, and must be able to tell it already did it (the `id` is the thing to remember).
Confirm after handling, not before.

To leave a message from another program (a script, a hook, a tool of an agent):

```
curl -H "Content-Type: application/json" -d '{"from":"backup","text":"The backup finished."}' http://127.0.0.1:7232/api/outbox
```

## Where the data is, and what the code guarantees

- One file, `outbox.json`, a JSON list of messages. Every deposit and every confirmation reads the whole file, changes it and writes it
  back through a temporary file that replaces the old one. One lock in the process keeps two requests of the server from writing
  together.
- Nothing is ever removed: a confirmed message stays in the file.
- Messages do not carry a recipient. Whoever holds any key sees all of them and may confirm any of them.

## What is wrong with it today

Found by reading the code and by running it on a scratch data folder (`serve/outbox_api.py` at the commits `a7a9e4664` and `c7fac21bb`).
The component works for one reader that polls now and then; it is a sketch of a mailbox, not yet one.

1. **A damaged file loses every message without a word.** `_read` answers an empty list for a file that cannot be read or parsed, and
   the next deposit writes that empty list plus the new message over it. Cutting the last bytes of the file and depositing once left
   one message of two; the unconfirmed one was gone and nothing said so.
2. **Nothing is ever deleted.** Confirmed messages stay forever; the file only grows and `GET` has no way to ask for less.
3. **Every deposit costs the whole file.** 2,000 deposits took 20 seconds on this PC (about 10 ms each and rising) and a 321 KB file.
4. **The length limit is in the route, not in the store.** `POST` cuts the text at 20,000 characters; `deposit()` itself, which other code
   can call, does not. Nothing limits the number of messages or the size of the file.
5. **No recipient, no ownership.** One shared mailbox: any key reads all and confirms all. Two readers (Buddy and another agent) would
   take each other's messages or confirm what the other never saw.
6. **No list parameters.** `GET /api/outbox` returns every unconfirmed message at once: no limit, no "since", no way to take only some.
7. **No confirmation of what was delivered.** A reader cannot say "I read this but cannot handle it yet", and TaDaMoo cannot ask whether
   a message was read; `done` is the only mark and it carries no time or reader.
8. **`count` answers without a key on the listener the phone reaches too.** It is meant for a polling hook with no credentials, but it
   tells anyone who can reach the port whether TaDaMoo has something waiting.
9. **No tests.** Nothing in `tests/` or `serve/tests/` exercises the outbox; the A2A tests cover the skill names the same commit added,
   not the routes.
10. **Nothing in the app shows it.** No page lists the pending messages, deletes one or says which key read them; the agent has no tool
    to leave a message (only the routes), so the messages that exist were made by hand.

The task that develops it further is in `docs/task_diary.md` and in the roadmap.
