"""Agent2Agent (A2A) client, protocol version 1.x, HTTP+JSON binding only.

It reads an agent's Agent Card from `/.well-known/agent-card.json`, picks its first `HTTP+JSON` interface, sends a text
message with `POST {url}/message:send` and asks for the task with `GET {url}/tasks/{id}` until it ends or asks something.
A task that is still running when the wait is over goes on at the agent: it is reported with its id, and `follow` takes it
up again, in another run too. A message with the id of a task that asks something answers it. The task is cancelled only
when the run is stopped or `cancel_task` is called. The files of a result are fetched into a folder. Agents are named by
the person (a file of addresses), never by the model, and everything an agent answers is untrusted text and data.
"""
from __future__ import annotations

import base64
import json
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlsplit

from tadamoo import netscope

CARD_PATH = "/.well-known/agent-card.json"
MEDIA_TYPE = "application/a2a+json"
BINDING = "HTTP+JSON"
TERMINAL = {"TASK_STATE_COMPLETED", "TASK_STATE_FAILED", "TASK_STATE_CANCELED", "TASK_STATE_REJECTED"}
INTERRUPTED = {"TASK_STATE_INPUT_REQUIRED", "TASK_STATE_AUTH_REQUIRED"}
REQUIRED_CARD_FIELDS = ("name", "description", "supportedInterfaces", "version", "capabilities", "defaultInputModes",
                        "defaultOutputModes", "skills")
TEXT_MAX = 20_000
BODY_MAX = 4 << 20
POLL_S = 1.0
POLL_MAX_S = 10.0                  # the pause between two looks grows up to this
LOST_MAX_S = 120.0                 # how long an agent that does not answer is asked again while its task runs


class A2AError(RuntimeError):
    """The card is unusable, or the agent answered with an error."""


class A2AUnreachable(A2AError):
    """The agent did not answer at all: it may be starting again."""


def _version(interface: Dict[str, Any]) -> str:
    """Major.Minor of an interface's protocol version (patch numbers are not part of the protocol)."""
    return ".".join(str(interface.get("protocolVersion", "")).split(".")[:2])


