"""The wake phrase in the voice service: the listener started and stopped as voice.json says, the recordings and the training of a phrase.

Routes (the control app already demands the bearer token on all of them):
    GET  /wake/status        the settings, whether the features model is installed, the takes, the training and the listener
    POST /wake/record        {"kind": "pos"|"neg"}: one take of the phrase (from the first voice to the next pause, at most 3 s, 409 `no_voice`
                             when nobody spoke within 6 s) or 5 s of other speech or of the room
    POST /wake/train         starts the training of the phrase in the background (409 `training` while one runs)
    POST /wake/false-alarm   the clip of the last hit joins the other sounds, so the next training learns from it
    POST /wake/clear         {"kind": "pos"|"neg"|"all"}: deletes the takes of the phrase (all: and its network)

The listener runs only with an action chosen, the features model installed and the phrase trained; `status` says which is missing. The
training enrols the takes as the owner's voice when the owner's contact has none yet, so `owner_only` has something to compare with."""
from __future__ import annotations

import logging
import threading
import time

import numpy as np

log = logging.getLogger("voice.wake")

RECORD_POS_WAIT_S = 6.0
RECORD_POS_MAX_S = 3.0
RECORD_NEG_S = 5.0
PAUSE_S = 0.6
MIN_VOICE_S = 0.25


class WakeService:
    def __init__(self, state, open_mic=None):
        self.state = state
        self._open_mic = open_mic
        self._lock = threading.Lock()
        self.listener = None
        self._wanted = None
        self.recording = False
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
                                             owner_check=self.owner_check, busy=self._busy, open_mic=self._open_mic)
                self.listener.start()
            except Exception as e:  # noqa: BLE001 (a listener that cannot start is reported in status, the service goes on)
                log.error("wake phrase not listening: %s", e)
                self.listener = None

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
                "recording": self.recording, "listener": self.listener.status() if self.listener is not None else None, "why_not": why}

    # ------------------------------------------------------------------ recordings
    def _record_raw(self, seconds: float):
        import sounddevice as sd
        audio = sd.rec(int(seconds * 16000), samplerate=16000, channels=1, dtype="float32", device=self.cfg.ptt_input_device)
        sd.wait()
        return audio[:, 0]

    def record(self, kind: str, capture=None) -> dict:
        """One take. `capture(seconds) -> float audio` is for tests."""
        if kind not in ("pos", "neg"):
            raise ValueError("kind is pos or neg")
        with self._lock:
            if self.recording or self.job["phase"] == "running":
                raise RuntimeError("busy")
            self.recording = True
        try:
            capture = capture or self._record_raw
            if kind == "neg":
                audio = capture(RECORD_NEG_S)
            else:
                audio = self._one_phrase(capture(RECORD_POS_WAIT_S + RECORD_POS_MAX_S))
                if audio is None:
                    return {"status": "no_voice", "takes": self.store().count()}
            path = self.store().add(kind, audio)
            level = float(np.sqrt(np.mean(audio ** 2)))
            return {"status": "saved", "file": path.name, "seconds": round(len(audio) / 16000, 2), "level": round(level, 4),
                    "takes": self.store().count()}
        finally:
            self.recording = False

    @staticmethod
    def _one_phrase(audio: np.ndarray) -> np.ndarray | None:
        """From a little before the first voice to the first pause after it, at most RECORD_POS_MAX_S."""
        frame = 320
        n = len(audio) // frame
        if n == 0:
            return None
        levels = np.sqrt(np.mean(audio[:n * frame].reshape(n, frame) ** 2, axis=1))
        floor = float(np.percentile(levels, 20))
        loud = levels > max(0.01, 4 * floor)
        if not loud.any():
            return None
        start = int(np.argmax(loud))
        quiet, end = 0, start
        for i in range(start, min(n, start + int(RECORD_POS_MAX_S * 16000 / frame))):
            if loud[i]:
                quiet, end = 0, i
            else:
                quiet += 1
                if quiet * frame / 16000 >= PAUSE_S:
                    break
        if (end - start + 1) * frame < MIN_VOICE_S * 16000:
            return None
        a, b = max(0, (start - 10) * frame), min(len(audio), (end + 8) * frame)
        return audio[a:b]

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
            for p in store.takes(kind):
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

    @app.post("/wake/record")
    def wake_record():
        body = request.get_json(silent=True) or {}
        try:
            out = wake.record(body.get("kind"))
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        except RuntimeError as e:
            return jsonify({"error": str(e)}), 409
        except Exception as e:  # noqa: BLE001 (no microphone, a device error)
            return jsonify({"error": f"microphone: {e}"}), 500
        return jsonify(out), (409 if out["status"] == "no_voice" else 200)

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
