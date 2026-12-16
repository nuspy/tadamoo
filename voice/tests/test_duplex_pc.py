"""Full duplex on the PC: words said over the voice are judged as on the phone (rules, then the technical session for the grey zone), words
heard while the brain is still writing are dropped, answered or joined to the request, a stopped answer is offered again, and a session asked
as half duplex runs full duplex when the echo canceller is there. Stand-in STT, TTS, brain and judge; no audio, no model."""
import json
import queue
import threading
import time

import numpy as np
from test_brains_switch import make_brain
from test_language_streaming import Stt, Tts

from callbridge import engines, ptt
from callbridge.config import Config
from callbridge.streaming import StreamingSession

ANSWER = "Domani il tempo sara sereno al mattino e nuvoloso nel pomeriggio con qualche pioggia verso sera e venti deboli"


class Brain:
    mode = "direct"

    def __init__(self):
        self.asked = []

    def respond_stream(self, text, source="mic", context_note="", **kw):
        self.asked.append((text, context_note))
        yield "Va bene. "


class Judge:
    def __init__(self, action, relation="related", urgency="normal"):
        self.verdict = {"relation": relation, "urgency": urgency, "action": action}
        self.calls = 0

    def __call__(self, system, user, timeout_s):
        self.calls += 1
        return json.dumps(self.verdict)


def session(judge=None, brain=None):
    s = StreamingSession(Config(), brain or Brain(), None, None, 16000, "if_sara", "it", half_duplex=False)
    s._im._judge = judge
    return s


def speaking(s, text=ANSWER, seconds=30.0):
    """The voice is in the middle of an answer."""
    s._im.begin_answer("che tempo fa domani")
    s._im.add_sentence(text)
    s._im.add_segment(text, seconds)
    s._tts_active.set()


def drive(s, stt, tts, *said, until):
    thread = threading.Thread(target=s._brain, args=(stt, tts), daemon=True)
    thread.start()
    for text in said:
        stt.utterances.put(text)
    end = time.time() + 5
    while time.time() < end and not until():
        time.sleep(0.01)
    s._stop.set()
    thread.join(2)


def test_words_the_judge_calls_noise_are_ignored_and_the_voice_goes_back_up():
    judge = Judge("ignore", relation="new", urgency="low")
    s, stt, tts = session(judge), Stt(), Tts()
    speaking(s)
    s._duck.abbassa()
    drive(s, stt, tts, "parlavo con mio fratello di una cosa", until=lambda: judge.calls)
    time.sleep(0.1)
    assert judge.calls == 1 and s.brain.asked == [] and not s._duck.abbassato and tts.generation == 0


class LiveVoice:
    """A stand-in recognizer whose VAD still hears the person right now."""

    @property
    def voice_at(self):
        return time.monotonic()


def test_while_the_person_still_speaks_an_ignored_mangled_take_does_not_raise_the_voice():
    # the echo canceller leaves the person's words noisy and the recognizer garbles a first take; judged "ignore", it must not pop the
    # voice back up while they are still speaking, or the voice ducks and then carries on
    judge = Judge("ignore", relation="new", urgency="low")
    s, stt, tts = session(judge), Stt(), Tts()
    s._stt_client = LiveVoice()
    speaking(s)
    s._duck.abbassa()
    drive(s, stt, tts, "e av offen", until=lambda: judge.calls)
    time.sleep(0.1)
    assert judge.calls == 1 and s._duck.abbassato and tts.generation == 0    # still down, waiting for a clean take


def test_a_new_request_that_cannot_wait_stops_the_voice_is_answered_and_the_rest_is_kept():
    s, stt, tts = session(Judge("stop_and_answer_now", relation="new", urgency="high")), Stt(), Tts()
    speaking(s)
    drive(s, stt, tts, "chiama subito il medico per favore", until=lambda: s.brain.asked)
    assert s.brain.asked[0][0] == "chiama subito il medico per favore" and "interrupted" not in s.brain.asked[0][1]
    assert tts.generation == 1                                            # the answer being spoken was cut
    assert s._im.has_parked()                                              # its unspoken part waits for the offer


def test_a_related_correction_stops_the_voice_and_the_brain_integrates_it():
    s, stt, tts = session(Judge("stop_and_integrate")), Stt(), Tts()
    speaking(s)
    drive(s, stt, tts, "intendevo dopodomani non domani", until=lambda: s.brain.asked)
    text, note = s.brain.asked[0]
    assert text == "intendevo dopodomani non domani"
    assert "The person interrupted with: intendevo dopodomani non domani" in note and "You were saying:" in note
    assert tts.generation == 1 and not s._im.has_parked()


