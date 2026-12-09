"""Half duplex: the turn pause counts from the end of speech and waits for a person who starts again; the answer goes to the TTS as a
short first piece (to the first sentence end after 10 words, at most 20 words) and then pieces of about 30 seconds, sent earlier when the
audio already queued is about to run out."""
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


def test_without_new_speech_the_turn_closes_after_the_pause():
    q, speech = queue.Queue(), queue.Queue()
    t = time.monotonic()
    assert coalesce_utterances(q, "ciao.", 0.3, speech=speech) == "ciao."
    assert time.monotonic() - t < 0.6


def words(n: int, start: int = 1) -> str:
    """n distinct words without digits (a period after a number is not a sentence end)."""
    return " ".join("parola" + "".join(chr(97 + d) for d in divmod(i, 26)) for i in range(start, start + n))


def test_the_first_piece_ends_at_the_first_period_after_ten_words():
    text = "Certo. " + words(11) + ". Poi " + words(30, 20) + "."
    cut = ts.first_piece_end(text)
    assert text[:cut] == "Certo. " + words(11) + "."              # "Certo." alone is under ten words


def test_the_first_piece_never_passes_twenty_words():
    text = words(14) + ", " + words(20, 15) + " e il resto"
    cut = ts.first_piece_end(text)
    assert text[:cut] == words(14) + ","                          # the last comma after ten words
    plain = words(25)
    assert plain[:ts.first_piece_end(plain)] == words(20)          # no break at all: word twenty


def test_the_first_piece_waits_while_it_cannot_decide():
    assert ts.first_piece_end(words(12)) is None                   # no end yet and under twenty words
    assert ts.first_piece_end(words(12) + " costa 3.") is None      # "3." may be "3.5"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_after_the_first_piece_the_pieces_are_about_thirty_seconds(monkeypatch):
    monkeypatch.setattr(chunk_policy, "caratteri_al_secondo", lambda: 20.0)
    clock = Clock()
    f = ts.TtsTextFilter(long_chunks=True, clock=clock)
    sentence = "Questa è una frase di prova che dura un paio di secondi buoni. "     # 63 characters
    first = f.feed(words(12) + ". ")
    assert len(first) == 1 and len(first[0].split()) == 12
    out = []
    for _ in range(40):                              # the model writes much faster than the voice speaks
        out += f.feed(sentence)
    # the second piece goes before thirty seconds: synthesizing that much would outlast the short first piece
    assert 0 < len(out[0]) < 30 * 20
    # with that audio queued, the next ones reach about thirty seconds, cut at a sentence end
    assert all(30 * 20 - 2 <= len(p) < 30 * 20 + len(sentence) for p in out[1:]) and len(out) >= 2
    rest = f.flush()
    assert len(rest) == 1 and rest[0].startswith("Questa")


def test_a_piece_goes_early_when_the_queued_audio_is_about_to_end(monkeypatch):
    monkeypatch.setattr(chunk_policy, "caratteri_al_secondo", lambda: 20.0)
    clock = Clock()
    f = ts.TtsTextFilter(long_chunks=True, clock=clock)
    f.feed(words(12) + ". ")                         # about six seconds of audio, ending near t+7.5
    assert f.feed("Una frase completa, ma corta. ") == []
    clock.t += 6.0                                   # the first piece is almost over and the model is slow
    out = f.feed("Ancora.")
    assert out == ["Una frase completa, ma corta"]            # the cleaner drops the last period


def test_the_short_policy_is_unchanged_without_long_chunks():
    f = ts.TtsTextFilter()
    assert f.feed("Ciao, come stai oggi? Io sto bene, grazie mille davvero.") != [] or f.flush() != []
