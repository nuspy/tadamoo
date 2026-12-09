"""Half duplex: the turn pause counts from the end of speech and waits for a person who starts again; the answer goes to the TTS as a
short first piece (about 3 seconds of speech, cut where the text allows) and then pieces that grow to the longest one synthesized before
the queued audio ends, up to 30 seconds; a piece goes earlier when the queued audio is about to run out."""
import queue
import threading
import time

from callbridge import chunk_policy, text_sanitize as ts
from callbridge.util import coalesce_utterances


def test_the_pause_counts_from_the_end_of_speech():
    q = queue.Queue()
    t = time.monotonic()
    assert coalesce_utterances(q, "che ore sono?", 0.5, endpoint_s=0.3) == "che ore sono?"
    assert 0.15 <= time.monotonic() - t < 0.4          # the STT already waited 0.3 of the 0.5


def test_the_transcription_runs_inside_the_pause():
    q = queue.Queue()
    voice_end = time.monotonic() - 0.4                  # the voice stopped 0.4 s ago: the STT waited and transcribed meanwhile
    t = time.monotonic()
    assert coalesce_utterances(q, "che ore sono?", 0.6, endpoint_s=0.3, voice_at=lambda: voice_end) == "che ore sono?"
    assert 0.1 <= time.monotonic() - t < 0.35          # only the 0.2 s left of the pause


def test_a_transcription_slower_than_the_pause_adds_no_wait():
    q = queue.Queue()
    voice_end = time.monotonic() - 2.0
    t = time.monotonic()
    assert coalesce_utterances(q, "ciao.", 1.5, voice_at=lambda: voice_end) == "ciao."
    assert time.monotonic() - t < 0.1


def test_speech_started_in_the_pause_keeps_the_turn_open_until_its_utterance():
    q, speech = queue.Queue(), queue.Queue()
    speech.put("speech_start")                          # the start of the first utterance: already in `first`

    def person():
        time.sleep(0.1)
        speech.put("speech_start")                      # talks again inside the pause...
        time.sleep(0.8)
        q.put("e domani?")                              # ...and the STT closes that utterance well after the pause

    threading.Thread(target=person, daemon=True).start()
    assert coalesce_utterances(q, "che tempo fa oggi", 0.3, endpoint_s=0.0, speech=speech) == "che tempo fa oggi e domani?"


def test_a_speech_start_the_stt_drops_does_not_hold_the_turn(monkeypatch):
    """A noise starts the VAD, the STT drops it as too quiet (no utterance): once the voice is silent for SPEECH_SETTLE_S the turn goes,
    instead of waiting for an utterance that never comes."""
    from callbridge import util
    monkeypatch.setattr(util, "SPEECH_SETTLE_S", 0.3)
    q, speech = queue.Queue(), queue.Queue()
    noise_at = time.monotonic()

    def noise():
        time.sleep(0.05)
        speech.put("speech_start")                      # a noise right after the sentence; no utterance follows

    threading.Thread(target=noise, daemon=True).start()
    t = time.monotonic()
    assert coalesce_utterances(q, "vado a dormire.", 0.0, speech=speech, voice_at=lambda: noise_at) == "vado a dormire."
    assert time.monotonic() - t < 1.0


def test_without_new_speech_the_turn_closes_after_the_pause():
    q, speech = queue.Queue(), queue.Queue()
    t = time.monotonic()
    assert coalesce_utterances(q, "ciao.", 0.3, speech=speech) == "ciao."
    assert time.monotonic() - t < 0.6


def words(n: int, start: int = 1) -> str:
    """n distinct words without digits (a period after a number is not a sentence end)."""
    return " ".join("parola" + "".join(chr(97 + d) for d in divmod(i, 26)) for i in range(start, start + n))


CPS = 20.0          # characters per second of speech in these tests; words(n) is 9n - 1 characters


def test_the_first_piece_ends_at_the_first_sentence_end_near_its_length():
    text = "Certo. " + words(5) + ". Poi " + words(30, 20) + "."
    cut = ts.first_piece_end(text, 3 * CPS)
    assert text[:cut] == "Certo. " + words(5) + "."               # "Certo." alone is far too short


def test_without_a_sentence_end_the_first_piece_takes_a_comma_or_stops_between_words():
    text = words(7) + ", " + words(20, 15) + " e il resto"
    assert text[:ts.first_piece_end(text, 3 * CPS)] == words(7) + ","
    plain = words(20)
    assert plain[:ts.first_piece_end(plain, 3 * CPS)] == words(10)    # the last word inside one and a half times the length


def test_the_first_piece_waits_while_it_cannot_decide():
    assert ts.first_piece_end(words(8), 3 * CPS) is None
    assert ts.first_piece_end(words(8) + " costa 3.", 3 * CPS) is None   # "3." may be "3.5"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_the_pieces_grow_until_they_reach_the_longest(monkeypatch):
    monkeypatch.setattr(chunk_policy, "caratteri_al_secondo", lambda: CPS)
    f = ts.TtsTextFilter(ramp=(3.0, 30.0), clock=Clock())
    sentence = "Questa è una frase di prova che dura un paio di secondi buoni. "     # 63 characters
    first = f.feed(words(5) + ". ")
    assert first == [words(5)]                                   # the cleaner drops the last period
    out = []
    for _ in range(40):                              # the model writes much faster than the voice speaks
        out += f.feed(sentence)
    sizes = [len(p) for p in out]
    assert sizes[0] < sizes[1]                                   # the second piece is only as long as the short first one allows
    assert all(30 * CPS - 2 <= n < 30 * CPS + len(sentence) for n in sizes[1:])     # then the longest, cut at a sentence end
    assert len(f.flush()) == 1


def test_a_piece_goes_early_when_the_queued_audio_is_about_to_end(monkeypatch):
    monkeypatch.setattr(chunk_policy, "caratteri_al_secondo", lambda: CPS)
    clock = Clock()
    f = ts.TtsTextFilter(ramp=(3.0, 30.0), clock=clock)
    f.feed(words(5) + ". ")                          # about two seconds of audio
    assert f.feed("Una frase completa, ma corta. ") == []
    clock.t += 2.0                                   # the first piece is almost over and the model is slow
    assert f.feed("Ancora.") == ["Una frase completa, ma corta"]


def test_the_short_policy_is_unchanged_without_the_ramp():
    f = ts.TtsTextFilter()
    assert f.feed("Ciao, come stai oggi? Io sto bene, grazie mille davvero.") != [] or f.flush() != []
