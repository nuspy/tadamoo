"""Cosa fare di una frase arrivata mentre l'avatar sta ancora parlando.

Tre esiti, non due. Il barge-in classico ne ha due — o tronca o non tronca
— e sbaglia in tutti e due i modi: tronca sull'eco della propria voce e su un
"sì sì" di cortesia, e non ha nessun modo di dire "ho capito, ne parliamo fra
un attimo". Le persone, fra loro, fanno altro: distinguono un cenno di ascolto
da un'interruzione.

    IGNORA   rumore, eco, cenno di ascolto -> si continua come se niente fosse
    FERMA    l'utente vuole la parola      -> si tronca subito
    ACCODA   cosa nuova, ma può aspettare  -> si finisce, poi si risponde

Qui ci sono solo le regole deterministiche, che costano zero e coprono la
maggioranza dei casi. La zona grigia, cioè tutto ciò che finisce in ACCODA, la
decide `interruption.py` con la sessione tecnica; ACCODA resta il ripiego
quando quella non risponde: non perde mai ciò che l'utente ha detto e non gli
toglie mai la parola di prepotenza.

Le regole sono in ordine e la prima che risponde vince. L'ordine non è
casuale: prima si toglie di mezzo ciò che non è voce dell'utente (rumore ed
eco), poi ciò che è voce ma non è un turno (i cenni), e solo alla fine si
decide fra le cose che un turno lo sono davvero.
"""
from __future__ import annotations

import re
from enum import Enum


class Esito(Enum):
    IGNORA = "ignora"
    FERMA = "ferma"
    ACCODA = "accoda"


#: Sotto questa lunghezza un enunciato non è un'interruzione: è un residuo del
#: VAD, un respiro, o una parola persa. Il valore viene dal gateway, dove era
#: nato come `_MIN_BARGEIN_CHARS` dopo averlo visto sbagliare dal vivo.
MIN_CARATTERI = 7

#: I cenni di ascolto: si dicono PER non interrompere. Trattarli come un
#: barge-in è il difetto più fastidioso di un vivavoce, perché punisce
#: esattamente chi sta collaborando. Lessico chiuso e corto di proposito: una
#: lista lunga comincia a mangiarsi le interruzioni vere.
BACKCHANNEL = {
    "sì", "si", "sisi", "sì sì", "certo", "ok", "okay", "va bene", "esatto",
    "giusto", "capito", "ho capito", "chiaro", "perfetto", "mmh", "mhm", "mm",
    "ah", "aha", "eh", "uhm", "bene", "vero", "d'accordo", "assolutamente",
    "yes", "yeah", "right", "sure",
}

#: Chi dice una di queste cose vuole la parola, adesso. È l'unico caso in cui
#: il ritardo si sente davvero — e, non per caso, è anche quello in cui un
#: modello non serve a niente.
STOP_ESPLICITO = re.compile(
    r"\b(basta|fermo|fermati|ferma|aspetta|aspetti|stop|smettila|smetti|zitt[oa]|taci|silenzio|"
    r"un attimo|un momento|no no|ho capito basta)\b",
    re.IGNORECASE)

#: "basta" è un ordine quando chiude la frase o è seguito da ciò che si dice a chi parla troppo ("basta così", "basta con questo", "basta per
#: ora"); non lo è quando regge il resto della frase ("basta che ci sia qualcosa", "basta un attimo") o quando è preceduto da un pronome o da
#: una negazione ("mi basta", "non basta").
BASTA_NON_ORDINE_DOPO = {"mi", "ti", "ci", "vi", "gli", "le", "ne", "non", "che", "se"}
BASTA_ORDINE_PRIMA_DI = {"così", "cosi", "con", "di", "per", "ora", "adesso", "subito", "dai", "su", "ti", "grazie", "basta", "smettila",
                         "stop", "ferma", "fermati", "fermo", "zitto", "zitta", "taci", "silenzio", "aspetta", "aspetti"}

#: Chiudere la sessione vocale, come con la scorciatoia: un verbo che chiude o spegne e ciò che si chiude ("chiudi la sessione", "interrompi la
#: funzione voice", "smettiamo la comunicazione"), oppure "spegniti". Solo frasi brevi e mai con una negazione ("non chiudere la conversazione").
CHIUDE_VERBO = (r"(chiud\w*|termin\w*|conclud\w*|finisc\w*|interromp\w*|interrompi\w*|spegn\w*|disattiv\w*|smett\w*|ferm\w*|stoppa\w*|esci|uscire)")
CHIUDE_OGGETTO = (r"(sessione|conversazione|comunicazione|chiamata|collegamento|ascolto|funzion\w*\s+(vocal\w*|voce|voice|di\s+(voce|ascolto))|"
                  r"(la|le)\s+(voce|voice)|voice|assistente|dialogo)")
