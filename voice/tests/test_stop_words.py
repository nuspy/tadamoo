"""Orders to stop said over the voice: "basta" stops only when it is the order and not the word of a sentence ("ma basta che ci sia qualcosa"),
and a quiet order, under the energy minimum of the recognizer, is still heard while the assistant speaks."""
import numpy as np

from callbridge.engines.whisper_stt import STT_RATE, NativeSttClient
from callbridge.interruption_policy import Esito, classifica, nomi_da

NOMI = nomi_da("Hey Shan")


def verdict(text):
    return classifica(text, nomi=NOMI)[0]


def test_an_order_to_stop_stops():
    for text in ("basta", "Basta!", "ma basta", "basta così", "basta, basta", "ok basta", "basta con questo", "basta Shan", "Shan basta",
                 "ferma", "fermati", "smettila", "Shan smettila", "basta, smettila", "stop", "stai zitta", "aspetta", "no no basta"):
        assert verdict(text) is Esito.FERMA, text


def test_basta_in_a_sentence_is_not_an_order():
    for text in ("ma basta che ci sia qualcosa", "basta che ci sia", "mi basta così", "non basta", "basta un attimo", "ti basta?",
                 "se basta una frase", "basta solo che parli", "mio cane Shan basta che"):
        assert verdict(text) is not Esito.FERMA, text


class Engine:
    def __init__(self, text):
        self.text, self.heard = text, 0

    def load(self):
        pass

    def transcribe(self, audio, lang=None):
        self.heard += 1
        return self.text


def quiet_word(seconds, level=0.003):
    t = np.arange(int(seconds * STT_RATE)) / STT_RATE
    return (level * np.sin(2 * np.pi * 200 * t)).astype(np.float32)


def client(text, speaks=True):
    c = NativeSttClient(Engine(text))
    c.voice_speaks = lambda: speaks
    c.is_stop = lambda t: verdict(t) is Esito.FERMA
    return c


def test_a_quiet_order_is_heard_while_the_voice_speaks():
    c = client("Basta.")
    c._finalize([quiet_word(0.8)])
    assert c.utterances.get_nowait() == "Basta."


def test_nothing_but_an_order_is_kept_from_a_quiet_segment():
    for text in ("Thank you.", "ciao a tutti", "ma basta che ci sia qualcosa", ""):
        c = client(text)
        c._finalize([quiet_word(0.8)])
        assert c.utterances.empty(), text


def test_a_quiet_segment_is_dropped_when_the_voice_is_not_speaking_or_it_is_long():
    c = client("basta", speaks=False)
    c._finalize([quiet_word(0.8)])
    assert c.utterances.empty() and c._engine.heard == 0
    c = client("basta")
    c._finalize([quiet_word(4.0)])
    assert c.utterances.empty() and c._engine.heard == 0


def test_a_segment_over_the_minimum_is_transcribed_as_ever():
    c = client("buongiorno a tutti")
    c._finalize([quiet_word(0.8, level=0.1)])
    assert c.utterances.get_nowait() == "buongiorno a tutti"
