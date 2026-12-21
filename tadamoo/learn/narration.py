"""The person's voice during a recording, kept in step with what they do.

The recorder listens to the microphone and cuts what it hears into sentences by the silences (`Segmenter`); each sentence is a small WAV file with the time it began and ended on the
recording's clock, which is the clock of every event. After the recording the server turns each file into words (the voice service's recognizer, one file at a time: a recognizer that gives
no times of its own still gives exact ones this way) and writes `narration` events. `keywords` reads in a sentence the phrases the person uses to say how the work is built: this value changes,
a loop begins or ends, wait until, if it is empty, this is a password."""
from __future__ import annotations

import re
import unicodedata
import wave
from collections import deque
from pathlib import Path
from typing import Deque, List, Tuple

import numpy as np

RATE = 16000
PHRASES = {
    "variable": ("questo cambia", "questo varia", "cambia ogni volta", "varia ogni volta", "questo e variabile", "e una variabile", "this changes", "this varies", "changes every time",
                 "is a variable", "this is variable"),
    "loop_start": ("comincia un ciclo", "inizia un ciclo", "inizio del ciclo", "comincia il ciclo", "per ogni riga", "per ogni articolo", "start a loop", "begin a loop", "for each"),
    "loop_end": ("fine del ciclo", "finisce il ciclo", "fine ciclo", "end of the loop", "end the loop", "end of loop"),
    "wait": ("aspetta che", "aspetta finche", "attendi che", "attendi finche", "wait until", "wait for", "wait till"),
    "if_empty": ("se e vuoto", "se e vuota", "se non c e niente", "if it is empty", "if it's empty", "if empty", "if there is nothing"),
    "secret": ("questa e la password", "e una password", "questa e una password", "this is a password", "this is the password", "it is a password"),
    "ask": ("chiedimelo", "chiedimela", "chiedilo a me", "chiedi a me", "ask me"),
    "photo": ("dalla foto", "dalla scansione", "dal foglio", "from the photo", "from the scan", "from the sheet"),
    "clipboard": ("dagli appunti", "dalla clipboard", "from the clipboard"),
}


def _plain(text: str) -> str:
    """Lower case, no accents, no punctuation: what is said is compared without how it was written."""
    text = unicodedata.normalize("NFKD", text.lower().replace("’", "'"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' ]+", " ", text)).strip()


def keywords(text: str) -> List[str]:
    """The tags of the phrases the sentence holds, in the order of PHRASES."""
    said = " " + _plain(text).replace("'", " ").replace("  ", " ") + " "
    found = []
    for tag, phrases in PHRASES.items():
        if any(f" {_plain(p).replace(chr(39), ' ')} " in said for p in phrases):
            found.append(tag)
    return found


def write_wav(path: Path, audio: np.ndarray, rate: int = RATE) -> None:
    pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(pcm.tobytes())


class Segmenter:
    """Cuts a stream of samples into sentences: speech is what is louder than the noise around it (that noise is followed as it changes), a sentence ends after a pause.

    `push(chunk, t)` takes samples and the time (seconds on the recording's clock) of the first one, and returns the sentences that ended: (start, end, samples)."""

    def __init__(self, rate: int = RATE, frame_s: float = 0.03, pause_s: float = 0.8, min_s: float = 0.4, max_s: float = 30.0, floor: float = 0.006, ratio: float = 3.0, preroll_s: float = 0.2) -> None:
        self.rate, self.frame = rate, int(rate * frame_s)
        self.pause_frames, self.min_s, self.max_frames = int(pause_s / frame_s), min_s, int(max_s / frame_s)
        self.floor, self.ratio = floor, ratio
        self.preroll: Deque[Tuple[float, np.ndarray]] = deque(maxlen=max(int(preroll_s / frame_s), 1))
        self.reset()

    def reset(self) -> None:
        self.rest = np.zeros(0, dtype=np.float32)
        self.rest_t = 0.0
        self.noise = self.floor
        self.frames: List[Tuple[float, np.ndarray]] = []
        self.quiet = 0
        self.preroll.clear()

    def push(self, chunk: np.ndarray, t: float) -> List[Tuple[float, float, np.ndarray]]:
        if len(self.rest):
            chunk = np.concatenate([self.rest, chunk.astype(np.float32)])
            t = self.rest_t
        else:
            chunk = chunk.astype(np.float32)
        out: List[Tuple[float, float, np.ndarray]] = []
        n = len(chunk) // self.frame
        for i in range(n):
            frame = chunk[i * self.frame:(i + 1) * self.frame]
            when = t + i * self.frame / self.rate
            loud = float(np.sqrt(np.mean(frame * frame)))
            speech = loud > max(self.floor, self.noise * self.ratio)
            if self.frames:
                self.frames.append((when, frame))
                self.quiet = 0 if speech else self.quiet + 1
                if self.quiet >= self.pause_frames or len(self.frames) >= self.max_frames:
                    done = self._finish()
                    if done:
                        out.append(done)
            elif speech:
                self.frames = list(self.preroll) + [(when, frame)]
                self.preroll.clear()
                self.quiet = 0
            else:
                self.noise = 0.95 * self.noise + 0.05 * loud
                self.preroll.append((when, frame))
        self.rest = chunk[n * self.frame:]
        self.rest_t = t + n * self.frame / self.rate
        return out

    def _finish(self):
        frames, self.frames, quiet, self.quiet = self.frames, [], self.quiet, 0
        keep = frames[:len(frames) - max(quiet - 7, 0)] if quiet else frames                    # about 0.2 s of the pause stays at the end
        if not keep:
            return None
        start, last = keep[0][0], keep[-1][0] + self.frame / self.rate
        if last - start - (0.2 if quiet else 0.0) < self.min_s:
            return None
        return start, last, np.concatenate([f for _, f in keep])

    def flush(self):
        """The sentence that was still going when the stream ended, or None."""
        return self._finish() if self.frames else None
