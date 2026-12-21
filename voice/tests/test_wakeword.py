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
from voice.wake_service import WakeService, split_phrases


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


def test_the_tail_of_an_answer_heard_back_is_an_echo_and_a_real_question_is_not():
    from callbridge.streaming import StreamingSession
    s = StreamingSession.__new__(StreamingSession)
    s._last_response = "Aaah, Carlo Magno! Il microfono ti aveva trasformato dimmi di Carlo Magno in dinni.diante, e io lì a cercare domini esotici"
    assert s._looks_like_echo("Uノretch u onto Dianthe e io lì a cercare domini esotici.")
    assert not s._looks_like_echo("Raccontami di Carlo Magno e dei suoi figli")
    assert not s._looks_like_echo("che ore sono adesso")


def test_the_two_first_forms_follow_who_answers():
    assert wl.ACTIONS["voice"] == ("", False) and wl.ACTIONS["avatar"] == ("", True)
    assert set(sb.WAKE_ACTIONS) == {"off"} | set(wl.ACTIONS)


def test_the_threshold_follows_the_sensitivity():
    assert wl.threshold(0.5) == 0.5 and wl.threshold(0.8) == pytest.approx(0.2) and wl.threshold(0.99) == 0.05 and wl.threshold(0.0) == 0.95


class FakeSession:
    def __init__(self, active=False):
        self.active = active
        self.started = []

    def session_state(self):
        return {"active": self.active}

    def start_session(self, mode, avatar=False, brain="", opening=None, keep_half=False):
        self.started.append((mode, avatar, brain))
        self.opening, self.keep_half = opening, keep_half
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


def make_listener(action="avatar", owner_only=False, session=None, owner_check=None, transcribe=None):
    cfg = Config()
    cfg.wake_action, cfg.wake_owner_only, cfg.wake_sensitivity = action, owner_only, 0.5
    mics = []
    listener = wl.WakeListener(cfg, FakeFeatures(), LoudHead(), session or FakeSession(), vad=Vad(True), owner_check=owner_check,
                               open_mic=lambda cb: mics.append(FakeMic(cb)) or mics[-1], transcribe=transcribe or (lambda audio: "Hey Shan"))
    return listener, mics


def feed_live(listener, mic, audio):
    for i in range(0, len(audio) - CHUNK + 1, CHUNK):
        while listener._q.qsize() > 20:                  # the microphone's own pace, not faster than the listener reads
            time.sleep(0.005)
        mic.callback(audio[i:i + CHUNK])
    deadline = time.time() + 10
    while not listener._q.empty() and time.time() < deadline:
        time.sleep(0.01)
    time.sleep(0.5)


def test_a_hit_opens_the_chosen_form_with_the_brain_of_who_answers():
    session = FakeSession()
    listener, mics = make_listener("avatar", session=session)
    listener.start()
    try:
        feed_live(listener, mics[0], np.concatenate([quiet(2), tone(1.5), quiet(2.5, seed=1)]))
    finally:
        listener.stop()
    assert session.started == [("half", True, "")] and session.keep_half is False      # full: the canceller may let the person talk over
    assert listener.last_hit["result"] == "opened" and listener.status()["hits"] == 1
    assert session.opening["text"] == "" and session.opening["greet"] in ("Yes?", "Dimmi.") and session.opening["idle_close_s"] == 30.0   # it greets


def test_what_is_said_after_the_phrase_is_the_first_request():
    session, heard = FakeSession(), []

    def transcribe(audio):
        heard.append(len(audio) / RATE)
        return "Shan, what time is it?"
    listener, mics = make_listener("voice", session=session, transcribe=transcribe)
    listener.start()
    try:
        feed_live(listener, mics[0], np.concatenate([quiet(2), tone(1.5), quiet(0.3, seed=1), tone(1.2, 0.2, 330), quiet(3, seed=2)]))
    finally:
        listener.stop()
    assert session.started == [("half", False, "")]
    assert session.opening["text"] == "what time is it?" and session.opening["greet"] in ("Okay, on it.", "Va bene, ci penso io.")
    assert heard and heard[0] >= 1.0


