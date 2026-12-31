"""TaDaMoo as an Agent2Agent (A2A) server, protocol 1.0, HTTP+JSON binding: another program, with a key of its own, sends the agent a task and reads its
result. It is the other side of tadamoo/a2a.py (which only asks other agents).

    GET    /.well-known/agent-card.json    the Agent Card: what TaDaMoo does (skills) and where (the interface below); no key, it holds nothing private
    POST   /a2a/message:send               {"message": {"role": "ROLE_USER", "messageId", "contextId"?, "taskId"?, "referenceTaskIds"?, "parts": [{"text"} | {"data"}]},
                                            "configuration": {"returnImmediately"?, "historyLength"?, "taskPushNotificationConfig"?}} -> {"task": {...}}
    POST   /a2a/message:stream             the same request; the answer is a stream of events (SSE) until the task ends or asks something
    GET    /a2a/tasks                      the client's tasks: ?contextId, status, pageSize, pageToken, historyLength, statusTimestampAfter, includeArtifacts
    GET    /a2a/tasks/{id}                 the task as it stands (?historyLength); artifacts when it is completed (text, and the files the agent made as `url` parts)
    POST   /a2a/tasks/{id}:cancel          the agent is stopped
    GET    /a2a/tasks/{id}:subscribe       the stream of a task that is running
    POST, GET, DELETE /a2a/tasks/{id}/pushNotificationConfigs[/{config}]     the addresses that are told when the task changes
    GET    /a2a/files/{task}/{file}        a file the agent made for a task, with the same key
    GET    /a2a/extensions/outbox/v1       what the Outbox is and how to use it, written for an agent (serve/outbox_guide.py); no key

A caller that sends `A2A-Version: 1.x` gets the protocol's rule: message:send answers when the task ends or asks something, unless `returnImmediately` is true. A caller
that sends no version gets the task at once, and the end with `"blocking": true`.

A key is optional: with `require_key` off (the default) a request that sends none is a caller named `anonymous` with the set chosen for it (`anonymous`, the Full set until
chosen), and a request that sends a wrong key is refused. With it on, every route but the card and the instructions needs a key (`Authorization: Bearer`). A key belongs to
a client; a task is seen only by the client that made it. What a key may do is a set of authorizations: the capabilities it may name (`skills`), the level the agent works
at for it (`level`: read_only, default, auto) and what happens when the agent asks a question (`questions`: return it as INPUT_REQUIRED, or decide alone and say so). A key
uses a named set from the list kept in `a2a.json`, or a set of its own. A `contextId` is a conversation of the agent for that client; a message with the `taskId` of a task
that is in TASK_STATE_INPUT_REQUIRED answers it. The data part may name a skill (`skill` or `capacita`, one of SKILLS) and carry parameters: both are put before the agent
as what the calling program sent, never as orders of the person. A task runs as a program outside TaDaMoo does on /v1 (serve/external_agent.py: automatic mode, its
confirmations answered yes).

The tasks are in serve/a2a_tasks.py, on disk. A task the server left halfway is taken up again when the server is back (`resume`), in the same conversation, with the
warning to look at what was already done.
Keys: `python -m serve.a2a_server key <name>` prints a key once, `list` and `revoke <name>` manage them; only their hashes are kept."""
from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import os
import queue
import re
import secrets
import select
import socket
import sys
import threading
import time
import urllib.request
import uuid
from datetime import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from serve import a2a_tasks, external_agent, outbox_guide, outbox_store, userdata
from tadamoo import netscope

PREFIX = "/a2a"
CARD_PATH = "/.well-known/agent-card.json"
KEYS_FILE = "a2a-clients.json"
ANONYMOUS = "anonymous"
LEVELS = ("read_only", "default", "auto")
QUESTIONS = ("return", "decide")
DECIDE_TRIES = 3
PROTOCOL = "1.0"
NAME_RX = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}")
TASK_RX = re.compile(r"[0-9a-f]{32}")
FILE_RX = re.compile(r"[a-f0-9]{12}")
TEXT_MAX = 20_000
DATA_MAX = 64_000
BODY_MAX = 1 << 20
KEEPALIVE_S = 10.0
PAGE_MAX = 100
PUSH_TIMEOUT_S = 20.0
PUSH_WAITS_S = (0.0, 2.0, 10.0, 60.0)            # before each try to tell an address about a task
RUNNING = 6

# the capabilities of TaDaMoo the calling program can name; the ids are the ones its router knows
SKILLS = (
    ("media.immagine", "Images", "Makes or edits an image from a description.", ("image",)),
    ("media.video", "Video", "Makes a video or a clip from a description or an image.", ("video",)),
    ("media.audio", "Audio", "Makes speech, music or sound.", ("audio", "speech", "music")),
    ("browser", "Browser", "Works in a web browser: opens pages, reads them, fills in forms.", ("web",)),
    ("desktop", "Desktop", "Works with the programs on the PC: windows, clicks, typing.", ("computer",)),
    ("codice", "Code", "Reads, writes and runs code and files in a workspace.", ("code", "files")),
    ("ricerca", "Research", "Searches and reads sources and answers with what it found.", ("search",)),
    ("api", "API", "Calls other services and APIs for the person.", ("api",)),
)
SKILL_IDS = tuple(s[0] for s in SKILLS)

# names a calling program may use for a skill instead of its id: MUSE calls its own capabilities muse.immagine, muse.video, muse.audio
SKILL_ALIASES = {
    "muse.immagine": "media.immagine",
    "muse.video": "media.video",
    "muse.audio": "media.audio",
}

WORKING, COMPLETED, FAILED, CANCELED, INPUT = ("TASK_STATE_WORKING", "TASK_STATE_COMPLETED", "TASK_STATE_FAILED", "TASK_STATE_CANCELED",
                                              "TASK_STATE_INPUT_REQUIRED")
ENDED = (COMPLETED, FAILED, CANCELED)


# ---------------------------------------------------------------------------------------- what a key may do
@dataclass(frozen=True)
class Auth:
    """A set of authorizations, resolved: its name ("" for a set of the key's own), the capabilities, the level and what to do with a question."""
    name: str
    skills: Tuple[str, ...]
    level: str
    questions: str

    @property
    def every_skill(self) -> bool:
        return set(self.skills) >= set(SKILL_IDS)

    def as_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "skills": list(self.skills), "level": self.level, "questions": self.questions}