CHIUDE_SESSIONE = re.compile(r'\b' + CHIUDE_VERBO + r'\b.*\b' + CHIUDE_OGGETTO + r'\b|\b(spegniti|disattivati|chiuditi|fine\s+(sessione|conversazione|comunicazione))\b',
                             re.IGNORECASE)
CHIUDE_MAX_PAROLE = 8


def chiude_la_sessione(testo: str) -> bool:
    """Se la frase chiede di chiudere la sessione vocale, come la scorciatoia che la ferma."""
    n = _normalizza(testo)
    parole = n.split()
    if not parole or len(parole) > CHIUDE_MAX_PAROLE or "non" in parole:
        return False
    return bool(CHIUDE_SESSIONE.search(n))


#: Le parole di stop dette accanto al nome dell'assistente ("basta Shan", "Shan, stai zitta") valgono anche dentro una frase di qualche parola
#: ("mio cane Shan basta, sto a visita subito"), e valgono le storpiature che il riconoscimento ne fa quando c'è il nome ("Hasta Shan"):
#: il nome rende chiaro che le parole sono rivolte a lei.
STOP_PAROLE = {"basta", "fermo", "fermati", "ferma", "aspetta", "aspetti", "stop", "smettila", "smetti", "zitto", "zitta", "taci", "silenzio"}
STOP_STORPIATE = {"hasta", "vasta"}
STOP_COL_NOME_PAROLE = 8        # oltre, con il nome vicino a una parola di stop, è una frase che racconta altro
STOP_COL_NOME_DISTANZA = 2      # parole fra il nome e la parola di stop

#: Le parole del nome con cui si risponde a un'attivazione ("Hey Shan" -> "shan"); i saluti non sono il nome.
_SALUTI = {"hey", "hei", "ehi", "ehy", "ok", "okay", "ciao", "hi", "hello", "salve", "buongiorno", "buonasera"}


def _parole_di(s: str) -> list:
    return "".join(c if (c.isalnum() or c == "'") else " " for c in (s or "").lower()).split()


def nomi_da(*frasi: str) -> tuple:
    """Il nome dell'assistente, dalle frasi che lo contengono (la frase di attivazione, il nome della personalità): le loro parole senza i saluti."""
    nomi: list = []
    for frase in frasi:
        for p in _parole_di(frase):
            if len(p) >= 3 and p not in _SALUTI and p not in nomi:
                nomi.append(p)
    return tuple(nomi)


def _basta_ordina(parole: list, i: int, nomi: tuple = ()) -> bool:
    """Se il "basta" in posizione `i` è l'ordine di fermarsi e non la parola di una frase ("ma basta che ci sia qualcosa")."""
    if i + 1 < len(parole) and parole[i + 1] == "che":                   # "basta che": la congiunzione, sempre
        return False
    if i > 0 and parole[i - 1] in nomi:                                  # "Shan basta, ...": chiamata per nome
        return True
    if i > 0 and parole[i - 1] in BASTA_NON_ORDINE_DOPO:
        return False
    return i == len(parole) - 1 or parole[i + 1] in BASTA_ORDINE_PRIMA_DI or parole[i + 1] in nomi


def _senza_basta_di_frase(parole: list, nomi: tuple = ()) -> list:
    """Le parole fino a un "basta" che regge la frase: da lì in poi non si cerca più un ordine ("basta un attimo")."""
    for i, p in enumerate(parole):
        if p == "basta" and not _basta_ordina(parole, i, nomi):
            return parole[:i]
    return parole


def _stop_col_nome(parole: list, nomi: tuple) -> bool:
    if not nomi or len(parole) > STOP_COL_NOME_PAROLE:
        return False
    posti = [i for i, p in enumerate(parole) if p in nomi]
    fermi = [i for i, p in enumerate(parole) if (p in STOP_PAROLE or p in STOP_STORPIATE) and (p != "basta" or _basta_ordina(parole, i, nomi))]
    return any(abs(i - j) <= STOP_COL_NOME_DISTANZA for i in posti for j in fermi)


#: "senti", "scusa", "ascolta" chiedono la parola solo in APERTURA. In mezzo a
#: una frase sono tutt'altro: "mi senti bene?" è una verifica del collegamento,
#: "scusa il ritardo" è una scusa. Costava un falso positivo su ogni "mi
#: senti", visto dal vivo al primo turno di prova.
ATTENZIONALE = re.compile(r"^(senti|senta|scusa|scusi|ascolta|ascolti)\b",
                          re.IGNORECASE)

#: Una domanda breve è un turno, non un cenno: "e domani?" sono nove caratteri
#: e vale come interruzione, mentre "va bene" ne ha sette e non vale.
DOMANDA = re.compile(r"[?]|^(che|chi|come|cosa|quando|quale|quanto|dove|perch)",
                     re.IGNORECASE)


