"""The end of a call: the brain says goodbye with a marker, the session plays the farewell in full, waits for the other side's goodbye and closes the line (within the
settings' seconds of the end of the farewell in any case); the agent's `final` line does the same; and a call follows the language its other side speaks."""
import queue
import threading
import time

import pytest

from callbridge import call_brain, external_brain, orchestrator
from callbridge.call_brain import END_MARK, CallerBrain, EndMarker, note_for, Caller
from callbridge.call_service import GuardedBrain
from callbridge.config import Config
from callbridge.orchestrator import CallSession


# ---- the marker -------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("chunks,text,found", [
    (["Grazie, arrivederci. [[end-call]]"], "Grazie, arrivederci. ", True),
    (["Grazie, arrivederci. [[end", "-call]]"], "Grazie, arrivederci. ", True),
    (["Ciao [", "[", "end-", "call]", "]"], "Ciao ", True),
    (["Grazie [[END-CALL]]"], "Grazie ", True),
    (["Un testo [[senza]] marcatore"], "Un testo [[senza]] marcatore", False),
    (["Quasi alla fine [[end-ca"], "Quasi alla fine [[end-ca", False)])
def test_the_marker_is_taken_out_wherever_the_chunks_cut_it(chunks, text, found):
    marker, out = EndMarker(), []
    for chunk in chunks:
        out.append(marker.feed(chunk))
    out.append(marker.flush())
    assert "".join(out) == text and marker.found is found


class Direct:
    mode = "direct"

    def __init__(self, pieces):
        self.pieces = pieces

    def respond_stream(self, text, source="mic", context_note="", reply_language="", knowledge=None):
        yield from self.pieces


class Harness:
    mode = "harness"

    def __init__(self, pieces):
        self.pieces = pieces

    def respond_stream(self, text, source="mic", full=False, state=""):
        yield from self.pieces


@pytest.mark.parametrize("inner_cls", [Direct, Harness])
def test_the_brain_ending_the_call_is_told_to_the_session_after_its_last_words(inner_cls):
    brain = CallerBrain(inner_cls(["Va bene, ", "grazie e arrivederci. [[end-", "call]]"]), "note")
    out = list(brain.respond_stream("x", "remote"))
    assert out[-1] == {"end_call": True} and "".join(p for p in out if isinstance(p, str)) == "Va bene, grazie e arrivederci. "


def test_a_reply_without_the_marker_does_not_end_the_call():
    out = list(CallerBrain(Direct(["Un momento."]), "note").respond_stream("x", "remote"))
    assert out == ["Un momento."]


def test_every_call_is_told_how_to_end_it():
    assert END_MARK in note_for(Caller("+1")) and "goodbye" in note_for(Caller("+1", True, True, "Andrea"), tools=True)


# ---- the agent's farewell ---------------------------------------------------------------------------------------------------------------

def test_the_agents_final_line_is_said_and_then_the_session_is_told_to_end():
    session = external_brain.ExternalCallSession("+36301234567", "Hello, I am an AI.")
    brain = external_brain.ExternalBrain(session, reply_wait_s=0.2)
    brain.greeting_pending = False
    session.say_q.put(("Thank you, goodbye.", True))
    assert list(brain.respond_stream("ok", "remote")) == ["Thank you, goodbye.", {"end_call": True}]
    assert session.events[-1] == {"speaker": "assistant", "text": "Thank you, goodbye."}
    session.say_q.put("one more thing")
    assert list(brain.respond_stream("yes", "remote")) == ["one more thing"]


class Policy:
    def monotonic(self):
        return 100.0


class Record:
    _policy, id, direction, origin, number, started, turns, hangup_requested = Policy(), "c", "outgoing", "agent", "+1", 100.0, 0, False

    def end(self, outcome=""):
        return True

    def elapsed(self):
        return 1.0


def test_a_message_to_the_session_passes_through_the_calls_brain_and_is_not_in_the_transcript():
    guard = GuardedBrain(Direct(["Arrivederci.", {"end_call": True}]), Record())
    assert list(guard.respond_stream("ciao", "remote")) == ["Arrivederci.", {"end_call": True}]
    assert [t["text"] for t in guard.transcript.turns] == ["ciao", "Arrivederci."]


# ---- the session -------------------------------------------------------------------------------------------------------------------------

class Phone:
    def __init__(self):
        self.hangups = 0

    def status(self):
        return {"state": "OFFHOOK"}

    def hangup(self):
        self.hangups += 1
        return {"status": "ok"}


class Stt:
    def __init__(self):
        self.utterances = queue.Queue()
        self.infos = queue.Queue()

    def take_language_info(self):
        try:
            return self.infos.get_nowait()
        except queue.Empty:
            return None

    def set_language(self, lang):
        pass

    def say(self, text, language=None):
        if language:
            self.infos.put({"language": language, "prob": 0.95, "duration_s": 3.0})
        self.utterances.put(text)