def test_the_agent_does_not_integrate_it_answers_at_once():
    brain = Brain()
    brain.mode = "harness"
    s, stt, tts = session(Judge("stop_and_integrate"), brain), Stt(), Tts()
    speaking(s)
    drive(s, stt, tts, "intendevo dopodomani non domani", until=lambda: brain.asked)
    assert brain.asked[0] == ("intendevo dopodomani non domani", "") and tts.generation == 1


def test_something_that_can_wait_is_answered_once_the_voice_has_finished():
    s, stt, tts = session(Judge("finish_then_answer", relation="new", urgency="low")), Stt(), Tts()
    speaking(s)
    threading.Timer(0.4, s._tts_active.clear).start()                     # the voice ends a moment later
    t0 = time.monotonic()
    drive(s, stt, tts, "poi ricordami di comprare il pane", until=lambda: s.brain.asked)
    assert s.brain.asked[0][0] == "poi ricordami di comprare il pane"
    assert time.monotonic() - t0 >= 0.4 and tts.generation == 0           # not cut: it waited


class Judges:
    """One verdict per call, in order: the first words over the voice, then the next."""

    def __init__(self, *verdicts):
        self.verdicts = [{"relation": r, "urgency": u, "action": a} for a, r, u in verdicts]
        self.calls = 0

    def __call__(self, system, user, timeout_s):
        v = self.verdicts[min(self.calls, len(self.verdicts) - 1)]
        self.calls += 1
        return json.dumps(v)


def test_while_the_voice_finishes_an_urgent_request_still_stops_it():
    judge = Judges(("finish_then_answer", "new", "normal"), ("stop_and_answer_now", "new", "high"))
    s, stt, tts = session(judge), Stt(), Tts()
    speaking(s, seconds=300.0)                                            # a long answer: it would never end by itself here
    threading.Thread(target=lambda: (time.sleep(0.3), stt.utterances.put("fermati subito che è urgente davvero")), daemon=True).start()
    drive(s, stt, tts, "ma è vera questa cosa che dici", until=lambda: s.brain.asked)
    assert judge.calls == 2 and tts.generation == 1                      # the second words were judged and cut the voice
    assert s.brain.asked[0][0] == "ma è vera questa cosa che dici fermati subito che è urgente davvero"


def test_while_the_voice_finishes_a_request_that_can_wait_joins_the_one_waiting():
    judge = Judges(("finish_then_answer", "new", "normal"), ("finish_then_answer", "new", "low"))
    s, stt, tts = session(judge), Stt(), Tts()
    speaking(s)
    threading.Thread(target=lambda: (time.sleep(0.2), stt.utterances.put("e poi ricordami il pane domattina")), daemon=True).start()
    threading.Timer(0.6, s._tts_active.clear).start()
    drive(s, stt, tts, "ma è vera questa cosa che dici", until=lambda: s.brain.asked)
    assert judge.calls == 2 and tts.generation == 0 and len(s.brain.asked) == 1
    assert s.brain.asked[0][0] == "ma è vera questa cosa che dici e poi ricordami il pane domattina"


def test_a_stop_word_stops_at_once_without_asking_the_judge():
    judge = Judge("ignore")
    s, stt, tts = session(judge), Stt(), Tts()
    speaking(s)
    drive(s, stt, tts, "basta così grazie", until=lambda: s.brain.asked)
    assert judge.calls == 0 and tts.generation == 1


def test_without_a_technical_session_the_grey_zone_waits_for_the_voice_to_finish():
    s, stt, tts = session(None), Stt(), Tts()
    speaking(s)
    threading.Timer(0.3, s._tts_active.clear).start()
    drive(s, stt, tts, "poi ricordami di comprare il pane", until=lambda: s.brain.asked)
    assert tts.generation == 0 and s.brain.asked[0][0] == "poi ricordami di comprare il pane"


def test_words_heard_while_the_brain_writes():
    s, stt = session(), Stt()
    stt.utterances.put("sì sì")
    assert s._words_while_writing("che tempo fa domani", stt) is False and not s._next_turns      # a nod: the answer goes on
    stt.utterances.put("basta così")
    assert s._words_while_writing("che tempo fa domani", stt) is True
    assert s._next_turns.popleft() == ("basta così", "")                                         # a stop: answered alone
    stt.utterances.put("e anche a Milano per favore")
    assert s._words_while_writing("che tempo fa domani", stt) is True
    assert s._next_turns.popleft() == ("che tempo fa domani e anche a Milano per favore", "")     # going on: asked together


