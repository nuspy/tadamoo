"""Speech from the cloud, for the voice and the phone: a text-to-speech service and a speech-recognition service that the person configured as providers (Models >
Providers: Qwen Cloud, or anything with OpenAI's /audio routes), used in place of the engines on this PC when the person chose them.

Two families, each with a speaker and a listener:
- Qwen Cloud (Alibaba Cloud Model Studio): the text goes to `.../api/v1/services/audio/tts/SpeechSynthesizer` and the audio comes back as a file to fetch; the
  speech goes to `.../api/v1/services/aigc/multimodal-generation/generation` as a Base64 data URI. The host is the workspace's own.
- OpenAI-compatible: `/audio/speech` and `/audio/transcriptions`.

The keys are the registry's (the Windows credential manager), read when a request is made; they are never logged, never put in an error, and never written anywhere
here. What is sent leaves this PC: the words the assistant speaks, and the audio of the other side of a call. A provider is used only when the person chose it.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import uuid
import wave
import urllib.error
import urllib.request

import numpy as np

log = logging.getLogger("callbridge.cloud_speech")

STT_RATE = 16000                  # what the recognizers of the voice service hand over
TTS_RATE = 24000                  # the rate the speaker is asked to answer in
TIMEOUT_S = 60.0
ERROR_TEXT_MAX = 300


class SpeechError(RuntimeError):
    """The service refused or could not be reached; the message is fit for the person and never holds the key."""

    def __init__(self, message: str, status: int = 0, code: str = "") -> None:
        super().__init__(message)
        self.status, self.code = status, code


def http_request(method: str, url: str, headers: dict, body: bytes | None, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, OSError) as e:
        raise SpeechError(f"the speech service cannot be reached ({type(e).__name__})") from None


def _failure(status: int, raw: bytes, key: str) -> SpeechError:
    """What the service said, as a short sentence: its own message (without the key), or the status."""
    code, message = "", ""
    try:
        body = json.loads(raw.decode("utf-8", "replace"))
        error = body.get("error") if isinstance(body.get("error"), dict) else body
        code, message = str(error.get("code") or ""), str(error.get("message") or "")
    except (ValueError, AttributeError):
        message = raw.decode("utf-8", "replace")[:ERROR_TEXT_MAX]
    text = (f"{code}: " if code else "") + (message or f"HTTP {status}")
    if key:
        text = text.replace(key, "<key>")
    return SpeechError(text[:ERROR_TEXT_MAX], status, code)


def wav_to_audio(data: bytes) -> tuple[np.ndarray, int]:
    """16-bit PCM WAV bytes -> (float32 mono, rate)."""
    with wave.open(io.BytesIO(data)) as w:
        rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        frames = w.readframes(w.getnframes())
    if width != 2:
        raise SpeechError(f"the service sent {width * 8}-bit audio: only 16-bit is read")
    audio = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    return audio, rate


def audio_to_wav(audio: np.ndarray, rate: int) -> bytes:
    pcm = (np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0) * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def _guess_language(text: str) -> str:
    """The language of a transcript when the service does not say: by its words, or ""."""
    try:
        from .voice_commands import detect_language
        code = detect_language(text) or ""
    except Exception:  # noqa: BLE001
        return ""
    return "zh" if code == "cmn" else code


def _transcript(text: str, hint: str | None) -> dict:
    """The shape the voice service reads from a recognizer: the text, the language and how sure it is (a language the person asked for is taken as it is)."""
    text = " ".join(str(text or "").split())
    if hint:
        return {"text": text, "language": hint, "language_prob": 0.0}
    language = _guess_language(text)
    return {"text": text, "language": language, "language_prob": 0.9 if language else 0.0}


# ---- Qwen Cloud -------------------------------------------------------------------------------------------------------------------------

class QwenTts:
    def __init__(self, host: str, key: str, model: str, http=http_request) -> None:
        self.host, self.key, self.model, self._http = host.rstrip("/"), key, model, http

    def synth(self, text: str, voice: str, lang: str = "", speed: float = 1.0) -> tuple[np.ndarray, int]:
        """The speech of `text` -> (float32 mono, rate). `speed` is not asked of this service."""
        text = (text or "").strip()
        if not text:
            return np.zeros(0, dtype=np.float32), TTS_RATE
        body = {"model": self.model, "input": {"text": text, "voice": voice, "format": "wav", "sample_rate": TTS_RATE}}
        if lang:
            body["input"]["language_hints"] = [lang[:2].lower()]
        status, raw = self._http("POST", self.host + "/api/v1/services/audio/tts/SpeechSynthesizer",
                                 {"Authorization": "Bearer " + self.key, "Content-Type": "application/json"}, json.dumps(body).encode("utf-8"), TIMEOUT_S)
        if status != 200:
            raise _failure(status, raw, self.key)
        try:
            url = json.loads(raw)["output"]["audio"]["url"]
        except (ValueError, KeyError, TypeError):
            raise SpeechError("the speech service answered without audio") from None
        status, wav = self._http("GET", url, {}, None, TIMEOUT_S)                 # the file is a link the service made: no key goes to it
        if status != 200:
            raise _failure(status, wav, self.key)
        return wav_to_audio(wav)


class QwenStt:
    def __init__(self, host: str, key: str, model: str, http=http_request) -> None:
        self.host, self.key, self.model, self._http = host.rstrip("/"), key, model, http

    def transcribe(self, audio_f32_16k: np.ndarray, lang: str | None = None, prompt: str = "") -> dict:
        """{text, language, language_prob} of 16 kHz mono audio. `lang`: the language to expect, which also leaves the service's own detection out."""
        if len(audio_f32_16k) < STT_RATE // 10:
            return _transcript("", lang)
        uri = "data:audio/wav;base64," + base64.b64encode(audio_to_wav(audio_f32_16k, STT_RATE)).decode("ascii")
        content = [{"type": "input_audio", "input_audio": {"data": uri}}]
        if prompt:
            content.insert(0, {"type": "input_text", "text": prompt[:400]})         # words the recognizer should know (a hotword list or what was said before)
        parameters = {"format": "wav", "sample_rate": str(STT_RATE)}
        if lang:
            parameters["language_hints"] = [lang[:2].lower()]
        body = {"model": self.model, "input": {"messages": [{"role": "user", "content": content}]}, "parameters": parameters}
        status, raw = self._http("POST", self.host + "/api/v1/services/aigc/multimodal-generation/generation",
                                 {"Authorization": "Bearer " + self.key, "Content-Type": "application/json", "X-DashScope-SSE": "disable"},
                                 json.dumps(body).encode("utf-8"), TIMEOUT_S)
        if status != 200:
            raise _failure(status, raw, self.key)
        try:
            out = json.loads(raw)["output"]
        except (ValueError, KeyError, TypeError):
            raise SpeechError("the speech service answered without text") from None
        text = out.get("text") or (out.get("sentence") or {}).get("text") or " ".join(str(s.get("text") or "") for s in out.get("sentences") or [])
        return _transcript(text, lang)


