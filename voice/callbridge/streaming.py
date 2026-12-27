"""Sessione di streaming audio <-> STT/TTS <-> cervello (brains.py).

Modello a thread condiviso tra le telefonate (`CallSession`, vedi
orchestrator.py) e il push-to-talk (`PushToTalkSession`, vedi ptt.py):

  - downlink: audio in  -> (resample 16 kHz) -> Handy STT WebSocket
  - brain:    enunciato STT -> cervello (streaming) -> Handy TTS WebSocket
  - uplink:   Handy TTS WebSocket -> (resample) -> audio out

Le sottoclassi possono aggiungere thread extra tramite `_extra_threads()`
(es. il watcher di stato della chiamata).

## Barge-in (Task #7)

Se l'interlocutore parla mentre il TTS sta riproducendo una risposta:
  - il downlink, durante il TTS, inoltra allo STT solo l'audio sopra una
    soglia di energia (filtra l'eco residua del TTS — euristica, non un AEC
    vero: vedi i limiti noti);
  - se ne risulta un nuovo enunciato, il brain interrompe la risposta in
    corso (svuota la coda audio del TTS e abortisce il segmento corrente) e
    processa subito il nuovo enunciato.
"""

from __future__ import annotations

import collections
from pathlib import Path
import io
import logging
import queue
import re
import threading
import time
import wave

import numpy as np

from .audio_hfp import HfpAudioIO, resample
from .config import Config
from .stt_client import STT_RATE, HandySttClient
from .tts_client import HandyTtsClient
from .turn_engine import ReplyProcessor, configure_tts
from .interruption import (IGNORE, STOP_AND_INTEGRATE, Decision, Heard, InterruptionManager, Interruptions, EngineJudge, TechnicalJudge,
                           integration_note, offer_line, voice_verdict)
from .interruption_policy import Esito, chiude_la_sessione, classifica, nomi_da
from .util import _sembra_sospeso, coalesce_utterances, drain_queue
from . import language_names, smart_turn, voice_style
from .language_follow import LanguageSettings, iso
from .language_session import LanguageSession, Outcome
from .voice_commands import LANG_TABLE, code_for_kokoro_lang, detect_language, parse_command, table_key

log = logging.getLogger("callbridge.streaming")


UPLINK_AHEAD_S = 0.4           # audio accodato alle casse oltre quello che suonano
def _echo_dump() -> "tuple[str, float] | None":
    """(folder, seconds) when logs/aec-dump.on asks for a recording of the session's audio (its number: seconds, default 120)."""
    flag = Path(__file__).resolve().parents[2] / "logs" / "aec-dump.on"
    if not flag.is_file():
        return None
    try:
        seconds = float(flag.read_text(encoding="utf-8").strip() or 120)
    except (OSError, ValueError):
        seconds = 120.0
    return str(flag.parent / "aec-dump"), max(1.0, min(seconds, 600.0))


VOICE_FRESH_S = 0.25           # a VAD window this recent means the person is speaking now
VOICE_GAP_S = 0.3              # a pause in the person's voice longer than this starts a new run
ECHO_QUIET = 0.003             # speakers quieter than this send nothing back worth comparing
ECHO_FLOOR = 0.0003            # the microphone's own noise, added to the expected echo
ECHO_MIN_SAMPLES = 20          # blocks of the avatar alone before the room's echo gain is trusted
ECHO_GAIN_START = 0.05         # the echo gain assumed until then (generous: a desk microphone near the speakers)
UPLINK_PREBUFFER_S = 0.8       # voce pronta prima di partire quando il motore sta ancora generando
STUCK_S = 8.0                  # a reply whose audio has not moved this long is over: the microphone opens again


def _pending(audio) -> float:
    """Secondi di voce accodati alle casse e non ancora suonati; 0 per un'uscita che non lo dice."""
    p = getattr(audio, "pending_s", None)
    return float(p()) if callable(p) else 0.0


def _rms(samples: np.ndarray) -> float:
    """Energia RMS di un blocco audio float32."""
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))


OWNER_VOICE_WAIT_S = 3.0             # the longest an answer waits to know whether the voice of the owner's number is the owner's


