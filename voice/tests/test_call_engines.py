"""callbridge/orchestrator.py: before a call the voice engines are loaded where they run. In the voice service they run in this process, and
no Handy server answers on its port: the call must not ask it. No phone, no model."""
from callbridge import orchestrator
from callbridge.config import Config


class NoHandy:
    def load_models(self, **kw):
        raise AssertionError("asked Handy")


def bridge(monkeypatch, loaded, **over):
    monkeypatch.setattr(orchestrator, "make_phone", lambda cfg: object())
    asked = []

    def ensure(cfg, stt_model=None, tts=True, **kw):
        asked.append((stt_model, tts))
        return loaded
    monkeypatch.setattr(orchestrator, "ensure_models_loaded", ensure)
    cfg = Config()
    for k, v in over.items():
        setattr(cfg, k, v)
    b = orchestrator.CallBridge(cfg, brain=None)
    return b, asked


def test_native_engines_load_in_process_without_handy(monkeypatch):
    b, asked = bridge(monkeypatch, True, stt_backend="native", tts_backend="native")
    b.handy = NoHandy()
    assert b.prepare(stt_model="medium") == {"status": "ready"}
    assert asked == [("medium", True)]


def test_native_engines_that_fail_say_error(monkeypatch):
    b, _ = bridge(monkeypatch, False, stt_backend="native", tts_backend="native")
    b.handy = NoHandy()
    assert b.prepare()["status"] == "error"


def test_handy_engines_are_still_asked_to_handy(monkeypatch):
    b, asked = bridge(monkeypatch, True, stt_backend="handy", tts_backend="handy")

    class Handy:
        def load_models(self, stt_model=None, tts=True):
            return {"status": "ready", "from": "handy"}
    b.handy = Handy()
    assert b.prepare() == {"status": "ready", "from": "handy"}
    assert asked == []


class Phone:
    def __init__(self, events):
        self.events = events

    def call(self, number):
        self.events.append("dial")


def outgoing(monkeypatch, tts_ready, loaded=True):
    b, _ = bridge(monkeypatch, loaded, stt_backend="native", tts_backend="native")
    events = []
    b.phone = Phone(events)
    monkeypatch.setattr(b, "_tts_ready", lambda: events.append("tts ready") or tts_ready)
    monkeypatch.setattr(b, "_prewarm_call_models", lambda: events.append("prewarm"))
    monkeypatch.setattr(b, "_wait_for_state", lambda *a, **k: False)
    monkeypatch.setattr(b, "_safe_hangup", lambda: events.append("hangup"))
    return b, events


def test_an_outgoing_call_dials_after_the_voice_engine_is_ready(monkeypatch):
    b, events = outgoing(monkeypatch, True)
    b._drive_outgoing_call("+36300000000", "shan", "it", None, engine="xtts")
    assert events == ["tts ready", "prewarm", "dial", "hangup"]


def test_an_outgoing_call_does_not_dial_while_the_voice_engine_is_not_ready(monkeypatch):
    b, events = outgoing(monkeypatch, False)
    b._drive_outgoing_call("+36300000000", "shan", "it", None, engine="xtts")
    assert events == ["tts ready"]


def test_an_outgoing_call_does_not_dial_when_the_models_do_not_load(monkeypatch):
    b, events = outgoing(monkeypatch, True, loaded=False)
    b._drive_outgoing_call("+36300000000", "shan", "it", None, engine="xtts")
    assert events == []


def router(monkeypatch, *steps):
    """A TTS router whose active engine goes through `steps` (one state per look); the last one stays."""
    from callbridge import engines
    looks = list(steps)

    class Router:
        def stato_motori(self):
            st = looks.pop(0) if len(looks) > 1 else looks[0]
            return {"xtts": {"state": st, "active": True}, "kokoro": {"state": "unloaded", "active": False}}
    monkeypatch.setattr(engines, "_get_tts_engine", lambda cfg: Router())
    monkeypatch.setattr(engines.time, "sleep", lambda s: None)
    return engines, looks


def test_a_voice_engine_already_in_memory_is_not_waited_for(monkeypatch):
    engines, looks = router(monkeypatch, "ready")
    assert engines.wait_tts_ready(Config(tts_backend="native")) is True


def test_a_voice_engine_that_is_loading_is_waited_for(monkeypatch):
    engines, _ = router(monkeypatch, "loading", "loading", "ready")
    assert engines.wait_tts_ready(Config(tts_backend="native")) is True


def test_a_voice_engine_that_fails_to_load_is_not_ready(monkeypatch):
    engines, _ = router(monkeypatch, "loading", "error")
    assert engines.wait_tts_ready(Config(tts_backend="native")) is False
