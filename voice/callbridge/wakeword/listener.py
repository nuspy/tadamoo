"""The microphone, the cascade and what a hit opens.

Every 80 ms of audio goes through: the level against the room's own noise floor (always, almost free); Silero's voice detection (only while the
level is above the floor); the features and the network (only while there is voice, and for one second after). The audio of the last 3 s is
kept, so the features start with the beginning of the phrase. A hit opens the session the person chose, as its hotkey would, unless a session
is already running; with `owner_only` the voice of the last 2.5 s must first match the contact marked as the owner (tadamoo/speech/voiceid.py).
The last 1.2 s are also transcribed (language detected, level as it is), and the session opens only when the recognizer heard the phrase's last
or first word in them, as written or misheard ("Sean", "Heishan", "Hei"): the network is the cheap first filter, the recognizer the second. The
recognizer is often wrong on a short phrase, so a hit it did not confirm is not final: the phrase heard again within 8 s opens the session.
After a hit the listener keeps the audio until the next pause (at most 10 s): what was said after the phrase is transcribed and becomes the
session's first request ("Hey Shan, what time is it?"); with nothing after it, the session greets so the person knows it listens. The session
closes by itself after `wake_idle_s` seconds with nobody speaking. Nothing is processed while a session, a dictation or a recording for the
training is running."""
from __future__ import annotations

import collections
import difflib
import logging
import queue
import re
import threading
import time

import numpy as np

from .features import CHUNK, CLIP_SAMPLES, RATE, Features, Stream
from .head import Head

log = logging.getLogger("callbridge.wakeword")

# the brain follows "Who answers" (Settings > Voice/Avatar > Common); the action says only whether the avatar comes too
ACTIONS = {"voice": ("", False), "avatar": ("", True)}
RING_S = 3.0
HANGOVER_S = 1.0
COOLDOWN_S = 3.0
OWNER_S = 2.5
FOLLOW_PAUSE_S = 0.8                    # the pause that ends what is said after the phrase
FOLLOW_MAX_S = 10.0
FOLLOW_MIN_VOICE_S = 0.6                # less voice than this after the phrase: nothing was asked, the session greets
FOLLOW_SETTLE_S = 0.8                   # after a hit the phrase may still be ending: what follows is kept once the score drops, or after this
MIN_LEVEL = 0.004
FLOOR_FACTOR = 3.0
FLOOR_RISE = 0.01
VAD_WIN = 512
CONFIRM_LIKE = 0.7                      # how alike a word the recognizer wrote and a word of the phrase must be
CONFIRM_S = 1.2                         # the last seconds of the hit that are transcribed
CONFIRM_RETRY_S = 8.0                   # a hit the recognizer did not confirm opens the session when the phrase is heard again within this time
HEY_FORMS = {"hei", "ehi", "hej", "hay"}   # how the recognizer writes a "hey"


def _words(text: str) -> list[str]:
    """The words of `text` in lower case, with the Italian spelling of the English "sh" ("scian") folded to it."""
    words = ["".join(c for c in w if c.isalnum()) for w in str(text).lower().split() if any(c.isalnum() for c in w)]
    return [re.sub(r"sc(?=[ie])", "sh", w) for w in words]