class StreamingSession:
    """Loop di streaming bidirezionale audio <-> Handy <-> cervello.

    `in_idx` / `out_idx` sono indici di device sounddevice (`None` = device
    di default del sistema operativo). `brain` e' duck-typed:
    `respond_stream(text, source) -> Iterator[str]` (vedi brains.py).
    """

    # Comandi vocali (cambio lingua, nuova conversazione) e auto-rilevamento
    # lingua: attivi SOLO nelle sessioni push-to-talk (le sottoclassi PTT lo
    # abilitano). Nelle telefonate resta False (la lingua la decide il prefisso).
    voice_commands_enabled = False
    # Where the words come from: "mic" is the person's own microphone (an approval can be answered by it), "remote" the other end of a call.
    utterance_source = "remote"
    # Al cambio lingua mantieni la voce corrente (True) invece di scegliere la
    # voce standard della lingua: usato dall'avatar per non perdere il timbro
    # clonato della persona (cambia solo la lingua di sintesi/risposta).
    keep_voice = False
    # Streaming TTS frase-per-frase: sintetizza/riproduce ogni frase mentre
    # l'agente genera il resto. DISATTIVATO di default: la sintesi per-frase
    # aspetta la generazione, quindi tra le frasi la coda audio si svuota e
    # l'OutputStream va in underrun -> glitch "uhap-uhap"/sovrapposizione al
    # confine. L'accumulo (False) sintetizza tutto di fila piu' veloce della
    # riproduzione -> audio liscio. Il lag reale era il warm-up del modello (gia'
    # risolto), non l'output. Riattivare solo con un jitter-buffer (silenzio di
    # riempimento tra le frasi) che tenga fed l'OutputStream.
    stream_tts = False
    # Set by the session's starter when full duplex was chosen because the echo canceller is there: if the canceller does not start, the
    # session goes back to half duplex instead of hearing its own voice from the speakers.
    half_if_no_aec = False
    follow_other_party_language = False    # a call follows the language its other side speaks; the voice commands stay the owner's

    def __init__(
        self,
        config: Config,
        brain,
        in_idx: int | None,
        out_idx: int | None,
        audio_rate: int,
        voice: str,
        lang: str,
        half_duplex: bool = False,
        voice_engine: str = "",
        audio_factory=None,
    ) -> None:
        self.cfg = config
        #: (rate, block_ms, gain) -> audio, for a line that is not a sound device (the Bluetooth radio's phone line); None = HfpAudioIO
        self._audio_factory = audio_factory
        self.brain = brain
        self.in_idx = in_idx
        self.out_idx = out_idx
        self.audio_rate = audio_rate
        self.voice = voice
        # Motore con cui pronunciare `voice` ("" = lo deduce il router dal nome).
        # Le voci clonate hanno lo STESSO nome su piu' motori: senza questo, la
        # persona che ha scelto XTTS veniva fatta parlare da un altro.
        self.voice_engine = (voice_engine or "").strip()
        self.lang = lang
        # Codice lingua corrente (ISO 639-1), ricavato dalla lang Kokoro iniziale.
        self._lang_code = iso(code_for_kokoro_lang(lang))
        # half_duplex: mentre il TTS riproduce, NON inoltrare audio allo STT
        # (evita che il microfono catturi l'audio del TTS dalle casse). Usato
        # dal push-to-talk con le casse; le chiamate restano full-duplex.
        self.half_duplex = half_duplex
        self._stop = threading.Event()
        # Il guadagno dell'uscita: la stessa classe del motore del gateway.
        # Quando l'utente comincia a parlare la voce si abbassa invece di
        # fermarsi — e su un PC a casse questo vale doppio, perche' meno
        # volume vuol dire anche meno eco da cancellare.
        from .duplex_engine import Ducking
        self._duck = Ducking(float(getattr(config, "interruption_duck_level", 0.3)))
        self._ultimo_parlato = 0.0
        #: full duplex, by the VAD on the cleaned microphone: when the current run of the person's voice started and was last heard
        self._voice_since: float | None = None
        self._voice_last = 0.0
        #: raw microphone over speakers while nobody speaks: how loud the echo comes back in this room
        self._echo_ratios: collections.deque = collections.deque(maxlen=300)
        #: the raw microphone with the speakers quiet and nobody speaking: its own noise
        self._noise_levels: collections.deque = collections.deque(maxlen=300)
        self._why_voice = ""
        #: the last seconds of the cleaned microphone at STT_RATE, for Smart Turn
        self._turn_buf: collections.deque = collections.deque()
        self._turn_samples = 0
        self._last_echo_log = 0.0
        # What is said over the voice is judged as on the phone (callbridge/interruption.py): the rules first, then the technical session
        # for the grey zone, with four outcomes: ignore, finish then answer, stop and integrate, stop and answer at once.
        self._im = InterruptionManager(
            Interruptions(getattr(config, "interruptions_enabled", True), getattr(config, "interruption_judge_timeout_ms", 800),
                          getattr(config, "interruption_duck_level", 0.3), getattr(config, "interruption_resume_offer", True)),
            judge=self._interruption_judge(), names=nomi_da(getattr(config, "wake_phrase", ""), getattr(config, "brain_persona", "")))
        self._next_turns: collections.deque = collections.deque()   # (text, note) answered before the next utterance
        self._answer_open = False                                  # an answer of the brain is being given (its memory is open)
        self._quiet_counting = False                               # the quiet before the offer to go on has started
        # _tts_active: il TTS sta riproducendo audio in questo momento.
        self._tts_active = threading.Event()
        # _processing: turno in elaborazione (half-duplex). Set dal momento in
        # cui l'enunciato viene inviato al cervello fino a fine riproduzione audio.
        # Mentre e' attivo il microfono e' muto (non si ascolta).
        self._processing = threading.Event()
        # _barge_in: richiesta di abortire il segmento TTS in riproduzione.
        self._barge_in = threading.Event()
        # _listening: il microfono e' attivo e gli enunciati vengono accettati.
        # Falso durante reasoning + TTS + post-TTS warmup. Diverso da _processing
        # perche' resta False anche nella fase di "calibrazione" post-TTS dove
        # il mic ascolta ma il brain ignora i primi enunciati.
        self._listening = threading.Event()
        self._listening.set()  # inizialmente attivo
        # Apertura dalla frase di attivazione (wakeword): `greeting` si dice subito (un saluto, o la conferma che si comincia),
        # poi la richiesta detta dopo la frase diventa il primo enunciato. `last_heard`: l'ultimo enunciato accettato.
        self.first_utterance = ""
        self.greeting = ""
        self.last_heard = time.monotonic()
        # Testo dell'ultima risposta pronunciata: serve alla guardia anti-eco
        # (se un enunciato coincide con quanto appena detto = TTS rientrato dal
        # microfono, non e' l'utente).
        self._last_response = ""
        # _cooldown: subito DOPO il TTS il mic resta muto un attimo (coda audio),
        # ma NON e' piu' "elaborazione": l'overlay deve mostrare "ascolto".
        self._cooldown = threading.Event()
        # Cambio lingua chiesto DA FUORI (pannello/GUI): non si applica sul
        # thread del chiamante — il TTS va riconfigurato dal thread `_brain`,
        # che lo possiede. Qui si deposita solo la richiesta.
        self._lang_request: str | None = None
        self._threads: list[threading.Thread] = []
        # Stato della lingua parlata (callbridge/language_session.py): solo dove i comandi vocali sono
        # attivi, cioe' con il microfono della persona. Telefonate e riunioni non ce l'hanno: la loro
        # lingua e' quella configurata e resta ferma.
        self._lang_session: LanguageSession | None = self._make_language_session() if (self.voice_commands_enabled or self.follow_other_party_language) else None
        # Voice identification (tadamoo/speech/voiceid.py, via tadamoo/contacts.py): who the downlink audio belongs to, best-effort.
        # Optional on purpose - a contacts store that fails to open, or the WavLM model not being installed, must never break a call.
        self._voice_channel = "mic" if self.utterance_source == "mic" else "phone"
        self._voice_buffer: collections.deque = collections.deque()
        self._voice_buffer_samples = 0
        self._voice_lock = threading.Lock()
        self.last_identity: dict | None = None
        self._contacts = self._open_contacts()
        self._voice_reading: threading.Thread | None = None

    def _interruption_judge(self):
        """The technical session of TaDaMoo's server as the judge of the grey zone; None when TaDaMoo's address is not usable."""
        from .tadamoo_api import TadamooApi
        try:
            api = TadamooApi(self.cfg.tadamoo_base_url, self.cfg.tadamoo_token)
            return EngineJudge(api, TechnicalJudge(api))
        except (ValueError, AttributeError):
            return None

    def _decide_over_voice(self, utterance: str) -> tuple[Decision, str]:
        """The decision for words said while the voice speaks, and the note for the brain when the answer is to be integrated. The voice
        goes back up when they are ignored; the unspoken part of an answer stopped for a new request is kept for the offer to go on."""
        spoken_part, left = self._im.split()
        d = self._im.decide(Heard(utterance), can_integrate=getattr(self.brain, "mode", "") == "direct", said=(spoken_part, left))
        log.info("Sopra la voce %r -> %s (%s, %s)", utterance[:48], d.action, d.source, d.reason)
        if d.action == IGNORE:
            # While the person is still speaking (the VAD heard voice within VOICE_FRESH_S), a mangled transcription judged "ignore"
            # must not pop the voice back up: the echo canceller leaves their words noisy and the recognizer often garbles a first
            # take, and releasing on it is what made the voice duck and then carry on. Stay down; _follow_voice releases it once they
            # actually stop. With the energy path (no VAD) last_voice stays stale, so this releases as before.
            if time.monotonic() - self.last_voice > VOICE_FRESH_S:
                self._release_voice(getattr(self, "_audio_io", None), "parole che non la fermano")
            return d, ""
        if d.action == STOP_AND_INTEGRATE:
            self._im.park("")
            return d, integration_note(spoken_part, utterance)
        if d.stops:
            self._im.park(left if d.offer_resume else "")
            self._quiet_counting = False
        return d, ""

    @staticmethod
    def _open_contacts():
        try:
            from serve import userdata
            from tadamoo.contacts import ContactStore
            return ContactStore(userdata.path("contacts.json"))
        except Exception as e:  # noqa: BLE001 - optional feature, never fatal to a call
            log.debug("Voice identification not available: %s", e)
            return None

    def _remember_for_voice(self, chunk: np.ndarray) -> None:
        """Keeps the last ~12s of downlink audio (at STT_RATE), for whenever the next utterance needs identifying."""
        if self._contacts is None:
            return
        max_samples = STT_RATE * 12
        with self._voice_lock:
            self._voice_buffer.append(chunk.copy())
            self._voice_buffer_samples += len(chunk)
            while self._voice_buffer_samples > max_samples and len(self._voice_buffer) > 1:
                self._voice_buffer_samples -= len(self._voice_buffer.popleft())

    def _remember_for_turn(self, chunk: np.ndarray) -> None:
        self._turn_buf.append(chunk.copy())
        self._turn_samples += len(chunk)
        while self._turn_samples > STT_RATE * smart_turn.SECONDS and len(self._turn_buf) > 1:
            self._turn_samples -= len(self._turn_buf.popleft())

    def _turn_unfinished(self, text: str) -> bool:
        """Whether the person seems to have stopped in the middle: Smart Turn on the audio of the turn says so, or the words end the
        way an unfinished thought does ("e", "perche'", a comma)."""
        if _sembra_sospeso(text):
            return True
        if not getattr(self.cfg, "smart_turn_enabled", True) or not self._turn_buf:
            return False
        p = smart_turn.shared().probability(np.concatenate(list(self._turn_buf)))
        if p is None:
            return False
        log.info("Smart Turn: turno finito con probabilita' %.2f", p)
        return p < float(getattr(self.cfg, "smart_turn_threshold", smart_turn.THRESHOLD))

    def _buffered_voice_wav(self) -> bytes | None:
        with self._voice_lock:
            if self._voice_buffer_samples < STT_RATE:            # under a second: not enough to identify from
                return None
            samples = np.concatenate(list(self._voice_buffer))
        pcm = np.clip(samples * 32767, -32768, 32767).astype(np.int16)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(STT_RATE)
            w.writeframes(pcm.tobytes())
        return buf.getvalue()

    def _identify_speaker_async(self) -> None:
        """Fires the identification in the background and never waits for it - the brain turn must never be slowed down by it.
        `last_identity` simply reflects whichever utterance finished identifying last, which is good enough: who is on a call or
        at the microphone does not change mid-conversation."""
        if self._contacts is None or (self._voice_reading is not None and self._voice_reading.is_alive()):
            return

        def run() -> None:
            wav = self._buffered_voice_wav()
            if wav is None:
                return
            try:
                from tadamoo.speech import voiceid
                reading = voiceid.read(wav)
                self.last_identity = self._contacts.match_voice(reading["embedding"], reading["f0_hz"])
                heard = getattr(self.brain, "voice_heard", None)
                if callable(heard):                       # a call from the owner's number: the privileges need the voice too (call_brain.py)
                    heard(self.last_identity)
            except Exception as e:  # noqa: BLE001 - optional feature, never fatal to a call
                log.debug("Voice identification failed: %s", e)

        self._voice_reading = threading.Thread(target=run, name="voice-id", daemon=True)
        self._voice_reading.start()

    def _wait_for_voice(self) -> None:
        """While a call from the owner's number has not been recognised by voice, the answer waits a moment for the reading that is being made."""
        if getattr(self.brain, "needs_voice", False) is True and not getattr(self.brain, "confirmed", True) and self._voice_reading is not None:
            self._voice_reading.join(OWNER_VOICE_WAIT_S)

    def _voice_note(self) -> str:
        """A one-line note on who the voice matched, for the brain's own context - "" when nothing is known yet or nothing matched."""
        found = self.last_identity
        if not found:
            return ""
        contact, confident = found["contact"], found["confident"]
        if confident:
            return f"[voice] This sounds like {contact['name']}, recognised by voice on the {found['channel']} channel."
        return f"[voice] This might be {contact['name']}, but the voice match is not confident enough to rely on."

    # --- lingua: leggibile e impostabile dall'esterno ----------------------

    def _make_language_session(self) -> LanguageSession:
        cfg = self.cfg

        def router():
            from .engines import _get_tts_engine
            return _get_tts_engine(cfg)

        return LanguageSession(LanguageSettings.from_config(cfg), language=self._lang_code, voice=self.voice, engine=self.voice_engine,
                               gender=self._infer_gender(), router_fn=router, stt_fixed=bool(getattr(cfg, "stt_language", "")), tts_lang=self.lang)

    @property
    def language(self) -> str:
        """Codice lingua corrente (ISO 639-1, es. "it").

        Cambia anche da solo — comando vocale o auto-rilevamento — quindi chi
        mostra un selettore deve rileggerlo, non fidarsi dell'ultimo valore
        impostato."""
        return self._lang_code

    @property
    def language_mode(self) -> str:
        """"follow" (la lingua segue il parlato) o "locked" (tenuta ferma: comando della persona, impostazione o sessione senza rilevamento)."""
        return self._lang_session.mode if self._lang_session is not None else "locked"

    def language_status(self) -> dict:
        """{language, mode, follow, enabled, engine_fallback, warnings}: la lingua e perche'."""
        if self._lang_session is None:
            return {"language": self._lang_code, "mode": "locked", "follow": False, "enabled": [self._lang_code], "engine_fallback": False,
                    "warnings": []}
        return self._lang_session.status(str(getattr(self.cfg, "stt_model", "") or ""))

    def request_language(self, code: str) -> bool:
        """Chiede il passaggio a `code` ("auto" = di nuovo automatica). False se la lingua non e' abilitata.

        Applicata dal thread `_brain` entro ~0,5s (vedi `_lang_request`)."""
        code = (code or "").strip().lower()
        ls = self._lang_session
        if ls is None:
            return False
        if code != "auto" and not (language_names.is_known(iso(code)) and ls.follower.is_enabled(iso(code))):
            return False
        self._lang_request = "auto" if code == "auto" else iso(code)
        return True

    @property
    def last_voice(self) -> float:
        """When the person's voice was last heard by the VAD, even before the utterance ends and is transcribed."""
        return float(getattr(getattr(self, "_stt_client", None), "voice_at", 0.0) or 0.0)

    @property
    def phase(self) -> str:
        """Fase corrente, derivata dagli Event interni. API pubblica cosi' GUI
        e overlay non leggono attributi privati (_tts_active/_processing/...):
        speaking > reasoning > cooldown/listening. An answer of the brain still being written is reasoning in full duplex too, so the
        idle close never drops it."""
        if self._tts_active.is_set():
            return "speaking"
        if self._processing.is_set() or self._answer_open:
            return "reasoning"
        return "listening"

    @staticmethod
    def _words(s: str) -> list[str]:
        return re.findall(r"\w+", s.lower())

    def _looks_like_echo(self, utterance: str) -> bool:
        """True se l'enunciato e' l'eco del TTS appena riprodotto.

        Criterio PRUDENTE (per non scartare frasi vere dell'utente che per caso
        condividono vocabolario): l'enunciato e' eco se e' contenuto quasi
        verbatim nell'ultima risposta (sottostringa di parole), oppure se e'
        lungo e ricalca quasi tutte le parole nell'ordine.

        L'eco che RIENTRA DALLE CASSE arriva pero' storpiata dallo STT ("le mie
        risposte" -> "le mie risponde"): il confronto per parole intere la
        mancava e la risposta dell'avatar tornava dentro come turno dell'utente,
        innescando il loop in cui parlava da solo. Per gli enunciati lunghi si
        usa quindi anche una similarita' fuzzy sui caratteri, che tollera le
        parole sbagliate senza allentare il criterio sulle frasi corte (dove il
        rischio di scartare l'utente vero sarebbe alto).
        """
        uw = self._words(utterance)
        if len(uw) < 3 or not self._last_response:
            return False
        u = " ".join(uw)
        r = " ".join(self._words(self._last_response))
        if u in r:                      # eco verbatim (anche parziale)
            return True
        # La coda di una risposta che rientra storpiata all'inizio ("... e io li' a cercare domini esotici"): una sequenza
        # di almeno 5 parole di fila della risposta che copre almeno meta' dell'enunciato.
        rw_ = self._words(self._last_response)
        best = 0
        for i in range(len(uw)):
            for j in range(len(rw_)):
                k = 0
                while i + k < len(uw) and j + k < len(rw_) and uw[i + k] == rw_[j + k]:
                    k += 1
                best = max(best, k)
        if best >= 5 and best * 2 >= len(uw):
            return True
        last = set(self._words(self._last_response))
        overlap = sum(1 for w in uw if w in last) / len(uw)
        if overlap >= 0.85 and len(uw) >= 6:
            return True
        # Enunciati lunghi: confronto tollerante alle storpiature. La soglia
        # scende con la lunghezza perche' piu' l'enunciato e' lungo, meno e'
        # plausibile che somigli per caso a quanto appena detto dall'avatar.
        if len(uw) >= 12:
            from difflib import SequenceMatcher
            ratio = SequenceMatcher(None, u, r).find_longest_match(
                0, len(u), 0, len(r)).size / max(len(u), 1)
            if ratio >= 0.35 or overlap >= 0.6:
                log.debug("Eco riconosciuta per similarita' (ratio=%.2f overlap=%.2f)",
                          ratio, overlap)
                return True
        return False

    def run(self) -> None:
        """Esegue la sessione fino a `stop()` (bloccante)."""
        # Factory: client nativo (in-process) o Handy (WS), secondo il backend
        # scelto in config. Interfaccia identica -> il resto di run() non cambia.
        from .engines import make_stt_client, make_tts_client
        ls = self._lang_session
        stt = make_stt_client(self.cfg, follow=ls is not None and ls.settings.follow and not ls.stt_fixed)
        self._stt_client = stt
        tts = make_tts_client(self.cfg)
        try:
            stt.start()
            tts.start()
            configure_tts(tts, self.cfg, self.voice, self.lang, self.voice_engine)
            # Allinea la lingua di RISPOSTA del cervello a quella della sessione:
            # cosi' "la lingua indicata nell'interfaccia" viene davvero usata.
            # Fatto per OGNI sessione (anche telefonate) perche' il cervello e'
            # condiviso: evita che una sessione erediti la lingua di quella precedente.
            self._set_reply_language(self._lang_code)
            self._sync_stt(stt)
            for warning in (ls.warnings(str(getattr(self.cfg, "stt_model", "") or "")) if ls is not None else ()):
                log.warning("Lingua: %s", warning)
        except Exception as e:  # noqa: BLE001
            # Qualunque errore in apertura: chiudi ENTRAMBI i WebSocket (uno dei
            # due potrebbe essersi aperto) per non lasciare connessioni/thread orfani.
            log.error("Apertura dei WebSocket di Handy fallita: %s", e)
            stt.close()
            tts.close()
            return

        # Cancellatore d'eco: senza, in vivavoce il microfono risente le casse
        # e lo STT trascrive la voce dell'avatar — misurato, la frase intera a
        # qualunque volume. WebRTC's own, in this process (callbridge/echo.py); without it the audio goes on as before.
        aec = None
        if self._audio_factory is not None:
            audio_io = self._audio_factory(self.audio_rate, self.cfg.block_ms, self._duck)       # a digital line: no speakers, no echo
        else:
            if getattr(self.cfg, "aec_pc", True):
                from . import echo
                aec = echo.shared(("pc", self.in_idx, self.out_idx), self.audio_rate,
                                  noise_suppression=bool(getattr(self.cfg, "aec_noise_suppression", True)),
                                  gain_control=bool(getattr(self.cfg, "aec_gain_control", True)))
            if aec is None and self.half_if_no_aec and not self.half_duplex:
                self.half_duplex = True
                log.warning("Cancellazione d'eco non attiva: la sessione torna half-duplex (microfono muto mentre la voce parla)")
            audio_io = HfpAudioIO(self.in_idx, self.out_idx, self.audio_rate,
                                  self.cfg.block_ms, aec=aec, gain=self._duck, dump=_echo_dump() if aec is not None else None)
        with audio_io as audio:
            self._threads = [
                threading.Thread(target=self._downlink, args=(audio, stt),
                                 name="downlink", daemon=True),
                threading.Thread(target=self._brain, args=(stt, tts),
                                 name="brain", daemon=True),
                threading.Thread(target=self._uplink, args=(audio, tts),
                                 name="uplink", daemon=True),
            ]
            self._threads.extend(self._extra_threads())
            if getattr(self.cfg, "smart_turn_enabled", True):
                # loaded now, not on the first turn (a couple of seconds the first time)
                threading.Thread(target=lambda: smart_turn.shared().probability(np.zeros(STT_RATE, dtype=np.float32)),
                                 name="smart-turn-warm", daemon=True).start()
            for t in self._threads:
                t.start()
            log.info("Sessione di streaming avviata (audio %d Hz)", self.audio_rate)

            # Attende la fine: _stop e' impostato da stop() o da un thread extra.
            self._stop.wait()
            log.info("Sessione di streaming in chiusura")

            # Ferma i thread PRIMA di chiudere gli stream audio.
            for t in self._threads:
                t.join(timeout=2.0)

        stt.close()                 # the canceller stays: what it learnt of the room serves the next session
        tts.close()
        log.info("Sessione di streaming terminata")

    def stop(self) -> None:
        """Richiede la chiusura della sessione."""
        self._stop.set()

    def _extra_threads(self) -> list[threading.Thread]:
        """Thread aggiuntivi specifici della sottoclasse (default: nessuno)."""
        return []

    def _farewell_done(self) -> None:
        """The reply that said goodbye has been played in full. A session that can end by itself (a call) starts waiting for the other side's goodbye."""

    def _after_farewell(self, utterance: str) -> bool:
        """True when `utterance` is what the other side said after the farewell: it is not answered."""
        return False

    # --- thread di lavoro -------------------------------------------------

    def _downlink(self, audio: HfpAudioIO, stt: HandySttClient) -> None:
        """Audio in -> (resample 16 kHz) -> Handy STT.

        Durante il TTS inoltra solo l'audio sopra la soglia di energia, per
        non rimandare allo STT l'eco del TTS (euristica anti-eco — Task #7).
        
        Half-duplex: due fasi dopo il TTS:
          1) _processing set → mic completamente muto (niente audio allo STT)
          2) _processing clear, _listening clear → mic attivo per calibrazione
             rumore di fondo, ma il brain scarterà i primi enunciati (eco)
        """
        threshold = self.cfg.barge_in_energy_threshold
        gate = self.cfg.barge_in_enabled
        while not self._stop.is_set():
            try:
                chunk = audio.read()
            except Exception as e:  # noqa: BLE001 - stream chiuso o errore device
                log.warning("downlink: lettura fallita: %s", e)
                break
            self._half_if_canceller_fell(audio)
            if self.half_duplex:
                # Half-duplex: mic muto mentre si elabora (_processing) e nella
                # breve coda post-TTS (_cooldown), per non ricatturare l'audio.
                if self._processing.is_set() or self._cooldown.is_set():
                    continue
            elif hasattr(stt, "voice_at"):
                # Full duplex with the recognizer's VAD, which hears the microphone after the canceller: the microphone always goes to
                # the transcription, and the voice ducks, pauses and comes back by what the VAD hears.
                self._follow_voice(audio, stt)
            elif gate and self._tts_active.is_set() and _rms(chunk) < threshold:
                # Full-duplex: filtra solo l'eco sotto soglia (barge-in attivo).
                continue
            elif self._tts_active.is_set() and _rms(chunk) >= threshold and self._over_the_echo(audio, chunk):
                # Qualcuno parla sopra l'avatar: si abbassa la voce subito,
                # senza aspettare di sapere COSA ha detto. Abbassare non e' una
                # decisione, e' cortesia; decidere viene dopo, con la frase in
                # mano. (Sul PC non c'e' `speech_start`: la soglia di energia e'
                # l'equivalente piu' vicino, e arriva altrettanto presto.)
                self._ultimo_parlato = time.monotonic()
                if not self._duck.abbassato:
                    self._duck.abbassa()
                    log.info("Voce abbassata: l'utente parla (mic %.3f, casse %.3f, pulito %.3f)",
                             getattr(audio, "mic_rms", 0.0), getattr(audio, "out_level", 0.0), _rms(chunk))
            if self.audio_rate != STT_RATE:
                chunk = resample(chunk, self.audio_rate, STT_RATE)
            self._remember_for_voice(chunk)
            self._remember_for_turn(chunk)
            stt.send_audio(chunk)

    def _follow_voice(self, audio, stt) -> None:
        """The person's voice over the avatar, by the VAD: after duck_min_voice_s of it the voice ducks, after interrupt_min_voice_s (when it is not 0) it
        pauses, and with nobody speaking for duck_release_s it comes back up and goes on (a noise, or words judged not to stop it)."""
        now = time.monotonic()
        heard = float(getattr(stt, "voice_at", 0.0) or 0.0)
        speaking = (self._tts_active.is_set() or self._duck.abbassato or getattr(audio, "paused", False))
        if heard and now - heard <= VOICE_FRESH_S and speaking and not self._only_echo(audio):
            if self._voice_since is None or heard - self._voice_last > VOICE_GAP_S:
                self._voice_since = heard
            self._voice_last = heard
            self._ultimo_parlato = now
            run = heard - self._voice_since
            if run >= float(getattr(self.cfg, "duck_min_voice_s", 0.2)) and not self._duck.abbassato:
                self._duck.abbassa()
                log.info("Voce abbassata a %.2f: l'utente parla (%.2f s di voce; %s)", self._duck.level, run, self._why_voice)
            pause_s = float(getattr(self.cfg, "interrupt_min_voice_s", 0.0))
            if pause_s > 0 and run >= pause_s and not getattr(audio, "paused", False):                 # 0: the voice only ducks, and goes on while the words are judged
                audio.pause()
                log.info("Voce in pausa: l'utente parla da %.2f s (%s)", run, self._why_voice)
            return
        if not (heard and now - heard <= VOICE_FRESH_S):
            self._learn_echo(audio)                          # nobody speaks: what the microphone hears is the echo
        if (self._duck.abbassato or getattr(audio, "paused", False)) and \
                now - self._ultimo_parlato > float(getattr(self.cfg, "duck_release_s", 2.0)):
            self._release_voice(audio, "nessuno parla piu'")

    def _only_echo(self, audio) -> bool:
        """True when what the VAD heard can be the avatar's own echo left by the canceller: the raw microphone is not well above the echo
        expected from what the speakers just played (echo_margin times the room's echo gain, learnt while nobody speaks)."""
        recent = getattr(audio, "recent_out", None)
        if not callable(recent):
            return False
        out, mic = float(recent()), float(getattr(audio, "mic_rms", 0.0) or 0.0)
        floor = self._noise_floor()
        if out < ECHO_QUIET:
            self._why_voice = f"mic {mic:.4f}, casse ferme, rumore {floor:.4f}"
            return False                                     # the speakers were quiet: nothing to come back
        gain = float(np.median(self._echo_ratios)) if len(self._echo_ratios) >= ECHO_MIN_SAMPLES else ECHO_GAIN_START
        expected = float(getattr(self.cfg, "duck_echo_margin", 3.0)) * gain * out + floor
        self._why_voice = f"mic {mic:.4f} > {expected:.4f} (eco {gain:.4f} x casse {out:.4f}, rumore {floor:.4f})"
        return mic <= expected

    def _noise_floor(self) -> float:
        """Twice the microphone's own noise (about 6 dB above it), learnt while the speakers are quiet and nobody speaks."""
        if len(self._noise_levels) < ECHO_MIN_SAMPLES:
            return ECHO_FLOOR
        return max(ECHO_FLOOR, 2.0 * float(np.median(self._noise_levels)))

    def _learn_echo(self, audio) -> None:
        recent = getattr(audio, "recent_out", None)
        if callable(recent):
            out, mic = float(recent()), float(getattr(audio, "mic_rms", 0.0) or 0.0)
            if out >= ECHO_QUIET:
                self._echo_ratios.append(mic / out)
            elif out < ECHO_QUIET / 10:
                self._noise_levels.append(mic)

    def _release_voice(self, audio, why: str) -> None:
        if getattr(audio, "paused", False):
            audio.resume()
        if self._duck.abbassato:
            self._duck.rialza()
        self._voice_since = None
        log.info("Voce rialzata: %s", why)

    def _over_the_echo(self, audio, chunk) -> bool:
        """True when the microphone, before the canceller, is louder than the echo of what the speakers play: the person speaks. What
        the canceller leaves of the voice's own echo (raised by the gain control) passes the energy threshold too, and lowered the voice
        again and again. Logged at most every few seconds when it is taken for the echo."""
        mic, out = getattr(audio, "mic_rms", 0.0), getattr(audio, "out_level", 0.0)
        if mic > getattr(self.cfg, "duck_echo_ratio", 0.5) * out:
            return True
        now = time.monotonic()
        if now - self._last_echo_log > 3.0:
            self._last_echo_log = now
            log.info("Voce non abbassata: eco (mic %.3f, casse %.3f, pulito %.3f)", mic, out, _rms(chunk))
        return False

    def _half_if_canceller_fell(self, audio) -> None:
        """Full duplex chosen for the echo canceller: if it stops in the middle of the session, the microphone would hear the voice from
        the speakers again, so the session goes on in half duplex."""
        if not self.half_if_no_aec or self.half_duplex:
            return
        aec = getattr(audio, "_aec", None)
        if aec is None or not aec.active:
            self.half_duplex = True
            self._duck.rialza()
            log.warning("Cancellazione d'eco caduta: la sessione continua half-duplex (microfono muto mentre la voce parla)")

    def _brain(self, stt: HandySttClient, tts: HandyTtsClient) -> None:
        """Enunciato STT -> cervello (streaming) -> Handy TTS, con barge-in."""
        if hasattr(stt, "is_stop"):                          # a quiet "basta" is heard while the voice speaks, and kept only as an order to stop
            stt.voice_speaks = self._tts_active.is_set
            stt.is_stop = lambda text: (chiude_la_sessione(text)
                                        or classifica(text, detto=self._last_response, nomi=self._im._names)[0] is Esito.FERMA)
            stt.close_command = self._close_by_voice
        if self.greeting:                                    # "Dimmi", or "Va bene, ci penso io" before the request said with the phrase
            self._say_alone(tts, stt, self.greeting)
        if self.first_utterance:
            stt.utterances.put(self.first_utterance)
        while not self._stop.is_set():
            # Cambio lingua chiesto dal pannello/GUI: si applica QUI, sul thread
            # che possiede il TTS, e anche quando non si sta parlando — se
            # aspettasse il prossimo enunciato, la lingua cambierebbe solo dopo
            # aver parlato ancora nella vecchia.
            richiesta, self._lang_request = self._lang_request, None
            if richiesta and self._lang_session is not None:
                self._apply_outcome(tts, stt, self._lang_session.request(richiesta), speak=False)
            note = ""
            if self._next_turns:
                utterance, note = self._next_turns.popleft()
            else:
                try:
                    utterance = stt.utterances.get(timeout=0.5)
                except queue.Empty:
                    self._maybe_offer(tts, stt)
                    continue
                if self._im.offer_open():
                    verdict = voice_verdict(utterance)
                    if verdict == "accept":
                        rest = self._im.accept()
                        log.info("Riprendo la risposta interrotta")
                        self._deliver_response(tts, rest, stt)
                        continue
                    self._im.decline()
                    if verdict == "decline":
                        continue

            # In half-duplex: se non siamo in fase di ascolto attivo, scarta.
            # Questo previene che eco del TTS o rumore durante il warmup venga
            # processato come enunciato valido.
            if self.half_duplex and not self._listening.is_set():
                log.debug("Brain: enunciato scartato (non in ascolto)")
                self._take_language_info(stt)
                continue

            # In half-duplex (turn-based) lo STT spezza una frase lunga su pause
            # brevi in piu' enunciati: li uniamo in un solo turno aspettando una
            # pausa di silenzio credibile, cosi' si fa UNA sola richiesta al cervello.
            if self.half_duplex:
                utterance = coalesce_utterances(
                    stt.utterances, utterance, self.cfg.ptt_turn_pause_s,
                    stop=self._stop,
                    pause_max_s=getattr(self.cfg, "ptt_turn_pause_max_s", 0.0),
                    endpoint_s=float(getattr(self.cfg, "stt_endpoint_silence_s", 0.0) or 0.0),
                    speech=getattr(stt, "speech_events", None),
                    voice_at=lambda: getattr(stt, "voice_at", 0.0),
                    unfinished=self._turn_unfinished)
                # Guardia anti-eco: se l'enunciato coincide in gran parte con
                # quanto APPENA detto, e' il TTS rientrato dal microfono -> non
                # e' l'utente: scartalo e RESTA in ascolto (niente turno nuovo).
                if self._looks_like_echo(utterance):
                    log.info("Scartato come eco del TTS: %r", utterance)
                    self._take_language_info(stt)
                    continue
                # Turno chiuso: da ora si SMETTE di ascoltare (mic muto) fino a
                # fine riproduzione della risposta + warmup post-TTS.
                self._processing.set()
                self._listening.clear()
            elif not note and not self._tts_active.is_set() and hasattr(stt, "voice_at"):
                # Full duplex: a turn left in the middle waits for the rest (up to ptt_turn_pause_max_s after the voice stopped); a
                # finished one goes at once.
                utterance = coalesce_utterances(
                    stt.utterances, utterance, 0.0, stop=self._stop,
                    pause_max_s=getattr(self.cfg, "ptt_turn_pause_max_s", 0.0),
                    speech=getattr(stt, "speech_events", None),
                    voice_at=lambda: getattr(stt, "voice_at", 0.0),
                    unfinished=self._turn_unfinished)

            log.info("Interlocutore: %s", utterance)
            if self._after_farewell(utterance):
                continue
            self.last_heard = time.monotonic()
            self._identify_speaker_async()
            heard = self._take_language_info(stt)
            # Solo cio' che viene dal microfono della persona puo' cambiare la lingua: in una sessione
            # che ascolta altri (telefonata, riunione) `voice_commands_enabled` e' falso e non succede nulla.
            owner = self.utterance_source == "mic"

            # Se il TTS sta ancora suonando, questo enunciato e' arrivato
            # sopra la voce dell'avatar: non e' automaticamente
            # un'interruzione. Stesso classificatore del gateway — un "si' si'"
            # non toglie la parola a nessuno, l'eco nemmeno, e una domanda
            # nuova puo' aspettare la fine della frase.
            if self._tts_active.is_set() and not note:
                d, note = self._decide_over_voice(utterance)
                if d.action == IGNORE:
                    continue
                if d.stops:
                    self._interrupt_tts(tts)
                else:
                    # finish_then_answer: the voice finishes what it was saying, then the answer comes.
                    utterance, note = self._finish_then_answer(stt, tts, utterance)

            try:
                # Comando vocale (cambio lingua / nuova conversazione)
                # riconosciuto come enunciato intero: eseguilo e conferma a voce,
                # SENZA passarlo all'agente. Solo nelle sessioni PTT.
                cmd = parse_command(utterance) if self.voice_commands_enabled else None
                lang_out: Outcome | None = None
                if cmd is not None and cmd["kind"] in ("lang", "lang_auto"):
                    lang_out = self._lang_session.on_command(cmd, owner) if self._lang_session is not None else None
                    if lang_out is None:
                        cmd = None      # una parola qualunque, o non e' la persona: risponde il cervello
                if lang_out is not None:
                    log.info("Comando vocale riconosciuto: %s", cmd)
                    self._apply_outcome(tts, stt, lang_out)
                elif cmd is not None:
                    log.info("Comando vocale riconosciuto: %s", cmd)
                    confirmation = self._run_voice_command(cmd, tts)
                    if confirmation:
                        self._deliver_response(tts, confirmation, stt)
                else:
                    # Lingua seguita dal parlato: se la persona parla un'altra lingua (rilevata da whisper,
                    # con isteresi), voce/lingua cambiano PRIMA di interrogare il cervello.
                    if self._lang_session is not None:
                        lang_out = self._lang_session.on_detection(utterance, heard, owner or self.follow_other_party_language)
                        if lang_out is not None:
                            self._apply_outcome(tts, stt, lang_out)
                    self._run_llm_turn(utterance, stt, tts, note=note)
            except Exception as e:  # noqa: BLE001 - errore lato cervello
                log.error("Il cervello ha fallito sull'enunciato: %s", e)
            finally:
                self._answer_open = False
                if self.half_duplex:
                    # Risposta finita: NON e' piu' "elaborazione". Si entra in una
                    # breve fase di COOLDOWN: il mic resta muto (coda audio del TTS
                    # + eco fisica dalle casse), ma l'overlay mostra "ascolto", non
                    # "elaborazione" (era questo il falso "torna a elaborare" di 1-2s).
                    self._processing.clear()
                    self._cooldown.set()
                    cooldown = self.cfg.ptt_post_tts_pause_s + self.cfg.ptt_listen_warmup_s
                    if cooldown > 0:
                        log.debug("Cooldown post-TTS (mic muto, overlay=ascolto): %.1fs",
                                  cooldown)
                        # Interrompibile: se la sessione chiude durante il
                        # cooldown il thread brain esce subito (niente attesa che
                        # sopravvive al join(2s) di run()).
                        self._stop.wait(cooldown)
                    # Scarta tutto cio' che fosse colato nello STT (eco/coda).
                    drain_queue(stt.utterances)
                    self._take_language_info(stt)
                    # Ascolto attivo.
                    self._cooldown.clear()
                    self._listening.set()
                    log.debug("Ascolto attivo")

    def _maybe_offer(self, tts, stt) -> None:
        """With the unspoken part of a stopped answer kept: once the voice has been quiet for a while, the offer to go on with it."""
        if not self._im.has_parked():
            return
        busy = self._tts_occupato(tts)
        if busy or not self._quiet_counting:
            self._im.answer_ended()          # the quiet before the offer starts when the voice is done
            self._quiet_counting = not busy
            return
        event = self._im.poll_offer()
        if event is not None and event[0] == "offer":
            self._deliver_response(tts, offer_line(self._lang_code), stt)

    def _say_alone(self, tts: HandyTtsClient, stt, text: str) -> None:
        """Dice `text` con il microfono muto, come una risposta: in half-duplex, poi la stessa pausa e lo scarto dell'eco di fine turno."""
        if not self.half_duplex:
            self._deliver_response(tts, text, stt)
            return
        self._listening.clear()
        self._processing.set()
        try:
            self._deliver_response(tts, text, stt)
        finally:
            self._processing.clear()
            self._cooldown.set()
            self._stop.wait(self.cfg.ptt_post_tts_pause_s + self.cfg.ptt_listen_warmup_s)
            drain_queue(stt.utterances)
            self._take_language_info(stt)
            self._cooldown.clear()
            self._listening.set()

    def _prepara_turno(self, utterance: str) -> None:
        """Aggancio all'INIZIO del turno, prima di interrogare il modello.

        Qui non fa niente. La sessione avatar lo sovrascrive per scaldare la
        GPU: fra questo istante e la generazione dei fotogrammi passano
        l'interrogazione dell'LLM e la sintesi della voce, e in quei secondi la
        scheda scende a 300 MHz — poi il primo batch del labiale paga la
        risalita.
        """

    def _mostra_testo(self, ruolo: str, testo: str, forza: bool = False) -> None:
        """Mostra il testo del turno da qualche parte ("utente" o "avatar").

        Qui non fa niente: una sessione senza video non ha dove scriverlo.
        La sessione avatar lo sovrascrive per stamparlo sotto l'anteprima.
        """

    def _run_llm_turn(self, utterance: str, stt: HandySttClient,
                      tts: HandyTtsClient, note: str = "") -> None:
        """Interroga l'agente sull'enunciato e ne consegna la risposta al TTS. `note`: what the brain must know besides the words (an
        interrupted answer to integrate)."""
        interrupted = False
        self._im.begin_answer(utterance)
        self._answer_open = True
        # ReplyProcessor condiviso (senza media: il PTT non mostra allegati).
        # Half duplex: nobody talks over the voice, so after a short first piece the pieces grow as long as the queued audio allows.
        ramp = (float(self.cfg.tts_first_piece_s), float(self.cfg.tts_piece_max_s)) if self.half_duplex else None
        reply = ReplyProcessor(extract_media=False, ramp=ramp)
        spoken_parts: list[str] = []
        raw_parts: list[str] = []
        streaming = self.stream_tts
        started = False  # almeno una frase inviata al TTS (streaming)
        end_call = False  # il cervello ha detto addio: finita la risposta, la sessione aspetta il saluto dell'altro
        _t0 = time.monotonic()
        _ttft = None  # time-to-first-token (diagnostica lag)
        _fuori_llm = 0.0   # tempo speso in sintesi/avatar dentro il ciclo
        # Nuovo turno: si scrive subito cosa si e' capito, e si sgombra la
        # riga della risposta — lasciare quella di prima mentre il modello
        # pensa fa credere che stia ancora rispondendo al turno passato.
        self._prepara_turno(utterance)
        self._mostra_testo("utente", utterance)
        self._mostra_testo("avatar", "")
        # Streaming: ogni frase completa viene sintetizzata/riprodotta SUBITO
        # mentre l'agente genera il resto -> primo audio molto prima. L'attesa di
        # fine avviene DOPO tutta la generazione (non tra le frasi), cosi' le
        # pause di generazione non riaprono il microfono a meta' risposta.
        self._wait_for_voice()
        voice_note = "\n".join(p for p in (note, self._voice_note()) if p)
        stream = (self.brain.respond_stream(utterance, self.utterance_source, context_note=voice_note) if voice_note
                 else self.brain.respond_stream(utterance, self.utterance_source))
        for text_chunk in stream:
            if self._stop.is_set():
                interrupted = True
                break
            # Full-duplex (cuffie): un nuovo enunciato in coda significa che
            # l'interlocutore sta gia' riparlando -> barge-in, abbandona la
            # risposta. In half-duplex NON si abbandona (turni gia' coalizzati).
            if not self.half_duplex and not stt.utterances.empty() and self._words_while_writing(utterance, stt):
                interrupted = True
                break
            # Metadati speciali: voice_change per cambio lingua/voce TTS a runtime
            if isinstance(text_chunk, dict):
                if text_chunk.get("end_call"):
                    end_call = True
                vc = text_chunk.get("voice_change")
                if vc and isinstance(vc, dict):
                    # `keep_voice` (avatar): la voce della persona non si
                    # tocca, cambia solo la lingua di sintesi. Il motore TTS
                    # e' legato alla voce, quindi cambiarla vorrebbe dire
                    # scaricare e ricaricare un motore — decine di secondi, e
                    # per giunta l'avatar parlerebbe con un timbro che nessuno
                    # ha scelto.
                    new_voice = self.voice if self.keep_voice                         else vc.get("voice", self.voice)
                    new_lang = vc.get("lang", self.lang)
                    log.info("🔊 Cambio voce TTS: %s/%s → %s/%s",
                             self.voice, self.lang, new_voice, new_lang)
                    self.voice = new_voice
                    self.lang = new_lang
                    self._lang_code = iso(code_for_kokoro_lang(new_lang))
                    # Il motore segue la voce: se la voce resta, resta anche il
                    # motore. Prima qui c'era `self.voice_engine if new_voice ==
                    # self.voice else ""`, che era codice morto — `self.voice`
                    # era gia' stato riassegnato due righe sopra, quindi il
                    # confronto era sempre vero.
                    configure_tts(tts, self.cfg, new_voice, new_lang,
                                  self.voice_engine)
                continue
            if _ttft is None:
                _ttft = time.monotonic() - _t0
            raw_parts.append(text_chunk)
            _t_fuori0 = time.monotonic()
            # Appena esce dal modello, senza aspettare la frase finita: e' il
            # solo modo di vedere che la LLM ha gia' risposto mentre la
            # sintesi e' ancora indietro.
            self._mostra_testo("avatar", voice_style.strip("".join(raw_parts)))
            for sent in reply.feed(text_chunk).tts_sentences:
                if not sent.strip():
                    continue
                spoken_parts.append(sent)
                if streaming:
                    self._stream_sentence(tts, sent)
                    started = True
            # `_stream_sentence` sintetizza e manda all'avatar, e BLOCCA: senza
            # scorporarlo, "generazione" sembrava tempo dell'LLM mentre era
            # quasi tutto TTS. Visto dal vivo: 61s attribuiti al modello,
            # quando il modello aveva finito in meno di un secondo e il resto
            # era la sintesi che falliva e la raccolta che aspettava invano.
            _fuori_llm += time.monotonic() - _t_fuori0
        if not interrupted:
            for sent in reply.flush().tts_sentences:
                if not sent.strip():
                    continue
                spoken_parts.append(sent)
                if streaming:
                    self._stream_sentence(tts, sent)
                    started = True
            # `_stream_sentence` sintetizza e manda all'avatar, e BLOCCA: senza
            # scorporarlo, "generazione" sembrava tempo dell'LLM mentre era
            # quasi tutto TTS. Visto dal vivo: 61s attribuiti al modello,
            # quando il modello aveva finito in meno di un secondo e il resto
            # era la sintesi che falliva e la raccolta che aspettava invano.
            _fuori_llm += time.monotonic() - _t_fuori0
        # Ultimo aggiornamento della riga, senza passare dal limitatore:
        # l'ultimo pezzo generato cade quasi sempre dentro la sua finestra, e
        # senza questo la risposta a schermo resterebbe monca della coda.
        self._mostra_testo("avatar", voice_style.strip("".join(raw_parts)), forza=True)
        full = " ".join(p.strip() for p in spoken_parts if p.strip())
        _tot = time.monotonic() - _t0
        log.info("LLM: TTFT %.2fs, modello %.2fs, sintesi+avatar %.2fs, "
                 "%d frasi%s",
                 _ttft if _ttft is not None else -1.0,
                 _tot - _fuori_llm, _fuori_llm, len(spoken_parts),
                 " (interrotto)" if interrupted else "")
        if not spoken_parts:
            # Nessun parlato: il cervello ha prodotto solo codice o markup
            # (niente da leggere a voce) oppure proprio nulla.
            raw = "".join(raw_parts)
            if raw.strip():
                log.warning("Niente di pronunciabile nella risposta: %r", raw[:400])
            else:
                log.warning("Cervello: risposta VUOTA (nessun testo).")
        if streaming:
            if full:
                self._last_response = full  # anti-eco
            # Attendi che TUTTO l'audio streammato sia riprodotto (half-duplex);
            # non attendere se interrotto (barge-in/stop) o in full-duplex.
            if started and not interrupted:
                self._finish_streamed_tts(tts, stt)
        else:
            # Avatar / non-streaming: risposta INTERA in un colpo (le sottoclassi
            # la instradano al worker video). "" se interrotta -> no-op.
            if full and not interrupted:
                self._follow_answer_language(tts, full)
            self._deliver_response(tts, full if not interrupted else "", stt)
        self._answer_open = False
        if end_call and not interrupted:
            self._farewell_done()

    def _close_by_voice(self, text: str) -> bool:
        """Words that ask to close the session close it, as the hotkey does, whoever is speaking: nothing more is answered or said. True when it did."""
        if not chiude_la_sessione(text):
            return False
        log.info("Sessione chiusa a voce: %r", text[:60])
        release = getattr(getattr(self.brain, "harness", self.brain), "release_pending", None)
        if release is not None:
            try:
                release()
            except Exception as e:  # noqa: BLE001 - a brain that cannot be reached does not keep the session open
                log.warning("Sessione chiusa a voce: la conferma in attesa non e' stata ritirata: %s", e)
        self.stop()
        return True

    def _words_while_writing(self, utterance: str, stt) -> bool:
        """Words heard while the brain writes, before anything is spoken. Noise, echo and a nod are dropped; a stop word drops the answer
        and is answered; anything else is the person going on with the request, so the answer is dropped and the two are asked together.
        True when the answer being written is dropped."""
        try:
            heard = stt.utterances.get_nowait()
        except queue.Empty:
            return False
        esito, why = classifica(heard, detto=self._last_response, nomi=self._im._names)
        if esito is Esito.IGNORA:
            log.info("Durante la generazione, ignorato %r (%s)", heard[:48], why)
            return False
        if esito is Esito.FERMA:
            log.info("Durante la generazione, la persona ferma: %r", heard[:48])
            self._next_turns.append((heard, ""))
        else:
            log.info("Durante la generazione la persona aggiunge %r: le due richieste insieme", heard[:48])
            self._next_turns.append((f"{utterance} {heard}", ""))
        return True

    def _log_tts_sentence(self, sentence: str) -> None:
        """Traccia COSA va al TTS: senza questo, un audio spezzato o storpiato
        non era diagnosticabile (il log riportava solo il numero di frasi)."""
        log.info("TTS <- %r", sentence[:160])

    def _follow_answer_language(self, tts: HandyTtsClient, text: str) -> None:
        """Before a sentence is spoken: when it is in another enabled language, the voice and the synthesis follow it."""
        if self._lang_session is None:
            return
        out = self._lang_session.on_reply(detect_language(voice_style.strip(text)))
        if out is not None:
            self._apply_outcome(tts, None, out, speak=False)

    def _stream_sentence(self, tts: HandyTtsClient, sentence: str) -> None:
        """Sintetizza e accoda SUBITO una frase (streaming): l'uplink la riproduce
        appena pronta, mentre l'agente genera il resto."""
        self._follow_answer_language(tts, sentence)
        self._log_tts_sentence(sentence)
        self._im.add_sentence(sentence)
        voice_style.send(tts, sentence)
        tts.send_text(sentence)
        tts.flush()

    def _finish_streamed_tts(self, tts: HandyTtsClient, stt=None) -> None:
        """A generazione finita, attende che tutto l'audio streammato sia stato
        riprodotto (solo half-duplex; in full-duplex il mic e' sempre attivo e il
        barge-in lo gestisce `_brain`)."""
        if self.half_duplex:
            self._wait_tts_drained(tts)

    def _wait_tts_drained(self, tts: HandyTtsClient, quiet: float = 1.5) -> None:
        """Attende che la coda audio sia vuota e nessun segmento in riproduzione
        per `quiet` secondi = tutto l'audio streammato e' stato riprodotto.

        A differenza di `_wait_tts_finished` NON attende un "avvio": l'audio dello
        streaming e' gia' partito durante la generazione, quindi se e' gia' tutto
        drenato esce dopo `quiet` (niente attesa a vuoto di 12s)."""
        last_active = time.monotonic()
        while not self._stop.is_set():
            if self._tts_occupato(tts):
                last_active = time.monotonic()
            elif time.monotonic() - last_active >= quiet:
                return
            time.sleep(0.05)

    # --- comandi vocali e cambio lingua ----------------------------------

    def _infer_gender(self) -> str:
        """Genere della voce corrente ('f'/'m'): 2° carattere dell'id Kokoro
        (if_sara='f', im_nicola='m', am_adam='m'). Default femminile."""
        return "m" if len(self.voice) > 1 and self.voice[1] == "m" else "f"

    def _set_reply_language(self, code: str) -> None:
        """Comunica al cervello la lingua in cui rispondere (se lo supporta)."""
        fn = getattr(self.brain, "set_reply_language", None)
        if not (language_names.is_known(code) and callable(fn)):
            return
        name = language_names.reply_name(code)
        try:
            fn(name, code)
        except TypeError:
            fn(name)                    # un cervello che non conosce il codice per la nota [state]
        except Exception as e:  # noqa: BLE001 - errore del cervello
            log.debug("set_reply_language fallito: %s", e)

    def _take_language_info(self, stt) -> dict | None:
        """Quel che whisper ha sentito (lingua, probabilita', durata) negli enunciati appena presi; None se lo STT non lo riporta."""
        fn = getattr(stt, "take_language_info", None)
        try:
            return fn() if callable(fn) else None
        except Exception as e:  # noqa: BLE001
            log.debug("take_language_info fallito: %s", e)
            return None

    def _sync_stt(self, stt) -> None:
        """Lo STT resta in rilevamento automatico finche' la lingua segue il parlato; tenuta ferma, la suggerisce (nessun ricaricamento)."""
        ls, fn = self._lang_session, getattr(stt, "set_language", None)
        if ls is not None and callable(fn):
            fn(ls.stt_hint() or None)

    def _apply_outcome(self, tts: HandyTtsClient, stt, out: Outcome, speak: bool = True) -> None:
        """Mette in pratica un cambio di lingua: la frase di avviso con la voce di prima, poi voce/lang del TTS, la lingua del cervello, l'indizio
        allo STT e la conferma con la voce nuova. Il motore selezionato non si tocca: a cambiare, per una lingua che non parla, e' solo il
        routing verso Piper deciso da `LanguageSession`."""
        if speak and out.pre_say:
            self._deliver_response(tts, out.pre_say, stt)
        if out.changed:
            self.voice, self.voice_engine, self.lang, self._lang_code = out.voice, out.engine, out.tts_lang, out.language
            configure_tts(tts, self.cfg, self.voice, self.lang, self.voice_engine)
            self._set_reply_language(out.language)
            log.info("Lingua -> %s (voce=%s, motore=%s, lang=%s)", out.language, self.voice, self.voice_engine or "?", self.lang)
        self._sync_stt(stt)
        if speak and out.say:
            self._deliver_response(tts, out.say, stt)

    def _run_voice_command(self, cmd: dict, tts: HandyTtsClient) -> str:
        """Esegue un comando vocale e ritorna la frase di conferma da pronunciare."""
        if cmd["kind"] == "brain":
            fn = getattr(self.brain, "set_mode", None)
            if callable(fn) and fn(cmd["mode"]):
                from .spoken import saying
                return saying(cmd["mode"], self._lang_code)
            return ""
        if cmd["kind"] == "new_session":
            fn = getattr(self.brain, "reset_session", None)
            ok = False
            if callable(fn):
                try:
                    ok = bool(fn())
                except Exception as e:  # noqa: BLE001
                    log.warning("reset_session fallito: %s", e)
            info = LANG_TABLE.get(table_key(self._lang_code), LANG_TABLE["it"])
            return info["new_session"] if ok else "Non sono riuscito a ripartire."
        return ""

    def _deliver_response(self, tts: HandyTtsClient, full: str, stt=None) -> None:
        """Consegna la risposta pronunciata `full` al TTS e ne attende la fine
        (in half-duplex). Comportamento di default: audio verso le casse locali
        via `_uplink`. Le sottoclassi (avatar) sovrascrivono per instradare
        l'audio altrove (worker video); `stt` consente loro di rilevare il
        barge-in in full-duplex."""
        from .text_sanitize import sanitize_for_tts
        full = sanitize_for_tts(full) if full else full     # a fixed line ("Dimmi.") too: XTTS says its final dot
        if full:
            log.info("TTS <- %r", full)
            self._remember_answer(full)
            voice_style.send(tts, full)
            tts.send_text(full)
            tts.flush()
            self._last_response = full
        # Half-duplex: attendi che TUTTO l'audio della risposta sia stato
        # riprodotto prima di riprendere l'ascolto. Solo se c'e' davvero audio in
        # arrivo (altrimenti niente attesa a vuoto di 12s).
        if self.half_duplex and full:
            self._wait_tts_finished(tts)

    def _remember_answer(self, full: str) -> None:
        """The text about to be spoken, in the memory that tells what was said when the person speaks over it; a line said outside an
        answer of the brain (a greeting, a confirmation, the offer) is an answer of its own."""
        if not self._answer_open:
            self._im.begin_answer("")
        self._im.add_sentence(full)

    def _finish_then_answer(self, stt: HandySttClient, tts: HandyTtsClient, utterance: str) -> tuple[str, str]:
        """The voice finishes what it was saying while what the person says meanwhile is still judged: words that stop the voice stop it at
        once, other requests join the one waiting. The turn to answer and its note for the brain."""
        waiting, note = [utterance], ""
        done = threading.Event()
        threading.Thread(target=lambda: (self._wait_tts_finished(tts), done.set()), name="voice-finish", daemon=True).start()
        while not done.is_set() and not self._stop.is_set():
            try:
                said = stt.utterances.get(timeout=0.1)
            except queue.Empty:
                continue
            if not self._tts_active.is_set():                # the voice has just ended: it is part of the request
                waiting.append(said)
                continue
            d, said_note = self._decide_over_voice(said)
            if d.action == IGNORE:
                continue
            waiting.append(said)
            if d.stops:
                self._interrupt_tts(tts)
                note = said_note
                break
        if len(waiting) > 1:
            log.info("Richieste unite mentre la voce finiva: %d", len(waiting))
        return " ".join(waiting), note

    def _wait_tts_finished(self, tts: HandyTtsClient,
                           start_timeout: float = 12.0, quiet: float = 1.5) -> None:
        """Attende l'avvio e poi il completamento della riproduzione TTS.

        Aspetta fino a `start_timeout` che arrivi il primo audio (il cervello puo'
        metterci a generare); se non arriva nulla, la risposta era vuota -> esce.
        Poi attende che coda audio vuota e nessun segmento in riproduzione per
        `quiet` secondi = riproduzione completata.
        """
        t0 = time.monotonic()
        while time.monotonic() - t0 < start_timeout:
            if self._stop.is_set():
                return
            if self._tts_active.is_set() or not tts.audio.empty():
                break
            time.sleep(0.05)
        else:
            return  # nessun audio prodotto (risposta vuota)
        last_active = time.monotonic()
        io = getattr(self, "_audio_io", None)
        moved, left = time.monotonic(), _pending(io) if io is not None else 0.0
        while not self._stop.is_set():
            if self._tts_occupato(tts):
                last_active = time.monotonic()
                now_left = _pending(io) if io is not None else 0.0
                if now_left != left or not tts.audio.empty():
                    moved, left = time.monotonic(), now_left
                elif time.monotonic() - moved >= STUCK_S:           # nothing plays and nothing comes: the listening opens again
                    busy = getattr(tts, "busy", None)
                    log.warning("Riproduzione ferma da %.0f s (in coda %.2f s, sintesi %s): il microfono si riapre",
                                STUCK_S, now_left, "in corso" if callable(busy) and busy() else "ferma")
                    if io is not None and hasattr(io, "clear_out"):
                        io.clear_out()
                    self._tts_active.clear()
                    return
            elif time.monotonic() - last_active >= quiet:
                return
            time.sleep(0.05)

    def _tts_occupato(self, tts: HandyTtsClient) -> bool:
        """Il TTS ha ancora qualcosa da dire: riproduce, ha audio in coda o sta
        ancora sintetizzando (`busy`, per i client che lo dichiarano).

        La sintesi in corso conta: con lo streaming una frase arriva a pezzi e
        fra un pezzo e l'altro la coda puo' restare vuota per un attimo. Senza,
        in half-duplex quel vuoto bastava a dichiarare finita la risposta e a
        riaprire il microfono mentre le casse stavano ancora per parlare."""
        if self._tts_active.is_set() or not tts.audio.empty():
            return True
        io = getattr(self, "_audio_io", None)
        if io is not None and _pending(io) > 0.0:
            return True
        occupato = getattr(tts, "busy", None)
        try:
            return bool(occupato()) if callable(occupato) else False
        except Exception:  # noqa: BLE001
            return False

    def _uplink(self, audio: HfpAudioIO, tts: HandyTtsClient) -> None:
        """Handy TTS -> (resample -> rate audio) -> audio out.

        L'audio va alle casse al loro ritmo: al massimo UPLINK_AHEAD_S accodati, cosi' `_tts_active` resta acceso finche' le casse
        suonano davvero (il microfono in half-duplex si riapre solo dopo) e un'interruzione taglia subito. Quando le casse sono ferme
        e il motore sta ancora generando, si aspetta di avere UPLINK_PREBUFFER_S di voce prima di partire: una sintesi a pezzi un po'
        piu' lenta del tempo reale (XTTS in streaming) non lascia buchi nella frase."""
        self._audio_io = audio
        hold: list = []
        hold_s = 0.0
        while not self._stop.is_set():
            try:
                seg = tts.audio.get(timeout=0.05 if hold else 0.2)
            except queue.Empty:
                if hold:                                 # niente altro in arrivo a breve: si suona quel che c'e'
                    pcm, hold, hold_s = np.concatenate(hold), [], 0.0
                    self._suona(audio, pcm)
                elif _pending(audio) <= 0.0:
                    self._tts_active.clear()
                continue

            # Scarta i segmenti ancora in sintesi per una risposta gia' abortita
            # (barge-in): senza, arriverebbero DOPO il drain e si mischierebbero
            # alla nuova risposta.
            if seg.generation != tts.generation:
                continue
            self._tts_active.set()
            self._barge_in.clear()
            pcm = seg.samples
            if seg.sample_rate != self.audio_rate:
                pcm = resample(pcm, seg.sample_rate, self.audio_rate)
            dur = len(pcm) / float(self.audio_rate)
            self._im.add_segment(getattr(seg, "testo", "") or "", dur)
            busy = getattr(tts, "busy", None)
            generating = bool(busy()) if callable(busy) else False
            if _pending(audio) < 0.05 and hold_s + dur < UPLINK_PREBUFFER_S and (generating or not tts.audio.empty()):
                hold.append(pcm)
                hold_s += dur
                continue
            if hold:
                pcm, hold, hold_s = np.concatenate([*hold, pcm]), [], 0.0
            self._suona(audio, pcm)

    def _suona(self, audio: HfpAudioIO, pcm: np.ndarray) -> None:
        """Scrive `pcm` a blocchi al ritmo delle casse, controllando stop e barge-in: chiusura reattiva e interruzione immediata."""
        block = audio.block_frames
        for i in range(0, len(pcm), block):
            if self._stop.is_set() or self._barge_in.is_set():
                break
            while _pending(audio) > UPLINK_AHEAD_S and not (self._stop.is_set() or self._barge_in.is_set()):
                time.sleep(0.02)
            # Rilascio del ducking: se nessuno parla piu' da duck_release_s era un rumore, e la voce risale. (The gain itself is
            # applied where the audio leaves for the speakers.)
            if (self._duck.abbassato and not hasattr(getattr(self, "_stt_client", None), "voice_at")
                    and time.monotonic() - self._ultimo_parlato > float(getattr(self.cfg, "duck_release_s", 2.0))):
                self._duck.rialza()
            try:
                audio.write(pcm[i:i + block])
            except Exception as e:  # noqa: BLE001 - stream chiuso o errore device
                log.warning("uplink: scrittura fallita: %s", e)
                return

    def _interrupt_tts(self, tts: HandyTtsClient) -> None:
        """Aborta la riproduzione TTS in corso e svuota la coda dei segmenti."""
        self._barge_in.set()
        # Apre una nuova generazione: i segmenti gia' in sintesi lato Handy per
        # il testo abortito (che arriveranno DOPO questo drain) porteranno la
        # generazione vecchia e verranno scartati da _uplink.
        tts.bump_generation()
        io = getattr(self, "_audio_io", None)
        if io is not None and hasattr(io, "clear_out"):
            io.clear_out()                           # il pezzo gia' accodato alle casse non si sente piu'
        if io is not None and getattr(io, "paused", False):
            io.resume()                              # the next answer plays
        self._duck.rialza()
        drained = drain_queue(tts.audio)
        if drained:
            log.debug("Barge-in: scartati %d segmenti audio in coda", drained)
