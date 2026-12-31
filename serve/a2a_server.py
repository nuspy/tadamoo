"""TaDaMoo as an Agent2Agent (A2A) server, protocol 1.0, HTTP+JSON binding: another program, with a key of its own, sends the agent a task and reads its
result. It is the other side of tadamoo/a2a.py (which only asks other agents).

    GET  /.well-known/agent-card.json      the Agent Card: what TaDaMoo does (skills) and where (the interface below); no key, it holds nothing private
    POST /a2a/message:send                 {"message": {"role": "ROLE_USER", "messageId", "contextId"?, "taskId"?, "parts": [{"text"} | {"data"}]},
                                            "configuration": {"blocking"?}} -> {"task": {...}}; the task is in TASK_STATE_WORKING when it answers
                                            (blocking: it waits for the end, up to BLOCK_S), TASK_STATE_COMPLETED when it was quick
    GET  /a2a/tasks/{id}                   the task as it stands; artifacts when it is completed (text, and the files the agent made as `url` parts)
    POST /a2a/tasks/{id}:cancel            the agent is stopped
    GET  /a2a/files/{task}/{file}          a file the agent made for a task, with the same key

A key is optional: with `require_key` off (the default) a request that sends none is a caller named `anonymous` with the set chosen for it (`anonymous`, the Full set until
chosen), and a request that sends a wrong key is refused. With it on, every route but the card needs a key (`Authorization: Bearer`). A key belongs to a client; a task is seen only by the client that made it. What a key may do
is a set of authorizations: the capabilities it may name (`skills`), the level the agent works at for it (`level`: read_only, default, auto) and what happens when the
agent asks a question (`questions`: return it as INPUT_REQUIRED, or decide alone and say so). A key uses a named set from the list kept in `a2a.json`, or a set of its own. A
`contextId` is a conversation of the agent for that client; a message with the `taskId` of a task that is in TASK_STATE_INPUT_REQUIRED answers it. The data
part may name a skill (`skill` or `capacita`, one of SKILLS) and carry parameters: both are put before the agent as what the calling program sent, never as
orders of the person. A task runs as a program outside TaDaMoo does on /v1 (serve/external_agent.py: automatic mode, its confirmations answered yes).
Not done: streaming, push notifications, an extended card. The tasks live in memory; the files they made stay in the agent's output store.
Keys: `python -m serve.a2a_server key <name>` prints a key once, `list` and `revoke <name>` manage them; only their hashes are kept."""
from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from serve import external_agent, userdata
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
BLOCK_S = 600.0
TASKS_KEEP = 200
TASK_TTL_S = 24 * 3600.0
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
class Task:
    def __init__(self, client: str, context: str) -> None:
        self.id, self.client, self.context = uuid.uuid4().hex, client, context
        self.state, self.text, self.question = WORKING, "", ""
        self.created = self.updated = time.time()
        self.files: List[Dict[str, Any]] = []
        self.cancel = threading.Event()
        self.auth: Optional[Auth] = None
        self.thread: Optional[threading.Thread] = None
        self.done = threading.Event()

    def finish(self, state: str, text: str = "", question: str = "") -> None:
        self.state, self.text, self.question, self.updated = state, text, question, time.time()
        self.done.set()


class Tasks:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_id: Dict[str, Task] = {}

    def add(self, task: Task) -> None:
        with self._lock:
            now = time.time()
            for tid in [t for t, v in self._by_id.items() if v.done.is_set() and now - v.updated > TASK_TTL_S]:
                del self._by_id[tid]
            while len(self._by_id) >= TASKS_KEEP:
                finished = [v for v in self._by_id.values() if v.done.is_set()]
                if not finished:
                    break
                del self._by_id[min(finished, key=lambda v: v.updated).id]
            self._by_id[task.id] = task

    def get(self, task_id: str, client: str) -> Optional[Task]:
        with self._lock:
            task = self._by_id.get(task_id)
        return task if task is not None and task.client == client else None

    def running(self, client: str) -> int:
        with self._lock:
            return sum(1 for t in self._by_id.values() if t.client == client and not t.done.is_set())


TASKS = Tasks()


