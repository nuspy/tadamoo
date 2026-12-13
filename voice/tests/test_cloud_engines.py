"""The cloud voice and the cloud speech recognition as the voice service has them: the engine "cloud" of the catalog and the router (available only with a provider that
is ready, its voices, the synthesis through the provider, an error that arrives as it is), and the recognizer of a session (a client made on the cloud engine when the session
chose it, the shared Whisper otherwise)."""
import numpy as np
import pytest

from callbridge import cloud_speech
from callbridge.config import Config
from callbridge.engines import catalog, make_stt_client, tts_router
from callbridge.engines.cloud_stt import CloudSttEngine


class Speaker:
    def __init__(self):
        self.calls = []

    def synth(self, text, voice, lang, speed):
        self.calls.append((text, voice, lang, speed))
        return np.full(2400, 0.2, dtype=np.float32), 24000


class Listener:
    def __init__(self, language="it"):
        self.language, self.calls = language, []

    def transcribe(self, audio, lang=None, prompt=""):
        self.calls.append((len(audio), lang, prompt))
        return {"text": "buongiorno", "language": self.language, "language_prob": 0.9}


def cfg(**more):
    c = Config(**more)
    c.kokoro_model_dir = ""
    return c


# ---- the voice --------------------------------------------------------------------------------------------------------------------------

def test_the_cloud_engine_is_in_the_catalog_and_has_no_model_of_this_pc():
    s = catalog.spec("cloud")
    assert s is not None and s.voices_from == "cloud" and catalog.model_id(cfg(), s) == "" and catalog.modello_mancante(cfg(), s) == ""


def test_it_is_available_only_with_a_provider_that_is_ready_and_offers_that_providers_voices(monkeypatch):
    s = catalog.spec("cloud")
    monkeypatch.setattr(cloud_speech, "available", lambda pid, role, registry=None: pid == "q1" and role == "tts")
    monkeypatch.setattr(cloud_speech, "voices", lambda pid, registry=None: (("longanlingxin", ""), ("longanlufeng", "")))
    assert catalog.disponibile(cfg(cloud_tts_provider="q1"), s) is True
    assert catalog.disponibile(cfg(cloud_tts_provider=""), s) is False and catalog.disponibile(cfg(cloud_tts_provider="other"), s) is False
    assert [v["voice"] for v in catalog.voci(cfg(cloud_tts_provider="q1"), s)] == ["longanlingxin", "longanlufeng"]


def test_the_router_speaks_through_the_provider_and_hands_the_audio_on(monkeypatch):
    speaker = Speaker()
    monkeypatch.setattr(cloud_speech, "adapter", lambda pid, role, registry=None, http=None: speaker if (pid, role) == ("q1", "tts") else None)
    router = tts_router.TtsRouter(cfg(cloud_tts_provider="q1"))
    audio, rate = router._synth_con("cloud", "Buongiorno.", "longanlingxin", "it", 1.0)
    assert rate == 24000 and len(audio) == 2400 and speaker.calls == [("Buongiorno.", "longanlingxin", "it", 1.0)]


def test_a_cloud_voice_that_is_not_set_up_or_refuses_says_so_and_no_other_voice_speaks_in_its_place(monkeypatch):
    router = tts_router.TtsRouter(cfg(cloud_tts_provider=""))
    with pytest.raises(cloud_speech.SpeechError, match="not set up"):
        router._synth_con("cloud", "ciao", "v", "it", 1.0)

    class Refusing:
        def synth(self, *a):
            raise cloud_speech.SpeechError("AccessDenied.Unpurchased: Access to model denied.", 403, "AccessDenied.Unpurchased")
    monkeypatch.setattr(cloud_speech, "adapter", lambda *a, **k: Refusing())
    with pytest.raises(cloud_speech.SpeechError, match="Unpurchased"):
        router._synth_con("cloud", "ciao", "v", "it", 1.0)


def test_the_router_counts_the_cloud_engine_as_available_through_the_catalog(monkeypatch):
    monkeypatch.setattr(cloud_speech, "available", lambda pid, role, registry=None: bool(pid))
    assert tts_router.TtsRouter(cfg(cloud_tts_provider="q1")).engine_available("cloud") is True
    assert tts_router.TtsRouter(cfg()).engine_available("cloud") is False


# ---- the recognizer ---------------------------------------------------------------------------------------------------------------------

def test_the_cloud_engine_answers_like_a_recognizer_with_the_text_the_language_and_how_sure():
    listener = Listener("it")
    engine = CloudSttEngine(cfg(), listener)
    audio = np.zeros(16000, dtype=np.float32)
    out = engine.transcribe_detailed(audio, None, False, detect=True, allowed=("it", "en"), prompt="Mario")
    assert out == {"text": "buongiorno", "language": "it", "language_prob": 0.9, "segments": []} and listener.calls == [(16000, None, "Mario")]
    assert engine.transcribe(audio, "it") == "buongiorno" and engine.loaded and engine.runtime_info()["device"] == "cloud"


def test_a_language_the_enabled_ones_do_not_include_is_not_reported():
    out = CloudSttEngine(cfg(), Listener("fr")).transcribe_detailed(np.zeros(16000, dtype=np.float32), None, detect=True, allowed=("it", "en"))
    assert out["text"] == "buongiorno" and out["language"] == "" and out["language_prob"] == 0.0


def test_an_engine_with_no_provider_is_not_loaded_and_refuses_to_listen(monkeypatch):
    monkeypatch.setattr(cloud_speech, "adapter", lambda *a, **k: None)
    engine = CloudSttEngine(cfg())
    assert engine.loaded is False and engine.controlla() == "no cloud provider"
    with pytest.raises(cloud_speech.SpeechError):
        engine.transcribe(np.zeros(16000, dtype=np.float32))


def test_a_session_that_chose_the_cloud_listens_through_it_and_otherwise_the_shared_whisper(monkeypatch):
    from callbridge import engines
    made = []

    class Native:
        def __init__(self, engine, **kw):
            made.append(engine)

    monkeypatch.setattr(engines, "NativeSttClient", Native)
    monkeypatch.setattr(engines, "_get_stt_engine", lambda c: "the shared whisper")
    monkeypatch.setattr(cloud_speech, "adapter", lambda *a, **k: Listener())
    make_stt_client(cfg(stt_backend="native", stt_cloud=True, cloud_stt_provider="q2"))
    make_stt_client(cfg(stt_backend="native", stt_cloud=False, cloud_stt_provider="q2"))
    assert isinstance(made[0], CloudSttEngine) and made[1] == "the shared whisper"
    monkeypatch.setattr(cloud_speech, "adapter", lambda *a, **k: None)
    make_stt_client(cfg(stt_backend="native", stt_cloud=True, cloud_stt_provider="q2"))                # not ready: it falls back to the Whisper of this PC
    assert made[2] == "the shared whisper"
