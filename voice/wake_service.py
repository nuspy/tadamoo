"""The wake phrase in the voice service: the listener started and stopped as voice.json says, the recordings and the training of a phrase.

Routes (the control app already demands the bearer token on all of them):
    GET  /wake/status        the settings, whether the features model is installed, the takes, the training and the listener
    POST /wake/record/start  {"kind": "pos"|"neg"}: a long recording starts: the phrase said again and again (at most 5 minutes), or the room
                             with its speech and noises (at most 15 minutes)
    POST /wake/record/stop   ends it: the phrase is cut into one take per repetition (`split_phrases`), the room kept in pieces of a minute
    POST /wake/train         starts the training of the phrase in the background (409 `training` while one runs)
    POST /wake/false-alarm   the clip of the last hit joins the other sounds, so the next training learns from it
    POST /wake/clear         {"kind": "pos"|"neg"|"all"}: deletes the takes of the phrase (all: and its network)

The listener runs only with an action chosen, the features model installed and the phrase trained; `status` says which is missing. When it
starts, and before every session it opens, the voice (STT and TTS) is made ready: a function that is not loaded is asked of TaDaMoo's server
(`/api/voice/functions/apply`, which keeps the VRAM plan with the model), so Shan can answer at once. The training enrols the takes as the
owner's voice when the owner's contact has none yet, so `owner_only` has something to compare with."""
from __future__ import annotations

import logging
import threading
import time

import numpy as np

log = logging.getLogger("voice.wake")

RECORD_MAX_S = {"pos": 300, "neg": 900}
VOICE_READY_S = 180.0                     # how long a session waits for the voice to load
ASK_AGAIN_S = 15.0
NEG_PIECE_S = 60
TAKE_MIN_S, TAKE_MAX_S = 0.3, 3.0         # a repetition of the phrase is this long
TAKE_GAP_S = 0.3                           # a pause shorter than this does not split a repetition
TAKE_PAD_S = 0.15
TAKE_ONE_MAX_S = 1.3                        # longer than this holds two repetitions at least
TAKE_SPLIT_MARGIN_S = 0.4                  # a part cut from a run is at least this long
TAKE_VALLEY = 0.35                         # a pause is as quiet as this share of the run's usual voice level
DETECT_PEAK = 0.5                          # the loudest of the recording is raised to this for the detection of the voice
DETECT_GAIN_MAX = 30.0


def _valleys(level: np.ndarray, a: int, b: int, step: float) -> list[tuple[int, int]]:
    """The repetitions inside one run of voice: a run longer than two phrases is cut at its deepest pause, and each part again."""
    if (b - a) * step <= TAKE_ONE_MAX_S:
        return [(a, b)]
    margin = max(1, int(round(TAKE_SPLIT_MARGIN_S / step)))
    inner = level[a + margin:b - margin]
    if not len(inner):
        return [(a, b)]
    k = a + margin + int(np.argmin(inner))
    voiced = level[a:b][level[a:b] > 0.1 * level[a:b].max()]
    if level[k] > TAKE_VALLEY * float(np.median(voiced)):                 # no real pause in it: one long sound, not repetitions
        return [(a, b)]
    return _valleys(level, a, k, step) + _valleys(level, k, b, step)


