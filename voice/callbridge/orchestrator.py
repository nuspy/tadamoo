"""Orchestratore del call-bridge.

`CallSession` e' la sessione di una telefonata attiva (estende
`StreamingSession` aggiungendo il watcher che chiude la sessione quando la
chiamata torna IDLE). `CallBridge` gestisce il lifecycle — prepare modelli,
compone/risponde, avvia la sessione — ed e' il punto d'ingresso usato sia
dalla CLI sia dal server di controllo.
"""

from __future__ import annotations

import logging
import threading
import time

from .audio_hfp import find_hfp_devices, negotiate_sample_rate
from .config import Config
from .handy_client import HandyControlClient, HandyError, ensure_models_loaded
from .lang_map import voice_lang_for_number
from .adb_phone import make_phone
from .call_settings import call_config, call_voice
from .phone_client import PhoneControlClient, PhoneError
from .streaming import StreamingSession

log = logging.getLogger("callbridge.orchestrator")

GOODBYE_GRACE_S = 0.7               # after the other side's goodbye, the pause before the line is closed
RING_SECONDS = 4.0                  # about how long one ring and its pause last, for a phone that cannot say how many it has rung


class CallSession(StreamingSession):
    """Sessione di una telefonata: `StreamingSession` + watcher di stato che
    chiude la sessione quando la chiamata torna IDLE."""

    def __init__(
        self,
        config: Config,
        brain,
        in_idx: int,
        out_idx: int,
        hfp_rate: int,
        voice: str,
        lang: str,
        phone: PhoneControlClient,
        audio_factory=None,
        voice_engine: str = "",
        half_duplex: bool = False,
    ) -> None:
        super().__init__(config, brain, in_idx, out_idx, hfp_rate, voice, lang, half_duplex=half_duplex, voice_engine=voice_engine, audio_factory=audio_factory)
        self.phone = phone
        self._closing: threading.Timer | None = None

    follow_other_party_language = True

    def _farewell_done(self) -> None:
        """The goodbye is said: the call ends when the other side answers it, and in any case after `call_closing_s` seconds."""
        seconds = max(1.0, float(getattr(self.cfg, "call_closing_s", 10) or 10))
        self._closing = threading.Timer(seconds, self._hang_up, args=("the goodbye got no answer",))
        self._closing.daemon = True
        self._closing.start()
        log.info("Congedo detto: la chiamata si chiude al saluto dell'altro o tra %.0f s", seconds)

    def _after_farewell(self, utterance: str) -> bool:
        timer = self._closing
        if timer is None:
            return False
        timer.cancel()
        self._closing = None
        threading.Timer(GOODBYE_GRACE_S, self._hang_up, args=("the other side said goodbye",)).start()
        return True

    def _hang_up(self, why: str) -> None:
        log.info("Chiudo la chiamata: %s", why)
        try:
            self.phone.hangup()
        except PhoneError as e:
            log.error("hangup() fallito: %s", e)
        self.stop()

    def _extra_threads(self) -> list[threading.Thread]:
        return [
            threading.Thread(
                target=self._state_watcher, name="state-watcher", daemon=True
            )
        ]

    def _state_watcher(self) -> None:
        """Chiude la sessione quando la chiamata torna IDLE."""
        while not self._stop.is_set():
            time.sleep(self.cfg.poll_status_interval_s)
            try:
                if self.phone.status().get("state") == "IDLE":
                    log.info("Chiamata terminata dall'altro capo (IDLE)")
                    self._stop.set()
                    return
            except PhoneError:
                pass  # transitorio: riprova al prossimo giro


