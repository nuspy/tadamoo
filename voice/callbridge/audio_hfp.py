"""I/O audio sull'endpoint Bluetooth HFP del telefono (host Windows).

- downlink (input): la voce dell'interlocutore -> verso lo STT
- uplink (output): la voce sintetizzata dal TTS -> verso la chiamata

Il link SCO si attiva quando si aprono gli stream: e' normale che il device
sia silenzioso finche' non c'e' una chiamata attiva instradata al PC.
"""

from __future__ import annotations

import collections
import logging
import queue
import threading
import time
from pathlib import Path

import numpy as np
import soxr

from . import ks_native

log = logging.getLogger("callbridge.audio")
#: the speakers' level above which a device underflow is counted: one while the voice plays, not in the silence between answers
SPEAKING_LEVEL = 0.005


class _LazySounddevice:
    """`sounddevice` on first use: importing it initializes PortAudio, which a service in standby must not do."""

    def __getattr__(self, name):
        import sounddevice
        return getattr(sounddevice, name)


sd = _LazySounddevice()

# Pattern specifici del telefono target: hanno priorita' nell'autodetect.
# Solo modelli di TELEFONO (non "andrea", che e' anche negli auricolari Buds):
# l'endpoint HFP che serve e' quello del telefono in chiamata, non delle cuffie.
PHONE_NAME_HINTS = ("s25", "s21", "ultra", "galaxy")
# Pattern HFP generici (fallback se il telefono target non e' identificato).
HFP_NAME_HINTS = ("hands-free", "headset", "hands free")
# L'A2DP non porta il microfono: inutilizzabile per le chiamate.
EXCLUDE_HINTS = ("a2dp", "stereo")
# Quanto resta, a ogni blocco, del livello di cio' che le casse hanno suonato: l'eco rientra con ritardo e coda.
OUT_LEVEL_DECAY = 0.7
ECHO_SPAN_S = (0.05, 0.7)        # the speakers' blocks whose echo can be reaching the microphone now (device and room delay)


def find_hfp_devices(bt_name: str = "") -> tuple[str, str]:
    """Ritorna (capture_path, render_path) dei filtri Kernel Streaming HFP.

    Gli endpoint HFP del telefono su Windows esistono SOLO come device Kernel
    Streaming (driver ``bthhfenum``), NON come endpoint Core Audio/sounddevice
    (PortAudio non li apre: -9996/-9999). Si passano quindi i PATH KS, che
    `HfpAudioIO` riconosce (str -> backend nativo). Solleva RuntimeError se non
    trova la coppia.

    `bt_name` e' il nome Bluetooth dichiarato dal telefono (es. "Andrea's S21
    Ultra"): Windows chiama i suoi endpoint "<nome BT> Hands-Free HF Audio",
    quindi passarlo individua il telefono giusto anche se ne sono appaiati
    piu' d'uno, e senza una lista di modelli cablata nel codice. Senza nome si
    ripiega sull'euristica per modelli noti."""
    return ks_native.find_hfp_paths(bt_name or None)


def negotiate_sample_rate(in_idx: int, out_idx: int, preferred: int) -> int:
    """Ritorna il primo sample rate supportato tra `preferred` e 8 kHz.

    Verifica ANCHE il fallback a 8000 Hz: se non e' supportato non si ripiega
    "alla cieca" (l'errore emergeva dopo, all'apertura degli stream, con un
    messaggio meno chiaro) ma si solleva un RuntimeError esplicito.
    """
    # Device KS (path str): leggi dal pin il sample rate REALE dell'HFP del
    # telefono connesso (wideband 16 kHz o narrowband 8 kHz), cosi' il prodotto
    # si adatta da solo al modello.
    if isinstance(in_idx, str) or isinstance(out_idx, str):
        try:
            _, cap_rates = ks_native.probe_pin(in_idx, 2)
            _, ren_rates = ks_native.probe_pin(out_idx, 1)
            common = set(cap_rates) & set(ren_rates)
            if preferred in common:
                return preferred
            if common:
                return max(common)
        except Exception as e:  # noqa: BLE001
            log.warning("probe del sample rate HFP fallito (%s): uso %d Hz", e, preferred)
        return preferred
    last_err: Exception | None = None
    for rate in (preferred, 8000):
        try:
            sd.check_input_settings(device=in_idx, samplerate=rate, channels=1)
            sd.check_output_settings(device=out_idx, samplerate=rate, channels=1)
            if rate != preferred:
                log.warning("%d Hz non supportato su HFP, uso %d Hz (narrowband)",
                            preferred, rate)
            return rate
        except Exception as e:  # noqa: BLE001
            last_err = e
    raise RuntimeError(
        f"Nessun sample rate utilizzabile sui device HFP "
        f"(provati {preferred} e 8000 Hz): {last_err}")