def split_phrases(audio: np.ndarray, vad=None, skipped: list | None = None) -> list[np.ndarray]:
    """One take per repetition of the phrase in a long recording: the stretches of voice (Silero when it is there, else the level against
    the recording's own quiet), joined across short pauses, kept when they last as long as a phrase does. The level is raised for the
    detection only, so a quiet repetition is found as well as a loud one; the takes are cut from the recording as it was. A run of several
    repetitions with no pause between them is cut at its pauses. `skipped` collects the length of what was left out."""
    win = 512
    n = len(audio) // win
    if n == 0:
        return []
    ref = float(np.percentile(np.abs(audio), 99.5))
    heard = audio * min(DETECT_GAIN_MAX, DETECT_PEAK / ref) if ref > 0 else audio
    frames = heard[:n * win].reshape(n, win)
    level = np.sqrt(np.mean(frames ** 2, axis=1))
    if vad is not None:
        vad.reset()
        voiced = np.array([vad.prob(f) > 0.5 for f in frames])
    else:
        voiced = level > max(0.01, 4 * float(np.percentile(level, 20)))
    step = win / 16000
    gap = int(round(TAKE_GAP_S / step))
    runs, i = [], 0
    while i < n:
        if not voiced[i]:
            i += 1
            continue
        j = i
        while j < n and (voiced[j] or (j + gap < n and voiced[j:j + gap + 1].any())):
            j += 1
        runs.append((i, j))
        i = j
    smooth = np.convolve(level, np.ones(3) / 3, mode="same")
    pad = int(TAKE_PAD_S * 16000)
    out = []
    for a, b in runs:
        for c, d in _valleys(smooth, a, b, step):
            if TAKE_MIN_S <= (d - c) * step <= TAKE_MAX_S:
                out.append(audio[max(0, c * win - pad):min(len(audio), d * win + pad)])
            elif skipped is not None:
                skipped.append(round((d - c) * step, 1))
    return out