def test_the_stopped_answer_is_offered_after_a_quiet_and_goes_on_when_accepted():
    now = [100.0]
    s, stt, tts = session(), Stt(), Tts()
    s._im._clock = lambda: now[0]
    s._im.park("e venti deboli da nord")
    s._maybe_offer(tts, stt)                                           # the quiet starts
    assert tts.sent == []
    now[0] += 3.0
    s._maybe_offer(tts, stt)
    assert tts.sent == ["Vuoi che continui con quello che stavo dicendo?"] and s._im.offer_open()
    drive(s, stt, tts, "sì continua", until=lambda: "e venti deboli da nord" in tts.sent)
    assert tts.sent[-1] == "e venti deboli da nord" and s.brain.asked == []


def test_declining_the_offer_drops_the_rest():
    now = [100.0]
    s, stt, tts = session(), Stt(), Tts()
    s._im._clock = lambda: now[0]
    s._im.park("e venti deboli da nord")
    s._maybe_offer(tts, stt)
    now[0] += 3.0
    s._maybe_offer(tts, stt)
    drive(s, stt, tts, "no lascia stare", "che ore sono adesso", until=lambda: s.brain.asked)
    assert not s._im.has_parked() and s.brain.asked[0][0] == "che ore sono adesso"


def test_an_answer_still_being_written_keeps_the_wake_session_open():
    release = threading.Event()

    class SlowBrain(Brain):
        mode = "harness"

        def respond_stream(self, text, source="mic", context_note="", **kw):
            self.asked.append((text, context_note))
            release.wait(5)                                              # the agent works with its tools, nothing written yet
            yield "Sono circa ottocento chilometri. "

    s, stt, tts = session(brain=SlowBrain()), Stt(), Tts()
    closed = []
    m = object.__new__(ptt.PushToTalkManager)
    m._lock, m._session = threading.Lock(), s
    m._stop_session_locked = lambda: closed.append(time.monotonic())
    brain = threading.Thread(target=s._brain, args=(stt, tts), daemon=True)
    brain.start()
    stt.utterances.put("quanto dista Milano")
    end = time.time() + 2
    while time.time() < end and not s.brain.asked:
        time.sleep(0.01)
    idle = threading.Thread(target=m._close_when_idle, args=(s, s.brain, 0.3, 0.05), daemon=True)
    idle.start()
    time.sleep(0.8)
    assert s.phase == "reasoning" and closed == []                     # longer than the idle time, still waiting for the brain
    release.set()
    idle.join(3)
    assert closed and tts.sent == ["Sono circa ottocento chilometri"]  # answered, then closed after the idle time
    s._stop.set()
    brain.join(2)


class Mic:
    """Blocks after the canceller at `clean` level, with the microphone before it at `mic` and the speakers at `out`."""

    def __init__(self, s, clean, mic, out, blocks=3):
        self.s, self.clean, self.mic_rms, self.out_level, self.left = s, clean, mic, out, blocks

    def read(self):
        self.left -= 1
        if self.left <= 0:
            self.s._stop.set()
        return np.full(1600, self.clean, dtype=np.float32)


class Sent:
    def __init__(self):
        self.blocks = 0

    def send_audio(self, chunk):
        self.blocks += 1


def test_the_echo_left_by_the_canceller_does_not_lower_the_voice():
    s, stt = session(), Sent()
    s._tts_active.set()
    s._downlink(Mic(s, clean=0.03, mic=0.03, out=0.1), stt)              # the voice's own echo: about a third of the speakers
    assert not s._duck.abbassato and stt.blocks == 3                     # still heard by the transcription


def test_the_person_speaking_over_the_voice_lowers_it():
    s, stt = session(), Sent()
    s._tts_active.set()
    s._downlink(Mic(s, clean=0.05, mic=0.09, out=0.1), stt)
    assert s._duck.abbassato and stt.blocks == 3


def _started(monkeypatch, aec, duplex_with_aec=True, keep_half=False):
    monkeypatch.setattr(engines, "in_sospensione", lambda: False)
    monkeypatch.setattr(ptt, "ensure_models_loaded", lambda cfg: True)
    monkeypatch.setattr(ptt, "negotiate_sample_rate", lambda i, o, rate: rate)
    monkeypatch.setattr(ptt, "aec_ready", lambda: aec)
    made = {}

    class FakeSession:
        half_if_no_aec = False

        def __init__(self, cfg, brain, in_idx, out_idx, rate, voice, lang, half_duplex=True, voice_engine=""):
            made["half"] = half_duplex
            made["session"] = self

        def run(self):
            pass

    monkeypatch.setattr(ptt, "PushToTalkSession", FakeSession)
    cfg = Config()
    cfg.duplex_with_aec = duplex_with_aec
    m = ptt.PushToTalkManager(cfg, make_brain(cfg))
    m._run_session = lambda session: None                                   # the session is not run: its mode stays to be read
    assert m._start_session_reserved("direct", True, mode="half", keep_half=keep_half)
    return made, m


