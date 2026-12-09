"""Whether the person has finished speaking, from the audio of the turn: Pipecat's Smart Turn v3.2 (BSD 2-clause, 23 languages,
Italian among them), the int8 CPU model.

It hears prosody, not words: "e poi..." said with a falling voice is finished, a pause in the middle of a list is not. Given the last
8 seconds of the turn at 16 kHz (padded in front when shorter), it gives the probability that the turn is complete.

The model is looked for next to the program (voice/models/smart-turn, where the package puts it) and in the voice models folder; when
it is in neither, it is downloaded once into the voice models folder and checked against its SHA-256. Until it is there, callers fall
back to their own rule (the words the turn ends with).
"""
from __future__ import annotations

import hashlib
import logging
import os
import threading
import urllib.request
from pathlib import Path

import numpy as np

log = logging.getLogger("callbridge.smart_turn")

MODEL_FILE = "smart-turn-v3.2-cpu.onnx"
MODEL_URL = "https://huggingface.co/pipecat-ai/smart-turn-v3/resolve/main/" + MODEL_FILE
MODEL_SHA256 = "2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f"
RATE = 16000
SECONDS = 8
THRESHOLD = 0.5


def shipped_path() -> Path:
    return Path(__file__).resolve().parents[1] / "models" / "smart-turn" / MODEL_FILE


def downloaded_path() -> Path | None:
    from . import models_store
    where = models_store.folder("turn", "smart-turn-v3.2")
    return Path(where) / MODEL_FILE if where else None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def find_model() -> Path | None:
    for p in (shipped_path(), downloaded_path()):
        if p is not None and p.is_file():
            return p
    return None


def download(dest: Path, url: str = MODEL_URL, opener=urllib.request.urlopen) -> Path:
    """Downloads the model to `dest`, keeping it only when its SHA-256 is the expected one."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    with opener(urllib.request.Request(url, headers={"User-Agent": "TaDaMoo-smart-turn"})) as r, open(part, "wb") as f:
        while True:
            block = r.read(1 << 20)
            if not block:
                break
            f.write(block)
    if _sha256(part) != MODEL_SHA256:
        part.unlink(missing_ok=True)
        raise ValueError("the Smart Turn model does not match its expected SHA-256")
    os.replace(part, dest)
    return dest


def turn_audio(audio: np.ndarray) -> np.ndarray:
    """The last SECONDS of the turn, padded with silence in front to exactly SECONDS (the model wants the speech at the end)."""
    n = RATE * SECONDS
    x = np.asarray(audio, dtype=np.float32).reshape(-1)[-n:]
    return np.pad(x, (n - x.size, 0)) if x.size < n else x


class SmartTurn:
    """probability(audio) -> 0..1 that the turn is complete, or None while the model is not available."""

    def __init__(self, fetch: bool = True) -> None:
        self._session = None
        self._features = None
        self._lock = threading.Lock()
        self._fetch = fetch
        self._fetching = False
        self.failed = False

    def _load(self) -> bool:
        if self._session is not None:
            return True
        if self.failed:
            return False
        path = find_model()
        if path is None:
            self._start_download()
            return False
        try:
            import onnxruntime as ort
            from transformers import WhisperFeatureExtractor
            so = ort.SessionOptions()
            so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            so.inter_op_num_threads = 1
            so.intra_op_num_threads = 1
            so.add_session_config_entry("session.intra_op.allow_spinning", "0")
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self._session = ort.InferenceSession(str(path), sess_options=so, providers=["CPUExecutionProvider"])
            self._features = WhisperFeatureExtractor(chunk_length=SECONDS)
            log.info("Smart Turn loaded (%s)", path)
            return True
        except Exception as e:  # noqa: BLE001
            self.failed = True
            log.warning("Smart Turn not loaded (%s): the end of a turn is judged from its words", e)
            return False

    def _start_download(self) -> None:
        dest = downloaded_path()
        if not self._fetch or self._fetching or dest is None:
            return
        self._fetching = True

        def work():
            try:
                download(dest)
                log.info("Smart Turn downloaded to %s", dest)
            except Exception as e:  # noqa: BLE001
                log.warning("Smart Turn not downloaded (%s)", e)
            finally:
                self._fetching = False

        threading.Thread(target=work, name="smart-turn-download", daemon=True).start()

    def probability(self, audio: np.ndarray) -> float | None:
        with self._lock:
            if not self._load():
                return None
            try:
                feats = self._features(turn_audio(audio), sampling_rate=RATE, return_tensors="np", padding="max_length",
                                       max_length=RATE * SECONDS, truncation=True, do_normalize=True)
                x = np.expand_dims(feats.input_features.squeeze(0).astype(np.float32), axis=0)
                return float(self._session.run(None, {"input_features": x})[0].reshape(-1)[0])
            except Exception as e:  # noqa: BLE001
                log.warning("Smart Turn failed (%s): the end of a turn is judged from its words", e)
                return None


_shared: SmartTurn | None = None
_shared_lock = threading.Lock()


def shared() -> SmartTurn:
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = SmartTurn()
        return _shared
