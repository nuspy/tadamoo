"""The pictures of a stream for the detectors: ffmpeg decodes, scales and thins the stream and hands over raw frames."""
from __future__ import annotations

import threading
import time
from typing import Callable

import numpy as np

from . import ffmpeg


class FrameGrabber(threading.Thread):
    """Reads `url` at `fps` pictures a second, `width` pixels wide, and calls `on_frame(frame, time)` with each (BGR, height x width x 3).
    When the stream stops it starts it again after a pause; `last` is the time of the latest picture and `error` what went wrong."""

    def __init__(self, url: str, on_frame: Callable[[np.ndarray, float], None], fps: float = 2.0, width: int = 640, retry_s: float = 5.0) -> None:
        super().__init__(daemon=True, name="frames")
        self.url, self.on_frame, self.fps, self.width, self.retry_s = url, on_frame, fps, width, retry_s
        self.last = 0.0
        self.error = ""
        self._stop_event = threading.Event()
        self._proc = None

    def run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._read()
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"
            self._stop_event.wait(self.retry_s)

    def _read(self) -> None:
        try:
            w, h = ffmpeg.probe_size(self.url)
            height = max(2, int(self.width * h / w) // 2 * 2)
        except Exception:
            height = self.width * 9 // 16 // 2 * 2
        size = self.width * height * 3
        args = [*ffmpeg.RTSP, "-i", self.url, "-vf", f"fps={self.fps},scale={self.width}:{height}", "-an", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
        self._proc = ffmpeg.popen(args)
        try:
            while not self._stop_event.is_set():
                buf = self._proc.stdout.read(size)
                if len(buf) < size:
                    self.error = "the stream ended"
                    return
                self.error = ""
                self.last = time.time()
                self.on_frame(np.frombuffer(buf, np.uint8).reshape(height, self.width, 3), self.last)
        finally:
            self._proc.kill()
            self._proc.wait()

    def stop(self) -> None:
        self._stop_event.set()
        if self._proc is not None and self._proc.poll() is None:
            self._proc.kill()