# ---- OpenAI-compatible ------------------------------------------------------------------------------------------------------------------

class OpenAiTts:
    def __init__(self, base_url: str, key: str, model: str, http=http_request) -> None:
        self.base, self.key, self.model, self._http = base_url.rstrip("/"), key, model, http

    def synth(self, text: str, voice: str, lang: str = "", speed: float = 1.0) -> tuple[np.ndarray, int]:
        text = (text or "").strip()
        if not text:
            return np.zeros(0, dtype=np.float32), TTS_RATE
        body = {"model": self.model, "input": text, "voice": voice or "alloy", "response_format": "wav"}
        if speed and abs(speed - 1.0) > 0.01:
            body["speed"] = max(0.25, min(4.0, float(speed)))
        status, raw = self._http("POST", self.base + "/audio/speech", {"Authorization": "Bearer " + self.key, "Content-Type": "application/json"},
                                 json.dumps(body).encode("utf-8"), TIMEOUT_S)
        if status != 200:
            raise _failure(status, raw, self.key)
        return wav_to_audio(raw)


class OpenAiStt:
    def __init__(self, base_url: str, key: str, model: str, http=http_request) -> None:
        self.base, self.key, self.model, self._http = base_url.rstrip("/"), key, model, http

    def transcribe(self, audio_f32_16k: np.ndarray, lang: str | None = None, prompt: str = "") -> dict:
        if len(audio_f32_16k) < STT_RATE // 10:
            return _transcript("", lang)
        boundary = "----tadamoo" + uuid.uuid4().hex
        fields = {"model": self.model, "response_format": "json"}
        if lang:
            fields["language"] = lang[:2].lower()
        if prompt:
            fields["prompt"] = prompt[:400]
        parts = []
        for name, value in fields.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8"))
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="speech.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode("utf-8")
                     + audio_to_wav(audio_f32_16k, STT_RATE) + f"\r\n--{boundary}--\r\n".encode("utf-8"))
        status, raw = self._http("POST", self.base + "/audio/transcriptions",
                                 {"Authorization": "Bearer " + self.key, "Content-Type": f"multipart/form-data; boundary={boundary}"}, b"".join(parts), TIMEOUT_S)
        if status != 200:
            raise _failure(status, raw, self.key)
        try:
            text = json.loads(raw).get("text", "")
        except (ValueError, AttributeError):
            raise SpeechError("the speech service answered without text") from None
        return _transcript(text, lang)


