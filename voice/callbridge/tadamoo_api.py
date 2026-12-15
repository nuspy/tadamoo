"""TaDaMoo's HTTP API as the voice service uses it: loopback only, with the service's token.

The server accepts the voice service's token (`voice-service.token`, the one the service checks on its own routes) on loopback for the routes
the brains need, and for nothing else. The service never imports `serve` or `tadamoo`."""
from __future__ import annotations

import http.client
import json
from collections.abc import Iterator
from urllib.parse import urlsplit

LOOPBACK = ("127.0.0.1", "::1", "localhost")
FUNCTION_HEADER = "X-Tadamoo-Function"          # names the function for the server: with a heavy job running, `voice` moves the request to the swap's provider (serve/heavy_forward.py)


class ApiError(Exception):
    """A request to TaDaMoo failed. `status` is the HTTP status, 0 when the server cannot be reached."""

    def __init__(self, message: str, status: int = 0, code: str = "") -> None:
        super().__init__(message)
        self.status, self.code = status, code


def error_text(body) -> tuple[str, str]:
    """(message, code) from a TaDaMoo error body."""
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        return str(err.get("message") or ""), str(err.get("code") or err.get("type") or "")
    return (str(err) if err else ""), ""


class TadamooApi:
    def __init__(self, base_url: str, token: str = "", timeout: float = 30.0) -> None:
        parts = urlsplit(base_url if "//" in base_url else "//" + base_url)
        host = parts.hostname or ""
        if parts.scheme not in ("", "http") or host not in LOOPBACK:
            raise ValueError("TaDaMoo's address must be http on this PC (127.0.0.1)")
        self.host = "127.0.0.1" if host == "localhost" else host
        self.port = parts.port or 80
        self.token = token
        self.timeout = timeout

    def _connect(self, timeout: float | None = None) -> http.client.HTTPConnection:
        return http.client.HTTPConnection(self.host, self.port, timeout=timeout or self.timeout)

    def _headers(self, body: bool) -> dict:
        headers = {"Authorization": "Bearer " + self.token} if self.token else {}
        if body:
            headers["Content-Type"] = "application/json"
        return headers

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict | None]:
        payload = None if body is None else json.dumps(body).encode("utf-8")
        conn = self._connect()
        try:
            conn.request(method, path, body=payload, headers=self._headers(payload is not None))
            r = conn.getresponse()
            raw = r.read(8 << 20)
        except (OSError, http.client.HTTPException) as e:
            raise ApiError(f"TaDaMoo does not answer ({e.__class__.__name__})") from None
        finally:
            conn.close()
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        return r.status, data if isinstance(data, dict) else None

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        """The JSON object of a successful answer; ApiError carrying TaDaMoo's own message otherwise."""
        status, data = self.request(method, path, body)
        if status >= 400 or data is None:
            message, code = error_text(data)
            raise ApiError(message or f"TaDaMoo answered {status}", status, code)
        return data

    def get(self, path: str) -> dict:
        return self.call("GET", path)

    def post(self, path: str, body: dict | None = None) -> dict:
        return self.call("POST", path, body if body is not None else {})

    def chat_stream(self, messages: list[dict], max_tokens: int | None = 400, timeout: float = 120.0, temperature: float | None = None,
                    extra: dict | None = None) -> Iterator[str]:
        """The `content` pieces of a streamed /v1/chat/completions answer. Reasoning pieces are not returned. `extra` fields go in the request."""
        for kind, value in self.chat_events(messages, max_tokens, timeout, temperature, extra):
            if kind == "text":
                yield value

    def chat_events(self, messages: list[dict], max_tokens: int | None = 400, timeout: float = 120.0, temperature: float | None = None,
                    extra: dict | None = None) -> Iterator[tuple[str, object]]:
        """A streamed /v1/chat/completions answer as ("text", piece) and, once at the end when the model asked for tools (`tools` in `extra`),
        ("tool_calls", [{"id", "name", "arguments"}]). Reasoning pieces are not returned."""
        request = {**(extra or {}), "messages": messages, "stream": True, **({"max_tokens": max_tokens} if max_tokens else {})}
        if temperature is not None:
            request["temperature"] = temperature
        payload = json.dumps(request).encode("utf-8")
        conn = self._connect(timeout)
        try:
            try:
                conn.request("POST", "/v1/chat/completions", body=payload, headers={**self._headers(True), FUNCTION_HEADER: "voice"})
                r = conn.getresponse()
            except (OSError, http.client.HTTPException) as e:
                raise ApiError(f"TaDaMoo does not answer ({e.__class__.__name__})") from None
            if r.status >= 400:
                try:
                    data = json.loads(r.read(1 << 16))
                except ValueError:
                    data = None
                message, code = error_text(data)
                raise ApiError(message or f"TaDaMoo answered {r.status}", r.status, code)
            asked: dict[int, dict] = {}
            while True:
                try:
                    line = r.readline()
                except (OSError, http.client.HTTPException) as e:
                    raise ApiError(f"the answer was cut ({e.__class__.__name__})") from None
                if not line:
                    break
                line = line.strip()
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    break
                try:
                    delta = json.loads(data)["choices"][0].get("delta") or {}
                except (ValueError, KeyError, IndexError, TypeError):
                    continue
                piece = delta.get("content")
                if isinstance(piece, str) and piece:
                    yield "text", piece
                for part in delta.get("tool_calls") or []:
                    if not isinstance(part, dict):
                        continue
                    call = asked.setdefault(part.get("index") if isinstance(part.get("index"), int) else len(asked), {"id": "", "name": "", "arguments": ""})
                    fn = part.get("function") or {}
                    call["id"] = part.get("id") or call["id"]
                    call["name"] += fn.get("name") or ""
                    call["arguments"] += fn.get("arguments") or ""
            if asked:
                yield "tool_calls", [asked[i] for i in sorted(asked)]
        finally:
            conn.close()

    def chat_once(self, messages: list[dict], max_tokens: int = 60, timeout: float = 1.0, extra: dict | None = None) -> str:
        """The content of one non-streamed /v1/chat/completions answer, greedy. `extra` is merged into the request (a technical-session call
        names its slot and its use there). The socket timeout applies to every wait, so a call that stalls ends after about `timeout`."""
        request = {"messages": messages, "stream": False, "max_tokens": max_tokens, "temperature": 0.0, **(extra or {})}
        payload = json.dumps(request).encode("utf-8")
        conn = self._connect(timeout)
        try:
            try:
                conn.request("POST", "/v1/chat/completions", body=payload, headers={**self._headers(True), FUNCTION_HEADER: "voice"})
                r = conn.getresponse()
                raw = r.read(1 << 20)
            except (OSError, http.client.HTTPException) as e:
                raise ApiError(f"TaDaMoo does not answer ({e.__class__.__name__})") from None
        finally:
            conn.close()
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if r.status >= 400 or not isinstance(data, dict):
            message, code = error_text(data)
            raise ApiError(message or f"TaDaMoo answered {r.status}", r.status, code)
        try:
            content = data["choices"][0]["message"].get("content")
        except (KeyError, IndexError, TypeError, AttributeError):
            return ""
        return content if isinstance(content, str) else ""
