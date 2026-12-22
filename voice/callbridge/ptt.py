"""Push-to-talk: dialogo a voce utente <-> cervello (diretto o harness, vedi brains.py) via hotkey.

L'utente preme una combinazione di tasti (default `Ctrl+Space`) per
aprire/chiudere una sessione di conversazione che usa i device audio di
**default del sistema operativo** (mic e casse del PC) — distinti
dall'endpoint Bluetooth HFP usato per le telefonate.

Premi la hotkey: parte la sessione (mic -> STT -> cervello -> TTS -> casse).
Premila di nuovo: la sessione si chiude.
"""

from __future__ import annotations

import logging
import threading
import time

from .audio_hfp import negotiate_sample_rate, resample
from .config import Config
from .desktop import Desktop, DesktopUnsupported, KeyHook
from .desktop import platform as desktop_platform
from .handy_client import ensure_models_loaded
from .streaming import StreamingSession
from . import voice_style
from .echo import available as aec_ready
from .interruption import IGNORE

log = logging.getLogger("callbridge.ptt")

# Lunghezza minima di una battuta accodata al worker (caratteri). Sotto questa
# soglia le frasi si accorpano: piu' corta e' la battuta, piu' probabile che
# finisca prima che la successiva sia pronta — e fra le due si sente la pausa.
# Tenuta bassa di proposito: alzandola le frasi restano in coda fino a fine
# turno, e si torna ad aspettare. 60 caratteri sono ~4 secondi di parlato,
# abbastanza per coprire la sintesi della battuta seguente.
_MIN_BATTUTA_CHARS = 60


class PushToTalkSession(StreamingSession):
    """Sessione push-to-talk: `StreamingSession` sui device di default dell'OS,
    senza watcher di stato (non c'e' una telefonata da sorvegliare)."""

    # Comandi vocali (cambia lingua / nuova conversazione) e auto-rilevamento
    # lingua abilitati nel push-to-talk (nelle telefonate restano off).
    voice_commands_enabled = True
    # Il microfono e' quello della persona: puo' rispondere a una richiesta di approvazione.
    utterance_source = "mic"


