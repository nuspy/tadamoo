"""The network that says whether 16 embeddings (1.28 s) end with the phrase: 1536 -> 64 -> 64 -> 1, ReLU, sigmoid. Trained with torch
(train.py), run here with numpy: a few hundred thousand multiply-adds per 80 ms."""
from __future__ import annotations

import numpy as np

from .features import DIM, FRAMES

HIDDEN = 64


class Head:
    def __init__(self, weights: dict):
        self.w = {k: np.asarray(v, dtype=np.float32) for k, v in weights.items()}

    @classmethod
    def load(cls, path: str) -> "Head":
        with np.load(path) as data:
            return cls({k: data[k] for k in data.files})

    def save(self, path: str) -> None:
        np.savez(path, **self.w)

    def score(self, window: np.ndarray) -> float:
        """The chance (0..1) that `window` (FRAMES, DIM) ends with the phrase."""
        return float(self.scores(window[None])[0])

    def scores(self, windows: np.ndarray) -> np.ndarray:
        x = np.asarray(windows, dtype=np.float32).reshape(-1, FRAMES * DIM)
        h = np.maximum(x @ self.w["w1"] + self.w["b1"], 0)
        h = np.maximum(h @ self.w["w2"] + self.w["b2"], 0)
        z = h @ self.w["w3"] + self.w["b3"]
        return (1 / (1 + np.exp(-z))).reshape(-1)