def _parole(s: str) -> set:
    return set(re.findall(r"\w+", (s or "").lower()))


def sovrapposizione(testo: str, detto: str) -> float:
    """Quanta parte di `testo` è fatta di parole appena pronunciate dall'avatar.

    Il confronto è sulle parole e non sui caratteri perché l'eco si trascrive
    male: le vocali si perdono, la punteggiatura si inventa, ma le parole
    piene restano.
    """
    p = _parole(testo)
    if not p or not detto:
        return 0.0
    return len(p & _parole(detto)) / len(p)


def _normalizza(testo: str) -> str:
    return re.sub(r"[^\w\s']", "", (testo or "").strip().lower()).strip()


_FANTASMI_SOPRA_LA_VOCE = frozenset({"thank you", "thanks", "thank you very much", "bye", "bye bye", "byebye", "you", "grazie a tutti",
                                     "i don't think i need anything"})


def classifica(testo: str, detto: str = "", durata_s: float = 0.0, nomi: tuple = ()) -> tuple[Esito, str]:
    """Decide cosa fare, e dice perché: il perché serve nei log più dell'esito.

    `detto` è ciò che l'avatar ha DAVVERO pronunciato negli ultimi secondi —
    non ciò che ha generato. La differenza è tutta la partita: confrontare
    l'eco col testo generato produce falsi positivi su materiale che nessuno
    ha mai sentito, ed è il difetto che il Copione esiste per risolvere.
    """
    t = (testo or "").strip()
    n = _normalizza(t)
    if not n:
        return Esito.IGNORA, "vuoto"

    # R1 — non è voce dell'utente: troppo corto, o una frase-fantasma di
    # quelle che Whisper produce sui silenzi ("Sottotitoli e revisione...").
    if len(n) < 3:
        return Esito.IGNORA, "troppo corto"
    try:
        from .engines.whisper_stt import _e_allucinazione
        if _e_allucinazione(t):
            return Esito.IGNORA, "frase-fantasma dello STT"
    except Exception:  # noqa: BLE001 - motore non importabile: si prosegue
        pass
    # Said over the avatar, these whole utterances are what Whisper makes of its echo or of a noise (its training subtitles), not words
    # the person said to stop it: seen live as "Thank you." again and again while the avatar spoke.
    if n in _FANTASMI_SOPRA_LA_VOCE:
        return Esito.IGNORA, "frase-fantasma dello STT sopra la voce"

    # R2 — l'eco della propria voce. Prima di tutto il resto: un'eco può
    # somigliare a qualunque cosa, comprese le parole di stop.
    ov = sovrapposizione(t, detto)
    if ov >= 0.6:
        return Esito.IGNORA, f"eco ({ov:.0%} di ciò che ho appena detto)"

    # R3 — cenno di ascolto. Va riconosciuto PRIMA dello stop esplicito:
    # "ok" e "va bene" sono cortesia, non un ordine di fermarsi.
    parole = n.split()
    if n in BACKCHANNEL or (len(parole) <= 3 and durata_s and durata_s < 1.2
                            and all(p in BACKCHANNEL for p in parole)):
        return Esito.IGNORA, "cenno di ascolto"

    # R4 — stop esplicito, senza passare da nessun modello: è il caso in cui
    # mezzo secondo di ritardo si sente come maleducazione.
    # Gli attenzionali hanno la soglia più stretta degli stop veri: da soli
    # chiedono la parola ("senti un attimo"), ma con un complemento dietro
    # sono già il turno ("scusa il ritardo di stamattina"), e quello può
    # aspettare la fine della frase.
    if len(parole) <= 5 and STOP_ESPLICITO.search(" ".join(_senza_basta_di_frase(parole, nomi))):
        return Esito.FERMA, "stop esplicito"
    if _stop_col_nome(parole, nomi):
        return Esito.FERMA, "stop col nome"
    if len(parole) <= 3 and ATTENZIONALE.match(n):
        return Esito.FERMA, "chiede la parola"

    # R5 — voce vera ma troppo poca per essere un turno. Le domande brevi
    # sono l'eccezione: "e domani?" è corto ma è una richiesta.
    if len(n) < MIN_CARATTERI and not DOMANDA.search(t):
        return Esito.IGNORA, "troppo poco per essere un turno"

    # R6 — è un turno. Che sia nuovo o riguardi ciò che si sta dicendo lo
    # decide la sessione tecnica; qui il ripiego è aspettare la fine.
    # Nessun ripescaggio dello stop qui: una richiesta di tacere è corta, e R4
    # l'ha già vista. Cercarla anche nelle frasi lunghe vuol dire troncare chi
    # sta semplicemente parlando — dal vivo, "mi senti bene adesso?" fermava
    # la risposta a metà perché conteneva "senti".
    return Esito.ACCODA, "turno nuovo, può aspettare"