class A2AClient:
    def __init__(self, base_url: str, token: str = "", timeout: float = 30.0, cancel: Optional[threading.Event] = None) -> None:
        if not base_url.startswith(("http://", "https://")):
            raise A2AError("The address of an A2A agent starts with http:// or https://.")
        self.base_url = base_url.rstrip("/")
        self.token, self.timeout, self.cancel_flag = token, timeout, cancel
        self.card: Dict[str, Any] = {}
        self.interface: Dict[str, Any] = {}

    # -- wire ------------------------------------------------------------------------------------

    def _http(self, method: str, url: str, body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        try:
            netscope.require_allowed(url)
        except netscope.OutsideNetwork as exc:
            raise A2AError(str(exc)) from None
        headers = {"Accept": MEDIA_TYPE + ", application/json"}
        if self.interface:
            headers["A2A-Version"] = _version(self.interface)
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = MEDIA_TYPE
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read(BODY_MAX + 1)
        except urllib.error.HTTPError as exc:
            kind = A2AUnreachable if exc.code in (502, 503, 504) else A2AError
            raise kind(self._error_text(exc.code, exc.read(8192))) from None
        except (urllib.error.URLError, OSError) as exc:
            raise A2AUnreachable(f"The agent could not be reached: {getattr(exc, 'reason', exc)}") from None
        if len(raw) > BODY_MAX:
            raise A2AError("The agent's answer is too large.")
        try:
            parsed = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            raise A2AError("The agent's answer is not JSON.") from None
        if not isinstance(parsed, dict):
            raise A2AError("The agent's answer is not a JSON object.")
        return parsed

    @staticmethod
    def _error_text(status: int, raw: bytes) -> str:
        try:
            err = json.loads(raw.decode("utf-8", errors="replace")).get("error") or {}
        except (ValueError, AttributeError):
            err = {}
        reasons = [d.get("reason") for d in err.get("details") or [] if isinstance(d, dict) and d.get("reason")]
        detail = err.get("message") or ""
        return f"The agent answered HTTP {status}" + (f" ({', '.join(reasons)})" if reasons else "") + (f": {detail}" if detail else ".")

    # -- discovery and tasks ---------------------------------------------------------------------

    def discover(self) -> Dict[str, Any]:
        """Reads the Agent Card and chooses the interface to speak to."""
        card = self._http("GET", self.base_url + CARD_PATH)
        missing = [f for f in REQUIRED_CARD_FIELDS if f not in card]
        if missing:
            raise A2AError(f"The Agent Card lacks required fields: {', '.join(missing)}.")
        interfaces = [i for i in card["supportedInterfaces"] if isinstance(i, dict)] if isinstance(card["supportedInterfaces"], list) else []
        rest = [i for i in interfaces if i.get("protocolBinding") == BINDING and isinstance(i.get("url"), str)]
        if not rest:
            offered = ", ".join(sorted({str(i.get("protocolBinding")) for i in interfaces})) or "none"
            raise A2AError(f"The agent has no {BINDING} interface (it offers: {offered}); only {BINDING} is supported.")
        usable = [i for i in rest if _version(i).split(".")[0] == "1"]
        if not usable:
            raise A2AError(f"The agent's {BINDING} interface speaks version {_version(rest[0])}; only 1.x is supported.")
        self.card, self.interface = card, usable[0]
        return card

    def _url(self) -> str:
        if not self.interface:
            raise A2AError("Read the Agent Card first.")
        return self.interface["url"].rstrip("/")

    def _stopped(self) -> bool:
        return self.cancel_flag is not None and self.cancel_flag.is_set()

    def send(self, text: str, wait_s: float = 600.0, task_id: str = "", context_id: str = "") -> Dict[str, Any]:
        """One message to the agent; {"agent", "state", "task_id", "context_id", "text", "artifacts"}. With `task_id` it answers a task that asked something;
        with `context_id` it goes on with a conversation. Needs `discover()` first."""
        url = self._url()
        message: Dict[str, Any] = {"messageId": str(uuid.uuid4()), "role": "ROLE_USER", "parts": [{"text": text}]}
        if task_id:
            message["taskId"] = task_id
        if context_id:
            message["contextId"] = context_id
        body: Dict[str, Any] = {"message": message, "configuration": {"acceptedOutputModes": ["text/plain"], "returnImmediately": True}}
        if self.interface.get("tenant"):
            body["tenant"] = self.interface["tenant"]
        reply = self._http("POST", url + "/message:send", body)
        if isinstance(reply.get("message"), dict):
            said = reply["message"]
            return {"agent": self.card.get("name", ""), "state": "message", "task_id": "", "context_id": str(said.get("contextId") or ""), "text": _parts_text(said.get("parts")),
                    "artifacts": [{"parts": said.get("parts")}]}
        task = reply.get("task")
        if not isinstance(task, dict) or not task.get("id"):
            raise A2AError("The agent's answer holds neither a task nor a message.")
        return self._wait(task, wait_s)

    def follow(self, task_id: str, wait_s: float = 600.0) -> Dict[str, Any]:
        """A task sent earlier: as it stands, or as it is when it ends or asks something within `wait_s`."""
        return self._wait(self._task(task_id), wait_s)

    def cancel_task(self, task_id: str) -> Dict[str, Any]:
        return self._result(self._http("POST", f"{self._url()}/tasks/{task_id}:cancel", {}))

    def _task(self, task_id: str) -> Dict[str, Any]:
        return self._http("GET", f"{self._url()}/tasks/{task_id}")

    def _result(self, task: Dict[str, Any]) -> Dict[str, Any]:
        return {"agent": self.card.get("name", ""), "state": _state(task), "task_id": str(task.get("id") or ""), "context_id": str(task.get("contextId") or ""),
                "text": _task_text(task), "artifacts": task.get("artifacts") or []}

    def _wait(self, task: Dict[str, Any], wait_s: float) -> Dict[str, Any]:
        task_id, deadline, pause, lost = str(task["id"]), time.monotonic() + wait_s, POLL_S, 0.0
        while _state(task) not in TERMINAL | INTERRUPTED:
            if self._stopped():
                try:
                    self.cancel_task(task_id)
                except A2AError:
                    pass
                raise A2AError("The task was cancelled because the run was cancelled.")
            left = deadline - time.monotonic()
            if left <= 0:
                break                                                        # it goes on at the agent
            until = time.monotonic() + min(pause, left)
            while time.monotonic() < until and not self._stopped():
                time.sleep(min(0.25, max(0.0, until - time.monotonic())))
            pause = min(pause * 1.3, POLL_MAX_S)
            try:
                task, lost = self._task(task_id), 0.0
            except A2AUnreachable:                                           # an agent that starts again has its tasks: it is asked again for a while
                lost = lost or time.monotonic()
                if time.monotonic() - lost > LOST_MAX_S:
                    raise
        return self._result(task)

    def fetch(self, artifacts: Any, folder: Callable[[], Path]) -> List[Dict[str, Any]]:
        """The files among the parts of a result, written in the folder: [{"name", "path"} or {"name", "error"}]. The token goes only to the agent's own address."""
        from tadamoo.attachments import clean_name
        out: List[Dict[str, Any]] = []
        for artifact in artifacts if isinstance(artifacts, list) else []:
            for part in (artifact.get("parts") if isinstance(artifact, dict) else None) or []:
                if not isinstance(part, dict) or not (isinstance(part.get("url"), str) or isinstance(part.get("raw"), str)):
                    continue
                name = clean_name(str(part.get("filename") or artifact.get("name") or urlsplit(str(part.get("url") or "")).path.rsplit("/", 1)[-1] or "file"))
                try:
                    where = _free(folder() / name)
                    if isinstance(part.get("raw"), str):
                        where.write_bytes(base64.b64decode(part["raw"], validate=True))
                    else:
                        self._download(part["url"], where)
                    out.append({"name": name, "path": str(where)})
                except (A2AError, OSError, ValueError) as exc:
                    out.append({"name": name, "error": str(exc)[:200]})
        return out

    def _download(self, url: str, where: Path) -> None:
        if not url.startswith(("http://", "https://")):
            raise A2AError("the file's address is not http or https")
        try:
            netscope.require_allowed(url, "the file's address")
        except netscope.OutsideNetwork as exc:
            raise A2AError(str(exc)) from None
        mine, there = urlsplit(self._url()), urlsplit(url)
        headers = {"Authorization": f"Bearer {self.token}"} if self.token and (mine.scheme, mine.netloc) == (there.scheme, there.netloc) else {}
        part = where.with_name(where.name + ".part")
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=self.timeout) as resp, open(part, "wb") as f:
                while True:
                    if self._stopped():
                        raise A2AError("the run was cancelled")
                    chunk = resp.read(1 << 18)
                    if not chunk:
                        break
                    f.write(chunk)
            part.replace(where)
        finally:
            part.unlink(missing_ok=True)


