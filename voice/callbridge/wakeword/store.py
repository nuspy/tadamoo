"""Where a phrase keeps its recordings and its trained network: `<user data>/voice/wakeword/<phrase slug>/`.

    pos/NNN.wav      the person saying the phrase, one take per file
    neg/NNN.wav      other speech or the sound of the room, and the clips of a false alarm the person marked
    rec/NNN.wav      each recording of the phrase as it was made, before it was cut into takes
    head.npz         the trained network
    meta.json        when and on what it was trained, and how it did on the takes it did not see

A changed phrase is another folder: its takes and network are its own, the old ones stay until cleared."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import time
import wave
from pathlib import Path

import numpy as np

from .features import RATE

KINDS = ("pos", "neg")


def base_dir() -> Path:
    from serve import userdata
    return Path(userdata.path("voice")) / "wakeword"


def slug(phrase: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", phrase.lower()).strip("-")
    return s[:40] or "phrase"


class PhraseStore:
    def __init__(self, phrase: str, root: Path | None = None):
        self.phrase = phrase
        self.dir = (root or base_dir()) / slug(phrase)

    def _kind_dir(self, kind: str) -> Path:
        if kind not in KINDS:
            raise ValueError(f"kind is one of {KINDS}")
        return self.dir / kind

    def add(self, kind: str, audio: np.ndarray) -> Path:
        folder = self._kind_dir(kind)
        folder.mkdir(parents=True, exist_ok=True)
        n = max([int(p.stem) for p in folder.glob("*.wav") if p.stem.isdigit()] + [0]) + 1
        path = folder / f"{n:03d}.wav"
        path.write_bytes(to_wav(audio))
        return path

    def keep_recording(self, audio: np.ndarray) -> Path:
        folder = self.dir / "rec"
        folder.mkdir(parents=True, exist_ok=True)
        n = max([int(p.stem) for p in folder.glob("*.wav") if p.stem.isdigit()] + [0]) + 1
        path = folder / f"{n:03d}.wav"
        path.write_bytes(to_wav(audio))
        return path

    def recordings(self) -> list[Path]:
        folder = self.dir / "rec"
        return sorted(folder.glob("*.wav")) if folder.is_dir() else []

    def takes(self, kind: str) -> list[Path]:
        folder = self._kind_dir(kind)
        return sorted(folder.glob("*.wav")) if folder.is_dir() else []

    def load(self, kind: str) -> list[np.ndarray]:
        return [read_wav(p.read_bytes()) for p in self.takes(kind)]

    def count(self) -> dict:
        return {k: len(self.takes(k)) for k in KINDS}

    def seconds(self, kind: str) -> float:
        return round(sum(len(a) for a in self.load(kind)) / RATE, 1)

    @property
    def head_path(self) -> Path:
        return self.dir / "head.npz"

    def meta(self) -> dict:
        try:
            return json.loads((self.dir / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def save_meta(self, meta: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / f"meta.json.{os.getpid()}.tmp"
        tmp.write_text(json.dumps({**meta, "phrase": self.phrase, "trained_at": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.dir / "meta.json")

    def trained(self) -> bool:
        return self.head_path.is_file()

    def clear(self) -> None:
        if self.dir.is_dir():
            shutil.rmtree(self.dir)


def to_wav(audio: np.ndarray) -> bytes:
    pcm = np.clip(np.asarray(audio, dtype=np.float32) * 32767, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def read_wav(data: bytes) -> np.ndarray:
    with wave.open(io.BytesIO(data), "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1 or w.getframerate() != RATE:
            raise ValueError("a take is 16-bit mono at 16 kHz")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