def test_the_session_opens_only_when_the_recognizer_heard_the_phrase():
    for written, opens in (("Hey Shan", True), ("Heishan", True), ("Sean, dimmi", True), ("Scian", True), ("Thank you.", False), ("www.mooji.org", False), ("", False)):
        session = FakeSession()
        listener, mics = make_listener("voice", session=session, transcribe=lambda audio, w=written: w)
        listener.start()
        try:
            feed_live(listener, mics[0], np.concatenate([quiet(2), tone(1.5), quiet(2.5, seed=1)]))
        finally:
            listener.stop()
        assert bool(session.started) is opens, written
        if not opens:
            assert listener.last_hit["result"] == "not_confirmed" and listener.last_hit["heard"] == written


def test_a_hit_the_recognizer_did_not_confirm_opens_when_the_phrase_is_heard_again():
    session = FakeSession()
    listener, mics = make_listener("voice", session=session, transcribe=lambda audio: "www.mooji.org")
    listener.start()
    try:
        feed_live(listener, mics[0], np.concatenate([quiet(2), tone(1.5), quiet(2.5, seed=1)]))
        assert session.started == [] and listener.last_hit["result"] == "not_confirmed"
        time.sleep(wl.COOLDOWN_S)                                  # the cascade counts the cooldown in real time
        feed_live(listener, mics[0], np.concatenate([quiet(1.5, seed=2), tone(1.5), quiet(2.5, seed=3)]))
    finally:
        listener.stop()
    assert session.started == [("half", False, "")] and listener.last_hit["result"] == "opened"


def test_a_recognizer_that_fails_does_not_hold_the_phrase_back():
    def broken(audio):
        raise RuntimeError("stt not loaded")
    session = FakeSession()
    listener, mics = make_listener("voice", session=session, transcribe=broken)
    listener.start()
    try:
        feed_live(listener, mics[0], np.concatenate([quiet(2), tone(1.5), quiet(2.5, seed=1)]))
    finally:
        listener.stop()
    assert session.started == [("half", False, "")]


def test_the_phrase_is_looked_for_by_its_last_word_and_its_mishearings():
    for text in ("Hey Shan", "HeiShan", "hey, sean!", "Shawn", "Chan", "Hasta Shan", "Scian dimmi", "Hey, Sam", "Hei, ciao!", "Ehi"):
        assert wl.heard_phrase(text, "Hey Shan"), text             # the last word or the first, as written or misheard: a short phrase is rarely written whole
    for text in ("Thank you.", "Ciao a tutti", "dimmi cosa vuoi", "www.mooji.org", "parlare ma solo se tu lo vuoi", ""):
        assert not wl.heard_phrase(text, "Hey Shan"), text
    assert wl.heard_phrase("Ciao Gianni", "Ciao Gianni") and wl.heard_phrase("qualunque cosa", "")


def test_nothing_is_heard_while_a_session_runs_and_a_stranger_opens_nothing():
    busy = FakeSession(active=True)
    listener, mics = make_listener(session=busy)
    listener.start()
    try:
        feed_live(listener, mics[0], np.concatenate([quiet(2), tone(1.5), quiet(2.5, seed=1)]))
    finally:
        listener.stop()
    assert busy.started == [] and listener.hits == 0

    session = FakeSession()
    listener, mics = make_listener("voice", owner_only=True, session=session, owner_check=lambda clip: (False, "not_owner"))
    listener.start()
    try:
        feed_live(listener, mics[0], np.concatenate([quiet(2), tone(1.5), quiet(2.5, seed=1)]))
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


