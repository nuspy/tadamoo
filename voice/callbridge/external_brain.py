"""Cervello ESTERNO: la conversazione la decide un altro programma, via REST.

Serve alle integrazioni tipo PGDCA (E:/Projects/OpenAGI): il chiamante
esterno piazza la chiamata con `POST /external/call`, spinge le battute con
`/say`, legge cio' che dice l'interlocutore con `/heard` e chiude con
`/hangup` (vedi api_external.py). Qui dentro c'e' solo il ponte: un "brain"
duck-typed (`respond_stream(text, source) -> Iterator[str]`) che invece di interrogare un
agente aspetta la prossima battuta dalla coda REST.

Regole:
- il `greeting` (che per gli agenti conformi contiene la disclosure AI come
  prima frase) e' SEMPRE la prima cosa detta dall'AI: sul trasporto GSM lo
  pronuncia la sessione stessa (run_outgoing), su Android lo pronuncia
  questo brain al primo turno, prima di qualunque battuta dalla coda;
- le trascrizioni sono dati non fidati: qui si registrano e basta, le
  etichette di fiducia le mette il consumatore.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
import uuid

log = logging.getLogger("callbridge.external")

#: quanto il brain aspetta la prossima battuta dall'esterno prima di cedere
#: il turno (la sessione riascolta l'interlocutore e richiamera' respond)
DEFAULT_REPLY_WAIT_S = 25.0

#: le sessioni terminate restano leggibili (transcript) per questo tempo
ENDED_TTL_S = 3600.0


class ExternalCallSession:
    """Stato condiviso di una chiamata pilotata dall'esterno."""

    def __init__(self, number: str, greeting: str) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.number = number
        self.greeting = greeting
        self.status = "calling"            # calling | active | ended
        self.transport: str | None = None
        self.events: list[dict] = []       # [{"speaker","text"}] in ordine
        self.say_q: queue.Queue = queue.Queue()          # lines to say: a text, or (text, True) for the farewell that ends the call; (text, False, N): a line written having read up to event N
        self.unsaid: list[str] = []         # lines the agent wrote before the other side's latest words: not said, handed back to the agent with what it missed
        self.cond = threading.Condition()
        self.created_at = time.time()
        self.ended_at: float | None = None

    def add(self, speaker: str, text: str) -> None:
        with self.cond:
            self.events.append({"speaker": speaker, "text": text})
            self.cond.notify_all()

    def wait_heard(self, after: int, timeout_s: float) -> tuple[dict | None, int]:
        """Quanto ha detto il CHIAMATO dopo l'indice `after`, in un solo testo (blocca fino a `timeout_s`): chi legge una battuta alla volta, se
        pensa piu' lentamente di quanto l'altro parla, resta indietro di un turno e risponde a cose gia' superate. Ritorna (evento|None,
        indice dell'ultimo evento letto)."""
        deadline = time.time() + max(0.0, timeout_s)
        with self.cond:
            while True:
                heard = [i for i in range(max(0, after + 1), len(self.events)) if self.events[i]["speaker"] != "assistant"]
                if heard:
                    text = " ".join(str(self.events[i]["text"]).strip() for i in heard if str(self.events[i]["text"]).strip())
                    return {**self.events[heard[-1]], "text": text}, heard[-1]
                if self.status == "ended":
                    return None, len(self.events) - 1
                left = deadline - time.time()
                if left <= 0:
                    return None, len(self.events) - 1
                self.cond.wait(timeout=min(left, 1.0))

    def take_unsaid(self) -> list[str]:
        with self.cond:
            out, self.unsaid = self.unsaid, []
            return out

    def last_callee_index(self) -> int:
        """The index of the newest event that is the other side's words (-1 for none)."""
        with self.cond:
            return next((i for i in range(len(self.events) - 1, -1, -1) if self.events[i]["speaker"] != "assistant"), -1)

    def mark_ended(self) -> None:
        with self.cond:
            if self.status != "ended":
                self.status = "ended"
                self.ended_at = time.time()
            self.cond.notify_all()

    def snapshot(self) -> dict:
        with self.cond:
            dur = (self.ended_at or time.time()) - self.created_at
            return {"call_id": self.id, "number": self.number,
                    "status": self.status, "transport": self.transport,
                    "duration_s": round(dur, 1),
                    "transcript": [dict(e) for e in self.events]}


class ExternalBrain:
    """Brain duck-typed che gira le battute da/verso la coda REST."""

    def __init__(self, session: ExternalCallSession,
                 reply_wait_s: float = DEFAULT_REPLY_WAIT_S) -> None:
        self.session = session
        self.reply_wait_s = reply_wait_s
        # True quando il greeting NON e' pronunciato dalla sessione (Android):
        # va detto al primo turno, prima di ogni battuta dalla coda.
        self.greeting_pending = True

    def respond_stream(self, text: str, source: str = "remote"):
        s = self.session
        if s.status == "calling":
            s.status = "active"
        if text:
            s.add("callee", text)
        if self.greeting_pending:
            self.greeting_pending = False
            s.add("assistant", s.greeting)
            yield s.greeting
            return
        deadline = time.time() + self.reply_wait_s
        while True:
            try:
                line = s.say_q.get(timeout=max(0.1, deadline - time.time()))
            except queue.Empty:
                log.info("external[%s]: nessuna battuta entro %.0fs, cedo il turno",
                         s.id, self.reply_wait_s)
                return
            text_, final, read_to = line if isinstance(line, tuple) and len(line) == 3 else (line[0], True, None) if isinstance(line, tuple) else (line, False, None)
            if not final and read_to is not None and read_to < s.last_callee_index():
                # written before the last words of the other side: it answers something already overtaken, and said now it would be a turn late
                log.info("external[%s]: battuta scartata, scritta prima delle ultime parole dell'altro (letto fino a %d, ultimo %d)",
                         s.id, read_to, s.last_callee_index())
                with s.cond:
                    s.unsaid.append(text_)
                continue
            s.add("assistant", text_)
            yield text_
            if final:
                yield {"end_call": True}
            return

    def call_ended(self) -> None:
        self.session.mark_ended()


# --- registro delle sessioni -------------------------------------------------

_sessions: dict[str, ExternalCallSession] = {}
_lock = threading.Lock()


def new_session(number: str, greeting: str) -> ExternalCallSession:
    s = ExternalCallSession(number, greeting)
    with _lock:
        # spazzino: le sessioni terminate da piu' di ENDED_TTL_S non servono
        now = time.time()
        for cid in [c for c, x in _sessions.items()
                    if x.ended_at and now - x.ended_at > ENDED_TTL_S]:
            _sessions.pop(cid, None)
        _sessions[s.id] = s
    return s


def get_session(call_id: str) -> ExternalCallSession | None:
    with _lock:
        return _sessions.get(call_id)


def active_session() -> ExternalCallSession | None:
    """La sessione non terminata piu' recente (il bridge fa una chiamata per
    volta: al piu' una)."""
    with _lock:
        live = [s for s in _sessions.values() if s.status != "ended"]
    return max(live, key=lambda s: s.created_at) if live else None
