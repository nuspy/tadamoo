"""Smart Turn: the turn's audio as the model wants it, the download kept only with the right SHA-256, and the session's rule (the model
or the words) deciding whether a turn waits for the rest, in half and in full duplex."""
import hashlib
import io
import queue
import time

import numpy as np
import pytest

from callbridge import smart_turn
from callbridge.config import Config
from callbridge.streaming import StreamingSession
from callbridge.util import coalesce_utterances

RATE = smart_turn.RATE


def test_the_turn_is_the_last_eight_seconds_with_silence_in_front():
    short = np.ones(RATE, np.float32)
    x = smart_turn.turn_audio(short)
    assert x.size == 8 * RATE and not x[:7 * RATE].any() and x[-RATE:].all()
    long = np.arange(10 * RATE, dtype=np.float32)
    assert np.array_equal(smart_turn.turn_audio(long), long[-8 * RATE:])


class Body(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_the_download_is_kept_only_with_the_expected_sha256(tmp_path, monkeypatch):
    data = b"onnx bytes"
    monkeypatch.setattr(smart_turn, "MODEL_SHA256", hashlib.sha256(data).hexdigest())
    dest = tmp_path / "turn" / smart_turn.MODEL_FILE
    assert smart_turn.download(dest, opener=lambda req: Body(data)) == dest and dest.read_bytes() == data
    other = tmp_path / "other" / smart_turn.MODEL_FILE
    with pytest.raises(ValueError):
        smart_turn.download(other, opener=lambda req: Body(b"tampered"))
    assert not other.exists() and not list(other.parent.iterdir())


def test_without_the_model_there_is_no_probability_and_no_download_when_asked_not_to(monkeypatch):
    monkeypatch.setattr(smart_turn, "find_model", lambda: None)
    started = []
    monkeypatch.setattr(smart_turn.threading, "Thread", lambda *a, **k: started.append(k) or type("T", (), {"start": lambda self: None})())
    assert smart_turn.SmartTurn(fetch=False).probability(np.zeros(RATE, np.float32)) is None and not started


class Model:
    def __init__(self, p):
        self.p, self.heard = p, []

    def probability(self, audio):
        self.heard.append(len(audio))
        return self.p


def session_with(monkeypatch, p):
    s = StreamingSession(Config(), None, None, None, 16000, "if_sara", "it", half_duplex=False)
    model = Model(p)
    monkeypatch.setattr(smart_turn, "shared", lambda: model)
    s._remember_for_turn(np.ones(2 * RATE, np.float32))
    return s, model


def test_the_session_waits_when_smart_turn_hears_an_unfinished_turn(monkeypatch):
    s, model = session_with(monkeypatch, 0.2)
    assert s._turn_unfinished("vorrei sapere una cosa") and model.heard == [2 * RATE]
    s, model = session_with(monkeypatch, 0.9)
    assert not s._turn_unfinished("che ore sono?")


def test_words_left_in_the_middle_wait_whatever_the_model_says(monkeypatch):
    s, model = session_with(monkeypatch, 0.99)
    assert s._turn_unfinished("devo comprare il latte, il pane,") and model.heard == []


def test_the_turn_buffer_keeps_only_the_last_eight_seconds(monkeypatch):
    s, _ = session_with(monkeypatch, 0.9)
    for _ in range(12):
        s._remember_for_turn(np.ones(RATE, np.float32))
    assert 8 * RATE <= s._turn_samples <= 9 * RATE


def test_full_duplex_sends_a_finished_turn_at_once_and_waits_for_an_unfinished_one():
    q = queue.Queue()
    stopped = time.monotonic()
    t = time.monotonic()
    assert coalesce_utterances(q, "che ore sono?", 0.0, pause_max_s=0.4, voice_at=lambda: stopped, unfinished=lambda text: False) == "che ore sono?"
    assert time.monotonic() - t < 0.1
    t = time.monotonic()
    assert coalesce_utterances(q, "vorrei sapere", 0.0, pause_max_s=0.4, voice_at=lambda: stopped, unfinished=lambda text: True) == "vorrei sapere"
    assert 0.25 <= time.monotonic() - t < 0.7
