"""Cloud speech: the requests the services expect (Qwen Cloud and OpenAI-compatible), what is read from their answers, what is said when they refuse, and the choice of the
provider from the registry. A stand-in for the network records every request; no key is real."""
import base64
import io
import json
import urllib.error
import wave

import numpy as np
import pytest

from callbridge import cloud_speech as cs

KEY = "sk-secret-123"


def wav_bytes(seconds=0.5, rate=24000, value=0.25):
    return cs.audio_to_wav(np.full(int(seconds * rate), value, dtype=np.float32), rate)


class Net:
    """Answers by a script: a list of (status, body bytes); every request is kept as (method, url, headers, body)."""

    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, method, url, headers, body, timeout):
        self.requests.append((method, url, headers, body))
        return self.answers.pop(0)


# ---- Qwen Cloud: text to speech -------------------------------------------------------------------------------------------------------

def test_qwen_tts_asks_the_workspace_and_fetches_the_file_it_names():
    net = Net((200, json.dumps({"output": {"audio": {"url": "https://files.example/a.wav"}}}).encode()), (200, wav_bytes(0.5, 24000)))
    audio, rate = cs.QwenTts("https://ws.ap-southeast-1.maas.aliyuncs.com/", KEY, "qwen-audio-3.0-tts-plus", net).synth("Buongiorno.", "longanlingxin", "IT")
    (method, url, headers, body), (method2, url2, headers2, _) = net.requests
    assert (method, url) == ("POST", "https://ws.ap-southeast-1.maas.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer")
    assert headers["Authorization"] == "Bearer " + KEY
    assert json.loads(body) == {"model": "qwen-audio-3.0-tts-plus", "input": {"text": "Buongiorno.", "voice": "longanlingxin", "format": "wav", "sample_rate": 24000,
                                                                             "language_hints": ["it"]}}
    assert (method2, url2) == ("GET", "https://files.example/a.wav") and "Authorization" not in headers2          # the key goes to the service only
    assert rate == 24000 and audio.dtype == np.float32 and abs(float(audio[0]) - 0.25) < 0.001 and len(audio) == 12000


def test_qwen_tts_with_nothing_to_say_asks_nothing():
    net = Net()
    audio, rate = cs.QwenTts("https://h", KEY, "m", net).synth("   ", "v")
    assert len(audio) == 0 and net.requests == []


def test_a_refusal_says_the_services_words_and_never_the_key():
    body = json.dumps({"code": "AccessDenied.Unpurchased", "message": f"Access to model denied for {KEY}."}).encode()
    with pytest.raises(cs.SpeechError) as e:
        cs.QwenTts("https://h", KEY, "m", Net((403, body))).synth("ciao", "v")
    assert e.value.status == 403 and e.value.code == "AccessDenied.Unpurchased"
    assert "AccessDenied.Unpurchased" in str(e.value) and KEY not in str(e.value) and "<key>" in str(e.value)


def test_an_answer_without_a_file_or_without_a_service_is_an_error_not_silence(monkeypatch):
    with pytest.raises(cs.SpeechError, match="without audio"):
        cs.QwenTts("https://h", KEY, "m", Net((200, b'{"output": {}}'))).synth("ciao", "v")

    def down(*a, **k):
        raise urllib.error.URLError("no route")
    monkeypatch.setattr(cs.urllib.request, "urlopen", down)
    with pytest.raises(cs.SpeechError, match="cannot be reached"):
        cs.http_request("GET", "https://h", {}, None, 1)


# ---- Qwen Cloud: speech recognition ----------------------------------------------------------------------------------------------------

def speech(seconds=1.0):
    return np.full(int(seconds * 16000), 0.1, dtype=np.float32)


def test_qwen_stt_sends_the_audio_as_a_data_uri_and_reads_the_text():
    net = Net((200, json.dumps({"output": {"sentence": {"text": "Vorrei prenotare un tavolo."}, "text": "Vorrei prenotare un tavolo per due."}}).encode()))
    out = cs.QwenStt("https://ws.ap-southeast-1.maas.aliyuncs.com", KEY, "qwen-audio-3.0-asr-flash", net).transcribe(speech(), "it", "Mario Rossi")
    (method, url, headers, body), = net.requests
    assert (method, url) == ("POST", "https://ws.ap-southeast-1.maas.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation")
    assert headers["X-DashScope-SSE"] == "disable" and headers["Authorization"] == "Bearer " + KEY
    sent = json.loads(body)
    assert sent["model"] == "qwen-audio-3.0-asr-flash" and sent["parameters"] == {"format": "wav", "sample_rate": "16000", "language_hints": ["it"]}
    content = sent["input"]["messages"][0]["content"]
    assert content[0] == {"type": "input_text", "text": "Mario Rossi"} and content[1]["type"] == "input_audio"
    uri = content[1]["input_audio"]["data"]
    assert uri.startswith("data:audio/wav;base64,")
    with wave.open(io.BytesIO(base64.b64decode(uri.split(",", 1)[1]))) as w:
        assert (w.getframerate(), w.getnchannels(), w.getnframes()) == (16000, 1, 16000)
    assert out == {"text": "Vorrei prenotare un tavolo per due.", "language": "it", "language_prob": 0.0}      # a language the person named is taken as it is