def heard_phrase(text: str, phrase: str) -> bool:
    """Whether `text`, as a recognizer wrote it, holds the last word of `phrase` or its first one: spelt so, inside a joined word ("heishan"), or alike
    enough to be a mishearing ("sean", "shawn", "chan"; "hei", "ehi"). A short phrase said alone is rarely written whole: "Hey, Sam" is a hit."""
    words = _words(phrase)
    if not words:
        return True
    targets = {words[-1], words[0]}
    for w in _words(text):
        for target in targets:
            if target in w or (len(w) >= 3 and w in target) or difflib.SequenceMatcher(None, w, target).ratio() >= CONFIRM_LIKE:
                return True
        if words[0] == "hey" and w in HEY_FORMS:
            return True
    return False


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

    def __init__(self, cfg, features: Features, head: Head, session, vad=None, owner_check=None, busy=lambda: False, open_mic=None, transcribe=None,
                 ready=None):
        self.cfg = cfg
        self.action = cfg.wake_action
        self.owner_only = bool(cfg.wake_owner_only)
        self.session = session
        self.owner_check = owner_check
        self.busy = busy
        self.cascade = Cascade(features, head, cfg.wake_sensitivity, vad)
        self.transcribe = transcribe or self._whisper
        self.transcribe_phrase = transcribe or self._whisper_detecting       # the phrase is often English in an Italian house: the language is not forced
        self.ready = ready or (lambda: True)              # makes the voice ready (STT and TTS loaded) before a session opens
        self._follow: dict | None = None
        self._open_mic = open_mic or self._sounddevice
        self._q: queue.Queue = queue.Queue(maxsize=50)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._mic = None
        self.hits = 0
        self.last_hit: dict | None = None
        self.last_clip: np.ndarray | None = None
        self._rejected_at = -1e9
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
                if self._follow is not None:
                    self._follow_up(chunk)
                elif clip is not None:
                    self.hits += 1
                    self.last_clip = clip
                    self._follow = {"clip": clip, "score": self.cascade.stats["last_score"], "chunks": [], "quiet": 0.0, "voiced": 0.0,
                                    "settle": 0.0}

    def _follow_up(self, chunk: np.ndarray) -> None:
        """Keeps what is said after the phrase until a pause; then the hit is handled with it."""
        f = self._follow
        step = CHUNK / RATE
        if f["settle"] < FOLLOW_SETTLE_S and self.cascade.stats["last_score"] >= self.cascade.thr / 2:
            f["settle"] += step                                # still the phrase: its end is not a request
            return
        f["settle"] = FOLLOW_SETTLE_S
        f["chunks"].append(chunk)
        loud = float(np.sqrt(np.mean(chunk ** 2))) > max(MIN_LEVEL, FLOOR_FACTOR * self.cascade.floor)
        f["voiced"], f["quiet"] = (f["voiced"] + step, 0.0) if loud else (f["voiced"], f["quiet"] + step)
        if f["quiet"] >= FOLLOW_PAUSE_S or len(f["chunks"]) * step >= FOLLOW_MAX_S:
            self._follow = None
            after = np.concatenate(f["chunks"]) if f["voiced"] >= FOLLOW_MIN_VOICE_S else None
            threading.Thread(target=self._hit, args=(f["clip"], f["score"], after), name="wake-hit", daemon=True).start()

    def _whisper(self, audio: np.ndarray, detect: bool = False) -> str:
        from callbridge.engines import _get_stt_engine
        from callbridge.engines.whisper_stt import _e_allucinazione
        lang = None if detect else (getattr(self.cfg, "stt_language", "") or (str(getattr(self.cfg, "default_lang", "") or "")[:2].lower() or None))
        text, _ms = _get_stt_engine(self.cfg).transcribe_timed(audio, lang)
        return "" if not text or _e_allucinazione(text) else text

    def _whisper_detecting(self, audio: np.ndarray) -> str:
        return self._whisper(audio, detect=True)

    def _confirmed(self, clip: np.ndarray) -> tuple[bool, str]:
        """(whether the recognizer heard the phrase in the clip, what it wrote). A recognizer that fails does not hold the phrase back."""
        try:
            text = (self.transcribe_phrase(clip) or "").strip()
        except Exception as e:  # noqa: BLE001
            log.warning("wake: the phrase was not transcribed, so it is taken as heard: %s", e)
            return True, ""
        return heard_phrase(text, self.cfg.wake_phrase), text

    def _request_of(self, after: np.ndarray | None) -> str:
        """What was asked after the phrase, without the phrase itself when the transcription caught its end."""
        if after is None:
            return ""
        try:
            text = (self.transcribe(after) or "").strip()
        except Exception as e:  # noqa: BLE001 (a failed transcription: the session greets and listens)
            log.warning("wake: what was said after the phrase was not transcribed: %s", e)
            return ""
        words = [w.lower() for w in str(self.cfg.wake_phrase).split()]
        tokens = text.split()
        while tokens and tokens[0].strip(",.!?;:").lower() in words:
            tokens.pop(0)
        request = " ".join(tokens).strip(" ,.;:")
        return request if len(request.split()) >= 2 else ""            # one stray word is the phrase's tail or a noise, not a request

    def _hit(self, clip: np.ndarray, score: float, after: np.ndarray | None = None) -> None:
        hit = {"at": time.time(), "score": round(score, 3), "result": ""}
        self.last_hit = hit
        if self.owner_only:
            ok, why = self.owner_check(clip) if self.owner_check else (False, "no_owner_check")
            if not ok:
                hit["result"] = why
                log.info("wake phrase heard (%.2f) but not opened: %s", score, why)
                return
        ok, text = self._confirmed(clip[-int(CONFIRM_S * RATE):])
        if not ok and time.monotonic() - self._rejected_at < CONFIRM_RETRY_S:
            ok = True                                       # said twice in a row: the recognizer is often wrong on a short phrase, the network was right twice
            log.info("wake phrase heard again (%.2f, recognizer wrote %r): opened without the recognizer's word", score, text)
        if not ok:
            self._rejected_at = time.monotonic()
            hit["result"], hit["heard"] = "not_confirmed", text
            log.info("wake phrase heard (%.2f) but the recognizer wrote %r: not opened, again within %.0f s opens it", score, text, CONFIRM_RETRY_S)
            return
        self._rejected_at = -1e9
        brain, avatar = ACTIONS[self.action]
        t0 = time.monotonic()
        request = self._request_of(after)
        t1 = time.monotonic()
        if not self.ready():
            hit["result"] = "voice_not_ready"
            log.warning("wake phrase heard (%.2f) but the voice could not be loaded", score)
            return
        t2 = time.monotonic()
        from callbridge import spoken
        lang = spoken.language_of(self.cfg.default_lang)
        opening = {"text": request, "greet": spoken.saying("on_it" if request else "hello", lang),
                   "idle_close_s": float(getattr(self.cfg, "wake_idle_s", 30) or 0)}
        ok, detail = self.session.start_session("half", avatar=avatar, brain=brain, opening=opening,
                                                keep_half=getattr(self.cfg, "wake_duplex", "full") == "half")
        hit["result"] = "opened" if ok else detail
        hit["request"] = request
        hit["heard"] = text
        log.info("wake phrase heard (%.2f, recognizer wrote %r): %s%s; transcribed in %.1f s, voice ready in %.1f s, session in %.1f s", score, text,
                 hit["result"], f", asked: {request!r}" if request else ", greeted", t1 - t0, t2 - t1, time.monotonic() - t2)

    def status(self) -> dict:
        s = self.cascade.stats
        n = max(1, s["chunks"])
        return {"listening": self._thread is not None and self._thread.is_alive(), "action": self.action, "threshold": self.cascade.thr,
                "owner_only": self.owner_only, "hits": self.hits, "last_hit": self.last_hit, "score": round(s["last_score"], 3),
                "peak": round(s["peak"], 3), "loud_share": round(s["loud"] / n, 3), "voice_share": round(s["voice"] / n, 3),
                "net_runs": s["net"], "net_ms": round(s["net_ms"] / max(1, s["net"]), 3), "error": self.error}
