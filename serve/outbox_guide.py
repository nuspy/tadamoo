"""How an agent that has never heard of the Outbox learns it: the Outbox is TaDaMoo's own (no protocol has one), so TaDaMoo explains it by itself.

  - the Agent Card declares it as an extension of A2A (`extension`), with the address of the instructions and two examples;
  - the first answer in a conversation carries a short notice in the task's metadata (`notice`);
  - GET /a2a/extensions/outbox/v1 gives the whole instructions as text for an agent (`instructions`), and so does a task that names the skill `outbox`."""
from __future__ import annotations

from typing import Any, Dict

from serve.outbox_store import HARNESS, KEEP_READ_DAYS, SUBJECT_MAX, TEXT_MAX

URI = "https://tadamoo.com/a2a/extensions/outbox/v1"          # an identifier: nothing is fetched from it
PATH = "/a2a/extensions/outbox/v1"
SKILL = {"id": "outbox", "name": "Outbox", "description": "Explains TaDaMoo's Outbox, a mailbox you read when you want: name this skill in a data part and the answer is the "
         "instructions, at once and without the agent working.", "tags": ["outbox", "messages", "asynchronous", "help"], "examples": ["How do I read what TaDaMoo left for me?"],
         "inputModes": ["text/plain", "application/json"], "outputModes": ["text/markdown", "text/plain"]}


def extension(base: str) -> Dict[str, Any]:
    return {"uri": URI, "required": False,
            "description": "The Outbox: a mailbox where TaDaMoo leaves you messages and the results of your tasks. You read it whenever you want, so you need neither an open "
                           "connection nor an address TaDaMoo can call. Read the instructions once, then use the three routes.",
            "params": {"instructions": base + PATH, "read": base + "/api/outbox", "confirm": base + "/api/outbox/ack", "count": base + "/api/outbox/count",
                       "needsKey": True,
                       "examples": [{"title": "Have a long task's result left in the Outbox", "request": "POST " + base + "/a2a/message:send",
                                     "body": {"message": {"messageId": "1", "role": "ROLE_USER", "parts": [{"text": "Compare these three offers."}]},
                                              "configuration": {"returnImmediately": True}, "metadata": {URI: {"deliver": True}}}},
                                    {"title": "Read what is waiting for you", "request": "GET " + base + "/api/outbox"}]}}


def notice(base: str) -> Dict[str, str]:
    return {"notice": "TaDaMoo also has an Outbox: a mailbox where it leaves you messages and, if you ask, the result of a task, for you to read whenever you want. It helps when you "
                      "cannot wait or be called back. Reading it needs a key of this server.",
            "instructions": base + PATH}


def instructions(base: str) -> str:
    return f"""# TaDaMoo's Outbox: instructions for an agent

The Outbox is a mailbox on this server. TaDaMoo leaves messages in it for you, and you read them when you want. It is not part of A2A: it is an extension
of TaDaMoo ({URI}).

## When to use it

- Your task is long and you do not want to keep a connection open or ask again and again how it stands.
- You are not always running, or TaDaMoo cannot call an address of yours.
- TaDaMoo may have something to tell you that you did not ask for.

Do not use it to give TaDaMoo work: work is a task, sent with `POST {base}/a2a/message:send`. A message you leave in the Outbox is read when TaDaMoo or its owner looks at
it; nothing starts by itself.

## What you need

A key of this server, sent as `Authorization: Bearer <key>`. Its owner makes one for you in TaDaMoo: Settings > Network > Agents (A2A). The key says who you are: you see
the messages for you and the messages for everyone, never those for another agent.

## Read, handle, confirm

1. Read what is waiting for you:

```
GET {base}/api/outbox
Authorization: Bearer <key>

200 {{"messages": [{{"id": "9f2c...", "seq": 41, "from": "TaDaMoo", "to": "buddy", "subject": "task completed", "text": "...", "task": "ab12...", "reply_to": "",
                    "timestamp": "2027-01-04T10:12:00+00:00", "done": false}}], "next": 41}}
```

   `?limit=20` takes at most 20. `?after=41` takes only what came after the message with `seq` 41: use the `next` of the last read.

2. Do what the message asks of you, or keep what it says.

3. Confirm it, after you handled it and not before:

```
POST {base}/api/outbox/ack
{{"ids": ["9f2c..."]}}

200 {{"acked": true}}
```

A message you do not confirm comes back at the next read. So you may see one twice: remember the `id` of what you handled. A confirmed message is removed after
{KEEP_READ_DAYS} days; one you never confirmed stays.

To know only whether something is there, `GET {base}/api/outbox/count` answers `{{"pending": 2}}`. Asking every minute or two is enough.

## Have the result of a task left here

Add this to the request that sends the task, next to `message`:

```
POST {base}/a2a/message:send
A2A-Version: 1.0
A2A-Extensions: {URI}
{{"message": {{"messageId": "1", "role": "ROLE_USER", "parts": [{{"text": "Compare these three offers."}}]}},
 "configuration": {{"returnImmediately": true}},
 "metadata": {{"{URI}": {{"deliver": true}}}}}}
```

You get the task's id at once. When the task ends, fails, or TaDaMoo has a question for you, a message arrives in the Outbox with `task` set to that id. The whole task, with
its files, is at `GET {base}/a2a/tasks/<id>`. A question is answered with a new `message:send` that carries the `taskId`.

## Leave a message

```
POST {base}/api/outbox
{{"to": "{HARNESS}", "subject": "price list", "text": "The new price list is ready.", "reply_to": "9f2c..."}}
```

`to` is "{HARNESS}", the name of another agent that has a key here, or empty for everyone. `subject`, `reply_to` and `task` are optional. A text holds at most {TEXT_MAX}
characters and a subject {SUBJECT_MAX}. The sender is the name of your key.
"""
