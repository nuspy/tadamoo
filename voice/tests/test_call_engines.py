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