def _free(path: Path) -> Path:
    """The path, or the first `name-2.ext`, `name-3.ext`... that is not there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    out, n = path, 1
    while out.exists():
        n += 1
        out = path.with_name(f"{path.stem}-{n}{path.suffix}")
    return out


def _state(task: Dict[str, Any]) -> str:
    status = task.get("status")
    return str(status.get("state", "")) if isinstance(status, dict) else ""


def _parts_text(parts: Any) -> str:
    """The text of the parts, and what a data part holds as JSON."""
    out = []
    for p in parts if isinstance(parts, list) else []:
        if isinstance(p, dict) and isinstance(p.get("text"), str):
            out.append(p["text"])
        elif isinstance(p, dict) and p.get("data") is not None:
            out.append(json.dumps(p["data"], ensure_ascii=False))
    return "\n".join(out)


def _task_text(task: Dict[str, Any]) -> str:
    chunks: List[str] = []
    for artifact in task.get("artifacts") or []:
        if isinstance(artifact, dict):
            chunks.append(_parts_text(artifact.get("parts")))
    status = task.get("status") if isinstance(task.get("status"), dict) else {}
    if isinstance(status.get("message"), dict):
        chunks.append(_parts_text(status["message"].get("parts")))
    whole = "\n\n".join(c for c in chunks if c).strip()
    return whole if len(whole) <= TEXT_MAX else whole[:TEXT_MAX] + f"\n[cut here: {len(whole)} characters in all]"


def ask_agent(base_url: str, text: str, token: str = "", cancel: Optional[threading.Event] = None, wait_s: float = 600.0) -> Dict[str, Any]:
    client = A2AClient(base_url, token=token, cancel=cancel)
    client.discover()
    return client.send(text, wait_s)