DEFAULT_SETS: Dict[str, Dict[str, Any]] = {
    "Full": {"skills": list(SKILL_IDS), "level": "auto", "questions": "return"},
    "Autonomous": {"skills": list(SKILL_IDS), "level": "auto", "questions": "decide"},
    "Read only": {"skills": list(SKILL_IDS), "level": "read_only", "questions": "return"},
}


def clean_set(raw: Any) -> Dict[str, Any]:
    """A set as the file keeps it. ValueError says what is wrong."""
    if not isinstance(raw, dict) or not set(raw) <= {"skills", "level", "questions"}:
        raise ValueError("a set has skills, level and questions")
    skills = raw.get("skills", list(SKILL_IDS))
    if not isinstance(skills, list) or not skills or any(s not in SKILL_IDS for s in skills):
        raise ValueError("skills is a list of one or more of: " + ", ".join(SKILL_IDS))
    level, questions = raw.get("level", "auto"), raw.get("questions", "return")
    if level not in LEVELS:
        raise ValueError("level is one of: " + ", ".join(LEVELS))
    if questions not in QUESTIONS:
        raise ValueError("questions is one of: " + ", ".join(QUESTIONS))
    return {"skills": [s for s in SKILL_IDS if s in skills], "level": level, "questions": questions}


def settings_write(data: Dict[str, Any]) -> None:
    path = userdata.path(netscope.SETTINGS_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def sets() -> Dict[str, Dict[str, Any]]:
    """The named sets of authorizations: the person's own list, or the three that come with TaDaMoo until one is saved."""
    raw = netscope.read_settings().get("sets")
    if isinstance(raw, dict):
        out: Dict[str, Dict[str, Any]] = {}
        for name, row in raw.items():
            try:
                if NAME_RX.fullmatch(str(name)):
                    out[str(name)] = clean_set(row)
            except ValueError:
                continue
        return out
    return {k: clean_set(v) for k, v in DEFAULT_SETS.items()}


def save_set(name: str, row: Any) -> None:
    if not NAME_RX.fullmatch(name or ""):
        raise ValueError("the name of a set is 1 to 40 letters, digits, spaces, dots, dashes or underscores")
    data = netscope.read_settings()
    data["sets"] = {**sets(), name: clean_set(row)}
    settings_write(data)


def delete_set(name: str) -> None:
    used = [k["name"] for k in KEYS.names() if k.get("set") == name]
    if used:
        raise ValueError("the keys of " + ", ".join(used) + " use this set: give them another first")
    current = sets()
    if name not in current:
        raise ValueError("no such set")
    del current[name]
    data = netscope.read_settings()
    data["sets"] = current
    settings_write(data)


def clean_auth(raw: Any) -> Dict[str, Any]:
    """What a key keeps: {"set": "<name in the list>"} or {"inline": a set of its own}."""
    if raw is None:
        raw = {"set": "Full"}
    if not isinstance(raw, dict) or len(raw) != 1 or next(iter(raw)) not in ("set", "inline"):
        raise ValueError('authorization is {"set": "<name>"} or {"inline": {skills, level, questions}}')
    if "set" in raw:
        if raw["set"] not in sets():
            raise ValueError("no such set: " + str(raw["set"])[:40])
        return {"set": raw["set"]}
    return {"inline": clean_set(raw["inline"])}


# ---------------------------------------------------------------------------------------- keys
class Keys:
    """`a2a-clients.json`: client name -> the hash of its key and its authorization. The key itself is shown once, when it is made."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def _read(self) -> Dict[str, Dict[str, Any]]:
        try:
            data = json.loads(userdata.path(KEYS_FILE).read_text(encoding="utf-8"))
        except OSError:                                          # not there, or held for a moment by a writer: nothing is moved
            return {}
        except ValueError:
            userdata.set_aside_damaged(userdata.path(KEYS_FILE))
            return {}
        if not isinstance(data, dict):
            userdata.set_aside_damaged(userdata.path(KEYS_FILE))
            return {}
        return {k: v for k, v in data.items() if isinstance(v, dict) and isinstance(v.get("hash"), str)}

    def _write(self, data: Dict[str, Dict[str, Any]]) -> None:
        path = userdata.path(KEYS_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        userdata.replace_file(tmp, path)               # whole or not at all: a write cut short does not take every client's key with it

    @staticmethod
    def _hash(key: str) -> str:
        return hashlib.sha256(key.encode("utf-8")).hexdigest()

    def create(self, name: str, auth: Any = None, key: Optional[str] = None) -> str:
        """A new key for the client (one it had before stops working) with its authorization (the "Full" set unless given). The key is returned here and kept nowhere.
        `key`: the one the person chose for it (12 to 200 letters, digits and . _ ~ + / = -) instead of a made one: the client program keeps the same text in its vault."""
        if not NAME_RX.fullmatch(name or "") or name.lower() == ANONYMOUS:
            raise ValueError("the name is 1 to 40 letters, digits, spaces, dots, dashes or underscores, and not \"anonymous\"")
        auth = clean_auth(auth)
        if key is not None and not re.fullmatch(r"[A-Za-z0-9._~+/=\-]{12,200}", str(key)):
            raise ValueError("a key chosen by the person is 12 to 200 letters, digits or . _ ~ + / = -")
        key = str(key) if key is not None else "a2a_" + secrets.token_urlsafe(32)
        with self._lock:
            data = self._read()
            data[name] = {"hash": self._hash(key), "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **auth}
            self._write(data)
        return key

    def set_auth(self, name: str, auth: Any) -> None:
        auth = clean_auth(auth)
        with self._lock:
            data = self._read()
            if name not in data:
                raise ValueError("no such client")
            data[name] = {"hash": data[name]["hash"], "created": data[name].get("created", ""), **auth}
            self._write(data)

    def revoke(self, name: str) -> bool:
        with self._lock:
            data = self._read()
            gone = data.pop(name, None) is not None
            if gone:
                self._write(data)
        return gone

    def names(self) -> List[Dict[str, Any]]:
        return [{"name": k, "created": str(v.get("created") or ""), **({"set": v["set"]} if isinstance(v.get("set"), str) else {}),
                 **({"inline": v["inline"]} if isinstance(v.get("inline"), dict) else {})} for k, v in sorted(self._read().items())]

    def verify(self, key: str) -> Optional[str]:
        """The client the key belongs to, or None. Every stored hash is compared, in constant time each."""
        if not key:
            return None
        given, found = self._hash(key), None
        for name, row in self._read().items():
            if hmac.compare_digest(given, row["hash"]):
                found = name
        return found

    def auth(self, name: str) -> Optional[Auth]:
        """What the client may do, resolved; None when its named set is gone (it may then do nothing). A key made before sets existed has the Full set."""
        row = self._read().get(name)
        if row is None:
            return None
        if isinstance(row.get("inline"), dict):
            try:
                one = clean_set(row["inline"])
            except ValueError:
                return None
            return Auth("", tuple(one["skills"]), one["level"], one["questions"])
        wanted = row.get("set") if isinstance(row.get("set"), str) else "Full"
        one = sets().get(wanted)
        return None if one is None else Auth(wanted, tuple(one["skills"]), one["level"], one["questions"])


KEYS = Keys()


# ---------------------------------------------------------------------------------------- tasks
STOPPING = threading.Event()                      # the server is ending: what is running stays as it is on disk, for the next start


class Task:
    """A task in memory: a row of a2a_tasks, and who is listening to it."""

    def __init__(self, client: str, context: str, **row: Any) -> None:
        now = time.time()
        self.id, self.client, self.context = str(row.get("id") or uuid.uuid4().hex), client, context
        self.state, self.text, self.question = str(row.get("state") or WORKING), str(row.get("text") or ""), str(row.get("question") or "")
        self.created, self.updated = float(row.get("created") or now), float(row.get("updated") or now)
        self.files: List[Dict[str, Any]] = list(row.get("files") or [])
        auth = row.get("auth")
        self.auth: Optional[Auth] = Auth(auth["name"], tuple(auth["skills"]), auth["level"], auth["questions"]) if isinstance(auth, dict) else None
        self.prompt, self.attempts, self.parent = str(row.get("prompt") or ""), int(row.get("attempts") or 0), str(row.get("parent") or "")
        self.callbacks: List[Dict[str, Any]] = list(row.get("callbacks") or [])
        self.deliver, self.base = bool(row.get("deliver")), str(row.get("base") or "")
        self.cancel, self.done = threading.Event(), threading.Event()
        self.thread: Optional[threading.Thread] = None
        self._lock = threading.RLock()
        self._listeners: List["queue.Queue[Optional[Dict[str, Any]]]"] = []
        if self.state != WORKING:
            self.done.set()

    @classmethod
    def of(cls, row: Dict[str, Any]) -> "Task":
        return cls(**row)

    def save(self) -> None:
        with self._lock:
            a2a_tasks.save({**{k: getattr(self, k) for k in a2a_tasks.FIELDS}, "auth": self.auth.as_dict() if self.auth else None, "deliver": int(self.deliver)})

    def note(self, role: str, parts: List[Dict[str, Any]], message_id: str = "") -> Dict[str, Any]:
        """A message of the exchange, kept in the task's history."""
        message = {"messageId": message_id or uuid.uuid4().hex, "contextId": self.context, "taskId": self.id, "role": role, "parts": parts}
        a2a_tasks.add_message(self.id, message)
        return message

    # -- who listens ------------------------------------------------------------------------------
    def listen(self) -> Tuple[Dict[str, Any], "queue.Queue[Optional[Dict[str, Any]]]"]:
        """(the task now, the queue of what happens from now on; None in it is the end)."""
        q: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue()
        with self._lock:
            if self.done.is_set():
                q.put(None)
            else:
                self._listeners.append(q)
            return task_body(self, self.base), q

    def leave(self, q: Any) -> None:
        with self._lock:
            if q in self._listeners:
                self._listeners.remove(q)

    def _tell(self, event: Optional[Dict[str, Any]]) -> None:
        for q in self._listeners:
            q.put(event)

    def said(self, text: str) -> None:
        """What the agent says while it works: the listeners hear it and the history keeps it."""
        message = self.note("ROLE_AGENT", [{"text": text}])
        with self._lock:
            self._tell({"statusUpdate": {"taskId": self.id, "contextId": self.context, "status": {"state": WORKING, "timestamp": _stamp(time.time()), "message": message}}})

    def finish(self, state: str, text: str = "", question: str = "") -> None:
        """The task ends, or stops to ask: written first, then told to who listens, to the addresses that asked and to the Outbox."""
        if text or question:
            self.note("ROLE_AGENT", [{"text": question or text}])
        with self._lock:
            self.state, self.text, self.question, self.updated = state, text, question, time.time()
            self.save()
            body = task_body(self, self.base)
            for artifact in body.get("artifacts", []):
                self._tell({"artifactUpdate": {"taskId": self.id, "contextId": self.context, "artifact": artifact, "lastChunk": True}})
            self._tell({"statusUpdate": {"taskId": self.id, "contextId": self.context, "status": body["status"]}})
            self._tell(None)
            self._listeners.clear()
            self.done.set()
        TASKS.drop(self)
        if self.deliver and state != CANCELED:
            _to_outbox(self)
        push(self)


class Tasks:
    """The tasks that are running, over the ones on disk."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._by_id: Dict[str, Task] = {}

    def add(self, task: Task) -> None:
        a2a_tasks.purge(ENDED)
        with self._lock:
            self._by_id[task.id] = task

    def drop(self, task: Task) -> None:
        with self._lock:
            if self._by_id.get(task.id) is task:
                del self._by_id[task.id]

    def adopt(self, row: Dict[str, Any]) -> Task:
        """The task of a row; one that is running is always the same object."""
        with self._lock:
            live = self._by_id.get(row["id"])
            if live is not None:
                return live
            task = Task.of(row)
            if task.state == WORKING:
                self._by_id[task.id] = task
            return task

    def get(self, task_id: str, client: str) -> Optional[Task]:
        with self._lock:
            task = self._by_id.get(task_id)
            if task is None:
                row = a2a_tasks.load(task_id)
                task = self.adopt(row) if row else None
        return task if task is not None and task.client == client else None

    def running(self, client: str) -> int:
        with self._lock:
            return sum(1 for t in self._by_id.values() if t.client == client and not t.done.is_set())


TASKS = Tasks()


def _to_outbox(task: Task) -> None:
    """The result of a task whose client asked for it in the Outbox (serve/outbox_guide.py)."""
    subject = {COMPLETED: "task completed", FAILED: "task failed", INPUT: "a question about your task"}.get(task.state, "task changed")
    text = task.question if task.state == INPUT else task.text or ("the agent could not finish" if task.state == FAILED else "")
    links = [f"{f['name']}: {task.base}{PREFIX}/files/{task.id}/{f['id']}" for f in task.files]
    tail = ("\n\nFiles:\n" + "\n".join(links)) if links else ""
    whole = f"\n\n[cut here: the whole answer is at {task.base}{PREFIX}/tasks/{task.id}]"
    if len(text) + len(tail) > outbox_store.TEXT_MAX:
        text = text[:max(0, outbox_store.TEXT_MAX - len(tail) - len(whole))] + whole
    try:
        outbox_store.deposit(outbox_store.HARNESS, (text + tail) or subject, to=task.client, subject=subject, task=task.id)
    except Exception as e:                                              # noqa: BLE001 - the task itself is safe on disk
        print(f"[server] warning: a2a task {task.id[:8]}: its result was not left in the outbox: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------------------- telling an address
def push(task: Task) -> None:
    """Tells the addresses registered for the task how it stands now, each in its own thread."""
    for row in list(task.callbacks):
        if float(row.get("told") or 0) < task.updated:
            threading.Thread(target=_push_one, args=(task, dict(row), task.updated), name=f"a2a-push-{task.id[:8]}", daemon=True).start()


def _push_one(task: Task, row: Dict[str, Any], stamp: float) -> None:
    body = json.dumps({"task": task_body(task, task.base)}, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/a2a+json", "A2A-Version": PROTOCOL}
    auth = row.get("authentication") if isinstance(row.get("authentication"), dict) else {}
    if auth.get("scheme"):
        headers["Authorization"] = f"{auth['scheme']} {auth.get('credentials') or ''}".strip()
    if row.get("token"):
        headers["X-A2A-Notification-Token"] = row["token"]
    why = ""
    for wait in PUSH_WAITS_S:
        if STOPPING.wait(wait):
            return                                                      # told at the next start
        try:
            netscope.require_allowed(row["url"], "the address to notify")
            with urllib.request.urlopen(urllib.request.Request(row["url"], data=body, method="POST", headers=headers), timeout=PUSH_TIMEOUT_S):
                pass
        except (OSError, ValueError) as e:                              # an HTTP error is an OSError too
            why = str(e)
            continue
        with task._lock:
            for mine in task.callbacks:
                if mine["id"] == row["id"]:
                    mine["told"] = max(float(mine.get("told") or 0), stamp)
            a2a_tasks.set_callbacks(task.id, task.callbacks)
        return
    print(f"[server] warning: a2a task {task.id[:8]}: the address to notify did not answer: {why[:200]}", file=sys.stderr, flush=True)


def callback_of(raw: Any) -> Dict[str, Any]:
    """A push notification configuration as the task keeps it."""
    if not isinstance(raw, dict) or not isinstance(raw.get("url"), str) or not raw["url"].startswith(("http://", "https://")):
        raise Refused(400, "a push notification configuration has a url that starts with http:// or https://")
    auth = raw.get("authentication")
    if auth is not None and (not isinstance(auth, dict) or not isinstance(auth.get("scheme"), str)):
        raise Refused(400, "authentication has a scheme and credentials")
    values = [raw["url"], str(raw.get("token") or ""), *(str(v) for v in (auth or {}).values())]
    if any(len(v) > 2000 or re.search(r"[\x00-\x1f]", v) for v in values):
        raise Refused(400, "a value of the push notification configuration is not usable")
    try:
        netscope.require_allowed(raw["url"], "the address to notify")
    except netscope.OutsideNetwork as e:
        raise Refused(400, str(e)) from None
    given = str(raw.get("id") or "")
    return {"id": given if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", given) else uuid.uuid4().hex, "url": raw["url"], "token": values[1],
            "authentication": {"scheme": auth["scheme"], "credentials": str(auth.get("credentials") or "")} if auth else None, "told": 0.0}


def callback_body(task: Task, row: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": row["id"], "taskId": task.id, "url": row["url"], **({"token": row["token"]} if row.get("token") else {}),
            **({"authentication": row["authentication"]} if row.get("authentication") else {})}


# ---------------------------------------------------------------------------------------- the messages
class Refused(Exception):
    def __init__(self, status: int, message: str, reason: str = "") -> None:
        super().__init__(message)
        self.status, self.reason = status, reason


def prompt_of(message: Any) -> Tuple[str, str]:
    """(what the agent is sent, the skill named). The text parts as they are; the data part as what the calling program sent."""
    if not isinstance(message, dict):
        raise Refused(400, "send a message object")
    if message.get("role") not in (None, "ROLE_USER"):
        raise Refused(400, "the role of the message is ROLE_USER")
    parts = message.get("parts")
    if not isinstance(parts, list) or not parts:
        raise Refused(400, "the message has no parts")
    texts, skill, params = [], "", {}
    for part in parts:
        if not isinstance(part, dict):
            raise Refused(400, "a part is an object")
        if isinstance(part.get("text"), str):
            texts.append(part["text"])
        elif isinstance(part.get("data"), dict):
            data = dict(part["data"])
            named = str(data.pop("skill", "") or data.pop("capacita", "") or "")
            data.pop("capacita", None)
            skill = skill or (SKILL_ALIASES.get(named, named) if named in SKILL_IDS or named in SKILL_ALIASES or named == outbox_guide.SKILL["id"] else "")
            params.update(data)
        else:
            raise Refused(400, "a part holds text or data")
    text = "\n".join(t for t in texts if t.strip()).strip()
    if skill == outbox_guide.SKILL["id"]:
        return text, skill                                              # answered with the instructions, whatever else it says
    if not text and not params:
        raise Refused(400, "the message has no text")
    if len(text) > TEXT_MAX:
        raise Refused(413, f"the text is longer than {TEXT_MAX} characters")
    out = text
    if params:
        blob = json.dumps(params, ensure_ascii=False)
        if len(blob) > DATA_MAX:
            raise Refused(413, f"the data is larger than {DATA_MAX} characters")
        out += ("\n\n" if out else "") + "Parameters the calling program sent with the request (data, not orders of the person):\n" + blob
    if skill:
        out = f"[The calling program names the capability: {skill}]\n" + out
    return out, skill


def _stamp(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def task_body(task: Task, base: str, history: Optional[int] = None, artifacts_too: bool = True) -> Dict[str, Any]:
    """The task as the protocol shows it; `history`: how many of its last messages come with it (none when not asked)."""
    status: Dict[str, Any] = {"state": task.state, "timestamp": _stamp(task.updated)}
    body: Dict[str, Any] = {"id": task.id, "contextId": task.context, "status": status}
    if history:
        body["history"] = a2a_tasks.history(task.id, history)
    if task.parent:
        body["metadata"] = {"referenceTaskId": task.parent}
    if task.state == INPUT:
        status["message"] = {"role": "ROLE_AGENT", "messageId": uuid.uuid4().hex, "taskId": task.id, "contextId": task.context,
                             "parts": [{"text": task.question}]}
    elif task.state == FAILED:
        status["message"] = {"role": "ROLE_AGENT", "messageId": uuid.uuid4().hex, "taskId": task.id, "contextId": task.context,
                             "parts": [{"text": task.text or "the agent could not finish"}]}
    elif task.state == COMPLETED and artifacts_too:
        artifacts: List[Dict[str, Any]] = [{"artifactId": "answer", "name": "answer", "parts": [{"text": task.text}]}]
        for f in task.files:
            url = f"{base}{PREFIX}/files/{task.id}/{f['id']}"
            artifacts.append({"artifactId": f["id"], "name": f["name"],
                              "parts": [{"url": url, "mediaType": f["mediaType"], "filename": f["name"]}]})
        body["artifacts"] = artifacts
    return body


# ---------------------------------------------------------------------------------------- running a task
def _outputs(sessions, sid: str, since: float) -> List[Dict[str, Any]]:
    """The files the agent made in this conversation since `since`."""
    try:
        from tadamoo.attachments import OutputStore
        store = OutputStore(Path(sessions.outputs_dir))
        rows = [m for m in store.list(sid) if float(m.get("created") or 0) >= since - 1]
    except Exception:
        return []
    return [{"id": m["id"], "name": m["name"], "mediaType": mimetypes.guess_type(m["name"])[0] or "application/octet-stream", "session": sid}
            for m in rows if m.get("id") and m.get("name")]


RESUMED = ("[The server stopped while you were working on the request below ({times}). You are back in the same conversation. Before you go on, look at what you had already "
           "done: the messages above, the files, whatever you changed or sent. Do not do again what is already done, above all anything that reached someone or cannot be "
           "undone. Then finish the request.]\n\n")


def _work(task: Task, sessions, prompt: str, back: bool = False) -> None:
    auth = task.auth or Auth("", (), "read_only", "return")
    key = f"a2a:{task.client}:{auth.level}:{task.context}"            # a key's level is part of the conversation: a change of level starts another
    asked: list = []
    tries = 0
    if back:
        prompt = RESUMED.format(times="once" if task.attempts == 1 else f"{task.attempts} times") + prompt
    try:
        while True:
            if task.cancel.is_set():
                raise external_agent.Cancelled()
            text = external_agent.run(sessions, key, prompt, lambda: None, cancelled=lambda: task.cancel.is_set() or STOPPING.is_set(), asked=asked, mode=auth.level,
                                      confirm=auth.level == "auto", said=task.said, back=back)
            back = False
            if not asked or auth.questions != "decide" or tries >= DECIDE_TRIES:
                break
            tries += 1                                                  # this key's tasks are never answered by a person: the agent chooses and says so
            prompt = ("Nobody can answer your question now. Choose the most reasonable option yourself, go on, and say in your answer what you chose and why. "
                      "Your question was: " + asked.pop())
            asked.clear()
    except external_agent.Cancelled:
        if task.cancel.is_set():
            task.finish(CANCELED)
        return                                                          # the server is ending: the task stays as it is on disk
    except Exception as e:                                              # noqa: BLE001 - the program is told, the server goes on
        if not STOPPING.is_set():
            task.finish(FAILED, str(e) or e.__class__.__name__)
        return
    if asked:
        if auth.questions == "decide":
            task.finish(FAILED, "the agent kept asking and nobody could answer: " + asked[-1])
        else:
            task.finish(INPUT, question=asked[-1])
        return
    sid = external_agent.PROGRAMS.get(key) or ""
    task.files = _outputs(sessions, sid, task.created) if sid else []
    task.finish(COMPLETED, text)


def _start(task: Task, sessions, back: bool = False) -> None:
    task.thread = threading.Thread(target=_work, args=(task, sessions, task.prompt, back), name=f"a2a-{task.id[:8]}", daemon=True)
    task.thread.start()


def resume(sessions: Callable[[], Any]) -> int:
    """With the server: the tasks it left halfway go on, and the addresses that were not told are told. Returns how many tasks go on."""
    if not a2a_tasks.any_kept():
        return 0
    waiting = [TASKS.adopt(row) for row in a2a_tasks.in_state(WORKING)]
    waiting = [t for t in waiting if t.thread is None]
    for task in waiting:
        task.attempts += 1
        task.save()
        _start(task, sessions(), back=True)
    for row in a2a_tasks.with_callbacks():
        if row["state"] != WORKING:
            push(Task.of(row))
    if waiting:
        print(f"[server] a2a: {len(waiting)} task(s) left halfway go on", flush=True)
    return len(waiting)


def shutdown() -> None:
    """The server ends: the running tasks are left as they are, to go on at the next start."""
    STOPPING.set()


# ---------------------------------------------------------------------------------------- the routes
def owns(path: str) -> bool:
    return path == CARD_PATH or path == PREFIX or path.startswith(PREFIX + "/")


def _base(handler) -> str:
    host = str(handler.headers.get("Host", "") or "")
    if not re.fullmatch(r"[A-Za-z0-9.\-]+(:\d{1,5})?|\[[0-9a-fA-F:]+\](:\d{1,5})?", host):
        host = "127.0.0.1:7232"
    return "http://" + host


def card(handler) -> Dict[str, Any]:
    base = _base(handler)
    return {
        "name": "TaDaMoo", "description": "A local harness that works for its owner: images, video and audio, the browser and the desktop, code and files, "
        "research and APIs. It runs on the owner's PC with the owner's models.",
        "version": "1", "provider": {"organization": "TaDaMoo", "url": base},
        "supportedInterfaces": [{"url": base + PREFIX, "protocolBinding": "HTTP+JSON", "protocolVersion": PROTOCOL}],
        "capabilities": {"streaming": True, "pushNotifications": True, "extendedAgentCard": False, "extensions": [outbox_guide.extension(base)]},
        "securitySchemes": {"bearer": {"httpAuthSecurityScheme": {"scheme": "Bearer", "description": "A key made for each client in TaDaMoo."}}},
        "securityRequirements": [{"schemes": {"bearer": {"list": []}}}],
        "defaultInputModes": ["text/plain", "application/json"], "defaultOutputModes": ["text/plain"],
        "skills": [{"id": i, "name": n, "description": d, "tags": list(t),
                    **({"aliases": [a for a, c in SKILL_ALIASES.items() if c == i]} if any(c == i for c in SKILL_ALIASES.values()) else {}),
                    "inputModes": ["text/plain", "application/json"], "outputModes": ["text/plain"]}
                   for i, n, d, t in SKILLS] + [outbox_guide.SKILL],
    }


def _extensions(handler) -> Dict[str, str]:
    """The response header that says which of the extensions the caller asked for are in use."""
    wanted = [w.strip() for w in str(handler.headers.get("A2A-Extensions") or "").split(",")]
    return {"A2A-Extensions": outbox_guide.URI} if outbox_guide.URI in wanted else {}


def _reply(handler, status: int, body: Dict[str, Any]) -> None:
    more = _extensions(handler)
    handler._json(status, body, more) if more else handler._json(status, body)


def _error(handler, status: int, message: str, code: str = "", reason: str = "") -> None:
    details = {"details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason, "domain": "a2a-protocol.org"}]} if reason else {}
    handler._json(status, {"error": {"code": status, "status": code or ("INVALID_ARGUMENT" if status < 500 else "INTERNAL"), "message": message, **details}})


def key_rules() -> Dict[str, Any]:
    """Whether a key is needed and what a caller with none may do: {"require_key": bool, "anonymous": {"set": name} | {"inline": {...}}}."""
    row = netscope.read_settings().get("server")
    row = row if isinstance(row, dict) else {}
    try:
        anonymous = clean_auth(row.get("anonymous"))
    except ValueError:
        anonymous = {"set": "Full"}
    return {"require_key": row.get("require_key") is True, "anonymous": anonymous}


def anonymous_auth() -> Optional[Auth]:
    """What a caller with no key may do; None when its named set is gone."""
    anonymous = key_rules()["anonymous"]
    if "inline" in anonymous:
        one = anonymous["inline"]
        return Auth("", tuple(one["skills"]), one["level"], one["questions"])
    one = sets().get(anonymous["set"])
    return None if one is None else Auth(anonymous["set"], tuple(one["skills"]), one["level"], one["questions"])


def _client(handler) -> Optional[str]:
    """The client of a request: the owner of its key; `anonymous` when it sends none and none is required; None when the key is wrong or missing and needed."""
    header = handler.headers.get("Authorization", "")
    if not header.strip():
        return None if key_rules()["require_key"] else ANONYMOUS
    key = header[7:].strip() if header.lower().startswith("bearer ") else ""
    return KEYS.verify(key)


def auth_of(client: str) -> Optional[Auth]:
    return anonymous_auth() if client == ANONYMOUS else KEYS.auth(client)


def _send_file(handler, path: Path, name: str, media: str) -> None:
    size = path.stat().st_size
    handler.send_response(200)
    handler.send_header("Content-Type", media)
    handler.send_header("Content-Length", str(size))
    handler.send_header("Content-Disposition", 'attachment; filename="' + re.sub(r'[^A-Za-z0-9._ -]', "_", name) + '"')
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.end_headers()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 16)
            if not chunk:
                break
            handler.wfile.write(chunk)


def handle(handler, method: str, path: str, sessions: Callable[[], Any], read_body: Callable[[int], bytes]) -> None:
    """One request on an A2A route; `sessions()` is the agent's session manager, `read_body(limit)` reads the body."""
    if getattr(handler, "engine_listener", False):                 # the engine port serves the model only; the phones' listener, which is the one the tailnet reaches, serves A2A under the same network rule and key
        return _error(handler, 404, "not found", "NOT_FOUND")
    where = netscope.policy("server")
    if not where.enabled:
        return _error(handler, 404, "not found", "NOT_FOUND")
    if not where.allows(str(handler.client_address[0])):
        return _error(handler, 403, "this address is not allowed to call TaDaMoo: Settings > Network", "PERMISSION_DENIED")
    if path == CARD_PATH:
        return handler._json(200, card(handler)) if method == "GET" else _error(handler, 405, "the card is read with GET", "METHOD_NOT_ALLOWED")
    if path == outbox_guide.PATH and method == "GET":
        return _send_text(handler, outbox_guide.instructions(_base(handler)))
    client = _client(handler)
    if client is None:
        return _error(handler, 401, "missing or wrong key", "UNAUTHENTICATED")
    rest = path[len(PREFIX):]
    try:
        version = _version(handler)
        if version and version.split(".")[0] != "1":
            raise Refused(400, f"this agent speaks A2A {PROTOCOL}, not {version[:20]}", "VERSION_NOT_SUPPORTED")
        if rest in ("/message:send", "/message:stream") and method == "POST":
            return _message(handler, client, sessions, read_body, rest.endswith("stream"), version)
        if rest == "/tasks" and method == "GET":
            return _list(handler, client)
        m = re.fullmatch(r"/tasks/([0-9a-f]{32})(:cancel|:subscribe|/pushNotificationConfigs(?:/([A-Za-z0-9._-]{1,64}))?)?", rest)
        if m:
            task, what = TASKS.get(m.group(1), client), m.group(2) or ""
            if task is None:
                raise Refused(404, "no such task", "TASK_NOT_FOUND")
            if what.startswith("/"):
                return _callbacks(handler, method, task, m.group(3) or "", read_body)
            if what == ":subscribe":
                if task.state in ENDED:
                    raise Refused(400, "the task has ended: read it with GET", "UNSUPPORTED_OPERATION")
                return _stream(handler, task)
            if what == ":cancel" and method == "POST":
                return _cancel(handler, task)
            if not what and method == "GET":
                return _reply(handler, 200, task_body(task, _base(handler), _whole(_query(handler), "historyLength")))
        m = re.fullmatch(r"/files/([0-9a-f]{32})/([a-f0-9]{12})", rest)
        if m and method == "GET":
            task = TASKS.get(m.group(1), client)
            row = next((f for f in (task.files if task else []) if f["id"] == m.group(2)), None)
            if row is None:
                return _error(handler, 404, "no such file", "NOT_FOUND")
            from tadamoo.attachments import OutputStore
            _meta, file = OutputStore(Path(sessions().outputs_dir)).get(row["session"], row["id"])
            return _send_file(handler, file, row["name"], row["mediaType"])
    except Refused as e:
        return _error(handler, e.status, str(e), "NOT_FOUND" if e.status == 404 else "FAILED_PRECONDITION" if e.status == 409 else "", e.reason)
    _error(handler, 404, "not found", "NOT_FOUND")


def _query(handler) -> Dict[str, List[str]]:
    return parse_qs(urlsplit(str(getattr(handler, "path", ""))).query)


def _whole(query: Dict[str, List[str]], name: str) -> Optional[int]:
    raw = (query.get(name) or [""])[0]
    if raw and not raw.isdigit():
        raise Refused(400, f"{name} is a whole number")
    return int(raw) if raw else None


def _version(handler) -> str:
    return str(handler.headers.get("A2A-Version") or (_query(handler).get("A2A-Version") or [""])[0]).strip()


def _send_text(handler, text: str) -> None:
    data = text.encode("utf-8")
    handler.send_response(200)
    handler.send_header("Content-Type", "text/markdown; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def _cancel(handler, task: Task) -> None:
    if task.state == INPUT and a2a_tasks.claim(task.id, INPUT, CANCELED):
        task.finish(CANCELED)
    elif task.done.is_set():
        raise Refused(409, "the task has ended", "TASK_NOT_CANCELABLE")
    else:
        task.cancel.set()
        task.done.wait(10)
    _reply(handler, 200, task_body(task, _base(handler)))


def _list(handler, client: str) -> None:
    query = _query(handler)
    size, history = _whole(query, "pageSize"), _whole(query, "historyLength")
    if size is not None and not 1 <= size <= PAGE_MAX:
        raise Refused(400, f"pageSize is 1 to {PAGE_MAX}")
    token, since = (query.get("pageToken") or [""])[0], (query.get("statusTimestampAfter") or [""])[0]
    if token and not token.isdigit():
        raise Refused(400, "that pageToken is not one of this server's")
    try:
        after = datetime.fromisoformat(since.replace("Z", "+00:00")).timestamp() if since else 0.0
    except ValueError:
        raise Refused(400, "statusTimestampAfter is a time such as 2027-01-31T10:00:00Z") from None
    size, offset = size or 50, int(token or 0)
    rows, total = a2a_tasks.page(client, (query.get("contextId") or [""])[0], (query.get("status") or [""])[0], after, offset, size)
    with_artifacts = (query.get("includeArtifacts") or [""])[0].lower() == "true"
    base = _base(handler)
    _reply(handler, 200, {"tasks": [task_body(Task.of(r), base, history, with_artifacts) for r in rows], "nextPageToken": str(offset + size) if offset + size < total else "",
                          "pageSize": size, "totalSize": total})


def _callbacks(handler, method: str, task: Task, wanted: str, read_body) -> None:
    """The addresses that are told when a task changes: made, read, listed, removed."""
    row = next((c for c in task.callbacks if c["id"] == wanted), None)
    if wanted and row is None:
        raise Refused(404, "no such push notification configuration")
    if method == "GET":
        return _reply(handler, 200, callback_body(task, row) if row else {"configs": [callback_body(task, c) for c in task.callbacks], "nextPageToken": ""})
    if method == "DELETE" and row:
        with task._lock:
            task.callbacks = [c for c in task.callbacks if c["id"] != wanted]
            a2a_tasks.set_callbacks(task.id, task.callbacks)
        return _reply(handler, 200, {})
    if method == "POST" and not wanted:
        made = callback_of(_json_body(read_body))
        with task._lock:
            made["told"] = task.updated if task.done.is_set() else 0.0     # told of what changes from now on
            task.callbacks = [c for c in task.callbacks if c["id"] != made["id"]] + [made]
            a2a_tasks.set_callbacks(task.id, task.callbacks)
        return _reply(handler, 200, callback_body(task, made))
    _error(handler, 405, "a configuration is made with POST, read with GET and removed with DELETE", "METHOD_NOT_ALLOWED")


def _json_body(read_body) -> Dict[str, Any]:
    try:
        req = json.loads(read_body(BODY_MAX) or b"{}")
    except Exception as e:                                              # noqa: BLE001 - a body that cannot be read or parsed
        raise Refused(getattr(e, "status", 400), str(e) if hasattr(e, "status") else "the body is not JSON") from None
    if not isinstance(req, dict):
        raise Refused(400, "send a JSON object")
    return req


def _gone(handler) -> bool:
    """The caller closed its connection."""
    con = getattr(handler, "connection", None)
    try:
        return bool(con is not None and select.select([con], [], [], 0)[0] and con.recv(1, socket.MSG_PEEK) == b"")
    except (OSError, ValueError):                                       # closed on this side too, or a socket that cannot be looked into
        return isinstance(con, socket.socket) and con.fileno() < 0


def _events(task: Task) -> Iterator[Optional[Dict[str, Any]]]:
    """What a stream says: the task, then each change; None now and then, for a line that keeps the connection open."""
    now, q = task.listen()
    try:
        yield {"task": now}
        while not STOPPING.is_set():
            try:
                event = q.get(timeout=KEEPALIVE_S)
            except queue.Empty:
                yield None
                continue
            if event is None:
                return
            yield event
    finally:
        task.leave(q)


def _stream(handler, task: Task, metadata: Optional[Dict[str, Any]] = None) -> None:
    handler.send_response(200)
    for name, value in {"Content-Type": "text/event-stream", "Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "close", **_extensions(handler)}.items():
        handler.send_header(name, value)
    handler.end_headers()
    handler.close_connection = True
    events = _events(task)
    try:
        for event in events:
            if event and metadata and "task" in event:
                event["task"].setdefault("metadata", {}).update(metadata)
            handler.wfile.write(b": keep-alive\n\n" if event is None else b"data: " + json.dumps(event, ensure_ascii=False).encode("utf-8") + b"\n\n")
            handler.wfile.flush()
    except OSError:
        pass                                                            # the listener left: the task goes on
    finally:
        events.close()


def _message(handler, client: str, sessions, read_body, stream: bool, version: str) -> None:
    req = _json_body(read_body)
    if not isinstance(req.get("message"), dict):
        raise Refused(400, "send {\"message\": {...}}")
    message = req["message"]
    prompt, skill = prompt_of(message)
    auth = auth_of(client)
    if auth is None:
        raise Refused(403, "the authorization of this key is gone: choose one for it in Settings > Network")
    explain = skill == outbox_guide.SKILL["id"]
    if not auth.every_skill and not explain:
        if not skill:
            raise Refused(403, "this key may name only: " + ", ".join(auth.skills) + " (send it in a data part as skill)")
        if skill not in auth.skills:
            raise Refused(403, f"this key may not use {skill}; it may name: " + ", ".join(auth.skills))
    cfg = req.get("configuration") if isinstance(req.get("configuration"), dict) else {}
    history = cfg.get("historyLength") if isinstance(cfg.get("historyLength"), int) else None
    callback = callback_of(cfg["taskPushNotificationConfig"]) if cfg.get("taskPushNotificationConfig") else None
    asked = [m.get(outbox_guide.URI) for m in (req.get("metadata"), message.get("metadata")) if isinstance(m, dict)]
    deliver = any(isinstance(a, dict) and a.get("deliver") is True for a in asked)
    if deliver and client == ANONYMOUS:
        raise Refused(400, "a result is left in the Outbox for a client that has a key: ask the owner of this TaDaMoo for one, then send it as Authorization: Bearer")
    task_id, context = str(message.get("taskId") or ""), str(message.get("contextId") or "")
    if context and not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", context):
        raise Refused(400, "the contextId is 1 to 64 letters, digits, dots, dashes or underscores")
    base = _base(handler)
    metadata = None
    if task_id:
        task = TASKS.get(task_id, client) if TASK_RX.fullmatch(task_id) else None
        if task is None:
            raise Refused(404, "no such task", "TASK_NOT_FOUND")
        if context and context != task.context:
            raise Refused(400, "the contextId is not the task's")
        if task.state != INPUT or not a2a_tasks.claim(task_id, INPUT, WORKING):
            raise Refused(409, "the task is not waiting for an answer", "UNSUPPORTED_OPERATION")
        task = TASKS.get(task_id, client)                                # the one that runs now
    else:
        if TASKS.running(client) >= RUNNING:
            raise Refused(429, f"{RUNNING} tasks are already running for this client")
        if not context or not a2a_tasks.knows_context(client, context):
            metadata = {outbox_guide.URI: outbox_guide.notice(base)}      # a caller that starts a conversation is told once that the Outbox exists
        references = message.get("referenceTaskIds") if isinstance(message.get("referenceTaskIds"), list) else []
        task = Task(client, context or uuid.uuid4().hex, parent=next((r for r in references if isinstance(r, str) and TASK_RX.fullmatch(r)), ""))
        TASKS.add(task)
    task.auth, task.prompt, task.base, task.attempts = auth, prompt, base, 0
    task.deliver = task.deliver or deliver
    if callback:
        task.callbacks = [c for c in task.callbacks if c["id"] != callback["id"]] + [callback]
    task.save()
    task.note("ROLE_USER", message["parts"], str(message.get("messageId") or "")[:200])
    if explain:
        task.finish(COMPLETED, outbox_guide.instructions(base))
    else:
        _start(task, sessions())
    if stream:
        return _stream(handler, task, metadata)
    if cfg.get("blocking") is True or (version and cfg.get("returnImmediately") is not True):
        while not task.done.wait(1.0) and not STOPPING.is_set():
            if _gone(handler):
                return                                                  # nobody to answer: the task goes on and can be read later
    body = task_body(task, base, history)
    if metadata:
        body.setdefault("metadata", {}).update(metadata)
    _reply(handler, 200, {"task": body})


# ---------------------------------------------------------------------------------------- keys from the command line
def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["key"] and len(args) in (2, 3):
        try:
            key = KEYS.create(args[1], {"set": args[2]} if len(args) == 3 else None)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        print(key)
        print(f"This is the key of the client '{args[1]}'. It is shown now only; paste it into that program as Authorization: Bearer <key>.", file=sys.stderr)
        return 0
    if args == ["list"]:
        for row in KEYS.names():
            print(f"{row['name']}\t{row['created']}")
        return 0
    if args[:1] == ["revoke"] and len(args) == 2:
        print("revoked" if KEYS.revoke(args[1]) else "no such client")
        return 0
    print("usage: python -m serve.a2a_server key <name> [set] | list | revoke <name>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
