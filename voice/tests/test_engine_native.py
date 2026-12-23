"""An engine whose compiled program is not there offers no voice to hear, says what is missing, and a synthesis failure names its cause."""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from callbridge.engines import catalog, venv_tts  # noqa: E402
from serve import engine_needs  # noqa: E402


def test_an_engine_without_its_program_offers_no_voice_and_says_what_is_missing(monkeypatch):
    spec = catalog.spec("zonos3")
    monkeypatch.setattr(engine_needs, "built", lambda env, root=None: False)
    monkeypatch.setattr(engine_needs, "missing", lambda env, root=None: ["CMake", "Ninja"])
    assert catalog.voci(SimpleNamespace(), spec) == []
    text = catalog.native_missing(spec)
    assert "not built" in text and "CMake, Ninja" in text
    monkeypatch.setattr(engine_needs, "built", lambda env, root=None: True)
    assert catalog.native_missing(spec) == ""


def test_a_failed_synthesis_names_the_cause_the_helper_wrote():
    engine = venv_tts.VenvTtsEngine.__new__(venv_tts.VenvTtsEngine)
    import collections
    engine._cola = collections.deque(["loading", "RuntimeError: the ZONOS3-Mini server is not installed (x/zonos3-server.exe): run tools/windows/build_zonos3.ps1", "bye"], maxlen=12)
    assert "server is not installed" in engine._causa()
    engine._cola = collections.deque(maxlen=12)
    assert "log" in engine._causa()


def test_the_try_of_a_voice_is_refused_before_the_helper_starts_when_the_program_is_missing():
    import pathlib
    text = (pathlib.Path(__file__).resolve().parents[1] / "speech_routes.py").read_text(encoding="utf-8")
    assert "catalog.native_missing(spec)" in text and '"engine_not_installed"' in text and ", 409" in text


def test_a_try_without_a_voice_uses_a_voice_of_the_engine_asked_for_in_the_language_asked_for():
    import pathlib
    text = (pathlib.Path(__file__).resolve().parents[1] / "speech_routes.py").read_text(encoding="utf-8")
    assert "_default_voice_of(cfg, engine, lang)" in text and "engine != hc._engine_id_valido(cfg.tts_engine)" in text