def test_with_the_echo_canceller_a_half_duplex_session_runs_full_duplex_and_falls_back_by_itself(monkeypatch):
    made, m = _started(monkeypatch, aec=True)
    assert made["half"] is False and m._mode == "full" and made["session"].half_if_no_aec is True


def test_without_the_echo_canceller_or_with_the_setting_off_the_session_stays_half_duplex(monkeypatch):
    for aec, setting in ((False, True), (True, False)):
        made, m = _started(monkeypatch, aec=aec, duplex_with_aec=setting)
        assert made["half"] is True and m._mode == "half" and made["session"].half_if_no_aec is False


def test_the_wake_phrase_set_to_half_duplex_stays_half_duplex_with_the_canceller(monkeypatch):
    made, m = _started(monkeypatch, aec=True, keep_half=True)
    assert made["half"] is True and m._mode == "half" and made["session"].half_if_no_aec is False


def test_the_session_goes_back_to_half_duplex_when_the_canceller_does_not_start(monkeypatch):
    from callbridge import echo
    s = session()
    s.half_if_no_aec = True
    monkeypatch.setattr(echo, "shared", lambda *a, **k: None)
    opened = {}

    class Audio:
        def __init__(self, *a, aec=None, **k):
            opened["aec"] = aec

        def __enter__(self):
            s._stop.set()
            return self

        def __exit__(self, *a):
            return False

    class Client:
        def __init__(self, *a, **k):
            pass

        def __getattr__(self, name):
            return lambda *a, **k: None

    import callbridge.streaming as streaming
    monkeypatch.setattr(streaming, "HfpAudioIO", Audio)
    monkeypatch.setattr(engines, "make_stt_client", lambda *a, **k: Client())
    monkeypatch.setattr(engines, "make_tts_client", lambda *a, **k: Client())
    monkeypatch.setattr(streaming, "configure_tts", lambda *a, **k: None)
    s.run()
    assert s.half_duplex is True and opened["aec"] is None


class Clock:
    def __init__(self):
        self.t = 5000.0

    def monotonic(self):
        return self.t


class VadStt:
    """A recognizer with a VAD: voice_at is when it last heard the person's voice."""

    def __init__(self):
        self.voice_at = 0.0


class Speakers:
    def __init__(self):
        self.paused = False

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False


def _follow(monkeypatch):
    from callbridge import streaming
    clock = Clock()
    monkeypatch.setattr(streaming, "time", type("T", (), {"monotonic": staticmethod(clock.monotonic), "sleep": staticmethod(time.sleep)}))
    s, stt, out = session(), VadStt(), Speakers()
    s._tts_active.set()
    return s, stt, out, clock


def test_the_voice_ducks_then_pauses_as_the_person_keeps_talking_by_the_vad(monkeypatch):
    s, stt, out, clock = _follow(monkeypatch)
    s.cfg.interrupt_min_voice_s = 0.5                        # a pause is asked for: the default is to duck only
    for step in range(7):                                    # 0.6 s of voice heard by the VAD, every 0.1 s
        stt.voice_at = clock.t
        s._follow_voice(out, stt)
        if step == 1:
            assert not s._duck.abbassato                     # 0.1 s: a click or a breath does not duck it
        if step == 3:
            assert s._duck.abbassato and not out.paused      # 0.3 s: ducked
        clock.t += 0.1
    assert s._duck.abbassato and out.paused                  # 0.6 s: paused, waiting for what was said


def test_a_short_noise_ducks_nothing_and_a_pause_comes_back_when_nobody_speaks(monkeypatch):
    s, stt, out, clock = _follow(monkeypatch)
    s.cfg.interrupt_min_voice_s = 0.5
    stt.voice_at = clock.t
    s._follow_voice(out, stt)
    clock.t += 1.0                                           # one VAD window, then silence
    stt.voice_at = clock.t
    s._follow_voice(out, stt)
    assert not s._duck.abbassato and not out.paused          # two separate windows are not a run of voice
    for _ in range(8):
        stt.voice_at = clock.t
        s._follow_voice(out, stt)
        clock.t += 0.1
    assert out.paused
    clock.t += 2.1                                           # nobody speaks for longer than duck_release_s, and nothing was said
    s._follow_voice(out, stt)
    assert not out.paused and not s._duck.abbassato


