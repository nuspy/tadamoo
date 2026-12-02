"""The wake phrase (callbridge/wakeword, voice/wake_service.py): the cascade spends nothing in silence and on noise that is not voice, a hit opens
the session the person chose and only one, the owner filter and a running session hold it back, a take is cut from the first voice to the next
pause, and a training saves a network that the listener loads. The two openWakeWord models are replaced by a stand-in that turns loudness into
the features, so no model file is needed."""
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from callbridge.config import Config
from callbridge.wakeword import listener as wl
from callbridge.wakeword import train as wt
from callbridge.wakeword.features import CHUNK, CLIP_SAMPLES, DIM, FRAMES, RATE, Stream
from callbridge.wakeword.head import HIDDEN, Head
from callbridge.wakeword.store import PhraseStore, read_wav, to_wav
from voice import settings_bridge as sb
from voice.wake_service import WakeService


class FakeFeatures:
    """8 mel frames per 80 ms whose value is the loudness of the audio; an embedding is the mean of its window, repeated."""

    def __init__(self):
        self.mel_calls = 0

    def mel(self, pcm):
        self.mel_calls += 1
        pcm = np.asarray(pcm, dtype=np.float32)
        n = max(1, (len(pcm) - 400) // 160 + 1)
        frames = np.array_split(pcm, n)
        return np.array([[float(np.sqrt(np.mean(f ** 2))) / 3000] * 32 for f in frames], np.float32)

    def embed(self, mel):
        starts = range(0, mel.shape[0] - 76 + 1, 8)
        return np.array([[float(mel[i:i + 76].mean())] * DIM for i in starts], np.float32).reshape(-1, DIM)

    def live(self, audio):
        from callbridge.wakeword import features as f
        return f.Features.live(self, audio)

    def tail(self, audio, n=FRAMES):
        return self.live(audio)[-n:]


class LoudHead:
    """Scores the loudness of the last embedding: loud means the phrase."""

    def score(self, window):
        return float(min(1.0, window[-1, 0] * 4))


def tone(seconds, level=0.3, f=220.0):
    t = np.arange(int(seconds * RATE)) / RATE
    return (level * np.sin(2 * np.pi * f * t)).astype(np.float32)


def quiet(seconds, level=0.001, seed=0):
    return (level * np.random.default_rng(seed).standard_normal(int(seconds * RATE))).astype(np.float32)


def run(cascade, audio, start=0.0):
    hits, now = [], start
    for i in range(0, len(audio) - CHUNK + 1, CHUNK):
        now += CHUNK / RATE
        if cascade.feed(audio[i:i + CHUNK], now) is not None:
            hits.append(round(now, 2))
    return hits


class Vad:
    def __init__(self, says=True):
        self.says = says
        self.calls = 0

    def prob(self, window):
        self.calls += 1
        return 0.9 if self.says else 0.1

    def reset(self):
        pass


def test_silence_costs_only_the_level_and_noise_that_is_not_voice_stops_at_the_detector():
    f, vad = FakeFeatures(), Vad(says=False)
    c = wl.Cascade(f, LoudHead(), 0.5, vad=vad)
    assert run(c, quiet(3)) == []
    assert (c.stats["loud"], vad.calls, c.stats["net"], f.mel_calls) == (0, 0, 0, 0)
    assert run(c, tone(2), 3.0) == []                                    # loud, but the detector says it is not voice
    assert vad.calls > 0 and c.stats["net"] == 0 and f.mel_calls == 0


def test_voice_runs_the_network_and_a_hit_fires_once_per_cooldown():
    c = wl.Cascade(FakeFeatures(), LoudHead(), 0.5, vad=Vad(True))
    hits = run(c, np.concatenate([quiet(2), tone(1.5), quiet(0.2, seed=1), tone(0.5), quiet(2, seed=2)]))
    assert len(hits) == 1                                                # the second burst falls inside the cooldown
    assert c.stats["net"] > 0
    later = run(c, np.concatenate([quiet(3, seed=3), tone(1.5)]), 10.0)
    assert len(later) == 1


def test_a_steady_noise_becomes_the_floor():
    c = wl.Cascade(FakeFeatures(), LoudHead(), 0.5, vad=Vad(True))
    run(c, quiet(30, level=0.02, seed=4))
    assert c.floor > 0.01
    before = c.stats["loud"]
    run(c, quiet(2, level=0.02, seed=5), 31.0)
    assert c.stats["loud"] - before < 3


def test_the_threshold_follows_the_sensitivity():
    assert wl.threshold(0.5) == 0.5 and wl.threshold(0.8) == pytest.approx(0.2) and wl.threshold(0.99) == 0.05 and wl.threshold(0.0) == 0.95


class FakeSession:
    def __init__(self, active=False):
        self.active = active
        self.started = []

    def session_state(self):
        return {"active": self.active}

    def start_session(self, mode, avatar=False, brain=""):
        self.started.append((mode, avatar, brain))
        return True, mode


class FakeMic:
    def __init__(self, callback):
        self.callback = callback

    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        pass


def make_listener(action="harness_avatar", owner_only=False, session=None, owner_check=None):
    cfg = Config()
    cfg.wake_action, cfg.wake_owner_only, cfg.wake_sensitivity = action, owner_only, 0.5
    mics = []
    listener = wl.WakeListener(cfg, FakeFeatures(), LoudHead(), session or FakeSession(), vad=Vad(True), owner_check=owner_check,
                               open_mic=lambda cb: mics.append(FakeMic(cb)) or mics[-1])
    return listener, mics


def feed_live(listener, mic, audio):
    for i in range(0, len(audio) - CHUNK + 1, CHUNK):
        mic.callback(audio[i:i + CHUNK])
    deadline = time.time() + 5
    while not listener._q.empty() and time.time() < deadline:
        time.sleep(0.01)
    time.sleep(0.2)


def test_a_hit_opens_the_chosen_form_as_its_hotkey_would():
    session = FakeSession()
    listener, mics = make_listener("harness_avatar", session=session)
    listener.start()
    try:
        feed_live(listener, mics[0], np.concatenate([quiet(2), tone(1.5), quiet(1, seed=1)]))
    finally:
        listener.stop()
    assert session.started == [("half", True, "harness")]
    assert listener.last_hit["result"] == "opened" and listener.status()["hits"] == 1


def test_nothing_is_heard_while_a_session_runs_and_a_stranger_opens_nothing():
    busy = FakeSession(active=True)
    listener, mics = make_listener(session=busy)
    listener.start()
    try:
        feed_live(listener, mics[0], np.concatenate([quiet(2), tone(1.5), quiet(1, seed=1)]))
    finally:
        listener.stop()
    assert busy.started == [] and listener.hits == 0

    session = FakeSession()
    listener, mics = make_listener("direct_voice", owner_only=True, session=session, owner_check=lambda clip: (False, "not_owner"))
    listener.start()
    try:
        feed_live(listener, mics[0], np.concatenate([quiet(2), tone(1.5), quiet(1, seed=1)]))
    finally:
        listener.stop()
    assert session.started == [] and listener.last_hit["result"] == "not_owner"


def test_stream_priming_gives_what_pushing_gives(tmp_path):
    f = FakeFeatures()
    audio = np.concatenate([quiet(1), tone(2), quiet(1, seed=2)])
    a = Stream(f)
    a.prime(audio[:CLIP_SAMPLES])
    pos = CLIP_SAMPLES
    while pos + CHUNK <= len(audio):
        a.push(audio[pos:pos + CHUNK])
        pos += CHUNK
    b = f.tail(audio[pos - (480 + 26 * CHUNK):pos])
    assert a.ready() and np.allclose(a.window(), b)


def test_a_take_is_cut_from_the_first_voice_to_the_next_pause():
    take = WakeService._one_phrase(np.concatenate([quiet(1.5), tone(0.8), quiet(2, seed=1), tone(0.8), quiet(1, seed=2)]))
    assert take is not None and 0.8 <= len(take) / RATE <= 1.3              # the second burst comes after the pause and is left out
    assert WakeService._one_phrase(quiet(9)) is None
    assert WakeService._one_phrase(np.concatenate([quiet(1), tone(0.1), quiet(3, seed=3)])) is None   # too short to be a phrase


def test_takes_round_trip_and_a_phrase_has_its_own_folder(tmp_path):
    a, b = PhraseStore("Hey Shan", tmp_path), PhraseStore("Ciao Shan", tmp_path)
    a.add("pos", tone(1))
    assert a.count() == {"pos": 1, "neg": 0} and b.count() == {"pos": 0, "neg": 0}
    back = read_wav(to_wav(tone(1)))
    assert np.abs(back - tone(1)).max() < 1e-3
    a.clear()
    assert a.count() == {"pos": 0, "neg": 0}


def test_training_saves_a_network_the_listener_loads(tmp_path):
    store = PhraseStore("Hey Prova", tmp_path)
    for i in range(wt.MIN_POSITIVES):
        store.add("pos", np.concatenate([quiet(0.1, seed=i), tone(0.7, 0.3, 200 + i), quiet(0.1, seed=i + 50)]))
    store.add("neg", quiet(6, level=0.003, seed=99))
    with pytest.raises(wt.TrainError):
        wt.train(PhraseStore("Vuota", tmp_path), FakeFeatures())
    with pytest.raises(wt.TrainError):
        wt.train(store, FakeFeatures(), synth=None, generic=True)          # for everyone needs a TTS
    old = wt.VARIANTS
    wt.VARIANTS = 3
    try:
        res = wt.train(store, FakeFeatures())
    finally:
        wt.VARIANTS = old
    assert store.trained() and res.positives > 0 and res.negatives > 0
    head = Head.load(str(store.head_path))
    assert head.w["w1"].shape == (FRAMES * DIM, HIDDEN)
    assert 0.0 <= head.score(np.zeros((FRAMES, DIM), np.float32)) <= 1.0
    assert store.meta()["phrase"] == "Hey Prova"


def test_the_settings_reach_the_config(tmp_path):
    import json
    path = tmp_path / "voice.json"
    path.write_text(json.dumps({"wake": {"action": "direct_avatar", "phrase": " Ciao  Shan ", "owner_only": True, "generic": True, "sensitivity": 0.7}}),
                    encoding="utf-8")
    cfg = Config()
    sb.apply(cfg, sb.load(path))
    assert (cfg.wake_action, cfg.wake_phrase, cfg.wake_owner_only, cfg.wake_generic, cfg.wake_sensitivity) == ("direct_avatar", "Ciao Shan", True, True, 0.7)
    path.write_text(json.dumps({"wake": {"action": "always", "sensitivity": 2}}), encoding="utf-8")
    sb.apply(cfg, sb.load(path))
    assert (cfg.wake_action, cfg.wake_sensitivity) == ("off", 0.5)


class FakeState:
    def __init__(self, tmp_path):
        self.config = Config()
        self.settings = SimpleNamespace(models_dir=str(tmp_path / "models"))
        self.session = FakeSession()


def test_the_service_says_what_is_missing_and_records_takes(tmp_path, monkeypatch):
    from callbridge.wakeword import store as store_mod
    monkeypatch.setattr(store_mod, "base_dir", lambda: tmp_path / "wake")
    svc = WakeService(FakeState(tmp_path), open_mic=lambda cb: FakeMic(cb))
    assert svc.status()["why_not"] == "off"
    svc.state.config.wake_action = "direct_voice"
    assert svc.status()["why_not"] == "no_features"
    out = svc.record("pos", capture=lambda s: np.concatenate([quiet(1), tone(0.8), quiet(s - 1.8, seed=1)]))
    assert out["status"] == "saved" and out["takes"] == {"pos": 1, "neg": 0}
    assert svc.record("pos", capture=lambda s: quiet(s))["status"] == "no_voice"
    assert svc.record("neg", capture=lambda s: quiet(s, 0.01))["takes"] == {"pos": 1, "neg": 1}
    svc.sync()
    assert svc.listener is None                                          # not trained: nothing listens
    assert svc.clear("all")["takes"] == {"pos": 0, "neg": 0}
    with pytest.raises(ValueError):
        svc.record("other")