class WakeService:
    def __init__(self, state, open_mic=None):
        self.state = state
        self._open_mic = open_mic
        self._lock = threading.Lock()
        self.listener = None
        self._wanted = None
        self.recording = False
        self._rec: dict | None = None
        self.job = {"phase": "idle", "step": "", "share": 0.0, "error": "", "result": None}
        self._train_thread: threading.Thread | None = None

    # ------------------------------------------------------------------ pieces
    @property
    def cfg(self):
        return self.state.config

    def store(self):
        from callbridge.wakeword.store import PhraseStore
        return PhraseStore(self.cfg.wake_phrase)

    def features(self):
        from callbridge import models_store
        from callbridge.wakeword.features import Features
        folder = models_store.wake_features_dir(self.state.settings.models_dir)
        return Features(folder) if folder else None

    def _vad(self):
        from callbridge import models_store
        from callbridge.engines.whisper_stt import SileroVad
        path = models_store.silero_path(self.state.settings.models_dir)
        return SileroVad(path) if path else None

    def _busy(self) -> bool:
        if self.recording or self.job["phase"] == "running":
            return True
        speaker = getattr(self.state, "speaker", None)
        if speaker is not None and speaker.speaking():               # Shan's own voice from the speakers is not the phrase
            return True
        try:
            from callbridge import dictation
            d = dictation.current()
            return bool(d is not None and getattr(d, "_recording", False))
        except Exception:  # noqa: BLE001
            return False

    def _contacts(self):
        from serve import userdata
        from tadamoo.contacts import ContactStore
        return ContactStore(userdata.path("contacts.json"))

    def owner_check(self, clip: np.ndarray) -> tuple[bool, str]:
        from callbridge.wakeword.store import to_wav
        from tadamoo.speech import voiceid
        contacts = self._contacts()
        me = contacts.self_contact()
        if me is None or not (me.get("voice") or {}).get("embeddings", {}).get("mic"):
            return False, "no_owner_voice"
        reading = voiceid.read(to_wav(clip))
        found = contacts.match_voice(reading["embedding"], reading["f0_hz"])
        if found is None or not found["contact"].get("is_self"):
            return False, "not_owner"
        return True, ""

    # ------------------------------------------------------------------ listener
    def sync(self) -> None:
        """Start, stop or restart the listener for the settings now in the Config."""
        c = self.cfg
        store = self.store()
        wanted = (c.wake_action, c.wake_phrase, bool(c.wake_owner_only), float(c.wake_sensitivity), store.trained(),
                  store.head_path.stat().st_mtime_ns if store.trained() else 0, c.ptt_input_device)
        with self._lock:
            if wanted == self._wanted:
                return
            self._wanted = wanted
            if self.listener is not None:
                self.listener.stop()
                self.listener = None
            if c.wake_action == "off" or not store.trained():
                return
            try:
                feats = self.features()
                if feats is None:
                    log.warning("wake phrase not listening: the openWakeWord features model is not installed")
                    return
                from callbridge.wakeword.head import Head
                from callbridge.wakeword.listener import WakeListener
                self.listener = WakeListener(c, feats, Head.load(str(store.head_path)), self.state.session, vad=self._vad(),
                                             owner_check=self.owner_check, busy=self._busy, open_mic=self._open_mic, ready=self.voice_ready)
                self.listener.start()
                threading.Thread(target=self.voice_ready, name="wake-voice-ready", daemon=True).start()
            except Exception as e:  # noqa: BLE001 (a listener that cannot start is reported in status, the service goes on)
                log.error("wake phrase not listening: %s", e)
                self.listener = None

    def _loaded(self, name: str) -> bool:
        functions = getattr(self.state, "functions", None)
        return functions is None or functions._live(name) == "loaded"

    def voice_ready(self, wait_s: float = VOICE_READY_S, sleep=time.sleep) -> bool:
        """STT and TTS loaded, asking TaDaMoo's server for the ones that are not; True once both are, False when they did not load in time."""
        if all(self._loaded(n) for n in ("stt", "tts")):
            return True
        from callbridge.tadamoo_api import TadamooApi
        api = TadamooApi(self.cfg.tadamoo_base_url, self.cfg.tadamoo_token, timeout=20)
        end = time.monotonic() + wait_s
        for name in ("stt", "tts"):                            # one at a time: the server runs one load of the voice functions at once
            asked = 0.0
            while not self._loaded(name):
                now = time.monotonic()
                if now >= end:
                    return False
                if now - asked >= ASK_AGAIN_S:                 # asked again while another load holds the server
                    asked = now
                    try:
                        api.post("/api/voice/functions/apply", {"only": name, "confirm": True})
                        log.info("wake phrase: the voice function %s was not loaded: asked TaDaMoo to load it", name)
                    except Exception as e:  # noqa: BLE001
                        log.info("wake phrase: loading %s: %s", name, e)
                sleep(1.0)
        return True

    def stop(self) -> None:
        with self._lock:
            if self.listener is not None:
                self.listener.stop()
                self.listener = None
            self._wanted = None

    # ------------------------------------------------------------------ status
    def status(self) -> dict:
        c = self.cfg
        store = self.store()
        from callbridge import models_store
        installed = bool(models_store.wake_features_dir(self.state.settings.models_dir))
        if c.wake_action == "off":
            why = "off"
        elif not installed:
            why = "no_features"
        elif not store.trained():
            why = "not_trained"
        elif self.listener is None:
            why = "not_started"
        else:
            why = ""
        return {"action": c.wake_action, "phrase": c.wake_phrase, "owner_only": bool(c.wake_owner_only), "generic": bool(c.wake_generic),
                "sensitivity": c.wake_sensitivity, "features_installed": installed, "takes": store.count(),
                "neg_seconds": store.seconds("neg"), "trained": store.trained(), "training": store.meta(), "job": dict(self.job),
                "recording": self.recording_state(), "listener": self.listener.status() if self.listener is not None else None, "why_not": why}

    # ------------------------------------------------------------------ recordings
    def _open_recording(self, callback):
        import sounddevice as sd
        return sd.InputStream(samplerate=16000, channels=1, dtype="float32", blocksize=1600, device=self.cfg.ptt_input_device,
                              callback=lambda indata, frames, t, status: callback(indata[:, 0].copy()))

    def record_start(self, kind: str, open_stream=None) -> dict:
        """A long recording: the phrase said many times (`pos`, at most RECORD_MAX_S["pos"]) or the room going on (`neg`). It runs until
        `record_stop`, or stops by itself at the most. `open_stream(callback)` is for tests."""
        if kind not in RECORD_MAX_S:
            raise ValueError("kind is pos or neg")
        with self._lock:
            if self.recording or self.job["phase"] == "running":
                raise RuntimeError("busy")
            self.recording = True
            self._rec = {"kind": kind, "chunks": [], "samples": 0, "level": 0.0, "started": time.monotonic()}
        try:
            stream = (open_stream or self._open_recording)(self._on_recorded)
            stream.start()
        except Exception:
            self.recording, self._rec = False, None
            raise
        self._rec["stream"] = stream
        return {"status": "recording", "kind": kind, "max_s": RECORD_MAX_S[kind]}

    def _on_recorded(self, chunk: np.ndarray) -> None:
        rec = self._rec
        if rec is None:
            return
        rec["chunks"].append(chunk)
        rec["samples"] += len(chunk)
        rec["level"] = float(np.sqrt(np.mean(chunk ** 2)))
        if rec["samples"] >= RECORD_MAX_S[rec["kind"]] * 16000 and not rec.get("ending"):
            rec["ending"] = True
            threading.Thread(target=self.record_stop, name="wake-record-stop", daemon=True).start()

    def recording_state(self) -> dict | None:
        rec = self._rec
        if rec is None:
            return None
        return {"kind": rec["kind"], "seconds": round(rec["samples"] / 16000, 1), "level": round(rec["level"], 4), "max_s": RECORD_MAX_S[rec["kind"]]}

    def record_stop(self) -> dict:
        """Ends the recording and keeps it: the phrase is cut into one take per repetition (the whole recording is kept beside them), the room is kept in pieces of a minute."""
        with self._lock:
            rec, self._rec = self._rec, None
        if rec is None:
            return {"status": "nothing", "takes": self.store().count()}
        try:
            stream = rec.get("stream")
            if stream is not None:
                stream.stop()
                stream.close()
        except Exception as e:  # noqa: BLE001
            log.debug("wake: recording close: %s", e)
        finally:
            self.recording = False
        audio = np.concatenate(rec["chunks"]) if rec["chunks"] else np.zeros(0, np.float32)
        store = self.store()
        if rec["kind"] == "neg":
            pieces = [audio[i:i + NEG_PIECE_S * 16000] for i in range(0, len(audio), NEG_PIECE_S * 16000)]
            pieces = [p for p in pieces if len(p) >= 16000]
            for p in pieces:
                store.add("neg", p)
            return {"status": "saved", "kind": "neg", "seconds": round(len(audio) / 16000, 1), "saved": len(pieces), "takes": store.count()}
        skipped: list = []
        takes = split_phrases(audio, self._vad(), skipped)
        if len(audio):
            store.keep_recording(audio)
        for t in takes:
            store.add("pos", t)
        return {"status": "saved" if takes else "no_voice", "kind": "pos", "seconds": round(len(audio) / 16000, 1), "saved": len(takes),
                "skipped": len(skipped), "takes": store.count()}

    def false_alarm(self) -> dict:
        clip = self.listener.last_clip if self.listener is not None else None
        if clip is None:
            return {"status": "nothing"}
        self.store().add("neg", clip)
        self.listener.last_clip = None
        return {"status": "saved", "takes": self.store().count()}

    def clear(self, kind: str) -> dict:
        store = self.store()
        if kind == "all":
            self.stop()
            store.clear()
        elif kind in ("pos", "neg"):
            for p in store.takes(kind) + (store.recordings() if kind == "pos" else []):
                p.unlink()
        else:
            raise ValueError("kind is pos, neg or all")
        self.sync()
        return {"status": "cleared", "takes": store.count()}

    # ------------------------------------------------------------------ training
    def _synth(self):
        from callbridge import engines
        router = getattr(engines, "_tts_engine", None)
        if router is None:
            return None
        voices = []
        for engine in engines.catalogo_voci(self.cfg):
            if not engine.get("is_downloaded"):
                continue
            for v in (engine.get("voices") or [])[:8]:
                if v.get("voice"):
                    voices.append((engine.get("id", ""), v["voice"], v.get("lang") or self.cfg.default_lang))

        def synth(text: str, k: int) -> list[np.ndarray]:
            from scipy.signal import resample_poly
            out = []
            for i in range(k):
                if not voices:
                    break
                eng, vid, lang = voices[i % len(voices)]
                try:
                    samples, rate = router.synth(text, vid, lang, (0.9, 1.0, 1.1)[i % 3], eng)
                except Exception as e:  # noqa: BLE001 (one voice that fails is skipped)
                    log.debug("wake training: voice %s/%s failed: %s", eng, vid, e)
                    continue
                a = np.asarray(samples, dtype=np.float32).reshape(-1)
                if rate != 16000:
                    a = resample_poly(a, 16000, int(rate)).astype(np.float32)
                peak = float(np.abs(a).max()) or 1.0
                out.append(a / peak * 0.7)
            return out
        return synth if voices else None

    def train(self, wait: bool = False) -> dict:
        with self._lock:
            if self.job["phase"] == "running":
                raise RuntimeError("training")
            if self.recording:
                raise RuntimeError("busy")
            self.job = {"phase": "running", "step": "start", "share": 0.0, "error": "", "result": None, "started": time.time()}
        self._train_thread = threading.Thread(target=self._train, name="wake-train", daemon=True)
        self._train_thread.start()
        if wait:
            self._train_thread.join()
        return dict(self.job)

    def _train(self) -> None:
        from callbridge.wakeword import train as wt
        try:
            feats = self.features()
            if feats is None:
                raise wt.TrainError("Install the openWakeWord audio features first (Settings > Voice/Avatar > Voice, support models).")
            store = self.store()

            def progress(step, share):
                self.job.update(step=step, share=round(share, 2))
            res = wt.train(store, feats, synth=self._synth(), generic=bool(self.cfg.wake_generic), progress=progress)
            self._enrol_owner(store)
            self.job.update(phase="done", result=res.__dict__)
        except Exception as e:  # noqa: BLE001 (the person reads why in status)
            log.error("wake training failed: %s", e)
            self.job.update(phase="error", error=str(e))
        finally:
            self._wanted = None
            self.sync()

    def _enrol_owner(self, store) -> None:
        """The takes become the owner's voice when the owner's contact has no microphone voice yet."""
        try:
            contacts = self._contacts()
            me = contacts.self_contact()
            if me is None or (me.get("voice") or {}).get("embeddings", {}).get("mic"):
                return
            from callbridge.wakeword.store import to_wav
            takes = store.load("pos")
            joined = [np.concatenate(takes[i:i + 4]) for i in range(0, min(len(takes), 12), 4)]
            contacts.enroll_voice(me["id"], [to_wav(a) for a in joined], "mic")
            log.info("wake training: the takes were enrolled as the owner's voice")
        except Exception as e:  # noqa: BLE001 (the voice filter stays unavailable, the training is not lost)
            log.warning("wake training: owner voice not enrolled: %s", e)


def register(app, wake: WakeService) -> None:
    from flask import jsonify, request

    @app.get("/wake/status")
    def wake_status():
        return jsonify(wake.status())

    @app.post("/wake/record/start")
    def wake_record_start():
        body = request.get_json(silent=True) or {}
        try:
            return jsonify(wake.record_start(body.get("kind")))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        except RuntimeError as e:
            return jsonify({"error": str(e)}), 409
        except Exception as e:  # noqa: BLE001 (no microphone, a device error)
            return jsonify({"error": f"microphone: {e}"}), 500

    @app.post("/wake/record/stop")
    def wake_record_stop():
        return jsonify(wake.record_stop())

    @app.post("/wake/train")
    def wake_train():
        try:
            return jsonify(wake.train()), 202
        except RuntimeError as e:
            return jsonify({"error": str(e)}), 409

    @app.post("/wake/false-alarm")
    def wake_false_alarm():
        return jsonify(wake.false_alarm())

    @app.post("/wake/clear")
    def wake_clear():
        body = request.get_json(silent=True) or {}
        try:
            return jsonify(wake.clear(body.get("kind")))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
