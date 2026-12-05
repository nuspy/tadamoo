"""The Chat page and the voice service while the local model is out for a heavy job (docs/heavy-swap.md): their requests to `/v1/chat/completions` go to the
provider the swap named, with the provider's key and model, and the answer is handed back as it arrives. Only the page of this PC asks for it (the header
`X-Tadamoo-Function: chat`) and the voice service with its token (`voice`: the copilot, the meetings, the calls and the avatar's direct brain); any other program
that calls the server still meets the local model and the 503 that says why it is out. Without a swap the voice service's requests go to the provider its
function points at when that is not this server (the Primary model in the cloud, for one), so the direct brain answers with the model the person chose."""
from __future__ import annotations

import json
import re
import threading

import requests

from serve import settings
from tadamoo import untrusted
from tadamoo.llm import store as _store  # noqa: F401 (adds the type of this server to TYPES)
from tadamoo.llm.usage import counts as usage_counts
from tadamoo.llmswitch.providers import TYPES
from tadamoo.rag.recall import CLOSING, SOURCE
from tadamoo.rag.rt_block import LOCAL_BLOCK

HEADER = "X-Tadamoo-Function"
FUNCTIONS = ("chat", "voice")
KEEP = ("messages", "model", "stream", "temperature", "top_p", "max_tokens", "stop", "tools", "tool_choice", "response_format", "presence_penalty",
        "frequency_penalty", "seed", "stream_options")        # what an OpenAI-style provider takes; the page's own fields stay here
ARCHIVE = re.compile(rf'<{untrusted.TAG} source="{re.escape(SOURCE)}"(?: id="([0-9a-f]+)")?>.*?</{untrusted.TAG}(?: id="\1")?>\n?(?:{re.escape(CLOSING)})?', re.S)
OPENAI_LIKE = ("openai", "lmstudio", "vllm")                  # the kinds whose servers take an OpenAI chat request as it is
HOP = {"connection", "keep-alive", "transfer-encoding", "content-length", "content-encoding", "server", "date"}
CONNECT_S = 30          # to open the connection, the TLS handshake included
READ_S = 600            # between two pieces of the answer
CONNECT_TRIES = 2       # a connection that does not open is tried once more: nothing has been sent to the provider yet

_sessions: dict[str, requests.Session] = {}
_sessions_lock = threading.Lock()


def _session(base: str) -> requests.Session:
    """One session per provider address: its connections stay open between requests, so a turn does not pay a new TLS handshake."""
    with _sessions_lock:
        s = _sessions.get(base)
        if s is None:
            s = _sessions[base] = requests.Session()
        return s


def _post(base: str, body: dict, key: str):
    """The provider's streamed answer. Only a connection that did not open is tried again; a request the provider received is never sent twice."""
    url = base.rstrip("/") + "/chat/completions"
    headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    for attempt in range(CONNECT_TRIES):
        try:
            return _session(base).post(url, json=body, headers=headers, stream=True, timeout=(CONNECT_S, READ_S))
        except (requests.ConnectionError, requests.Timeout) as e:
            if attempt + 1 == CONNECT_TRIES or not _not_sent(e):
                raise


def function_of(handler) -> str:
    """The function a request names: `chat` from the page of this PC, `voice` only from the voice service (its token); "" for any other."""
    name = handler.headers.get(HEADER)
    if name not in FUNCTIONS or handler.remote_listener or not settings.is_loopback(handler.client_address[0]):
        return ""
    return name if name == "chat" or getattr(handler, "_via_voice", False) else ""


def _swap(svc):
    """The server's swap manager, made here when nothing has made it yet: a TaDaMoo started at boot with no page open has none until a
    request needs it, and the voice service's words must still reach the provider of the voice function."""
    swap = getattr(svc, "heavy_swap", None)
    if swap is None:
        from serve import heavy_api
        swap = heavy_api.swap_of(svc)
    return swap


def wants(handler, svc) -> bool:
    """Whether this request is the Chat page's or the voice service's and a swap is on, or the voice service's and the voice function points at a
    provider that is not this server (the Primary model in the cloud, for one): its words then go where the person sent that function."""
    function = function_of(handler)
    if not function:
        return False
    swap = _swap(svc)
    if swap is None:
        return False
    if swap.registry.swap() is not None:
        return True
    if function != "voice":
        return False
    prov = swap.registry.provider_for(function)
    return bool(prov) and not TYPES.get(prov.get("type") or "", {}).get("this_server")


