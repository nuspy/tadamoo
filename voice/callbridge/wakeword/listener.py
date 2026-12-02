"""The microphone, the cascade and what a hit opens.

Every 80 ms of audio goes through: the level against the room's own noise floor (always, almost free); Silero's voice detection (only while the
level is above the floor); the features and the network (only while there is voice, and for one second after). The audio of the last 3 s is
kept, so the features start with the beginning of the phrase. A hit opens the session the person chose, as its hotkey would, unless a session
is already running; with `owner_only` the voice of the last 2.5 s must first match the contact marked as the owner (tadamoo/speech/voiceid.py).
Nothing is processed while a session, a dictation or a recording for the training is running."""
from __future__ import annotations

import collections
import logging
import queue
import threading
import time

import numpy as np

from .features import CHUNK, CLIP_SAMPLES, RATE, Features, Stream
from .head import Head

log = logging.getLogger("callbridge.wakeword")

ACTIONS = {"direct_voice": ("direct", False), "harness_voice": ("harness", False), "direct_avatar": ("direct", True), "harness_avatar": ("harness", True)}
RING_S = 3.0
HANGOVER_S = 1.0
COOLDOWN_S = 3.0
OWNER_S = 2.5
MIN_LEVEL = 0.004
FLOOR_FACTOR = 3.0
FLOOR_RISE = 0.01
VAD_WIN = 512


def threshold(sensitivity: float) -> float:
    """The network's score that counts as a hit: higher sensitivity, lower threshold."""
    return float(min(0.95, max(0.05, 1.0 - sensitivity)))


class Cascade:
    """The decision part, without the microphone: chunks of 80 ms in, a hit (the audio around it) or None out. Counts what each stage did."""

    def __init__(self, features: Features, head: Head, sensitivity: float, vad=None):
        self.stream = Stream(features)
        self.head = head
        self.thr = threshold(sensitivity)
        self.vad = vad
        self.ring = collections.deque(maxlen=int(RING_S * RATE / CHUNK))
        self.floor = 0.0
        self.voice_until = 0.0
        self.active = False
        self.cool_until = 0.0
        self.vad_rest = np.zeros(0, np.float32)
        self.stats = {"chunks": 0, "loud": 0, "voice": 0, "net": 0, "net_ms": 0.0, "last_score": 0.0, "peak": 0.0, "peak_at": 0.0}

    def _is_voice(self, chunk: np.ndarray) -> bool:
        if self.vad is None:
            return True
        x = np.concatenate([self.vad_rest, chunk])
        probs = []
        while len(x) >= VAD_WIN:
            probs.append(self.vad.prob(x[:VAD_WIN]))
            x = x[VAD_WIN:]
        self.vad_rest = x
        return bool(probs) and max(probs) > 0.5

    def feed(self, chunk: np.ndarray, now: float) -> np.ndarray | None:
        s = self.stats
        s["chunks"] += 1
        self.ring.append(chunk)
        level = float(np.sqrt(np.mean(chunk ** 2)))
        # the floor follows the quietest recent level: down at once, up slowly, so a steady noise becomes the floor
        self.floor = level if self.floor == 0 or level < self.floor else self.floor + FLOOR_RISE * (level - self.floor)
        loud = level > max(MIN_LEVEL, FLOOR_FACTOR * self.floor)
        if loud:
            s["loud"] += 1
        if loud and self._is_voice(chunk):
            s["voice"] += 1
            self.voice_until = now + HANGOVER_S
        elif not loud and self.vad is not None and now > self.voice_until:
            self.vad.reset()
            self.vad_rest = np.zeros(0, np.float32)
        if now > self.voice_until:
            self.active = False
            return None
        t0 = time.perf_counter()
        if not self.active:
            self.active = True
            self.stream.prime(np.concatenate(self.ring)[-CLIP_SAMPLES:])
        else:
            self.stream.push(chunk)
        if not self.stream.ready():
            return None
        score = self.head.score(self.stream.window())
        s["net"] += 1
        s["net_ms"] += (time.perf_counter() - t0) * 1000
        s["last_score"] = score
        if score >= s["peak"] or now - s["peak_at"] > 5:
            s["peak"], s["peak_at"] = score, now
        if score >= self.thr and now >= self.cool_until:
            self.cool_until = now + COOLDOWN_S
            return np.concatenate(self.ring)[-int(OWNER_S * RATE):]
        return None