def test_by_default_the_voice_only_ducks_and_goes_on_while_the_person_talks(monkeypatch):
    s, stt, out, clock = _follow(monkeypatch)
    assert s.cfg.interrupt_min_voice_s == 0                  # the default: no pause
    for _ in range(40):                                      # four seconds of voice heard by the VAD
        stt.voice_at = clock.t
        s._follow_voice(out, stt)
        clock.t += 0.1
    assert s._duck.abbassato and not out.paused              # ducked all along, never paused: it goes on while the words are judged
    clock.t += 2.1                                           # nobody speaks and nothing was said: the voice comes back up
    s._follow_voice(out, stt)
    assert not s._duck.abbassato and not out.paused


def test_with_the_vad_the_microphone_always_reaches_the_transcription(monkeypatch):
    s, stt = session(), Sent()
    stt.voice_at = 0.0
    s._tts_active.set()
    s._downlink(Mic(s, clean=0.001, mic=0.001, out=0.1), stt)   # far below the old energy gate
    assert stt.blocks == 3 and not s._duck.abbassato


def test_the_ducking_acts_on_the_next_device_block_not_after_the_queue():
    from callbridge.audio_hfp import HfpAudioIO
    from callbridge.duplex_engine import DUCK_G, Ducking
    duck = Ducking()
    io = HfpAudioIO(0, 1, 16000, 100, gain=duck)
    io.write(np.full(16000, 0.5, np.float32))                # one second queued
    out = np.zeros((1600, 1), np.float32)
    io._cb_out(out, 1600, None, None)
    assert np.allclose(out[:, 0], 0.5)
    duck.abbassa()
    for _ in range(3):                                       # the ramp, then the lowered level
        io._cb_out(out, 1600, None, None)
    assert np.allclose(out[:, 0], 0.5 * DUCK_G, atol=1e-3)


def test_paused_speakers_play_silence_and_keep_what_is_queued():
    from callbridge.audio_hfp import HfpAudioIO
    io = HfpAudioIO(0, 1, 16000, 100)
    io.write(np.full(3200, 0.5, np.float32))
    io.pause()
    out = np.ones((1600, 1), np.float32)
    io._cb_out(out, 1600, None, None)
    assert not out.any() and abs(io.pending_s() - 0.2) < 1e-6
    io.resume()
    io._cb_out(out, 1600, None, None)
    assert np.allclose(out[:, 0], 0.5) and abs(io.pending_s() - 0.1) < 1e-6


def test_the_page_settings_reach_the_session(tmp_path):
    """voice.json interruptions (Settings > Voice/Avatar, Speaking over the avatar) become the session's timings and its ducking level."""
    from voice import settings_bridge as sb
    path = tmp_path / "voice.json"
    path.write_text(json.dumps({"interruptions": {"duck_level": 0.4, "duck_min_voice_s": 0.3, "interrupt_min_voice_s": 0.9,
                                                  "duck_release_s": 4, "smart_turn": False}}), encoding="utf-8")
    cfg = Config()
    sb.apply(cfg, sb.load(path))
    assert (cfg.duck_min_voice_s, cfg.interrupt_min_voice_s, cfg.duck_release_s, cfg.smart_turn_enabled) == (0.3, 0.9, 4.0, False)
    s = StreamingSession(cfg, make_brain(cfg), None, None, 16000, "if_sara", "it", half_duplex=False)
    assert s._duck.level == 0.4


class Room:
    """Speakers that just played `out`, a raw microphone at `mic`."""

    def __init__(self, out, mic):
        self.out, self.mic_rms, self.paused = out, mic, False

    def recent_out(self):
        return self.out

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False


def test_the_avatars_own_echo_is_told_from_the_person_by_the_raw_microphone():
    s = session()
    for _ in range(30):                                      # the avatar alone: the room sends back about 1% of the speakers
        s._learn_echo(Room(out=0.08, mic=0.0008))
    assert s._only_echo(Room(out=0.08, mic=0.0012))          # within the margin: it can be the echo
    assert not s._only_echo(Room(out=0.08, mic=0.01))        # well above it: the person speaks
    assert not s._only_echo(Room(out=0.0, mic=0.0012))       # the speakers were quiet: nothing to come back


def test_the_microphones_own_noise_is_learnt_while_everything_is_quiet():
    s = session()
    assert s._noise_floor() == 0.0003                        # until learnt
    for _ in range(30):
        s._learn_echo(Room(out=0.0, mic=0.002))
    assert abs(s._noise_floor() - 0.004) < 1e-9              # twice the noise, about 6 dB above it