class AvatarPushToTalkSession(PushToTalkSession):
    """PushToTalkSession che mostra anche l'avatar video (MuseTalk).

    L'audio della risposta NON esce dalle casse locali: viene riprodotto dal
    worker avatar (sul suo `avatar_audio_device`) con labiale sincronizzato,
    esattamente come nelle video call. Riusa il pattern PCM->WAV->speak_wav del
    copilota (`copilot._speak_worker`). Finche' il worker non e' pronto sulla
    persona (prima preparazione: minuti) ricade sulle casse locali, cosi' la
    voce funziona subito.
    """

    # L'avatar non cambia voce al cambio lingua: la voce del manifest della persona resta (un motore
    # multilingue la rende nella lingua nuova); una lingua che il suo motore non parla e' resa da Piper
    # solo finche' dura (callbridge/language_voice.py), senza riscrivere la scelta della persona.
    keep_voice = True
    # Streaming frase-per-frase: ogni frase completa viene sintetizzata e
    # accodata SUBITO al worker, che la rende mentre il bridge prepara la
    # successiva. Prima si aspettava l'intera risposta — con un TTS a 0,9x
    # realtime erano secondi di silenzio prima che l'avatar aprisse bocca.
    # `avatar_stream_sentences=False` in config torna al vecchio comportamento
    # (una battuta sola, nessun taglio fra le frasi).
    stream_tts = True

    def __init__(self, *args, avatar=None, avatar_persona: str = "",
                 **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.stream_tts = bool(getattr(self.cfg, "avatar_stream_sentences", True))
        self.avatar = avatar
        self.avatar_persona = avatar_persona
        # Riferimento all'HfpAudioIO aperto in run(): lo stasha `_uplink` (che
        # qui non riproduce nulla), cosi' il fallback-casse puo' riusare lo
        # stesso stream di uscita invece di aprirne un secondo.
        self._audio_io = None

    def _uplink(self, audio, tts) -> None:
        # Niente riproduzione automatica sulle casse: l'audio della risposta lo
        # instrada `_deliver_response` (al worker avatar, o alle casse in
        # fallback). Qui memorizziamo solo lo stream di uscita per il fallback.
        self._audio_io = audio

    def _interrupt_tts(self, tts) -> None:
        super()._interrupt_tts(tts)
        # Le frasi in attesa appartengono alla risposta abbandonata: dirle dopo
        # l'interruzione significherebbe rispondere a una domanda superata.
        self._coda_frasi = ""
        self._battuta_inviata = False
        if self.avatar is not None:
            try:
                self.avatar.interrupt()  # barge-in: tronca anche video/audio
            except Exception as e:  # noqa: BLE001 - worker non raggiungibile
                log.warning("Avatar: interrupt (barge-in) fallito: %s", e)

    def stop(self) -> None:
        if self.avatar is not None:
            try:
                self.avatar.interrupt()
            except Exception as e:  # noqa: BLE001
                log.warning("Avatar: interrupt in chiusura fallito: %s", e)
        super().stop()

    def _collect_pcm(self, tts, attesi_caratteri: int = 0):
        """Accumula i segmenti TTS di UNA battuta in un unico buffer float32.

        Non c'e' un marker di fine-sintesi nel protocollo, quindi finora si
        usava solo il silenzio: quattro secondi di coda vuota e si chiudeva.
        Con la GPU contesa fra LLM e MuseTalk i segmenti distano molto di piu',
        la battuta si chiudeva a META' e i segmenti rimasti in coda venivano
        raccolti dalla chiamata SUCCESSIVA — sentito come "non legge tutta la
        risposta, e al turno dopo legge la parte che manca".

        Il criterio in piu': si sa quanti caratteri si sono mandati, e quanti
        caratteri valga un secondo di parlato lo misura `chunk_policy` dal
        vivo. Finche' l'audio raccolto e' molto meno di quello atteso, il
        silenzio non significa "finito" ma "sta ancora sintetizzando".

        Ritorna (pcm, rate) oppure (None, rate) se nulla e' stato prodotto."""
        import queue as _q
        import time as _time

        import numpy as _np

        # Se il client sa dire quando ha finito (`busy()`, motori nativi), lo si
        # usa: l'attesa a vuoto sotto costava 4 s FISSI per ogni battuta, che
        # con la sintesi a meno di un secondo erano quasi tutto il ritardo tra
        # "risposta pronta" e "avatar che parla". Il fallback a tempo resta per
        # i client che non lo espongono (Handy via WebSocket).
        occupato = getattr(tts, "busy", None)
        from . import chunk_policy
        # Quanto parlato ci si aspetta da questo testo. E' l'unico modo di
        # sapere se la sintesi ha finito: il protocollo non manda un "ho
        # finito" e questo client non espone `busy()`.
        attesa_s = (attesi_caratteri / chunk_policy.caratteri_al_secondo()
                    if attesi_caratteri > 0 else 0.0)
        campioni = 0
        chunks, rate, last = [], 24000, _time.monotonic()

        def _scadenza() -> float:
            """Fino a quando si resta in attesa, dall'ultimo segmento ricevuto.

            Tre casi, e vanno tenuti distinti perche' confonderli e' costato
            due difetti opposti:

            - non e' ancora arrivato NIENTE: la prima sintesi puo' essere
              lenta (motore freddo), si concede molto;
            - e' arrivato tutto quello che il testo lascia prevedere: si
              chiude subito, e infatti il ramo sotto esce prima di arrivare
              qui;
            - ne manca un pezzo: il silenzio NON significa "finito" ma "sta
              ancora sintetizzando", e si aspetta in proporzione a quanto
              manca. Un tetto fisso di due secondi non bastava con la GPU
              contesa: visto dal vivo, di una battuta da 102 caratteri se ne
              raccoglievano 1,3s e il resto finiva nel turno DOPO.
            """
            if not chunks:
                return 30.0
            manca = attesa_s - campioni / max(rate, 1)
            if attesa_s > 0 and manca > 0:
                # 4s di silenzio normale + il tempo che quel pezzo dovrebbe
                # durare, con un tetto perche' una stima sbagliata non blocchi
                # il turno.
                return min(4.0 + manca * 1.5, 20.0)
            return 4.0

        while _time.monotonic() - last < _scadenza():
            if self._stop.is_set() or self._barge_in.is_set():
                break
            try:
                seg = tts.audio.get(timeout=0.3)
            except _q.Empty:
                if chunks and callable(occupato) and not occupato():
                    break          # sintesi conclusa e coda vuota: si parte
                continue
            if seg.generation != tts.generation:
                continue  # segmenti di una risposta gia' abortita (barge-in)
            chunks.append(seg.samples)
            campioni += len(seg.samples)
            rate = seg.sample_rate
            last = _time.monotonic()
            # Arrivato tutto il previsto: si chiude SUBITO invece di stare
            # secondi ad ascoltare il silenzio — erano 4s fissi per battuta,
            # una decina per turno. Soglia alta (95%) perche' una stima
            # ottimista taglierebbe la coda di una frase.
            if attesa_s > 0 and campioni / max(rate, 1) >= attesa_s * 0.95:
                break
        if not chunks:
            return None, rate
        ottenuto = campioni / max(rate, 1)
        if attesa_s > 0 and ottenuto < attesa_s * 0.8:
            # Non e' fatale — meglio una battuta corta che un turno bloccato —
            # ma va detto: e' il sintomo di una GPU che non sta dietro.
            log.warning("TTS: battuta incompleta, %.1fs di audio contro %.1fs "
                        "attesi da %d caratteri (%.1f car/s: %s)",
                        ottenuto, attesa_s, attesi_caratteri,
                        chunk_policy.caratteri_al_secondo(),
                        "misurati" if chunk_policy.stato()["campioni_cps"]
                        else "di ripiego")
        return _np.concatenate(chunks), rate

    def _play_local(self, pcm, rate) -> None:
        """Fallback: riproduce `pcm` sulle casse locali riusando l'HfpAudioIO
        gia' aperto (come `StreamingSession._uplink`). Usato finche' il worker
        avatar non e' pronto sulla persona."""
        audio = self._audio_io
        if audio is None:
            return
        out = pcm if rate == self.audio_rate else resample(pcm, rate, self.audio_rate)
        block = audio.block_frames
        for i in range(0, len(out), block):
            if self._stop.is_set() or self._barge_in.is_set():
                break
            try:
                audio.write(out[i:i + block])
            except Exception as e:  # noqa: BLE001 - stream chiuso o errore device
                log.warning("avatar-fallback: scrittura casse fallita: %s", e)
                return

    @staticmethod
    def _rifila_coda(pcm, rate: int, margine_s: float = 0.12):
        """Toglie il silenzio in CODA alla battuta sintetizzata.

        XTTS chiude ogni clip con 0,65-0,72 s di silenzio (misurato sulle
        clip vere). Il worker riproduce una battuta per volta, quindi quel
        silenzio diventa una PAUSA fra una frase e la successiva: con tre
        battute per turno sono due secondi di vuoto che sembrano un
        tentennamento dell'avatar. Si lascia `margine_s` di respiro, cosi'
        la coda della parola non viene tagliata e la giuntura resta naturale.
        """
        import numpy as _np
        if pcm is None or len(pcm) == 0:
            return pcm
        picco = float(_np.abs(pcm).max())
        if picco <= 0:
            return pcm
        forte = _np.where(_np.abs(pcm) > picco * 0.02)[0]
        if len(forte) == 0:
            return pcm
        fine = int(forte[-1]) + int(margine_s * rate)
        return pcm[:fine] if fine < len(pcm) else pcm

    def _wav_da_pcm(self, pcm, rate: int) -> str:
        """Scrive il PCM in un wav temporaneo e ne restituisce il percorso.

        Il worker legge il file in modo ASINCRONO, quindi non si cancella
        quello corrente: si potano solo i vecchi (>5 min)."""
        import glob as _glob
        import os as _os
        import tempfile as _tempfile
        import time as _time
        import wave as _wave

        import numpy as _np

        tmp = _tempfile.gettempdir()
        cutoff = _time.time() - 300
        for old in _glob.glob(_os.path.join(tmp, "avatar_say_*.wav")):
            try:
                if _os.path.getmtime(old) < cutoff:
                    _os.remove(old)
            except OSError:
                pass
        fd, wav_path = _tempfile.mkstemp(suffix=".wav", prefix="avatar_say_")
        _os.close(fd)
        with _wave.open(wav_path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes((_np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes())
        return wav_path

    def _stream_sentence(self, tts, sentence: str) -> None:
        """Sintetizza UNA frase e la manda subito al worker, che la accoda.

        È il pezzo che toglie l'attesa: prima si sintetizzava l'intera risposta
        e solo allora l'avatar apriva bocca — con un TTS a 0,9x realtime, quattro
        secondi di silenzio per quattro di parlato. Così il labiale parte dopo
        la PRIMA frase, e le successive si sintetizzano mentre lui parla.

        Il jitter fra una frase e l'altra lo assorbe il worker, che ha già un
        prebuffer di frame e tiene l'ultimo fotogramma quando la generazione
        arranca (`hold`), invece di far scattare il video.
        """
        if not sentence.strip() or self._stop.is_set():
            return
        # Accumulo: la PRIMA battuta parte appena c'è una frase (l'attesa
        # iniziale è ciò che si voleva togliere), le successive si accorpano
        # fino a `_MIN_BATTUTA_CHARS`. Due motivi:
        #  - i motori autoregressivi allucinano sugli input corti ("I'm all
        #    yours." da solo produceva farfugliato al posto della frase);
        #  - una battuta troppo breve finisce prima che la successiva sia
        #    sintetizzata — XTTS va a 0,86x realtime, cioè più piano di quanto
        #    l'avatar parli — e fra le due si sente la pausa.
        coda = getattr(self, "_coda_frasi", "")
        coda = (coda + " " + sentence.strip()).strip() if coda else sentence.strip()
        coda = voice_style.Styled(coda, getattr(sentence, "style", None) or {})      # a joined line is spoken with its last sentence's style
        if getattr(self, "_battuta_inviata", False) and len(coda) < _MIN_BATTUTA_CHARS:
            self._coda_frasi = coda
            return
        self._coda_frasi = ""
        self._battuta_inviata = True
        self._invia_battuta(tts, coda)

    def _invia_battuta(self, tts, testo: str) -> None:
        """Sintetizza `testo` e lo accoda al worker (o lo suona sulle casse
        se il worker non è ancora pronto sulla persona)."""
        if not testo.strip() or self._stop.is_set():
            return
        self._log_tts_sentence(testo)
        self._barge_in.clear()
        voice_style.send(tts, testo)
        tts.send_text(testo)
        tts.flush()
        pcm, rate = self._collect_pcm(tts, len(testo))
        # Via il silenzio finale del motore: e' la pausa che si sente fra
        # una battuta e l'altra (il worker le riproduce una per volta).
        pcm = self._rifila_coda(pcm, rate)
        if pcm is None or self._stop.is_set():
            return
        self._tts_active.set()
        if self.avatar is None or not self.avatar.is_ready(self.avatar_persona):
            self._play_local(pcm, rate)     # worker non pronto: casse locali
            return
        try:
            self.avatar.speak_wav(self._wav_da_pcm(pcm, rate))
        except Exception as e:  # noqa: BLE001 - il turno non deve morire qui
            log.warning("Avatar: invio della battuta al worker fallito: %s", e)

    def _finish_streamed_tts(self, tts, stt=None) -> None:
        """Manda l'ultimo pezzo accumulato e attende che il worker abbia
        pronunciato TUTTE le battute accodate.

        Il worker segnala `idle` a fine battuta: fra una frase e l'altra ci
        passa, quindi non basta il primo `idle` — si aspetta che resti fermo.
        """
        import time as _time
        # Coda residua: l'ultima frase di un turno e' quasi sempre sotto la
        # soglia di accorpamento e resterebbe muta.
        resto = getattr(self, "_coda_frasi", "")
        if resto:
            self._coda_frasi = ""
            self._invia_battuta(tts, resto)
        self._battuta_inviata = False      # il turno dopo riparte "reattivo"
        if self.avatar is None:
            super()._finish_streamed_tts(tts, stt)
            return
        fermo_da = None
        deadline = _time.monotonic() + 300.0
        while _time.monotonic() < deadline:
            if self._stop.is_set() or self._barge_in.is_set():
                break
            parlato = self.avatar.wait_until_spoken(0.2)
            if parlato:
                # Battuta conclusa: se ne resta un'altra in coda il worker
                # ricomincia subito, quindi si concede un momento di grazia.
                fermo_da = fermo_da or _time.monotonic()
                if _time.monotonic() - fermo_da > 1.2:
                    break
            else:
                fermo_da = None
        self._tts_active.clear()

    def _over_avatar(self, stt, tts) -> bool:
        """Words heard while the avatar speaks, judged like any other voice: ignored, answered once it finishes, or answered at once with
        the avatar stopped. True when the avatar was stopped."""
        import queue as _queue
        try:
            heard = stt.utterances.get_nowait()
        except _queue.Empty:
            return False
        d, note = self._decide_over_voice(heard)
        if d.action == IGNORE:
            return False
        self._next_turns.append((heard, note))
        if not d.stops:
            return False
        self._interrupt_tts(tts)
        return True

    def _deliver_response(self, tts, full: str, stt=None) -> None:
        from .text_sanitize import sanitize_for_tts
        full = sanitize_for_tts(full) if full else full     # a fixed line ("Dimmi.") too: XTTS says its final dot
        if not full:
            return
        import glob as _glob
        import os as _os
        import tempfile as _tempfile
        import time as _time
        import wave as _wave

        import numpy as _np

        self._last_response = full
        self._remember_answer(full)
        # Testo EFFETTIVAMENTE pronunciato dall'avatar. Le sessioni avatar non
        # passano da `_stream_sentence` (accumulano e mandano un WAV unico),
        # quindi senza questo nei log non restava traccia di cosa fosse stato
        # detto: una frase spezzata male o una parola fuori contesto non erano
        # diagnosticabili a posteriori.
        log.info("Avatar dice <- %r", full[:400])
        # Nuovo turno: azzera il flag di barge-in (nel percorso base lo fa
        # `_uplink`, qui no-op) per non bloccare la raccolta/riproduzione.
        self._barge_in.clear()
        try:
            tts.send_text(full)
            tts.flush()
            pcm, rate = self._collect_pcm(tts, len(full))
            if pcm is None or self._stop.is_set():
                return
            # Inizio riproduzione: overlay "speaking" e (in half-duplex) mic muto
            # finche' non e' finita.
            self._tts_active.set()
            self._im.add_segment(full, len(pcm) / float(rate or 24000))
            if self.avatar is None or not self.avatar.is_ready(self.avatar_persona):
                # Worker non pronto (prima preparazione): casse locali.
                self._play_local(pcm, rate)
                return
            # Pota i vecchi avatar_say_*.wav (>5 min): il worker li legge in modo
            # asincrono, quindi non si cancella quello corrente.
            tmp = _tempfile.gettempdir()
            cutoff = _time.time() - 300
            for old in _glob.glob(_os.path.join(tmp, "avatar_say_*.wav")):
                try:
                    if _os.path.getmtime(old) < cutoff:
                        _os.remove(old)
                except OSError:
                    pass
            fd, wav_path = _tempfile.mkstemp(suffix=".wav", prefix="avatar_say_")
            _os.close(fd)
            with _wave.open(wav_path, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes((_np.clip(pcm, -1, 1) * 32767)
                              .astype("<i2").tobytes())
            self.avatar.speak_wav(wav_path)
            # Attende la fine della riproduzione (ack idle/interrupted del
            # worker); timeout di sicurezza = durata del wav + margine. L'attesa
            # e' interrompibile: in full-duplex un nuovo enunciato in coda e' un
            # barge-in -> tronca l'avatar (via _interrupt_tts override).
            deadline = _time.monotonic() + len(pcm) / float(rate or 24000) + 5.0
            while _time.monotonic() < deadline:
                if self._stop.is_set() or self.avatar.wait_until_spoken(0.1):
                    break
                if not self.half_duplex and stt is not None \
                        and not stt.utterances.empty() and self._over_avatar(stt, tts):
                    break
        finally:
            self._tts_active.clear()


class PushToTalkManager:
    """Ascolta la hotkey globale e apre/chiude la sessione push-to-talk."""

    def __init__(self, config: Config, brains, overlay=None,
                 copilot=None, avatar=None, desktop: Desktop | None = None, avatar_getter=None) -> None:
        self.cfg = config
        # Il desktop che fornisce le hotkey globali (Windows, X11, o "non supportato");
        # None = quello di questo processo, scelto alla prima `start()`.
        self._desktop = desktop
        # brains: il `ModeBrain` di base; ogni sessione ne prende una copia
        # (`fork`) nel modo scelto dalla hotkey, dal selettore o dalla config.
        self.brains = brains
        self._brain = None      # il cervello della sessione in corso
        self.overlay = overlay  # overlay del desktop (o None se UI non disponibile)
        self.copilot = copilot  # CopilotController (o None) -> Shift+F4
        # AvatarClient CONDIVISO (uno solo per processo, vincolo VRAM): abilita
        # le hotkey Ctrl+Shift+F1/F2 con avatar. None se avatar disabilitato.
        self._avatar_fixed = avatar
        # In alternativa, una funzione che lo da' quando serve (il servizio vocale lo abilita dopo l'avvio delle hotkey).
        self._avatar_getter = avatar_getter
        # True mentre e' attiva una sessione con avatar (per session_state).
        self._avatar_active = False
        self._session: PushToTalkSession | None = None
        # Chiusura della sessione del cervello.
        self._session_end = None
        # Mutex logico dell'avvio: il preload (ensure_models_loaded, fino a 180s)
        # avviene SENZA tenere `_lock`, cosi' hotkey ed endpoint /session/* non
        # si congelano se Handy e' lento; `_starting` impedisce avvii concorrenti.
        self._starting = False
        # Ultimo toggle da hotkey (monotonic): per il debounce anti auto-repeat.
        self._last_toggle = 0.0
        self._lock = threading.Lock()
        self._listener: KeyHook | None = None
        # Modalita' della sessione corrente: "half" | "full" | None.
        self._mode: str | None = None
        # The last voice read for the personality: used when TaDaMoo does not answer in time, instead of a generic voice.
        self._last_voice: dict = {}


    def _session_voice(self, avatar_name: str) -> tuple[str, str]:
        """(voice, engine) a session speaks with: the personality's own (Settings > Personalities), with or without the avatar; else the voice
        the avatar was made with; else the last one read for the personality; cfg.default_voice only when none is known. The engine too, not
        only the name: cloned voices exist with the same name on several engines."""
        found, source = {}, ""
        if self.cfg.brain_persona:
            from .tadamoo_api import TadamooApi
            from voice import persona_link
            api = TadamooApi(self.cfg.tadamoo_base_url, self.cfg.tadamoo_token, timeout=5)
            found, source = persona_link.voice_of(self.cfg.brain_persona, api), "personality"
            if found.get("voice"):
                self._last_voice = found
        if not found.get("voice") and avatar_name and self._avatar is not None:
            found, source = self._avatar.voice_for(avatar_name), "avatar"
        if not found.get("voice") and self._last_voice:
            found, source = self._last_voice, "last read"
            log.warning("session voice: personality %r not read, last voice kept", self.cfg.brain_persona)
        if not found.get("voice"):
            log.warning("session voice: no voice for personality %r, default %s", self.cfg.brain_persona, self.cfg.default_voice)
            return self.cfg.default_voice, ""
        log.info("session voice: %s (%s, from the %s)", found["voice"], found.get("engine") or "?", source)
        return found["voice"], (found.get("engine") or "").strip()

    @property
    def _avatar(self):
        """The shared avatar client, or None when the avatar function is off: asked for each time, so loading it later is enough."""
        if self._avatar_fixed is not None:
            return self._avatar_fixed
        try:
            return self._avatar_getter() if self._avatar_getter is not None else None
        except Exception:                                    # noqa: BLE001 (a getter that fails means no avatar, not a broken hotkey)
            return None

    def start(self) -> None:
        """Registra le hotkey globali (non bloccante).

        - Ctrl+Shift+F1: cervello DIRETTO (il modello caricato, senza strumenti), solo voce.
        - Ctrl+Shift+F2: cervello HARNESS (l'agente di TaDaMoo), solo voce.
        - Ctrl+Shift+F3: AUTOMATICO (il motore decisionale manda la richiesta al diretto, con gli strumenti del desktop, o all'agente), solo voce.
        - Ctrl+Shift+F6: AUTOMATICO con l'avatar video.
        - Ctrl+Shift+F4: DIRETTO con l'avatar video.
        - Ctrl+Shift+F5: HARNESS con l'avatar video.
        Tutte half-duplex (casse: mic muto durante risposta e TTS). Le varianti full-duplex
        (cuffie: ascolta sempre, barge-in possibile) non hanno un tasto finche' non ne
        scrivi uno nella config (campi `_full` / `_fullduplex`).
        """
        if not self.cfg.push_to_talk_enabled:
            # Il flag serve a evitare conflitti di registrazione (es. hotkey gia'
            # posseduta da un altro programma): rispettalo qui, non solo lato API.
            log.info("Push-to-talk disabilitato (push_to_talk_enabled=false)")
            return
        from .engines import in_sospensione
        if in_sospensione():
            # Stato su disco: dopo un riavvio le hotkey restano spente finche'
            # l'utente non preme Riprendi (che richiama start()).
            log.info("Push-to-talk NON attivato: i componenti sono sospesi")
            return
        if self._listener is not None:
            return                      # gia' attivo (es. Riprendi senza Sospendi)
        # Un tasto per volta: la combinazione scatta solo con ESATTAMENTE i suoi
        # modificatori (Shift+F1 non scatta con Ctrl+Shift+F1 premuto). Lo garantisce
        # il desktop (`Desktop.push_to_talk_keys`), non queste callback.
        table = (
            (self.cfg.push_to_talk_hotkey_direct_voice, "direct", True, "half", False),
            (self.cfg.push_to_talk_hotkey, "harness", True, "half", False),
            (self.cfg.push_to_talk_hotkey_direct, "direct", True, "half", True),
            (self.cfg.push_to_talk_hotkey_avatar, "harness", True, "half", True),
            (self.cfg.push_to_talk_hotkey_auto, "auto", True, "half", False),
            (self.cfg.push_to_talk_hotkey_avatar_auto, "auto", True, "half", True),
            (self.cfg.push_to_talk_hotkey_direct_voice_full, "direct", False, "full", False),
            (self.cfg.push_to_talk_hotkey_fullduplex, "harness", False, "full", False),
            (self.cfg.push_to_talk_hotkey_direct_full, "direct", False, "full", True),
            (self.cfg.push_to_talk_hotkey_avatar_full, "harness", False, "full", True),
        )
        hotkeys = {}
        for combo, brain, half, mode, with_avatar in table:
            if not combo:
                continue                                   # no key written: not registered
            hotkeys[combo] = (lambda b=brain, h=half, m=mode, av=with_avatar: self._toggle(b, half_duplex=h, mode=m, avatar=av) if av
                              else self._toggle(b, half_duplex=h, mode=m))
        # Shift+F4: copilota da conversazione (apre/chiude la finestra).
        if self.copilot is not None:
            hotkeys[self.cfg.push_to_talk_hotkey_copilot] = lambda: self._toggle_copilot()
        try:
            desktop = self._desktop or desktop_platform()
            hook = desktop.push_to_talk_keys("ptt", hotkeys)
        except DesktopUnsupported as e:
            # Wayland, macOS, nessun display: le sessioni restano avviabili da GUI e API.
            log.error("Push-to-talk: hotkey globali non disponibili: %s", e)
            return
        except Exception as e:  # noqa: BLE001 - backend assente
            log.error("Push-to-talk non avviato: %s", e)
            return
        if not hook.start():
            log.error("Push-to-talk non avviato: le hotkey non partono (dettaglio sopra)")
            return
        self._listener = hook
        log.info("Push-to-talk attivo: %s diretto, %s harness, %s diretto con avatar, %s harness con avatar%s",
                 self.cfg.push_to_talk_hotkey_direct_voice, self.cfg.push_to_talk_hotkey,
                 self.cfg.push_to_talk_hotkey_direct, self.cfg.push_to_talk_hotkey_avatar,
                 f", {self.cfg.push_to_talk_hotkey_copilot} (copilota)" if self.copilot else "")

    @property
    def hotkeys_attive(self) -> bool:
        return self._listener is not None

    def sospendi(self) -> bool:
        """Sospendi: toglie TUTTE le hotkey (sessioni, avatar, chat avatar,
        copilota), chiude la sessione e il copilota. True se erano attive.
        Il root Tk dell'overlay resta (lo usa la dettatura per l'icona del
        microfono): senza sessioni e senza copilota non mostra nulla."""
        erano = self._listener is not None
        self.stop()
        return erano

    def riprendi(self) -> None:
        """Riprendi: ri-registra le hotkey (no-op se push_to_talk_enabled=false)."""
        self.start()

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
        self._stop_session()
        if self.copilot is not None:
            try:
                self.copilot._deactivate()
            except Exception as e:  # noqa: BLE001
                log.warning("Copilota: stop fallito: %s", e)

    def _toggle_copilot(self) -> None:
        if self.copilot is not None:
            self.copilot.toggle()

    # --- API programmatica (control server / GUI) -------------------------

    def start_session(self, mode: str, avatar: bool = False, brain: str = "", opening: dict | None = None,
                      keep_half: bool = False) -> tuple[bool, str]:
        """Avvia una sessione come le hotkey, ma IDEMPOTENTE (niente toggle:
        se una sessione e' gia' attiva NON la chiude — evita che una chiamata
        API spenga la sessione appena aperta dall'utente con la hotkey).

        mode: "half" (casse) o "full" (cuffie).
        brain: "harness", "direct" o "auto"; vuoto = il modo scelto nelle impostazioni.
        avatar: True -> mostra l'avatar video.
        opening: dalla frase di attivazione, {"text": la richiesta detta dopo la frase, "greet": il saluto se non c'e',
                 "idle_close_s": secondi senza enunciati dopo cui la sessione si chiude da sola}.
        keep_half: "half" resta half duplex anche con la cancellazione d'eco (la frase di attivazione con duplex half).
        Ritorna (ok, dettaglio): dettaglio = mode oppure il motivo del rifiuto.
        """
        from .engines import in_sospensione
        if in_sospensione():
            return False, "suspended"
        if mode not in ("half", "full"):
            return False, f"modalita' sconosciuta: {mode}"
        if brain and brain not in ("harness", "direct", "auto"):
            return False, f"cervello sconosciuto: {brain}"
        if avatar and self._avatar is None:
            return False, "avatar_unavailable"
        with self._lock:
            if self._session is not None:
                return False, "session_active"
            if self._starting:
                return False, "starting"
            self._starting = True
        try:
            ok = self._start_session_reserved(
                brain, half_duplex=(mode != "full"), mode=mode, avatar=avatar, opening=opening, keep_half=keep_half)
        finally:
            with self._lock:
                self._starting = False
        # modelli non pronti o device audio non disponibili
        return (True, mode) if ok else (False, "start_failed")

    def stop_session(self) -> bool:
        """Chiude la sessione attiva (se c'e'). Ritorna True se c'era."""
        with self._lock:
            had = self._session is not None
            self._stop_session_locked()
        return had

    def session_state(self) -> dict:
        """Stato per la GUI: {active, mode, phase, avatar, brain}. La fase replica la
        logica dell'overlay (speaking > reasoning > listening)."""
        with self._lock:
            s = self._session
            if s is None:
                return {"active": False, "mode": None, "phase": "idle",
                        "avatar": False, "brain": None}
            return {"active": True, "mode": self._mode, "phase": s.phase,
                    "avatar": self._avatar_active, "language": s.language, "language_mode": s.language_mode,
                    "brain": self._brain.mode if self._brain is not None else None}

    def language_status(self) -> dict:
        """{language, mode, follow, enabled, engine_fallback, warnings} della sessione in corso; {} se non ce n'e' nessuna."""
        with self._lock:
            return self._session.language_status() if self._session is not None else {}

    def current_language(self) -> str:
        """Lingua della sessione in corso ("" se non ce n'è nessuna)."""
        with self._lock:
            return self._session.language if self._session is not None else ""

    def set_language(self, code: str) -> bool:
        """Cambia la lingua della sessione in corso. False se non c'è sessione
        o la lingua non è supportata."""
        with self._lock:
            s = self._session
        return bool(s is not None and s.request_language(code))

    def voice_status(self) -> dict:
        """Who the current session's voice most recently matched (tadamoo/speech/voiceid.py), for the GUI's "Who is this?"
        control - {"active": False} with no session running."""
        with self._lock:
            s = self._session
        if s is None:
            return {"active": False}
        found = s.last_identity
        identity = None if not found else {"contact_id": found["contact"]["id"], "name": found["contact"]["name"],
                                            "score": found["score"], "confident": found["confident"]}
        return {"active": True, "channel": s._voice_channel, "identity": identity}

    def voice_confirm(self, contact_id: str) -> str:
        """Enrolls the current session's buffered audio under `contact_id` - "" on success, else why not."""
        with self._lock:
            s = self._session
        if s is None:
            return "no_session"
        if s._contacts is None:
            return "unavailable"
        wav = s._buffered_voice_wav()
        if wav is None:
            return "not_enough_audio"
        try:
            s._contacts.enroll_voice(contact_id, [wav], s._voice_channel)
        except Exception as e:  # noqa: BLE001 - reported to the GUI as text, not a 500
            return str(e)
        return ""

    # --- gestione sessione -----------------------------------------------

    def _toggle(self, brain: str, half_duplex: bool, mode: str,
                avatar: bool = False) -> None:
        # Lock BREVE per decidere start/stop; il preload lento avviene fuori.
        with self._lock:
            # Debounce: l'auto-repeat della tastiera (tasto tenuto premuto) fa
            # scattare la hotkey piu' volte; la pressione ripetuta trovava la
            # sessione appena creata e la CHIUDEVA subito (start+stop nello
            # stesso secondo). Un toggle entro 1s dall'ultimo viene ignorato.
            now = time.monotonic()
            if now - self._last_toggle < 1.0:
                return
            self._last_toggle = now
            if self._session is not None:
                self._stop_session_locked()
                return
            if self._starting:
                return  # avvio gia' in corso: ignora la seconda pressione
            self._starting = True
        try:
            self._start_session_reserved(brain, half_duplex, mode=mode,
                                         avatar=avatar)
        finally:
            with self._lock:
                self._starting = False

    def _start_session_reserved(self, brain: str, half_duplex: bool,
                                mode: str | None = None,
                                avatar: bool = False, opening: dict | None = None, keep_half: bool = False) -> bool:
        """Prepara e avvia la sessione. Va chiamato con `_starting=True` gia'
        impostato e SENZA tenere `_lock`: il preload (ensure_models_loaded, fino
        a 180s) non deve bloccare le altre hotkey/endpoint. Ritorna True se
        avviata."""
        from .engines import in_sospensione
        if in_sospensione():
            log.info("Push-to-talk: sessione rifiutata, i componenti sono sospesi")
            return False
        # With the echo canceller the speakers stay out of the microphone, so the person can talk over the voice: a session asked as half
        # duplex runs full duplex, and goes back to half duplex by itself if the canceller does not start. keep_half: the person chose half.
        auto_full = bool(half_duplex and not keep_half and getattr(self.cfg, "duplex_with_aec", True) and getattr(self.cfg, "aec_pc", True) and aec_ready())
        if auto_full:
            half_duplex, mode = False, "full"
        in_idx = self.cfg.ptt_input_device   # None = device di default dell'OS
        out_idx = self.cfg.ptt_output_device
        # Assicura che i modelli TTS (e STT) siano caricati in Handy: la
        # `StreamingSession` apre subito il WebSocket /tts/stream, che fallisce
        # con TimeoutError se Kokoro/Piper non e' in VRAM -> la sessione
        # abortirebbe senza fare nulla.
        if not ensure_models_loaded(self.cfg):
            log.error("Push-to-talk: caricamento modelli fallito (Handy non pronto?)")
            return False
        try:
            rate = negotiate_sample_rate(in_idx, out_idx, self.cfg.sample_rate)
        except Exception as e:  # noqa: BLE001 - device di default non disponibili
            log.error("Push-to-talk: device audio non disponibili: %s", e)
            return False
        # Avatar: usa l'avatar di `avatar_persona`; la voce e' quella della personalita' (_session_voice).
        # Se la persona non e' configurata, degrada a sessione normale (warning).
        use_avatar = bool(avatar and self._avatar is not None)
        persona = self.cfg.avatar_persona if use_avatar else ""
        if use_avatar and not persona:
            log.warning("Push-to-talk avatar richiesto ma avatar_persona vuota: "
                        "avvio senza avatar")
            use_avatar = False
        lang = self.cfg.default_lang
        voice, voice_engine = self._session_voice(persona if use_avatar else "")
        if use_avatar and not self._avatar.is_ready(persona):
            # Avvio del worker in background (la prima preparazione di un clip
            # puo' richiedere minuti); se e' gia' caldo sulla persona, riuso.
            self._avatar.start_async(persona)

        # Il cervello di QUESTA sessione: le due copie condividono i cervelli e il
        # registro degli scambi, il modo e' proprio (lo cambia un comando vocale).
        session_brain = self.brains.fork(brain)
        session_end = getattr(session_brain, "end", None)
        # Inizio sessione: contesto del cervello nuovo e personalita' dalle impostazioni.
        try:
            session_brain.begin_session(None)
        except Exception as e:  # noqa: BLE001 - non bloccare l'avvio
            log.warning("begin_session fallito: %s", e)
        if use_avatar:
            session = AvatarPushToTalkSession(
                self.cfg, session_brain, in_idx, out_idx, rate,
                voice, lang, half_duplex=half_duplex,
                voice_engine=voice_engine,
                avatar=self._avatar, avatar_persona=persona,
            )
        else:
            session = PushToTalkSession(
                self.cfg, session_brain, in_idx, out_idx, rate,
                voice, lang, half_duplex=half_duplex,
                voice_engine=voice_engine,
            )
        session.half_if_no_aec = auto_full
        if opening:
            session.first_utterance = str(opening.get("text") or "")
            session.greeting = str(opening.get("greet") or "")
            try:
                session_brain.reset_session()                # a session opened by the wake phrase starts a conversation of its own
            except Exception as e:  # noqa: BLE001
                log.warning("Push-to-talk: nuova conversazione non avviata: %s", e)
        with self._lock:
            self._session = session
            self._brain = session_brain
            self._session_end = session_end
            self._avatar_active = use_avatar
            self._mode = mode or ("half" if half_duplex else "full")
            # Overlay a 3 stati: ascolto (blu) -> reasoning (ambra, a
            # registrazione finita mentre il cervello elabora) -> parla (viola,
            # mentre il TTS riproduce).
            if self.overlay is not None:
                self.overlay.set_state_fn(lambda s=session: s.phase)
        threading.Thread(
            target=self._run_session, args=(session,),
            name="ptt-session", daemon=True,
        ).start()
        idle = float((opening or {}).get("idle_close_s") or 0)
        if idle > 0:
            threading.Thread(target=self._close_when_idle, args=(session, session_brain, idle), name="ptt-idle", daemon=True).start()
        log.info("Push-to-talk: sessione avviata (%s, cervello %s%s)",
                 "half-duplex" if half_duplex else "full-duplex",
                 session_brain.mode,
                 f", avatar={persona}" if use_avatar else "")
        return True

    def _close_when_idle(self, session, brain, idle_s: float, every_s: float = 1.0) -> None:
        """Chiude la sessione dopo `idle_s` secondi in ascolto senza enunciati (ne' risposte in corso). Una conferma lasciata sullo schermo
        viene ritirata, cosi' l'agente va avanti e la sua finestra si chiude."""
        last = time.monotonic()
        while True:
            time.sleep(every_s)
            with self._lock:
                if self._session is not session:
                    return
            now = time.monotonic()
            if session.phase != "listening":
                last = now
            last = max(last, session.last_heard, getattr(session, "last_voice", 0.0))
            if now - last < idle_s:
                continue
            log.info("Push-to-talk: sessione chiusa dopo %.0f s senza parlare", idle_s)
            release = getattr(getattr(brain, "harness", brain), "release_pending", None)
            if release is not None:
                try:
                    release()
                except Exception as e:  # noqa: BLE001 - il cervello non raggiungibile non tiene aperta la sessione
                    log.warning("Push-to-talk: la conferma in attesa non e' stata ritirata: %s", e)
            with self._lock:
                if self._session is session:
                    self._stop_session_locked()
            return

    def _run_session(self, session: PushToTalkSession) -> None:
        try:
            session.run()
        finally:
            with self._lock:
                if self._session is session:
                    self._session = None
                    self._mode = None
                    self._brain = None
                    self._avatar_active = False
                    if self.overlay is not None:
                        self.overlay.set_state_fn(lambda: "hidden")

    def _stop_session(self) -> None:
        with self._lock:
            self._stop_session_locked()

    def _stop_session_locked(self) -> None:
        if self._session is not None:
            log.info("Push-to-talk: sessione chiusa")
            self._session.stop()
            self._session = None
            self._mode = None
            self._brain = None
            self._avatar_active = False
            if self.overlay is not None:
                self.overlay.set_state_fn(lambda: "hidden")
            if self._session_end is not None:
                try:
                    self._session_end()
                except Exception as e:  # noqa: BLE001 - cervello non raggiungibile
                    log.warning("Push-to-talk: chiusura del cervello fallita: %s", e)
                self._session_end = None
