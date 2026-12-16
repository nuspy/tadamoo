"""A call speaks with the voice of the personality it speaks as, on the engine that voice names, and the assistant greets as soon as the other side answers."""
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from callbridge import orchestrator as orch  # noqa: E402
from callbridge.config import Config  # noqa: E402


def make(**cfg):
    o = orch.CallBridge.__new__(orch.CallBridge)
    o.cfg = Config(**cfg)
    return o


@pytest.fixture
def personalities(monkeypatch):
    voices = {"shan": {"voice": "Shan clone", "engine": "xtts"}, "maria": {"voice": "Maria", "engine": ""}, "mute": {}}
    seen = []

    def voice_of(slug, api):
        seen.append(slug)
        return voices.get(slug, {})
    from voice import persona_link
    monkeypatch.setattr(persona_link, "voice_of", voice_of)
    return seen


def test_a_voice_asked_for_the_call_wins(personalities):
    assert make(brain_persona="shan")._call_voice("custom", "maria") == ("custom", "")
    assert personalities == []


def test_the_voice_chosen_for_calls_wins_over_a_personality(personalities):
    o = make(call_voice="if_sara", call_voice_engine="kokoro", brain_persona="shan")
    assert o._call_voice(None) == ("if_sara", "kokoro")


def test_a_call_speaks_as_the_personality_chosen_for_it_else_the_voice_chat_one(personalities):
    assert make(brain_persona="shan")._call_voice(None) == ("Shan clone", "xtts")                       # the voice chat's personality
    assert make(brain_persona="shan", call_persona="maria", tts_engine="kokoro")._call_voice(None) == ("Maria", "kokoro")   # the call's own; no engine of its own: the selected one
    assert make(brain_persona="shan", call_persona="maria")._call_voice(None, "shan") == ("Shan clone", "xtts")   # this call's, named by the task


def test_the_default_personality_of_calls_speaks_with_its_own_voice_and_engine(personalities):
    d = {"name": "Assistente", "engine": "zonos3", "voice": "Voce di prova"}
    assert make(call_persona="@default", call_default_persona=d, brain_persona="shan")._call_voice(None) == ("Voce di prova", "zonos3")
    assert make(call_persona="@default", call_default_persona={"name": "A", "voice": "Solo nome"}, tts_engine="kokoro")._call_voice(None) == ("Solo nome", "kokoro")
    assert make(call_persona="@default", call_default_persona={"name": "A"}, default_voice="if_sara")._call_voice(None) == ("if_sara", "")        # no voice chosen: the generic one
    assert make(call_persona="maria", call_default_persona=d)._call_voice(None, "@default") == ("Voce di prova", "zonos3")                       # a task can ask for it too
    assert personalities == []                                                                                                                  # no lookup of a personality


def test_the_chat_personality_can_be_named_explicitly(personalities):
    assert make(call_persona="@default", brain_persona="shan", call_default_persona={})._call_voice(None, "@chat") == ("Shan clone", "xtts")


def test_with_no_voice_to_be_found_the_generic_one_is_used(personalities):
    assert make(brain_persona="mute", default_voice="if_sara")._call_voice(None) == ("if_sara", "")
    assert make(default_voice="if_sara")._call_voice(None) == ("if_sara", "")


def test_a_personality_that_cannot_be_read_does_not_stop_the_call(monkeypatch):
    from voice import persona_link

    def boom(slug, api):
        raise OSError("down")
    monkeypatch.setattr(persona_link, "voice_of", boom)
    assert make(brain_persona="shan", default_voice="if_sara")._call_voice(None) == ("if_sara", "")


def test_the_greeting_and_the_engine_go_from_the_start_of_the_call_to_the_session(monkeypatch, personalities):
    o = make(brain_persona="shan")
    captured = {}
    done = threading.Event()

    def drive(number, voice, lang, stt_model, brain, greeting, engine):
        captured.update(number=number, voice=voice, greeting=greeting, engine=engine)
        done.set()
    monkeypatch.setattr(o, "_drive_outgoing_call", drive)
    o.start_outgoing_call("+36300000000", greeting="Buongiorno, sono Shan.", persona="").join(5)
    assert done.wait(5)
    assert captured == {"number": "+36300000000", "voice": "Shan clone", "greeting": "Buongiorno, sono Shan.", "engine": "xtts"}


def test_the_warm_up_loads_the_engine_the_voice_needs(monkeypatch):
    from callbridge import engines
    calls = []

    class Eng:
        def attiva(self, name):
            calls.append(name)

        def load(self):
            calls.append("kokoro-load")

    monkeypatch.setattr(engines, "_get_tts_engine", lambda cfg: Eng())
    monkeypatch.setattr(engines, "_get_stt_engine", lambda cfg: type("S", (), {"load": lambda self: None})())
    cfg = Config(stt_backend="native", tts_backend="native", tts_engine="kokoro")
    assert engines.warm_up(cfg, "xtts") is True and calls == ["xtts"]


def test_what_a_call_would_load_in_the_middle_of_it_is_loaded_while_the_phone_rings(monkeypatch):
    from callbridge import smart_turn
    from callbridge.streaming import StreamingSession
    seen = []

    class Turn:
        def probability(self, audio):
            seen.append(("smart-turn", len(audio)))
            return 0.5

    monkeypatch.setattr(smart_turn, "shared", lambda: Turn())
    monkeypatch.setattr(StreamingSession, "_open_contacts", staticmethod(lambda: None))
    make(smart_turn_enabled=True)._prewarm_call_models()
    assert seen == [("smart-turn", 16000)]
    seen.clear()
    make(smart_turn_enabled=False)._prewarm_call_models()
    assert seen == []


def test_a_try_of_the_zonos3_reading_settings_reaches_the_request_without_being_saved():
    from callbridge.engines import tts_router
    router = tts_router.TtsRouter.__new__(tts_router.TtsRouter)
    router._cfg = Config(speech_params={})
    assert router._to_engine("zonos3", None) == {}
    assert router._to_engine("zonos3", {"rate": 1.3, "speed": 1.2}) == {"rate": 1.3, "speed": 1.2}
    assert router._to_engine("zonos3", {"rate": True}) == {}                                        # not a number
    assert router._to_engine("xtts", {"rate": 1.3}) == {}                                           # other engines take their own list only