class WakeListener:
    """The running listener. `session` has start_session(mode, avatar, brain) and session_state(); `busy()` says whether something else uses
    the microphone (a dictation, a recording)."""

    def __init__(self, cfg, features: Features, head: Head, session, vad=None, owner_check=None, busy=lambda: False, open_mic=None):
        self.cfg = cfg
        self.action = cfg.wake_action
        self.owner_only = bool(cfg.wake_owner_only)
        self.session = session
        self.owner_check = owner_check
        self.busy = busy
        self.cascade = Cascade(features, head, cfg.wake_sensitivity, vad)
        self._open_mic = open_mic or self._sounddevice
        self._q: queue.Queue = queue.Queue(maxsize=50)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._mic = None
        self.hits = 0
        self.last_hit: dict | None = None
        self.last_clip: np.ndarray | None = None
        self.error = ""

    def _sounddevice(self, callback):
        import sounddevice as sd
        return sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=CHUNK, device=self.cfg.ptt_input_device,
                              callback=lambda indata, frames, t, status: callback(indata[:, 0].copy()))

    def _on_audio(self, chunk: np.ndarray) -> None:
        try:
            self._q.put_nowait(chunk)
        except queue.Full:
            pass

    def start(self) -> None:
        self._mic = self._open_mic(self._on_audio)
        self._mic.start()
        self._thread = threading.Thread(target=self._run, name="wake-listener", daemon=True)
        self._thread.start()
        log.info("wake phrase listening: %s, threshold %.2f, owner only %s", self.action, self.cascade.thr, self.owner_only)

    def stop(self) -> None:
        self._stop.set()
        if self._mic is not None:
            try:
                self._mic.stop()
                self._mic.close()
            except Exception as e:  # noqa: BLE001
                log.debug("wake: microphone close: %s", e)
        if self._thread is not None:
            self._thread.join(2)

    def _paused(self) -> bool:
        try:
            if self.busy():
                return True
            return bool(self.session.session_state().get("active"))
        except Exception:  # noqa: BLE001 (a session that cannot say counts as running)
            return True

    def _run(self) -> None:
        pending = np.zeros(0, np.float32)
        checked, paused = 0.0, False
        while not self._stop.is_set():
            try:
                data = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            now = time.monotonic()
            if now - checked > 0.5:
                checked, paused = now, self._paused()
            if paused:
                pending = np.zeros(0, np.float32)
                self.cascade.active = False
                continue
            pending = np.concatenate([pending, data])
            while len(pending) >= CHUNK:
                chunk, pending = pending[:CHUNK], pending[CHUNK:]
                try:
                    clip = self.cascade.feed(chunk, now)
                except Exception as e:  # noqa: BLE001 (a failing step is reported, the listener keeps listening)
                    self.error = str(e)
                    log.warning("wake: %s", e)
                    continue
                if clip is not None:
                    self.hits += 1
                    self.last_clip = clip
                    threading.Thread(target=self._hit, args=(clip, self.cascade.stats["last_score"]), name="wake-hit", daemon=True).start()

    def _hit(self, clip: np.ndarray, score: float) -> None:
        hit = {"at": time.time(), "score": round(score, 3), "result": ""}
        self.last_hit = hit
        if self.owner_only:
            ok, why = self.owner_check(clip) if self.owner_check else (False, "no_owner_check")
            if not ok:
                hit["result"] = why
                log.info("wake phrase heard (%.2f) but not opened: %s", score, why)
                return
        brain, avatar = ACTIONS[self.action]
        ok, detail = self.session.start_session("half", avatar=avatar, brain=brain)
        hit["result"] = "opened" if ok else detail
        log.info("wake phrase heard (%.2f): %s", score, hit["result"])

    def status(self) -> dict:
        s = self.cascade.stats
        n = max(1, s["chunks"])
        return {"listening": self._thread is not None and self._thread.is_alive(), "action": self.action, "threshold": self.cascade.thr,
                "owner_only": self.owner_only, "hits": self.hits, "last_hit": self.last_hit, "score": round(s["last_score"], 3),
                "peak": round(s["peak"], 3), "loud_share": round(s["loud"] / n, 3), "voice_share": round(s["voice"] / n, 3),
                "net_runs": s["net"], "net_ms": round(s["net_ms"] / max(1, s["net"]), 3), "error": self.error}