def forward(handler, svc, raw: bytes) -> bool:
    """True when the request was answered here; False when the swap provider cannot take it (the request is then answered as it would be without a swap)."""
    reg = _swap(svc).registry
    function = function_of(handler) or "chat"
    prov = reg.provider_for(function)
    resolved = reg.endpoint_for(function, carica=False)
    if not prov or not resolved or TYPES.get(prov.get("type") or "", {}).get("api") not in OPENAI_LIKE:
        return False
    base, key, model = resolved
    try:
        body = json.loads(raw or b"{}")
        if not isinstance(body, dict):
            return False
    except ValueError:
        return False
    body = {k: v for k, v in body.items() if k in KEEP}
    body["messages"] = without_archives(body.get("messages"))
    body["model"] = model or body.get("model")
    try:
        reply = _post(base, body, key)
    except requests.RequestException as e:
        handler._json(502, {"error": {"type": "server_error", "message": f"{prov.get('name') or prov['id']} did not answer: {e}"}})
        return True
    tokens, said = 0, {}
    try:
        handler.send_response(reply.status_code)
        for k, v in reply.headers.items():
            if k.lower() not in HOP and not k.lower().startswith("access-control"):
                handler.send_header(k, v)
        handler._cors()
        handler.end_headers()
        for chunk in reply.iter_content(chunk_size=None):
            if not chunk:
                continue
            tokens = max(tokens, _usage(chunk))
            said = _counts(chunk) or said
            handler.wfile.write(chunk)
            handler.wfile.flush()
    except (ConnectionError, OSError):
        pass                                                         # the page left: closing the relay ends the request
    finally:
        reply.close()
        handler.close_connection = True
        if tokens:
            _record(prov["id"], tokens)
        log = getattr(svc, "usage_log", None)
        if log is not None and said:
            log.record(prov["id"], prov.get("name") or prov["id"], model or "", function, said["prompt"], said["completion"], said["cached"])
    return True


def _not_sent(e: Exception) -> bool:
    """Whether the request surely never reached the provider: the connection or its TLS handshake did not open (a handshake that times out is reported by
    urllib3 as a read timeout carrying the connect timeout's value)."""
    if isinstance(e, requests.ConnectTimeout):
        return True
    text = str(e)
    return "NewConnectionError" in text or "Max retries exceeded" in text and ("ConnectTimeout" in text or "SSLError" in text) or \
        f"read timeout={CONNECT_S}" in text


def without_archives(messages):
    """The messages without the passages of knowledge archives the page or the voice service put in them: which archives they came from is not known here, and an
    archive not cleared for cloud models must not leave this PC. A voice block composed for a provider outside this PC (`knowledge-archive-cloud`) holds only
    cleared archives and stays."""
    if not isinstance(messages, list):
        return messages
    out = []
    for m in messages:
        if isinstance(m, dict) and isinstance(m.get("content"), str):
            m = {**m, "content": _strip(m["content"]).strip()}
        elif isinstance(m, dict) and isinstance(m.get("content"), list):
            m = {**m, "content": [{**p, "text": _strip(p["text"]).strip()} if isinstance(p, dict) and isinstance(p.get("text"), str) else p for p in m["content"]]}
        out.append(m)
    return out


def _strip(text: str) -> str:
    return LOCAL_BLOCK.sub("", ARCHIVE.sub("", text))


def _counts(chunk: bytes) -> dict:
    """The prompt, completion and cached tokens a piece of the answer reports (empty when it reports none)."""
    best: dict = {}
    for line in chunk.decode("utf-8", "replace").splitlines():
        text = line[5:].strip() if line.startswith("data:") else line.strip()
        if '"total_tokens"' not in text:
            continue
        try:
            best = usage_counts(json.loads(text) or {}) or best
        except (ValueError, TypeError, AttributeError):
            continue
    return best


def _usage(chunk: bytes) -> int:
    """The total tokens a piece of the answer reports, 0 when it reports none."""
    best = 0
    for line in chunk.decode("utf-8", "replace").splitlines():
        text = line[5:].strip() if line.startswith("data:") else line.strip()
        if '"total_tokens"' not in text:
            continue
        try:
            usage = (json.loads(text) or {}).get("usage") or {}
            best = max(best, int(usage.get("total_tokens") or 0))
        except (ValueError, TypeError, AttributeError):
            continue
    return best


def _record(pid: str, tokens: int) -> None:
    try:
        from tadamoo.llm import Ledger
        Ledger().record(pid, tokens)
    except Exception:  # noqa: BLE001 - the count is a courtesy
        pass