# ---- the provider the person chose ------------------------------------------------------------------------------------------------------

ADAPTERS = {"qwen_tts": QwenTts, "qwen_stt": QwenStt, "openai_tts": OpenAiTts, "openai_stt": OpenAiStt}
QWEN_HOST_SUFFIX = "/compatible-mode/v1"


def load_provider(provider_id: str, registry=None) -> dict | None:
    """The provider with this id from the registry, key included; None when it is not there."""
    if not provider_id:
        return None
    try:
        if registry is None:
            from tadamoo.llm.store import SecureRegistry
            registry = SecureRegistry()
        data = registry.load()
    except Exception as e:  # noqa: BLE001 - no registry: no cloud
        log.warning("cloud speech: the providers cannot be read (%s)", e)
        return None
    return next((p for p in data.get("providers", []) if p.get("id") == provider_id), None)


def adapter(provider_id: str, role: str, registry=None, http=http_request):
    """The speaker (`role` "tts") or the listener ("stt") for this provider; None when it is not there, not of that kind or has no key or address."""
    prov = load_provider(provider_id, registry)
    if not prov or ADAPTERS.get(prov.get("type", "")) is None or not prov.get("type", "").endswith("_" + role):
        return None
    address = (prov.get("base_url") or "").strip()
    if address.endswith(QWEN_HOST_SUFFIX):
        address = address[:-len(QWEN_HOST_SUFFIX)]
    key, model = (prov.get("api_key") or "").strip(), (prov.get("model") or "").strip()
    if not (address and key and model) or "WORKSPACE" in address:
        return None
    return ADAPTERS[prov["type"]](address, key, model, http)


VOICES = {"qwen_tts": (("longanlingxin", ""), ("longanlufeng", "")),
          "openai_tts": tuple((v, "") for v in ("alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer"))}


def voices(provider_id: str, registry=None) -> tuple:
    """The voices a speaker offers, as (name, language) pairs: the ones its documentation names. Any other voice of the service can be typed in by name."""
    prov = load_provider(provider_id, registry)
    return VOICES.get((prov or {}).get("type", ""), ())


def available(provider_id: str, role: str, registry=None) -> bool:
    return adapter(provider_id, role, registry) is not None
