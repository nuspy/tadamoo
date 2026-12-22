"""Motion in a sequence of pictures: how much of the picture differs from a slowly updated background."""
from __future__ import annotations

from typing import Optional

import cv2
import numpy as np

LIGHT_CHANGE = 0.6          # more than this share changed at once: the light or the day/night mode switched, not a movement


class MotionDetector:
    def __init__(self, area: float = 0.004, threshold: int = 25, learn: float = 0.05) -> None:
        self.area, self.threshold, self.learn = area, threshold, learn
        self._background: Optional[np.ndarray] = None
        self.share = 0.0

    def feed(self, frame: np.ndarray) -> bool:
        """True when this picture has moved against the background by at least `area` of its pixels."""
        gray = cv2.GaussianBlur(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (7, 7), 0).astype(np.float32)
        if self._background is None:
            self._background = gray
            self.share = 0.0
            return False
        diff = cv2.absdiff(gray, self._background)
        self.share = float(np.count_nonzero(diff > self.threshold)) / diff.size
        if self.share > LIGHT_CHANGE:
            self._background = gray
            self.share = 0.0
            return False
        cv2.accumulateWeighted(gray, self._background, self.learn)
        return self.share >= self.area
