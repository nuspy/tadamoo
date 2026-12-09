"""Echo cancellation inside the voice service: WebRTC's audio processing module (AEC3, noise suppression, high-pass filter, gain
control), the one browsers run, through livekit's binding.

It is fed the way a browser feeds it: what goes to the speakers, from the output callback as it goes out; the microphone, from the
input callback as it comes in; both in 10 ms frames; and the delay between the two from the latencies the audio device reports. One
canceller per channel (the PC's microphone and speakers, a phone line, a meeting), each with the reference of what that channel plays.

Rule of this module: it must never break the audio. When the binding is missing or a call fails, the microphone goes through as it is.
"""
from __future__ import annotations

import logging
import threading

import numpy as np

log = logging.getLogger("callbridge.echo")


def available() -> bool:
    """Whether the canceller can run here (the livekit binding is installed)."""
    try:
        from livekit import rtc  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


_shared: dict = {}
_shared_lock = threading.Lock()


def shared(channel, rate: int, noise_suppression: bool = True, gain_control: bool = True) -> "EchoCanceller | None":
    """The canceller of a channel, kept between sessions: AEC3 takes a few seconds of the voice to learn the room. None when it cannot
    run."""
    key = (channel, int(rate), bool(noise_suppression), bool(gain_control))
    with _shared_lock:
        c = _shared.get(key)
        if c is None or not c.active:
            try:
                c = EchoCanceller(rate, noise_suppression=noise_suppression, gain_control=gain_control)
            except Exception as e:  # noqa: BLE001
                log.warning("echo canceller not started: %s", e)
                return None
            _shared[key] = c
        return c


def _int16(samples) -> np.ndarray:
    if isinstance(samples, (bytes, bytearray, memoryview)):
        return np.frombuffer(bytes(samples), dtype="<i2")
    x = np.asarray(samples, dtype=np.float32).reshape(-1)
    return (np.clip(x, -1.0, 1.0) * 32767).astype("<i2")


class EchoCanceller:
    """Takes out of the microphone the echo of what the speakers played. render() and capture() may run on two threads at once."""

    def __init__(self, rate: int, noise_suppression: bool = True, gain_control: bool = True) -> None:
        from livekit import rtc
        self._rtc = rtc
        self.rate = int(rate)
        self.frame = self.rate // 100
        self._apm = rtc.AudioProcessingModule(echo_cancellation=True, noise_suppression=noise_suppression,
                                              high_pass_filter=True, auto_gain_control=gain_control)
        self._lock = threading.Lock()
        self._render_rest = np.zeros(0, dtype="<i2")
        self._capture_rest = np.zeros(0, dtype="<i2")
        self._out_rest = np.zeros(0, dtype=np.float32)
        self.delay_ms: int | None = None
        self.active = True
        log.info("echo canceller on (WebRTC AEC3, %d Hz, noise suppression %s, gain control %s)", self.rate, noise_suppression, gain_control)

    def _fail(self, what: str, e: Exception) -> None:
        if self.active:
            log.warning("echo canceller stopped (%s: %s): the microphone goes through as it is", what, e)
        self.active = False

    def set_delay_ms(self, ms: float) -> None:
        """The delay between a sample going to the speakers and its echo reaching the microphone, as the device reports it."""
        ms = int(round(ms))
        if not self.active or ms == self.delay_ms or ms < 0:
            return
        try:
            with self._lock:
                self._apm.set_stream_delay_ms(ms)
            self.delay_ms = ms
        except Exception as e:  # noqa: BLE001
            self._fail("delay", e)

    def render(self, samples) -> None:
        """What is going to the speakers now (float32, or PCM int16 in bytes), at the canceller's rate."""
        if not self.active:
            return
        pcm = _int16(samples)
        try:
            with self._lock:
                buf = np.concatenate([self._render_rest, pcm]) if self._render_rest.size else pcm
                n = self.frame
                full = (buf.size // n) * n
                for i in range(0, full, n):
                    self._apm.process_reverse_stream(self._rtc.AudioFrame(buf[i:i + n].tobytes(), self.rate, 1, n))
                self._render_rest = buf[full:].copy()
        except Exception as e:  # noqa: BLE001
            self._fail("reference", e)

    def capture(self, samples: np.ndarray) -> np.ndarray:
        """The microphone block without the echo, as long as the one given. A block that is not a whole number of 10 ms frames comes
        back shifted by the remainder."""
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        if not self.active or x.size == 0:
            return x
        try:
            with self._lock:
                pcm = _int16(x)
                buf = np.concatenate([self._capture_rest, pcm]) if self._capture_rest.size else pcm
                n = self.frame
                full = (buf.size // n) * n
                outs = []
                for i in range(0, full, n):
                    f = self._rtc.AudioFrame(buf[i:i + n].tobytes(), self.rate, 1, n)
                    self._apm.process_stream(f)
                    outs.append(np.frombuffer(bytes(f.data), dtype="<i2"))
                self._capture_rest = buf[full:].copy()
            done = (np.concatenate(outs).astype(np.float32) / 32768.0) if outs else np.zeros(0, dtype=np.float32)
            ready = np.concatenate([self._out_rest, done]) if self._out_rest.size else done
            if ready.size < x.size:                       # the first block of a remainder: silence in front, once
                ready = np.concatenate([np.zeros(x.size - ready.size, dtype=np.float32), ready])
            self._out_rest = ready[x.size:].copy()
            return ready[:x.size]
        except Exception as e:  # noqa: BLE001
            self._fail("microphone", e)
            return x