def test_a_long_recording_is_cut_into_one_take_per_repetition():
    parts = [quiet(1)]
    for i in range(6):
        parts += [tone(0.8, 0.3, 200 + 10 * i), quiet(0.12, seed=i), tone(0.3, 0.3, 260), quiet(0.9, seed=i + 20)]   # a short pause inside a repetition
    parts += [tone(0.1), quiet(1, seed=40), tone(4.0), quiet(1, seed=41)]                                         # too short, too long
    takes = split_phrases(np.concatenate(parts))
    assert len(takes) == 6 and all(1.1 <= len(t) / RATE <= 1.7 for t in takes)
    assert split_phrases(quiet(9)) == []


def test_repetitions_said_without_pauses_are_cut_at_their_pauses_not_thrown_away():
    parts = [quiet(1)]
    for i in range(8):
        parts += [tone(0.5, 0.3, 200 + 10 * i), quiet(0.1, seed=i)]                       # one run of 4.8 s: more than a take may last
    parts += [quiet(1, seed=60), tone(4.0), quiet(1, seed=61)]                              # a long steady sound has no pause to cut at
    skipped = []
    takes = split_phrases(np.concatenate(parts), None, skipped)
    assert len(takes) >= 4 and all(len(t) / RATE <= 1.3 + 0.3 + 0.1 for t in takes)
    assert len(skipped) == 1 and skipped[0] > 3.5


def test_a_quiet_repetition_is_found_as_well_as_a_loud_one():
    parts = [quiet(1, 0.0005)]
    for i in range(6):
        parts += [tone(0.7, 0.3 if i % 2 else 0.012, 200 + 10 * i), quiet(0.8, 0.0005, seed=i + 5)]
    assert len(split_phrases(np.concatenate(parts))) == 6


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
    assert store.meta()["false_per_min"] is None and res.false_per_min is None            # 6 s of the room: no stretch long enough to keep aside


def test_false_alarms_are_measured_on_the_end_of_each_recording_of_the_room(tmp_path):
    store = PhraseStore("Hey Prova", tmp_path)
    for i in range(wt.MIN_POSITIVES):
        store.add("pos", np.concatenate([quiet(0.1, seed=i), tone(0.7, 0.3, 200 + i), quiet(0.1, seed=i + 50)]))
    room = np.concatenate([quiet(20, level=0.003, seed=99), tone(1.0, 0.3, 300), quiet(2, level=0.003, seed=98)])        # the end holds a loud sound
    store.add("neg", room)
    seen = []
    old_fit, old_vars = wt._fit, wt.VARIANTS
    wt._fit = lambda pos, neg, rng: seen.append(len(neg)) or old_fit(pos, neg, rng)
    wt.VARIANTS = 3
    try:
        res = wt.train(store, FakeFeatures())
    finally:
        wt._fit, wt.VARIANTS = old_fit, old_vars
    assert 0 < res.held_out_s <= len(room) * wt.HOLD_OUT / RATE            # windows of the kept-aside stretch, a little less than the stretch itself
    assert res.false_per_min is not None and res.false_per_min >= 0
    assert len(seen) == 2 and seen[1] > seen[0]                    # trained once to measure, once more with the kept-aside stretch too
    assert store.meta()["false_per_min"] == res.false_per_min


def test_the_settings_reach_the_config(tmp_path):
    import json
    path = tmp_path / "voice.json"
    path.write_text(json.dumps({"wake": {"action": "avatar", "phrase": " Ciao  Shan ", "owner_only": True, "generic": True, "sensitivity": 0.7,
                                         "duplex": "half"}}), encoding="utf-8")
    cfg = Config()
    sb.apply(cfg, sb.load(path))
    assert (cfg.wake_action, cfg.wake_phrase, cfg.wake_owner_only, cfg.wake_generic, cfg.wake_sensitivity, cfg.wake_idle_s) == ("avatar", "Ciao Shan", True, True, 0.7, 30)
    assert cfg.wake_duplex == "half"
    path.write_text(json.dumps({"wake": {"action": "always", "sensitivity": 2, "duplex": "auto"}}), encoding="utf-8")
    sb.apply(cfg, sb.load(path))
    assert (cfg.wake_action, cfg.wake_sensitivity, cfg.wake_duplex) == ("off", 0.5, "full")


