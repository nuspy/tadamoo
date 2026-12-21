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


def test_words_that_close_the_session_close_it_and_others_do_not():
    from callbridge.interruption_policy import chiude_la_sessione
    for text in ("chiudi la sessione", "Chiudi la conversazione.", "interrompi la funzione voice", "interrompi la funzione vocale", "spegni la voce", "spegniti",
                 "smettiamo la comunicazione", "termina la sessione", "disattiva la funzione voce", "fine conversazione", "Shan chiudi la conversazione",
                 "ok chiudiamo la sessione", "concludi la conversazione", "chiudi il collegamento"):
        assert chiude_la_sessione(text), text
    for text in ("chiudi la finestra", "non chiudere la conversazione", "interrompi la funzione di ricerca", "basta", "ferma", "stop", "ciao",
                 "chiudi il file", "spegni la luce", "termina il programma", "la conversazione di ieri",
                 "apri la sessione di lavoro di ieri e leggimi tutto quello che c'è dentro"):
        assert not chiude_la_sessione(text), text


def test_a_segment_that_asks_to_close_is_acted_on_and_not_queued_even_when_quiet():
    from callbridge.interruption_policy import chiude_la_sessione
    closed = []
    c = client("Chiudi la sessione.")
    c.close_command = lambda text: chiude_la_sessione(text) and (closed.append(text) or True)
    c.is_stop = lambda text: chiude_la_sessione(text) or verdict(text) is Esito.FERMA
    c._finalize([quiet_word(0.8)])                     # under the energy minimum, while the voice speaks
    assert closed == ["Chiudi la sessione."] and c.utterances.empty()
    c = client("buongiorno a tutti")
    c.close_command = lambda text: chiude_la_sessione(text)
    c._finalize([quiet_word(0.8, level=0.1)])
    assert c.utterances.get_nowait() == "buongiorno a tutti"