# ---------------------------------------------------------------------------------------- the messages
class Refused(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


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
            skill = skill or (SKILL_ALIASES.get(named, named) if named in SKILL_IDS or named in SKILL_ALIASES else "")
            params.update(data)
        else:
            raise Refused(400, "a part holds text or data")
    text = "\n".join(t for t in texts if t.strip()).strip()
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


def task_body(task: Task, base: str) -> Dict[str, Any]:
    status: Dict[str, Any] = {"state": task.state, "timestamp": _stamp(task.updated)}
    body: Dict[str, Any] = {"id": task.id, "contextId": task.context, "status": status}
    if task.state == INPUT:
        status["message"] = {"role": "ROLE_AGENT", "messageId": uuid.uuid4().hex, "taskId": task.id, "contextId": task.context,
                             "parts": [{"text": task.question}]}
    elif task.state == FAILED:
        status["message"] = {"role": "ROLE_AGENT", "messageId": uuid.uuid4().hex, "taskId": task.id, "contextId": task.context,
                             "parts": [{"text": task.text or "the agent could not finish"}]}
    elif task.state == COMPLETED:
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


def _work(task: Task, sessions, prompt: str) -> None:
    auth = task.auth or Auth("", (), "read_only", "return")
    key = f"a2a:{task.client}:{auth.level}:{task.context}"            # a key's level is part of the conversation: a change of level starts another
    started = time.time()
    asked: list = []
    tries = 0
    try:
        while True:
            text = external_agent.run(sessions, key, prompt, lambda: None, cancelled=task.cancel.is_set, asked=asked, mode=auth.level, confirm=auth.level == "auto")
            if not asked or auth.questions != "decide" or tries >= DECIDE_TRIES:
                break
            tries += 1                                                  # this key's tasks are never answered by a person: the agent chooses and says so
            prompt = ("Nobody can answer your question now. Choose the most reasonable option yourself, go on, and say in your answer what you chose and why. "
                      "Your question was: " + asked.pop())
            asked.clear()
    except external_agent.Cancelled:
        task.finish(CANCELED)
        return
    except Exception as e:                                              # noqa: BLE001 - the program is told, the server goes on
        task.finish(FAILED, str(e) or e.__class__.__name__)
        return
    if asked:
        if auth.questions == "decide":
            task.finish(FAILED, "the agent kept asking and nobody could answer: " + asked[-1])
        else:
            task.finish(INPUT, question=asked[-1])
        return
    sid = external_agent.PROGRAMS.get(key) or ""
    task.files = _outputs(sessions, sid, started) if sid else []
    task.finish(COMPLETED, text)


def _start(task: Task, sessions, prompt: str) -> None:
    task.state, task.updated = WORKING, time.time()
    task.done.clear()
    task.thread = threading.Thread(target=_work, args=(task, sessions, prompt), name=f"a2a-{task.id[:8]}", daemon=True)
    task.thread.start()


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
        "capabilities": {"streaming": False, "pushNotifications": False, "extendedAgentCard": False},
        "securitySchemes": {"bearer": {"httpAuthSecurityScheme": {"scheme": "Bearer", "description": "A key made for each client in TaDaMoo."}}},
        "securityRequirements": [{"schemes": {"bearer": {"list": []}}}],
        "defaultInputModes": ["text/plain", "application/json"], "defaultOutputModes": ["text/plain"],
        "skills": [{"id": i, "name": n, "description": d, "tags": list(t),
                    **({"aliases": [a for a, c in SKILL_ALIASES.items() if c == i]} if any(c == i for c in SKILL_ALIASES.values()) else {}),
                    "inputModes": ["text/plain", "application/json"], "outputModes": ["text/plain"]}
                   for i, n, d, t in SKILLS],
    }


def _error(handler, status: int, message: str, code: str = "") -> None:
    handler._json(status, {"error": {"code": status, "status": code or ("INVALID_ARGUMENT" if status < 500 else "INTERNAL"), "message": message}})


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
    client = _client(handler)
    if client is None:
        return _error(handler, 401, "missing or wrong key", "UNAUTHENTICATED")
    rest = path[len(PREFIX):]
    try:
        if rest == "/message:send" and method == "POST":
            return _message(handler, client, sessions, read_body)
        m = re.fullmatch(r"/tasks/([0-9a-f]{32})(:cancel)?", rest)
        if m and ((method == "GET" and not m.group(2)) or (method == "POST" and m.group(2))):
            task = TASKS.get(m.group(1), client)
            if task is None:
                return _error(handler, 404, "no such task", "NOT_FOUND")
            if m.group(2):
                task.cancel.set()
                if task.done.is_set():
                    return _error(handler, 409, "the task has ended", "FAILED_PRECONDITION")
                task.done.wait(10)
            return handler._json(200, task_body(task, _base(handler)))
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
        return _error(handler, e.status, str(e))
    _error(handler, 404, "not found", "NOT_FOUND")


def _message(handler, client: str, sessions, read_body) -> None:
    try:
        req = json.loads(read_body(BODY_MAX) or b"{}")
    except Exception as e:                                              # noqa: BLE001 - a body that cannot be read or parsed
        return _error(handler, getattr(e, "status", 400), str(e) if hasattr(e, "status") else "the body is not JSON")
    if not isinstance(req, dict) or not isinstance(req.get("message"), dict):
        return _error(handler, 400, "send {\"message\": {...}}")
    message = req["message"]
    prompt, _skill = prompt_of(message)
    auth = auth_of(client)
    if auth is None:
        raise Refused(403, "the authorization of this key is gone: choose one for it in Settings > Network")
    if not auth.every_skill:
        if not _skill:
            raise Refused(403, "this key may name only: " + ", ".join(auth.skills) + " (send it in a data part as skill)")
        if _skill not in auth.skills:
            raise Refused(403, f"this key may not use {_skill}; it may name: " + ", ".join(auth.skills))
    cfg = req.get("configuration") if isinstance(req.get("configuration"), dict) else {}
    task_id, context = str(message.get("taskId") or ""), str(message.get("contextId") or "")
    if context and not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", context):
        raise Refused(400, "the contextId is 1 to 64 letters, digits, dots, dashes or underscores")
    if task_id:
        task = TASKS.get(task_id, client) if TASK_RX.fullmatch(task_id) else None
        if task is None:
            raise Refused(404, "no such task")
        if task.state != INPUT:
            raise Refused(409, "the task is not waiting for an answer")
        if context and context != task.context:
            raise Refused(400, "the contextId is not the task's")
    else:
        if TASKS.running(client) >= RUNNING:
            raise Refused(429, f"{RUNNING} tasks are already running for this client")
        task = Task(client, context or uuid.uuid4().hex)
        TASKS.add(task)
    task.auth = auth
    _start(task, sessions(), prompt)
    if cfg.get("blocking") is True:
        task.done.wait(BLOCK_S)
    handler._json(200, {"task": task_body(task, _base(handler))})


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