class CallBridge:
    """Orchestratore: lifecycle delle chiamate + sessioni di streaming.

    `brain` e' il cervello (vedi brains.py): `respond_stream(text, source)`.
    """

    def __init__(self, config: Config, brain) -> None:
        self.cfg = config
        self.brain = brain
        # True mentre il watcher delle chiamate in arrivo e' fermo per la
        # sospensione (lo mostra /components/status).
        self.watcher_sospeso = False
        self.gate = None                   # CallService: decide se rispondere e come aprire la chiamata
        #: the dedicated Bluetooth radio (callbridge/bumble_phone.py) when the Config asks for one: it carries both the call's audio and its control
        self.radio = None
        if (getattr(config, "bt_radio", "") or "").strip() and (config.call_transport or "").lower() in ("auto", "android"):      # only when telephony is on
            from .bumble_phone import open_configured
            self.radio = open_configured(config)
        self.phone = self.radio if self.radio is not None else make_phone(config)
        self.handy = HandyControlClient(config)
        self._session: CallSession | None = None
        self._session_busy = False  # slot prenotato durante il setup (guarda _session_lock)
        self._session_lock = threading.Lock()

    @property
    def call_cfg(self):
        """The settings a call runs with: the Voice's with the choices for calls over them, read when the call starts."""
        return call_config(self.cfg)

    # --- comandi (usati da CLI e da control_server) ----------------------

    def prepare(self, stt_model: str | None = None, tts: bool = True) -> dict:
        """Carica i modelli in VRAM in vista di una chiamata."""
        return self._load_models(stt_model=stt_model, tts=tts)

    def _load_models(self, stt_model: str | None = None, tts: bool = True) -> dict:
        """{'status': 'ready'|'error', ...}: i motori di questo processo quando sono nativi, altrimenti quelli di Handy."""
        if self.cfg.stt_backend == "native" or self.cfg.tts_backend == "native":
            if ensure_models_loaded(self.cfg, stt_model=stt_model, tts=tts):
                return {"status": "ready"}
            return {"status": "error", "message": "i motori voce di questo processo non si sono caricati"}
        return self.handy.load_models(stt_model=stt_model, tts=tts)

    def start_outgoing_call(
        self,
        number: str,
        voice: str | None = None,
        lang: str | None = None,
        stt_model: str | None = None,
        brain=None,
    ) -> threading.Thread:
        """Avvia una chiamata in uscita. Non bloccante: ritorna il thread driver.

        `brain` scavalca `self.brain` per QUESTA chiamata (es. l'ExternalBrain
        delle chiamate pilotate via REST)."""
        voice = voice or call_voice(self.cfg, self.cfg.default_voice)
        lang = lang or self.cfg.default_lang
        if stt_model is None:
            stt_model = self.cfg.default_stt_model

        t = threading.Thread(
            target=self._drive_outgoing_call,
            args=(number, voice, lang, stt_model, brain),
            name="call-driver",
            daemon=True,
        )
        t.start()
        return t

    def start_incoming_answer(self, ring_timeout: float = 30.0) -> threading.Thread:
        """Attende UNA chiamata in arrivo, la gestisce, poi termina (one-shot)."""

        def _drive() -> None:
            if self._wait_for_incoming(ring_timeout):
                self._handle_incoming_call(explicit=True)
            else:
                log.info("Nessuna chiamata in arrivo entro il timeout")

        t = threading.Thread(target=_drive, name="answer-driver", daemon=True)
        t.start()
        return t

    def start_incoming_watcher(self) -> threading.Thread:
        """Vigila in continuazione e gestisce ogni chiamata in arrivo."""

        def _watch() -> None:
            from .sospensione import in_sospensione
            log.info("Watcher chiamate in arrivo avviato")
            while True:
                if in_sospensione():
                    # Sospeso (stato su disco): non interroga il telefono e non
                    # risponde finche' l'utente non preme Riprendi.
                    self.watcher_sospeso = True
                    time.sleep(2.0)
                    continue
                self.watcher_sospeso = False
                if not self.cfg.incoming_auto_answer or (self.cfg.call_transport or "").lower() == "off":
                    time.sleep(2.0)
                    continue
                if self._wait_for_incoming(timeout=2.0):
                    self._handle_incoming_call()

        t = threading.Thread(target=_watch, name="incoming-watcher", daemon=True)
        t.start()
        return t

    def hangup(self) -> dict:
        """Termina la chiamata corrente e ferma la sessione."""
        with self._session_lock:
            session = self._session
        if session is not None:
            session.stop()
        try:
            self.phone.hangup()
            return {"status": "ok"}
        except PhoneError as e:
            return {"status": "error", "message": str(e)}

    def status(self) -> dict:
        """Stato: sessione attiva + stato telefono + modelli Handy."""
        with self._session_lock:
            active = self._session is not None
        out: dict = {"session_active": active}
        try:
            out["phone"] = self.phone.status()
        except PhoneError as e:
            out["phone"] = {"error": str(e)}
        try:
            out["handy"] = self.handy.models_status()
        except HandyError as e:
            out["handy"] = {"error": str(e)}
        return out

    def voice_status(self) -> dict:
        """Chi la voce dell'altra persona sulla chiamata in corso ha riconosciuto (tadamoo/speech/voiceid.py) - {"active": False}
        senza chiamata in corso."""
        with self._session_lock:
            s = self._session
        if s is None:
            return {"active": False}
        found = s.last_identity
        identity = None if not found else {"contact_id": found["contact"]["id"], "name": found["contact"]["name"],
                                            "score": found["score"], "confident": found["confident"]}
        return {"active": True, "channel": s._voice_channel, "identity": identity}

    def voice_confirm(self, contact_id: str) -> str:
        """Arruola l'audio recente della chiamata in corso su `contact_id` - "" se riuscito, altrimenti il perche'."""
        with self._session_lock:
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
        except Exception as e:  # noqa: BLE001 - riportato alla GUI come testo, non un 500
            return str(e)
        return ""

    # --- driver interni ---------------------------------------------------

    def _drive_outgoing_call(
        self, number: str, voice: str, lang: str, stt_model: str | None,
        brain=None,
    ) -> None:
        try:
            # 1. COMPONI SUBITO: il caricamento dei motori (decine di secondi) non
            # deve ritardare la composizione, altrimenti il chiamato non squilla
            # per un minuto e riaggancia. La chiamata parte, i modelli si scaldano
            # mentre suona.
            try:
                self.phone.call(number)
            except PhoneError as e:
                log.error("chiamata fallita: %s", e)
                return
            log.info("Chiamata OUTGOING a %s: composta, scaldo i motori mentre squilla", number)

            # 2. carica i motori voce IN PARALLELO (mentre il telefono squilla)
            prep: dict = {"ok": False, "err": None}

            def _carica_motori() -> None:
                try:
                    r = self._load_models(stt_model=stt_model, tts=True)
                    prep["ok"] = (r.get("status") != "error")
                    prep["err"] = r.get("message")
                except Exception as e:  # noqa: BLE001
                    prep["err"] = str(e)
            tload = threading.Thread(target=_carica_motori, name="call-prepare", daemon=True)
            tload.start()

            # 3. attendi che diventi attiva (l'utente risponde)
            if not self._wait_for_state("OFFHOOK", timeout=60):
                log.warning("La chiamata non e' diventata attiva entro il timeout")
                self._safe_hangup()
                return
            log.info("Chiamata OUTGOING attiva (OFFHOOK)")

            # 4. assicura i motori pronti (il caricamento parallelo deve finire)
            tload.join(timeout=120)
            if not prep["ok"]:
                log.error("motori voce non pronti: %s", prep.get("err"))
                self._safe_hangup()
                return

            # 5. risolvi i device audio HFP ORA: il canale SCO è attivo solo a
            # chiamata in corso, e gli endpoint WDM-KS del telefono compaiono/si
            # aprono solo adesso — risolverli prima (a riposo) fallisce.
            try:
                in_idx, out_idx, rate = self._resolve_devices()
            except RuntimeError as e:
                log.error("device HFP non risolti: %s", e)
                self._safe_hangup()
                return

            # 6. esegui la sessione di streaming
            self._run_session(in_idx, out_idx, rate, voice, lang,
                              direction="OUTGOING", number=number, brain=brain)
        finally:
            # un brain esterno resterebbe in attesa per sempre su un early
            # return (prepare/device/chiamata falliti): va avvisato comunque
            _ended = getattr(brain, "call_ended", None)
            if callable(_ended):
                _ended()

    def _handle_incoming_call(self, explicit: bool = False) -> None:
        """Flusso completo per una chiamata in arrivo: prefisso -> lingua,
        carica i modelli, accetta, avvia la sessione. Senza `explicit` (la
        persona ha chiesto di rispondere a questa chiamata) risponde solo se
        la risposta automatica e' accesa."""
        with self._session_lock:
            if self._session is not None:
                log.warning("Chiamata in arrivo ignorata: sessione gia' attiva")
                return

        if not explicit and not self._rang_enough():
            return

        # 1. numero del chiamante -> lingua/voce dal prefisso internazionale
        try:
            number = self.phone.status().get("number", "")
        except PhoneError as e:
            log.error("status() fallito: %s", e)
            return
        lang, voice = voice_lang_for_number(
            number, self.cfg.default_lang, call_voice(self.cfg, self.cfg.default_voice)
        )
        log.info("Chiamata in arrivo da %s -> lingua=%s voce=%s",
                 number or "?", lang, voice)
        brain = None
        if self.gate is not None:
            plan = self.gate.incoming(number, "android", explicit)
            if plan is None:
                return
            brain = plan.brain
        elif not explicit and not self.cfg.incoming_auto_answer:
            return
        try:
            self._answer_incoming(number, lang, voice, brain)
        finally:
            ended = getattr(brain, "call_ended", None)
            if callable(ended):
                ended()

    def _rang_enough(self) -> bool:
        """True when the call has rung as many times as the settings say and is still ringing: the person had their chance to answer first. A phone
        that does not count its rings (adb) is waited for by the clock."""
        need = max(1, int(getattr(self.cfg, "incoming_answer_after_rings", 4) or 1))
        start = time.monotonic()
        while True:
            try:
                status = self.phone.status()
            except PhoneError:
                return False
            if status.get("state") != "RINGING":
                return False                                    # answered on the phone, or stopped ringing
            rings = status.get("rings")
            if rings is not None:
                if rings >= need:
                    return True
            elif time.monotonic() - start >= need * RING_SECONDS:
                return True
            time.sleep(self.cfg.poll_status_interval_s)

    def _answer_incoming(self, number: str, lang: str, voice: str, brain) -> None:
        # 2. carica i modelli in VRAM
        try:
            result = self._load_models(tts=True)
            if result.get("status") == "error":
                log.error("prepare fallito: %s", result.get("message"))
                return
        except HandyError as e:
            log.error("prepare fallito: %s", e)
            return

        # 3. risolvi i device audio HFP
        try:
            in_idx, out_idx, rate = self._resolve_devices()
        except RuntimeError as e:
            log.error("device HFP non risolti: %s", e)
            return

        # 4. accetta la chiamata
        try:
            self.phone.answer()
        except PhoneError as e:
            log.error("answer fallito: %s", e)
            return
        if not self._wait_for_state("OFFHOOK", timeout=15):
            log.warning("La chiamata non e' diventata attiva dopo answer()")
            self._safe_hangup()
            return

        # 5. esegui la sessione di streaming
        self._run_session(in_idx, out_idx, rate, voice, lang,
                          direction="INCOMING", number=number, brain=brain)

    def _wait_for_incoming(self, timeout: float | None) -> bool:
        """Attende RINGING + direction INCOMING. `timeout=None` = indefinito."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while deadline is None or time.monotonic() < deadline:
            try:
                st = self.phone.status()
            except PhoneError:
                time.sleep(self.cfg.poll_status_interval_s)
                continue
            if st.get("state") == "RINGING" and st.get("direction") == "INCOMING":
                return True
            time.sleep(self.cfg.poll_status_interval_s)
        return False

    def _run_session(
        self,
        in_idx: int,
        out_idx: int,
        rate: int,
        voice: str,
        lang: str,
        *,
        direction: str,
        number: str = "",
        brain=None,
    ) -> None:
        """Avvia una sessione di streaming.

        `brain` scavalca `self.brain` per questa sessione (chiamate esterne).
        """
        # Prenota lo slot sessione ATOMICAMENTE prima di qualunque lavoro: una
        # outgoing (dal control server) e una incoming (dal watcher) concorrenti
        # passerebbero entrambe il check "sessione attiva" fatto altrove e la
        # seconda sovrascriverebbe `_session`, rendendo la prima non piu'
        # raggiungibile da hangup()/status().
        with self._session_lock:
            if self._session is not None or self._session_busy:
                log.warning("Sessione gia' attiva/in avvio: abbandono la nuova (%s)",
                            direction)
                return
            self._session_busy = True

        session: CallSession | None = None
        try:
            brain_for_session = brain if brain is not None else self.brain

            session = CallSession(
                self.call_cfg, brain_for_session, in_idx, out_idx, rate, voice, lang,
                self.phone, audio_factory=self.radio.audio_io if self.radio is not None else None,
                voice_engine=self.cfg.call_voice_engine if voice == self.cfg.call_voice else "", half_duplex=self.cfg.call_duplex == "half")
            with self._session_lock:
                self._session = session
            session.run()
        except Exception as e:  # noqa: BLE001
            # Senza questo guard un'eccezione (es. device HFP sparito) lascerebbe
            # la telefonata attiva senza bridge e senza riaggancio.
            log.error("Sessione %s fallita: %s", direction, e)
            self._safe_hangup()
        finally:
            with self._session_lock:
                if self._session is session:
                    self._session = None
                self._session_busy = False

    def _resolve_devices(self) -> tuple[int, int, int]:
        if self.radio is not None:
            from .bumble_phone import SCO_RATE
            return None, None, SCO_RATE                      # the radio carries the audio: no sound device to find
        in_idx = self.cfg.hfp_input_device
        out_idx = self.cfg.hfp_output_device
        if in_idx is None or out_idx is None:
            # Il nome BT arriva dal telefono stesso (GET /identify): lega
            # l'endpoint audio al telefono che sta davvero gestendo la chiamata.
            auto_in, auto_out = find_hfp_devices(self.phone.bt_name)
            in_idx = auto_in if in_idx is None else in_idx
            out_idx = auto_out if out_idx is None else out_idx
        rate = negotiate_sample_rate(in_idx, out_idx, self.cfg.sample_rate)
        return in_idx, out_idx, rate

    def _wait_for_state(self, target: str, timeout: float) -> bool:
        """Polla /status finche' lo stato == `target`. False su timeout, o su
        IDLE ma solo DOPO che la chiamata e' partita.

        Subito dopo `phone.call()` lo stato e' ancora IDLE per un istante (il
        TelecomManager non l'ha ancora portato a DIALING): trattare quell'IDLE
        iniziale come "caduta" faceva abortire la chiamata nello stesso secondo.
        Si aspetta di vedere DIALING/RINGING/OFFHOOK prima di considerare IDLE
        una chiusura."""
        deadline = time.monotonic() + timeout
        partita = False
        while time.monotonic() < deadline:
            try:
                state = self.phone.status().get("state")
            except PhoneError as e:
                log.error("status() fallito: %s", e)
                state = None
            if state == target:
                return True
            if state in ("DIALING", "RINGING", "OFFHOOK"):
                partita = True
            if target == "OFFHOOK" and state == "IDLE" and partita:
                return False
            time.sleep(self.cfg.poll_status_interval_s)
        return False

    def _safe_hangup(self) -> None:
        try:
            self.phone.hangup()
        except PhoneError as e:
            log.error("hangup() fallito: %s", e)