class Tts:
    def __init__(self):
        self.configured, self.sent = [], []
        self.audio = queue.Queue()
        self.generation = 0

    def configure(self, voice="", lang="", speed=1.0, engine=""):
        self.configured.append((voice, lang, engine))

    def send_text(self, text):
        self.sent.append(text)

    def flush(self):
        pass

    def bump_generation(self):
        self.generation += 1


class Brain:
    def __init__(self, reply):
        self.reply, self.asked = reply, []

    def respond_stream(self, text, source="remote", **kw):
        self.asked.append(text)
        yield from self.reply

    def set_reply_language(self, name, code=""):
        pass


def session_with(reply, closing_s=1):
    cfg = Config()
    cfg.call_closing_s = closing_s
    phone = Phone()
    s = CallSession(cfg, Brain(reply), None, None, 8000, "if_sara", "it", phone)
    s.utterance_source = "remote"
    return s, phone


def run_loop(s, stt, tts, wait):
    thread = threading.Thread(target=s._brain, args=(stt, tts), daemon=True)
    thread.start()
    end = time.time() + 6
    while time.time() < end and not wait():
        time.sleep(0.02)
    s._stop.set()
    thread.join(2)


def test_after_the_farewell_the_other_sides_goodbye_closes_the_line_and_is_not_answered(monkeypatch):
    monkeypatch.setattr(orchestrator, "GOODBYE_GRACE_S", 0.05)
    s, phone = session_with(["Grazie, arrivederci.", {"end_call": True}], closing_s=30)
    stt, tts = Stt(), Tts()
    stt.say("Grazie a lei", None)
    thread = threading.Thread(target=s._brain, args=(stt, tts), daemon=True)
    thread.start()
    end = time.time() + 6
    while time.time() < end and s._closing is None:
        time.sleep(0.02)
    assert s._closing is not None                                             # the farewell was played in full: now it waits
    assert phone.hangups == 0
    stt.say("Arrivederci", None)
    while time.time() < end and phone.hangups == 0:
        time.sleep(0.02)
    thread.join(2)
    assert phone.hangups == 1 and s.brain.asked == ["Grazie a lei"]           # their goodbye was not answered
    assert s._stop.is_set()


def test_a_goodbye_that_gets_no_answer_closes_the_line_after_the_seconds_of_the_settings():
    s, phone = session_with(["Arrivederci.", {"end_call": True}], closing_s=1)
    stt, tts = Stt(), Tts()
    stt.say("Va bene", None)
    t0 = time.time()
    run_loop(s, stt, tts, lambda: phone.hangups)
    assert phone.hangups == 1 and 0.9 <= time.time() - t0 < 4.0


def test_a_reply_without_the_end_does_not_close_anything():
    s, phone = session_with(["Certo, dimmi pure."])
    stt, tts = Stt(), Tts()
    stt.say("Una domanda", None)
    run_loop(s, stt, tts, lambda: s.brain.asked)
    time.sleep(0.2)
    assert s._closing is None and phone.hangups == 0


class Router:
    attivo = "kokoro"

    def __init__(self):
        self.changes = []

    def attiva(self, *a, **k):
        self.changes.append("attiva")

    def motore_di_voce(self, voice):
        return "kokoro"

    def parla_lingua(self, engine, lang):
        return True

    def engine_available(self, engine):
        return True

    def is_piper(self, voice):
        return False

    def piper_voices(self):
        return []


LONG = "this is a sentence with enough words in it"


def spoken_language(cls):
    """Runs one utterance the recognizer heard as French through a session of `cls` that listens to someone else; the voice configured for the synthesis, if any."""
    cfg = Config()
    cfg.language_enabled = ["it", "en", "fr"]
    s = cls(cfg, Brain(["Va bene."]), None, None, 8000, "if_sara", "it", Phone()) if cls is CallSession else cls(cfg, Brain(["Va bene."]), None, None, 8000, "if_sara", "it")
    s.utterance_source = "remote"
    if s._lang_session is not None:
        s._lang_session._router_fn = lambda: Router()
    stt, tts = Stt(), Tts()
    stt.say(LONG, "fr")
    run_loop(s, stt, tts, lambda: s.brain.asked)
    time.sleep(0.1)
    return s.language, tts.configured


def test_a_call_follows_the_language_the_other_side_speaks_where_a_session_that_listens_to_others_does_not():
    from callbridge.streaming import StreamingSession
    assert spoken_language(CallSession)[0] == "fr"
    assert spoken_language(StreamingSession)[0] == "it"