class FakeState:
    def __init__(self, tmp_path):
        self.config = Config()
        self.settings = SimpleNamespace(models_dir=str(tmp_path / "models"))
        self.session = FakeSession()


def test_the_voice_is_made_ready_by_asking_the_server_for_what_is_not_loaded(tmp_path, monkeypatch):
    from callbridge import tadamoo_api
    asked, live = [], {"stt": "loaded", "tts": "unloaded"}

    class Api:
        def __init__(self, *a, **k):
            pass

        def post(self, path, body=None):
            asked.append((path, body))
            live[body["only"]] = "loaded"
            return {}
    monkeypatch.setattr(tadamoo_api, "TadamooApi", Api)
    state = FakeState(tmp_path)
    state.functions = SimpleNamespace(_live=lambda name: live[name])
    svc = WakeService(state)
    assert svc.voice_ready(sleep=lambda s: None) is True
    assert asked == [("/api/voice/functions/apply", {"only": "tts", "confirm": True})]
    assert svc.voice_ready(sleep=lambda s: None) is True and len(asked) == 1          # loaded: nothing asked
    live["stt"] = live["tts"] = "unloaded"
    asked.clear()
    assert svc.voice_ready(sleep=lambda s: None) is True
    assert [b["only"] for _, b in asked] == ["stt", "tts"]                          # one at a time
    live["tts"] = "unloaded"
    Api.post = lambda self, path, body=None: asked.append((path, body)) or {}         # the load never comes
    assert svc.voice_ready(wait_s=0.0, sleep=lambda s: None) is False


def test_the_service_says_what_is_missing_and_records_takes(tmp_path, monkeypatch):
    from callbridge.wakeword import store as store_mod
    monkeypatch.setattr(store_mod, "base_dir", lambda: tmp_path / "wake")
    svc = WakeService(FakeState(tmp_path), open_mic=lambda cb: FakeMic(cb))
    assert svc.status()["why_not"] == "off"
    svc.state.config.wake_action = "voice"
    assert svc.status()["why_not"] == "no_features"
    svc._vad = lambda: None

    def recorded(audio):
        streams = []

        def open_stream(cb):
            streams.append(FakeMic(cb))
            return streams[-1]
        return open_stream, streams, audio

    kept = 0
    for kind, audio, want in (("pos", np.concatenate([quiet(1)] + [np.concatenate([tone(0.7), quiet(1, seed=i)]) for i in range(3)]), {"pos": 3, "neg": 0}),
                              ("pos", quiet(5), {"pos": 3, "neg": 0}),
                              ("neg", quiet(130, 0.01), {"pos": 3, "neg": 3})):
        open_stream, streams, audio = recorded(audio)
        assert svc.record_start(kind, open_stream=open_stream)["status"] == "recording"
        with pytest.raises(RuntimeError):
            svc.record_start("neg", open_stream=open_stream)                # one recording at a time
        for i in range(0, len(audio), 1600):
            streams[0].callback(audio[i:i + 1600])
        assert svc.status()["recording"]["kind"] == kind
        out = svc.record_stop()
        assert out["takes"] == want and svc.status()["recording"] is None
        if kind == "pos":
            kept += 1
            assert out["skipped"] == 0 and len(svc.store().recordings()) == kept          # every recording is kept whole, whatever was cut from it
    assert svc.record_stop()["status"] == "nothing"
    svc.sync()
    assert svc.listener is None                                          # not trained: nothing listens
    assert svc.clear("pos")["takes"] == {"pos": 0, "neg": 3} and svc.store().recordings() == []        # the whole recordings go with the takes
    assert svc.clear("all")["takes"] == {"pos": 0, "neg": 0}
    with pytest.raises(ValueError):
        svc.record_start("other")