def resample(samples: np.ndarray, from_rate: int, to_rate: int) -> np.ndarray:
    """Ricampiona audio mono float32 da `from_rate` a `to_rate` (soxr, alta qualita')."""
    if from_rate == to_rate:
        return samples
    return soxr.resample(samples, from_rate, to_rate).astype(np.float32)


class HfpAudioIO:
    """Apre gli stream HFP e fornisce read (downlink) / write (uplink) a blocchi.

    Uso:
        with HfpAudioIO(in_idx, out_idx, rate, block_ms) as io:
            chunk = io.read()          # np.ndarray float32 mono
            io.write(tts_chunk)        # np.ndarray float32 mono
    """

    def __init__(self, in_idx: int, out_idx: int, sample_rate: int, block_ms: int,
                 aec=None, gain=None, dump: "tuple[str, float] | None" = None) -> None:
        self.in_idx = in_idx
        self.out_idx = out_idx
        self.sample_rate = sample_rate
        self._block_ms = block_ms
        self.block_frames = int(sample_rate * block_ms / 1000)
        #: Cancellatore d'eco (callbridge/echo.py), se acceso. Questo e' il punto naturale dove
        #: metterlo: qui passano sia cio' che esce (il riferimento) sia cio'
        #: che entra, e sono gli unici due segnali che servono. None = il
        #: microfono passa com'e', che e' il comportamento storico.
        #: With it the device streams run in 10 ms blocks, as a browser runs them: the reference and the microphone reach it frame by
        #: frame as they happen, and read() still hands out block_frames.
        self._aec = aec
        #: The output gain (duplex_engine.Ducking), applied where the audio leaves for the speakers: lowering the voice takes effect
        #: at the next device block, not after what is already queued. paused: the speakers play silence and the queue waits.
        self._gain = gain
        self.paused = False
        self._dev_frames = (sample_rate // 100) if aec is not None else self.block_frames
        self._in_acc = np.zeros(0, dtype=np.float32)
        self._in_acc_sq = 0.0
        #: device timing (seconds): output buffer to the speakers, microphone to the callback; their sum is the canceller's delay
        self._render_delay = 0.0
        self._capture_delay = 0.0
        #: (folder, seconds): the raw microphone, what went to the speakers and the cleaned microphone of the first seconds, written as
        #: WAV files at the end (tuning the canceller on a real room)
        self._dump = dump
        self._dump_parts = {"mic": [], "speakers": [], "clean": []}
        self._dump_left = {k: int(dump[1] * sample_rate) if dump else 0 for k in self._dump_parts}
        self._istream: sd.InputStream | None = None
        self._ostream: sd.OutputStream | None = None
        # CALLBACK mode, non blocking. Gli endpoint Bluetooth HFP del telefono
        # su Windows esistono solo sotto l'host API WDM-KS, che PortAudio NON
        # apre in modalità blocking ("Blocking API not supported yet",
        # PaErrorCode -9999). In callback sì: gli stream sono guidati da
        # PortAudio e read()/write() passano da code, senza cambiare l'interfaccia
        # per l'orchestrator.
        self._in_q: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=64)
        self._out_buf = np.zeros(0, dtype=np.float32)  # uplink sounddevice (float)
        self._out_bytes = bytearray()  # uplink KS: PCM int16 gia' pronto (no numpy nel TX)
        self._out_lock = threading.Lock()
        # Backend: se i device sono PATH (str) è l'HFP del telefono, che su
        # Windows si apre solo via Kernel Streaming nativo (sounddevice/PortAudio
        # non lo vede). Se sono indici (int) è un device locale via sounddevice.
        self._ks = isinstance(in_idx, str) or isinstance(out_idx, str)
        self._cap: "ks_native.KsStream | None" = None
        self._ren: "ks_native.KsStream | None" = None
        self._tx_run = False
        self._tx_thread: threading.Thread | None = None
        #: diagnostica uplink: blocchi scritti e underrun (silenzio per buffer vuoto)
        self._tx_writes = 0
        self._tx_underruns = 0
        #: times the sound card itself ran dry while the voice played (output) or dropped microphone audio (input): PortAudio says so in
        #: the callbacks' status; the audio handed over can be whole and still crackle there
        self._glitches: dict = {"output underflow": collections.deque(maxlen=5000), "input overflow": collections.deque(maxlen=5000)}
        #: Livello (rms) del microfono prima del cancellatore, e di cio' che le casse hanno suonato negli ultimi blocchi (cala
        #: blocco dopo blocco): dal loro rapporto si capisce se sopra la voce parla la persona o rientra l'eco.
        self.mic_rms = 0.0
        self.out_level = 0.0
        #: (time, rms) of the speakers' recent blocks: the echo reaching the microphone now comes from what played a little before
        self._out_hist: "collections.deque" = collections.deque(maxlen=200)

    def _cb_in(self, indata, frames, time_info, status) -> None:  # noqa: ARG002
        if status and status.input_overflow:
            self._glitches["input overflow"].append(time.time())
        x = indata[:, 0].copy()
        if self._aec is None:
            self.mic_rms = float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0
            self._queue_in(x)
            return
        try:
            self._capture_delay = max(0.0, float(time_info.currentTime - time_info.inputBufferAdcTime))
        except Exception:  # noqa: BLE001 - a host API without timing: the canceller finds the delay by itself
            pass
        self._in_acc_sq += float(np.sum(np.square(x)))
        cleaned = self._aec.capture(x)
        self._keep("mic", x)
        self._keep("clean", cleaned)
        self._in_acc = np.concatenate([self._in_acc, cleaned])
        if self._in_acc.size >= self.block_frames:
            block, self._in_acc = self._in_acc[:self.block_frames], self._in_acc[self.block_frames:]
            self.mic_rms = float(np.sqrt(self._in_acc_sq / self.block_frames))
            self._in_acc_sq = 0.0
            self._aec.set_delay_ms((self._capture_delay + self._render_delay) * 1000)
            self._queue_in(block)

    def _log_glitches(self) -> None:
        """One line per kind at the end: how many times, and when the bursts were (within a second of each other), to match what was heard."""
        for kind, times in self._glitches.items():
            if not times:
                continue
            bursts: list = []
            for t in times:
                if bursts and t - bursts[-1][1] < 1.0:
                    bursts[-1][1], bursts[-1][2] = t, bursts[-1][2] + 1
                else:
                    bursts.append([t, t, 1])
            shown = ", ".join(f"{time.strftime('%H:%M:%S', time.localtime(a))} x{n}" for a, _b, n in bursts[:20])
            log.warning("audio device: %d %s while the voice played, %d bursts: %s%s", len(times), kind, len(bursts), shown,
                        " ..." if len(bursts) > 20 else "")

    def _keep(self, kind: str, x: np.ndarray) -> None:
        left = self._dump_left.get(kind, 0)
        if left > 0:
            part = np.array(x[:left], dtype=np.float32)
            self._dump_parts[kind].append(part)
            self._dump_left[kind] = left - part.size

    def _write_dump(self) -> None:
        if not self._dump or not any(self._dump_parts.values()):
            return
        import time as _time
        import wave
        folder = Path(self._dump[0])
        folder.mkdir(parents=True, exist_ok=True)
        stamp = _time.strftime("%Y%m%d-%H%M%S")
        for kind, parts in self._dump_parts.items():
            if not parts:
                continue
            pcm = (np.clip(np.concatenate(parts), -1.0, 1.0) * 32767).astype("<i2")
            with wave.open(str(folder / f"{stamp}-{kind}.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(self.sample_rate)
                w.writeframes(pcm.tobytes())
        log.info("echo canceller recording written to %s (%s-*.wav, delay %s ms)", folder, stamp, getattr(self._aec, "delay_ms", None))

    def _queue_in(self, x: np.ndarray) -> None:
        try:
            self._in_q.put_nowait(x)
        except queue.Full:
            pass  # il consumatore è indietro: si scarta questo blocco

    def _cb_out(self, outdata, frames, time_info, status) -> None:  # noqa: ARG002
        if status and status.output_underflow and self.out_level > SPEAKING_LEVEL:
            self._glitches["output underflow"].append(time.time())
        with self._out_lock:
            n = 0 if self.paused else min(frames, len(self._out_buf))
            if n:
                outdata[:n, 0] = self._out_buf[:n]
                self._out_buf = self._out_buf[n:]
            if n < frames:
                outdata[n:, 0] = 0.0  # underrun: silenzio, meglio di un gracchio
        if self._gain is not None:
            outdata[:, 0] = self._gain.applica(outdata[:, 0], self.sample_rate)
        level = float(np.sqrt(np.mean(np.square(outdata[:, 0]))))
        self.out_level = max(level, self.out_level * OUT_LEVEL_DECAY)
        self._out_hist.append((time.monotonic(), level))
        if self._aec is not None:
            # Il riferimento e' cio' che esce ADESSO, silenzio compreso: il cancellatore lo riceve al ritmo delle casse, non quando
            # la frase entra in coda (anche secondi prima che suoni).
            try:
                self._render_delay = max(0.0, float(time_info.outputBufferDacTime - time_info.currentTime))
            except Exception:  # noqa: BLE001
                pass
            self._aec.render(outdata[:, 0])
            self._keep("speakers", outdata[:, 0])

    def _enter_ks(self) -> "HfpAudioIO":
        # Rileva AUTOMATICAMENTE i pin di streaming e il sample rate del telefono
        # connesso: il prodotto gira su molti modelli (wideband 16 kHz o
        # narrowband 8 kHz, con pin id diversi). KsStream tiene piu' pacchetti in
        # volo (ritmo real-time); il RUN ritenta finche' il canale SCO e' pronto.
        cap_pin, cap_rates = ks_native.probe_pin(self.in_idx, 2)   # OUT = downlink
        ren_pin, ren_rates = ks_native.probe_pin(self.out_idx, 1)  # IN  = uplink
        common = set(cap_rates) & set(ren_rates)
        if self.sample_rate not in common:
            rate = (self.sample_rate if self.sample_rate in cap_rates
                    else (max(common) if common else cap_rates[0]))
            log.info("HFP: adatto il sample rate a %d Hz (cap=%s ren=%s)",
                     rate, cap_rates, ren_rates)
            self.sample_rate = rate
            self.block_frames = int(rate * self._block_ms / 1000)
        if self._aec is not None and self._aec.rate != self.sample_rate:
            log.warning("HFP: the line runs at %d Hz, the echo canceller at %d Hz: the microphone goes through as it is",
                        self.sample_rate, self._aec.rate)
            self._aec = None
        self._cap = ks_native.KsStream(self.in_idx, cap_pin, self.sample_rate, 1,
                                       self.block_frames, is_capture=True, npackets=16)
        self._ren = ks_native.KsStream(self.out_idx, ren_pin, self.sample_rate, 1,
                                       self.block_frames, is_capture=False, npackets=16)
        self._ren.prime_render()  # silenzio iniziale: avvia il flusso di uplink
        self._tx_run = True
        self._tx_thread = threading.Thread(target=self._tx_loop, name="hfp-ks-tx",
                                           daemon=True)
        self._tx_thread.start()
        log.info("Stream HFP aperti via Kernel Streaming (rate=%d, block=%d frame)",
                 self.sample_rate, self.block_frames)
        return self

    def _tx_loop(self) -> None:
        """Alimenta l'uplink a ritmo costante. Lavora su PCM int16 gia' pronto
        (`_out_bytes`): niente numpy qui dentro, cosi' l'overhead per blocco resta
        minimo e la scrittura tiene la velocita' piena del device (altrimenti il
        device va in underrun e la voce si spezza). `write_block` e' bloccante sul
        multi-buffer e CADENZA il loop al real-time."""
        nb = self.block_frames * 2  # mono, 16 bit
        silence = bytes(nb)
        while self._tx_run:
            with self._out_lock:
                if len(self._out_bytes) >= nb:
                    chunk = bytes(self._out_bytes[:nb])
                    del self._out_bytes[:nb]
                else:
                    chunk = None
            if chunk is None:
                chunk = silence
                self._tx_underruns += 1
            if self._ren is not None:
                self._ren.write_block(chunk)
                self._tx_writes += 1
            if self._aec is not None:
                self._aec.render(chunk)      # bytes int16: what the line plays now

    def __enter__(self) -> "HfpAudioIO":
        if self._ks:
            return self._enter_ks()
        self._istream = sd.InputStream(
            device=self.in_idx, samplerate=self.sample_rate,
            channels=1, dtype="float32", blocksize=self._dev_frames,
            callback=self._cb_in,
        )
        self._ostream = sd.OutputStream(
            device=self.out_idx, samplerate=self.sample_rate,
            channels=1, dtype="float32", blocksize=self._dev_frames,
            callback=self._cb_out,
        )
        self._istream.start()
        self._ostream.start()
        log.info("Stream HFP aperti in callback mode (rate=%d, block=%d frame)",
                 self.sample_rate, self.block_frames)
        return self

    def __exit__(self, *exc) -> None:
        if self._ks:
            self._tx_run = False
            if self._tx_thread is not None:
                self._tx_thread.join(timeout=1.0)
            for s in (self._cap, self._ren):
                if s is not None:
                    try:
                        s.close()
                    except Exception:  # noqa: BLE001 - cleanup best-effort
                        pass
            self._cap = self._ren = None
            log.info("Stream HFP (KS) chiusi")
            return
        for stream in (self._istream, self._ostream):
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception:  # noqa: BLE001 - cleanup best-effort
                    pass
        self._istream = self._ostream = None
        self._log_glitches()
        try:
            self._write_dump()
        except Exception as e:  # noqa: BLE001 - a recording must not break the session's end
            log.warning("echo canceller recording not written: %s", e)
        log.info("Stream HFP chiusi")

    def read(self) -> np.ndarray:
        """Legge un blocco di downlink (dal callback). float32 mono (block_frames,).

        Timeout: se il device non consegna (SCO non ancora attivo, o silenzio),
        ritorna un blocco di zeri invece di bloccare il ciclo per sempre."""
        if self._ks:
            raw = self._cap.read_block(timeout_ms=1000) if self._cap else None
            if not raw:
                x = np.zeros(self.block_frames, dtype=np.float32)
            else:
                x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                if len(x) < self.block_frames:
                    x = np.concatenate(
                        [x, np.zeros(self.block_frames - len(x), dtype=np.float32)])
                elif len(x) > self.block_frames:
                    x = x[:self.block_frames]
            if self._aec is not None:
                self.mic_rms = float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0
                x = self._aec.capture(x)
            return x
        try:
            return self._in_q.get(timeout=1.0)          # already through the canceller, in the input callback
        except queue.Empty:
            return np.zeros(self.block_frames, dtype=np.float32)

    def recent_out(self, oldest_s: float = ECHO_SPAN_S[1], newest_s: float = ECHO_SPAN_S[0]) -> float:
        """The loudest the speakers played between `oldest_s` and `newest_s` ago: what can be coming back into the microphone now."""
        now = time.monotonic()
        return max((lv for t, lv in list(self._out_hist) if newest_s <= now - t <= oldest_s), default=0.0)

    def pause(self) -> None:
        """The speakers stop where they are; what is queued waits for resume()."""
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    def pending_s(self) -> float:
        """Secondi di uplink gia' accodati e non ancora suonati."""
        with self._out_lock:
            n = len(self._out_bytes) // 2 if self._ks else len(self._out_buf)
        return n / float(self.sample_rate or 16000)

    def clear_out(self) -> None:
        """Scarta l'uplink non ancora suonato (interruzione della risposta)."""
        with self._out_lock:
            if self._ks:
                self._out_bytes = bytearray()
            else:
                self._out_buf = np.zeros(0, dtype=np.float32)

    def write(self, samples: np.ndarray) -> None:
        """Accoda un blocco di uplink (lo consuma il callback). float32 mono. Il cancellatore d'eco lo riceve quando il callback lo
        suona, non qui."""
        if self._ks:
            # Converti QUI (nel thread produttore) in PCM int16: il thread TX
            # deve restare senza numpy per tenere il ritmo del device. The gain goes here too, for the same reason.
            if self._gain is not None:
                samples = self._gain.applica(np.asarray(samples, dtype=np.float32).ravel(), self.sample_rate)
            pcm = (np.clip(samples.ravel(), -1.0, 1.0) * 32767).astype(np.int16)
            with self._out_lock:
                self._out_bytes += pcm.tobytes()
            return
        with self._out_lock:
            self._out_buf = np.concatenate(
                [self._out_buf, samples.astype(np.float32).ravel()])