def test_qwen_stt_without_a_language_guesses_it_from_the_words():
    net = Net((200, json.dumps({"output": {"sentence": {"text": "I would like to book a table for the evening and you are the one to ask"}}}).encode()))
    out = cs.QwenStt("https://h", KEY, "m", net).transcribe(speech(), None)
    assert out["language"] == "en" and out["language_prob"] == 0.9 and "language_hints" not in json.loads(net.requests[0][3])["parameters"]


def test_a_sound_too_short_to_hold_a_word_is_not_sent():
    net = Net()
    assert cs.QwenStt("https://h", KEY, "m", net).transcribe(np.zeros(100, dtype=np.float32), "it")["text"] == ""
    assert net.requests == []


# ---- OpenAI-compatible --------------------------------------------------------------------------------------------------------------------

def test_openai_tts_posts_the_text_and_reads_the_wav():
    net = Net((200, wav_bytes(0.25, 24000, 0.5)))
    audio, rate = cs.OpenAiTts("https://api.example/v1/", KEY, "gpt-4o-mini-tts", net).synth("Hello", "alloy", "en", 1.2)
    (method, url, headers, body), = net.requests
    assert (method, url) == ("POST", "https://api.example/v1/audio/speech") and headers["Authorization"] == "Bearer " + KEY
    assert json.loads(body) == {"model": "gpt-4o-mini-tts", "input": "Hello", "voice": "alloy", "response_format": "wav", "speed": 1.2}
    assert rate == 24000 and len(audio) == 6000


def test_openai_stt_posts_a_multipart_form_with_the_wav_and_reads_the_text():
    net = Net((200, b'{"text": "buongiorno a tutti"}'))
    out = cs.OpenAiStt("https://api.example/v1", KEY, "gpt-4o-mini-transcribe", net).transcribe(speech(), "it", "words")
    (method, url, headers, body), = net.requests
    assert url == "https://api.example/v1/audio/transcriptions" and headers["Content-Type"].startswith("multipart/form-data; boundary=")
    for part in (b'name="model"', b"gpt-4o-mini-transcribe", b'name="language"', b"\r\n\r\nit\r\n", b'name="prompt"', b'filename="speech.wav"', b"RIFF"):
        assert part in body
    assert out == {"text": "buongiorno a tutti", "language": "it", "language_prob": 0.0}


# ---- the provider the person chose -----------------------------------------------------------------------------------------------------

class Registry:
    def __init__(self, *providers):
        self.providers = list(providers)

    def load(self):
        return {"providers": self.providers}


def provider(pid, type_, base="https://ws.ap-southeast-1.maas.aliyuncs.com", key=KEY, model="m"):
    return {"id": pid, "type": type_, "base_url": base, "api_key": key, "model": model}


def test_the_chosen_provider_gives_its_speaker_or_listener():
    reg = Registry(provider("q1", "qwen_tts", model="qwen-audio-3.0-tts-plus"), provider("q2", "qwen_stt", model="qwen-audio-3.0-asr-flash"),
                   provider("o1", "openai_tts", base="https://api.openai.com/v1"))
    assert isinstance(cs.adapter("q1", "tts", reg), cs.QwenTts) and isinstance(cs.adapter("q2", "stt", reg), cs.QwenStt)
    assert isinstance(cs.adapter("o1", "tts", reg), cs.OpenAiTts)
    assert cs.available("q1", "tts", reg) and not cs.available("q1", "stt", reg)                # a speaker does not listen


def test_the_compatible_mode_address_of_a_qwen_provider_is_cut_to_its_host():
    reg = Registry(provider("q", "qwen_tts", base="https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1"))
    assert cs.adapter("q", "tts", reg).host == "https://token-plan.ap-southeast-1.maas.aliyuncs.com"


@pytest.mark.parametrize("prov", [provider("q", "qwen_tts", base="https://WORKSPACE.ap-southeast-1.maas.aliyuncs.com"), provider("q", "qwen_tts", key=""),
                                  provider("q", "qwen_tts", model=""), provider("q", "qwen_tts", base=""), provider("q", "openai", model="gpt")])
def test_a_provider_that_is_not_ready_gives_nothing(prov):
    assert cs.adapter("q", "tts", Registry(prov)) is None


def test_no_provider_chosen_or_missing_or_a_registry_that_fails_gives_nothing():
    assert cs.adapter("", "tts", Registry()) is None and cs.adapter("nope", "tts", Registry(provider("q", "qwen_tts"))) is None

    class Broken:
        def load(self):
            raise OSError("locked")
    assert cs.adapter("q", "tts", Broken()) is None
