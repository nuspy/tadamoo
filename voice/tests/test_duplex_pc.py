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
    from callbridge import aec_client
    s = session()
    s.half_if_no_aec = True
    monkeypatch.setattr(aec_client, "condiviso", lambda ritardo_ms=60: None)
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
