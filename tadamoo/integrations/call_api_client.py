"""Client for the voice service's telephony and transcription routes (REST control port).

Contract (the voice service's external API, Bearer token; its address and token are read from voice-service.json and voice-service.token). The caller decides every turn:
  POST /external/call {number, greeting, voice?, lang?, transport?}  -> {"call_id", "status", "transport"}
  POST /external/<id>/say {text}                                      -> {"status": "queued"}
  GET  /external/<id>/heard?after=N&timeout_s=T                       -> {"text" | null, "index"}
  GET  /external/<id>/transcript                                      -> {"transcript": [{"speaker", "text"}]}
  GET  /external/<id>/state                                           -> {"status", ...}
  POST /external/<id>/hangup                                          -> final state

A call reaches a real person and cannot be undone: callers must obtain explicit approval first, the
greeting must disclose that the caller is an AI, and a placement is never retried here, whatever went wrong. The service
applies its own rules as well (voice/callbridge/call_policy.py): an emergency number, a bad number or a greeting without the
disclosure is refused (`failed`, reason `refused`).
What came back tells the outcome apart: `calling`; `failed` (the service did not take it: not running, token refused, a call
already in progress (409), a refusal with its reason) or `unknown` (it may have started: no answer in time, a broken connection,
a server error), after which the caller must check the call before placing another.

The same port also analyses recordings, which is how the Chat reads audio and video attachments:
  POST   /analysis/start       multipart file (+ title, speakers) -> 202 {"id", "state"}; 409 while one runs;
                               400 for an extension it does not take; 501 without ffmpeg
  GET    /analysis/<id>        -> {"id", "state", "progress": {"phase", "percent"}, "error", "analysis": {...}}
  GET    /analysis/<id>/transcript -> {"segments": [{"start_s", "end_s", "text", "speaker"?}]}
  DELETE /analysis/<id>
It takes the sound of a video, not its pictures, and runs one job at a time.
"""
from __future__ import annotations

import os
import re
import time
import urllib.parse
from typing import Any, Callable, Dict, List, Optional, Tuple

from ._http import ServiceError, request_json, request_multipart

