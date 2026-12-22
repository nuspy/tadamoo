"""Recording around an event, with the seconds before it: ffmpeg copies the stream (no decoding) as MPEG-TS and the last seconds are held in memory.

Nothing is written while nothing happens. `start_event` writes what is held and keeps appending; `finish` (or `max_s`) closes the file and remuxes
it to MP4 in the same folder."""
from __future__ import annotations

import collections
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Deque, Optional, Tuple

from . import ffmpeg

CHUNK = 188 * 512


class RamRecorder(threading.Thread):
    def __init__(self, url: str, folder: Path | str, name: str, pre_s: float = 8, post_s: float = 15, max_s: float = 300,
                 on_done: Optional[Callable[[Path], None]] = None, retry_s: float = 5.0) -> None:
        super().__init__(daemon=True, name=f"rec-{name}")
        self.url, self.folder, self.name = url, Path(folder), name
        self.pre_s, self.post_s, self.max_s, self.on_done, self.retry_s = pre_s, post_s, max_s, on_done, retry_s
        self.error = ""
        self._ring: Deque[Tuple[float, bytes]] = collections.deque()
        self._lock = threading.Lock()
        self._file = None
        self._path: Optional[Path] = None
        self._began = 0.0
        self._last_activity = 0.0
        self._stop_event = threading.Event()
        self._proc = None

    @property
    def recording(self) -> bool:
        return self._file is not None

    def run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._read()
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"
            self._stop_event.wait(self.retry_s)

    def _read(self) -> None:
        self._proc = ffmpeg.popen([*ffmpeg.RTSP, "-i", self.url, "-c:v", "copy", "-c:a", "aac", "-f", "mpegts", "-"])
        try:
            while not self._stop_event.is_set():
                data = self._proc.stdout.read(CHUNK)
                if not data:
                    self.error = "the stream ended"
                    return
                self.error = ""
                self._add(data, time.time())
        finally:
            self._proc.kill()
            self._proc.wait()

    def _add(self, data: bytes, now: float) -> None:
        with self._lock:
            self._ring.append((now, data))
            while self._ring and now - self._ring[0][0] > self.pre_s:
                self._ring.popleft()
            if self._file is not None:
                self._file.write(data)
                if now - self._last_activity > self.post_s or now - self._began > self.max_s:
                    self._close_locked()

    def activity(self) -> None:
        """Something is still happening: the file stays open for `post_s` more seconds."""
        self._last_activity = time.time()

    def start_event(self, label: str = "event") -> Path:
        """Opens a new file with the held seconds in it, or only keeps the open one going; returns its path."""
        with self._lock:
            self._last_activity = time.time()
            if self._file is None:
                self.folder.mkdir(parents=True, exist_ok=True)
                stamp = time.strftime("%Y%m%d-%H%M%S")
                self._path = self.folder / f"{self.name}-{stamp}-{label}.ts"
                self._file = open(self._path, "wb")
                self._began = time.time()
                for _, data in self._ring:
                    self._file.write(data)
            return self._path

    def _close_locked(self) -> None:
        f, path = self._file, self._path
        self._file = None
        f.close()
        threading.Thread(target=self._remux, args=(path,), daemon=True).start()

    def _remux(self, path: Path) -> None:
        out = path.with_suffix(".mp4")
        try:
            subprocess.run([ffmpeg.binary(), *ffmpeg.QUIET, "-y", "-i", str(path), "-c", "copy", "-movflags", "+faststart", str(out)], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            path.unlink(missing_ok=True)
        except Exception as e:
            self.error = f"remux failed: {e}"
            return
        if self.on_done is not None:
            self.on_done(out)

    def stop(self) -> None:
        self._stop_event.set()
        if self._proc is not None and self._proc.poll() is None:
            self._proc.kill()
        with self._lock:
            if self._file is not None:
                self._close_locked()