DEFAULT_URL = "http://127.0.0.1:8770"
AGENT_ORIGIN = {"X-Call-Origin": "agent"}      # tells the service this placement comes from TaDaMoo's agent, which asked the person itself
TRANSPORTS = {"gsm_modem": "gsm", "bluetooth_android": "android"}
AI_DISCLOSURE_MARKERS = ("intelligenza artificiale", "assistente virtuale", "artificial intelligence", "virtual assistant", "mesterséges intelligencia", "virtuális asszisztens", "künstliche intelligenz", "virtueller assistent", "intelligence artificielle", "assistant virtuel", "inteligencia artificial", "asistente virtual")
_NUMBER = re.compile(r"^\+?[0-9][0-9 ()\-]{5,19}$")
_CALL_ID = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
VIDEO_EXT = frozenset({".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".ts"})
AUDIO_EXT = frozenset({".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".opus", ".wma"})
MEDIA_EXT = VIDEO_EXT | AUDIO_EXT


def has_ai_disclosure(text: str) -> bool:
    low = text.lower()
    return any(m in low for m in AI_DISCLOSURE_MARKERS)


INTRO_MODES = ("ai", "ai_behalf", "name", "none")
# The opening of a call in each language it can be spoken in: hello; the AI with a name; the AI without; on whose behalf; a person; only the name.
_OPENINGS = {
    "it": ("Buongiorno", "sono {name}, un assistente virtuale basato su intelligenza artificiale", "sono un assistente virtuale basato su intelligenza artificiale",
           "e chiamo per conto di {who}", "una persona", "sono {name}"),
    "en": ("Hello", "I am {name}, a virtual assistant based on artificial intelligence", "I am a virtual assistant based on artificial intelligence",
           "calling on behalf of {who}", "someone", "I am {name}"),
    "hu": ("Jó napot kívánok", "{name} vagyok, egy mesterséges intelligenciára épülő virtuális asszisztens", "egy mesterséges intelligenciára épülő virtuális asszisztens vagyok",
           "és {who} nevében telefonálok", "valaki", "{name} vagyok"),
    "de": ("Guten Tag", "ich bin {name}, ein virtueller Assistent auf Basis künstlicher Intelligenz", "ich bin ein virtueller Assistent auf Basis künstlicher Intelligenz",
           "und rufe im Auftrag von {who} an", "jemandem", "ich bin {name}"),
    "fr": ("Bonjour", "je suis {name}, un assistant virtuel basé sur l'intelligence artificielle", "je suis un assistant virtuel basé sur l'intelligence artificielle",
           "et j'appelle de la part de {who}", "quelqu'un", "je suis {name}"),
    "es": ("Buenos días", "soy {name}, un asistente virtual basado en inteligencia artificial", "soy un asistente virtual basado en inteligencia artificial",
           "y llamo de parte de {who}", "alguien", "soy {name}"),
}
_LANGUAGE_NAMES = {"it": ("italian", "italiano", "italienisch", "olasz"), "en": ("english", "inglese", "englisch", "angol"),
                   "hu": ("hungarian", "ungherese", "magyar", "ungarisch", "hongrois", "húngaro", "hungaro"),
                   "de": ("german", "tedesco", "deutsch", "német", "allemand", "alemán"), "fr": ("french", "francese", "francais", "français", "französisch", "francia"),
                   "es": ("spanish", "spagnolo", "espanol", "español", "spanisch", "spanyol")}


def language_code(value: str) -> str:
    """The two-letter code of a language given by a code or a name ("hu", "Hungarian", "ungherese"); "" for none; ValueError when it is neither."""
    text = (value or "").strip().lower()
    if not text:
        return ""
    for code, names in _LANGUAGE_NAMES.items():
        if text == code or text in names:
            return code
    if re.fullmatch(r"[a-z]{2}", text):
        return text
    raise ValueError(f"language: give a two-letter language code such as it, en, hu, de, fr or es (not {value!r})")


def build_greeting(on_behalf_of: str, purpose: str, assistant: str = "", intro: str = "ai_behalf", language: str = "") -> str:
    """First sentence of a call, by the person's choice `intro`: who the caller is (its name, when it has one) and that it is an AI (ai), also on whose
    behalf it calls (ai_behalf), only its name (name), or nothing about itself (none); then why it calls. The frame is in the language of the call (one
    without a frame of its own opens in English); `purpose` is already in that language."""
    frame = _OPENINGS.get(language) or (_OPENINGS["en"] if language else _OPENINGS["it"])
    hello, with_name, without, behalf, someone, only_name = frame
    name = assistant.strip()
    ai = with_name.format(name=name) if name else without
    behalf = behalf.format(who=on_behalf_of.strip() or someone)
    why = purpose.strip().rstrip(".")
    if intro == "ai":
        return f"{hello}, {ai}. {why}."
    if intro == "name" and name:
        return f"{hello}, {only_name.format(name=name)}. {why}."
    if intro in ("name", "none"):
        return f"{hello}. {why}."
    joiner = " " if frame is _OPENINGS["it"] and not name else ", "
    return f"{hello}, {ai}{joiner}{behalf}. {why}."


def _voice_service_target() -> Tuple[str, str]:
    """The running voice service's address and token (the same files the rest of TaDaMoo reads)."""
    from serve import voice_service
    host, port, token = voice_service.endpoint()
    return f"http://{host}:{port}", token


class CallAPICallClient:
    def __init__(
        self,
        endpoint: str = DEFAULT_URL,
        timeout: float = 5.0,
        token: Optional[str] = None,
        place_timeout: float = 20.0,
        upload_timeout: float = 900.0,
        resolve: Optional[Callable[[], Tuple[str, str]]] = None,
    ) -> None:
        self._endpoint = endpoint.rstrip("/")
        self.timeout = timeout
        self.place_timeout = place_timeout
        self.upload_timeout = upload_timeout
        self._token = token
        self._resolve = resolve

    @property
    def endpoint(self) -> str:
        return self._target()[0]

    def _target(self) -> Tuple[str, str]:
        """(base URL, token) now: the running voice service when no address was given, else the given ones."""
        if self._resolve is not None:
            try:
                return self._resolve()
            except Exception:
                pass
        return self._endpoint, self._token or ""

    @classmethod
    def from_environment(cls, **kwargs: Any) -> "CallAPICallClient":
        url = os.environ.get("TADAMOO_VOICE_URL")
        if url:
            return cls(endpoint=url, token=os.environ.get("TADAMOO_VOICE_TOKEN") or None, **kwargs)
        return cls(resolve=_voice_service_target, **kwargs)

    def _call(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None, timeout: Optional[float] = None,
              extra_headers: Optional[Dict[str, str]] = None) -> Any:
        base, token = self._target()
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        headers.update(extra_headers or {})
        return request_json(method, base + path, payload, headers, timeout or self.timeout)

    @staticmethod
    def _check_id(call_id: str) -> str:
        if not isinstance(call_id, str) or not _CALL_ID.match(call_id):
            raise ValueError(f"invalid call id: {call_id!r}")
        return urllib.parse.quote(call_id)

    def is_available(self) -> bool:
        """True when something answers on the control port (an error status still means it is up)."""
        try:
            self._call("GET", "/external/_probe/state")
        except ServiceError as e:
            return e.kind in ("not_found", "unauthorized", "http_error", "bad_response")
        return True

    def place_call(
        self,
        number: str,
        greeting: str,
        voice: Optional[str] = None,
        lang: Optional[str] = None,
        transport: Optional[str] = None,
        persona: Optional[str] = None,
        disclose: bool = True,
    ) -> Dict[str, Any]:
        """Places one call. Raises ValueError for a bad number or, unless the person chose an opening that does not say it (`disclose` False), a greeting
        without AI disclosure; the voice service decides again with the person's settings."""
        if not isinstance(number, str) or not _NUMBER.match(number.strip()):
            raise ValueError("invalid phone number")
        if disclose and not has_ai_disclosure(greeting):
            raise ValueError("the greeting must state that the caller is an AI")
        payload: Dict[str, Any] = {"number": number.strip(), "greeting": greeting}
        for key, value in (("voice", voice), ("lang", lang), ("transport", transport), ("persona", persona)):
            if value:
                payload[key] = value
        try:
            res = self._call("POST", "/external/call", payload, timeout=self.place_timeout, extra_headers=AGENT_ORIGIN)
        except ServiceError as e:
            return self._placement_failure(e, number)
        if isinstance(res, dict) and res.get("code") == "approval_required":
            return {"status": "failed", "reason": "approval_required", "phone_number": number,
                    "error": "the voice service holds this call until the person approves it in Settings > Voice; nothing was placed"}
        if not isinstance(res, dict) or not res.get("call_id"):
            return {"status": "unknown", "reason": "bad_answer", "phone_number": number,
                    "error": "the service answered without a call id; the call may have started: check it before placing another"}
        return res

    def _placement_failure(self, e: ServiceError, number: str) -> Dict[str, Any]:
        """What a failed POST /external/call means. Only a failure that left no doubt says `failed`; whenever the service may have
        acted the status is `unknown`, and nothing here ever sends the request again."""
        said = f": {e.detail}" if e.detail else ""
        out = {"phone_number": number, "http_status": e.status}
        if e.kind == "timeout":
            return {**out, "status": "unknown", "reason": "timeout", "error": "no answer in time; the call may have started: check the call before placing another"}
        if e.kind in ("interrupted", "bad_response"):
            return {**out, "status": "unknown", "reason": e.kind,
                    "error": "the connection broke before the service answered; the call may have started: check it before placing another"}
        if e.kind == "offline":
            return {**out, "status": "failed", "reason": "offline", "error": f"the voice service is not running or cannot be reached at {self.endpoint}; start it"}
        if e.kind == "unauthorized":
            return {**out, "status": "failed", "reason": "unauthorized", "error": f"the voice service refused the token (HTTP {e.status}){said}"}
        if e.status == 409:
            return {**out, "status": "failed", "reason": "busy", "error": f"the voice service is already in a call (HTTP 409){said}"}
        if e.kind == "not_found":
            return {**out, "status": "failed", "reason": "not_found", "error": f"the voice service does not offer /external/call (HTTP 404){said}"}
        if e.status is not None and e.status >= 500:
            return {**out, "status": "unknown", "reason": "server_error",
                    "error": f"the voice service reported an error (HTTP {e.status}){said}; the call may have started: check it before placing another"}
        return {**out, "status": "failed", "reason": "refused", "error": f"the voice service refused the call (HTTP {e.status}){said}"}

    def make_phone_call(self, phone_number: str, goal: str, persona_prompt: str = "", mode: str = "gsm_modem") -> Dict[str, Any]:
        """Places a call on behalf of `persona_prompt` for `goal`; conversation turns follow via say/heard."""
        if mode not in TRANSPORTS:
            raise ValueError(f"mode must be one of {sorted(TRANSPORTS)}")
        return self.place_call(phone_number, build_greeting(persona_prompt, goal), transport=TRANSPORTS[mode])

    def say(self, call_id: str, text: str, final: bool = False, reply_to: Optional[int] = None) -> bool:
        """Queues one line. `final`: it is the farewell; the call closes when the other side says goodbye, or a few seconds after the line.
        `reply_to`: the index of the last thing the other side said that the line was written after reading; a line written before their latest
        words is not said, because it answers something already overtaken."""
        body: Dict[str, Any] = {"text": text, "final": True} if final else {"text": text}
        if reply_to is not None and not final:
            body["reply_to"] = int(reply_to)
        try:
            self._call("POST", f"/external/{self._check_id(call_id)}/say", body)
        except ServiceError:
            return False
        return True

    def heard(self, call_id: str, after: int = -1, timeout_s: float = 15.0) -> Optional[Dict[str, Any]]:
        qs = urllib.parse.urlencode({"after": int(after), "timeout_s": float(timeout_s)})
        try:
            data = self._call("GET", f"/external/{self._check_id(call_id)}/heard?{qs}", timeout=timeout_s + self.timeout)
        except ServiceError:
            return None
        return data if isinstance(data, dict) else None

    def state(self, call_id: str) -> Optional[Dict[str, Any]]:
        try:
            data = self._call("GET", f"/external/{self._check_id(call_id)}/state")
        except ServiceError:
            return None
        return data if isinstance(data, dict) else None

    def get_call_transcript(self, call_id: str) -> Optional[str]:
        try:
            data = self._call("GET", f"/external/{self._check_id(call_id)}/transcript")
        except ServiceError:
            return None
        turns = data.get("transcript") if isinstance(data, dict) else None
        if not isinstance(turns, list):
            return None
        return "\n".join(f"{t.get('speaker', '?')}: {t.get('text', '')}" for t in turns if isinstance(t, dict))

    def hangup(self, call_id: str) -> bool:
        try:
            self._call("POST", f"/external/{self._check_id(call_id)}/hangup", {})
        except ServiceError:
            return False
        return True

    # ---- recordings: the Chat's audio and video attachments ------------------------------------------------

    def start_media_analysis(self, path: str, title: Optional[str] = None, speakers: int = 0,
                             max_bytes: Optional[int] = None, analyze: bool = True) -> Dict[str, Any]:
        """Sends one audio or video file to be transcribed. Raises ValueError for a file the service would refuse
        anyway; otherwise returns {"status": "queued", "id"}, {"status": "busy"} while another job runs (try again
        later) or {"status": "failed", "error"}. The file is only read, never changed."""
        if not isinstance(path, str) or not os.path.isfile(path):
            raise ValueError(f"not a file: {path!r}")
        ext = os.path.splitext(path)[1].lower()
        if ext not in MEDIA_EXT:
            raise ValueError(f"not an audio or video file the service takes: {ext or 'no extension'}")
        size = os.path.getsize(path)
        if max_bytes is not None and size > max_bytes:
            raise ValueError(f"the file is {size} bytes, over the limit of {max_bytes}")
        fields = {"speakers": str(max(0, int(speakers)))}
        if not analyze:
            fields["analyze"] = "0"          # the transcript only: a service that does not know the field still makes its summary
        if title:
            fields["title"] = title
        base, token = self._target()
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            res = request_multipart(base + "/analysis/start", fields, "file", path, os.path.basename(path),
                                    headers, self.upload_timeout)
        except ServiceError as e:
            if e.status == 409:
                return {"status": "busy", "error": "another recording is being analysed"}
            if e.kind == "timeout":
                # The upload may have been accepted: look at the analyses before sending it again.
                return {"status": "unknown", "error": "no answer in time; check the analyses before sending it again"}
            why = e.detail or e.kind
            return {"status": "failed", "error": f"the voice service could not take the file: {why}"}
        if not isinstance(res, dict) or not isinstance(res.get("id"), str) or not _CALL_ID.match(res["id"]):
            return {"status": "failed", "error": "the voice service answered without an analysis id"}
        return {"status": "queued", "id": res["id"]}

    def media_analysis(self, job_id: str) -> Optional[Dict[str, Any]]:
        """The job's state: {"state": queued|extracting|transcribing|diarizing|analyzing|done|error, "progress", ...}."""
        try:
            data = self._call("GET", f"/analysis/{self._check_id(job_id)}")
        except ServiceError:
            return None
        return data if isinstance(data, dict) else None

    def media_transcript(self, job_id: str) -> Optional[List[Dict[str, Any]]]:
        """The transcript's segments [{"start_s", "end_s", "text", "speaker"?}], None until there is one."""
        try:
            data = self._call("GET", f"/analysis/{self._check_id(job_id)}/transcript", timeout=30.0)
        except ServiceError:
            return None
        segments = data.get("segments") if isinstance(data, dict) else None
        return [x for x in segments if isinstance(x, dict)] if isinstance(segments, list) else None

    def wait_media_analysis(self, job_id: str, timeout_s: float = 3600.0, poll_s: float = 2.0,
                            sleep: Callable[[float], None] = time.sleep,
                            clock: Callable[[], float] = time.monotonic) -> Dict[str, Any]:
        """Polls until the job is done or failed: the last state, or {"state": "timeout"} / {"state": "unavailable"}."""
        end = clock() + timeout_s
        misses = 0
        while True:
            state = self.media_analysis(job_id)
            if state is None:
                misses += 1                  # a few lost answers are not the end of the job; a dead service is
                if misses >= 5:
                    return {"state": "unavailable", "id": job_id}
            else:
                misses = 0
                if state.get("state") in ("done", "error"):
                    return state
            if clock() >= end:
                return {"state": "timeout", "id": job_id, **({"progress": state.get("progress")} if state else {})}
            sleep(poll_s)

    def delete_media_analysis(self, job_id: str) -> bool:
        try:
            self._call("DELETE", f"/analysis/{self._check_id(job_id)}")
        except ServiceError:
            return False
        return True


def format_transcript(segments: List[Dict[str, Any]]) -> str:
    """Segments as lines the model can read: "[mm:ss] Speaker 1: text" (the speaker only when the service named one)."""
    lines = []
    for seg in segments:
        text = str(seg.get("text", "")).strip()
        if not text:
            continue
        try:
            t = max(0, int(float(seg.get("start_s", 0))))
            stamp = f"[{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}] " if t >= 3600 else f"[{t // 60:02d}:{t % 60:02d}] "
        except (TypeError, ValueError):
            stamp = ""
        who = str(seg.get("speaker") or "").strip()
        lines.append(f"{stamp}{who + ': ' if who else ''}{text}")
    return "\n".join(lines)
