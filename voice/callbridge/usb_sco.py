"""SCO audio towards a USB Bluetooth radio, written the way Linux's btusb writes it.

Bumble's USB transport sends each SCO packet as a transfer of its own and waits for it to finish before the next: between two transfers a USB frame goes by empty.
An audio stream of 16-bit samples at 8 kHz fills the isochronous endpoint to the last byte (17 bytes in every millisecond, the packet headers included), so each
empty frame is audio the radio never gets: it sends mostly silence and a few weak bursts. IsoOut submits every packet at once, as a transfer that is queued behind
the ones before it, so the frames follow one another with none left empty; it keeps its transfers in a pool, and drops a packet (and counts it) rather than let the
queue grow without end.

Pacer decides when each packet goes: the radio hands over what it received in batches of about 128 ms, so a packet per arrival would reach it as a burst it cannot hold and
then nothing for 100 ms. Pacer keeps time with the local clock, a few packets in hand, and uses the radio's batches only to correct the slow drift between the two clocks.
"""
from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger(__name__)

HEADER = 3                   # an HCI SCO packet: connection handle (2), data length (1), then the data
MAX_DATA = 255
POOL = 64                    # transfers that can be queued at once: about 190 ms of 48-byte packets


class IsoOut:
    def __init__(self, device, endpoint: int, max_packet_size: int, pool: int = POOL, max_frames: int = 0) -> None:
        if max_packet_size <= 0:
            raise ValueError("the isochronous endpoint has no bandwidth: select the SCO alternate setting first")
        self.device, self.endpoint, self.max_packet_size = device, endpoint, max_packet_size
        self._lock = threading.Lock()
        self.max_frames = max_frames or -(-(HEADER + MAX_DATA) // max_packet_size)          # the most one transfer can take
        self._free = [device.getTransfer(iso_packets=self.max_frames) for _ in range(pool)]
        self._busy: set = set()
        self.sent = self.dropped = self.errors = 0
        self.closed = False

    @classmethod
    def from_sink(cls, sink, pool: int = POOL, max_frames: int = 0) -> "IsoOut":
        """From Bumble's USB packet sink: the radio's USB handle and its isochronous OUT endpoint."""
        endpoint = sink.isochronous_out
        if endpoint is None:
            raise ValueError("this radio's USB transport has no SCO endpoints: open it with +sco=<alternate setting>")
        return cls(sink.device, endpoint.getAddress(), endpoint.getMaxPacketSize(), pool, max_frames)

    def send(self, packet: bytes) -> bool:
        """packet: one or more whole HCI SCO packets without their type byte (the header and the data). Returns False if it was dropped."""
        frames = [packet[i:i + self.max_packet_size] for i in range(0, len(packet), self.max_packet_size)]
        if len(frames) > self.max_frames:
            raise ValueError(f"{len(packet)} bytes do not fit one transfer of {self.max_frames} frames")
        with self._lock:
            if self.closed or not self._free:
                self.dropped += 1
                return False
            transfer = self._free.pop()
            self._busy.add(transfer)
        transfer.setIsochronous(self.endpoint, packet, callback=self._done, iso_transfer_length_list=[len(f) for f in frames])
        try:
            transfer.submit()
        except Exception as e:  # noqa: BLE001 - a radio that went away
            log.warning("SCO write failed: %s", e)
            self._release(transfer)
            with self._lock:
                self.errors += 1
            return False
        with self._lock:
            self.sent += 1
        return True

    def _done(self, transfer) -> None:
        if transfer.getStatus() != 0:
            with self._lock:
                self.errors += 1
        self._release(transfer)

    def _release(self, transfer) -> None:
        with self._lock:
            self._busy.discard(transfer)
            if not self.closed:
                self._free.append(transfer)

    def close(self) -> None:
        """Cancels what is still queued. Transfers that were never submitted are closed here; the others by the transport's own teardown."""
        with self._lock:
            self.closed = True
            busy, free = list(self._busy), list(self._free)
            self._free.clear()
        for transfer in busy:
            try:
                transfer.cancel()
            except Exception:  # noqa: BLE001 - already finished
                pass
        for transfer in free:
            try:
                transfer.close()
            except Exception:  # noqa: BLE001
                pass

    @property
    def in_flight(self) -> int:
        with self._lock:
            return len(self._busy)


def sco_packet(handle: int, pcm: bytes) -> bytes:
    """The HCI SCO packet for 16-bit PCM samples, as the radio takes it (without the packet type byte)."""
    if len(pcm) > MAX_DATA:
        raise ValueError(f"a SCO packet holds at most {MAX_DATA} bytes of data")
    return (handle & 0x0FFF).to_bytes(2, "little") + bytes([len(pcm)]) + pcm


class Pacer:
    """Sends fixed-size packets of samples at the sample rate. Call tick() often (every few milliseconds); on_received() with the sample count of every batch the radio delivers."""

    MAX_ADJUST = 0.002            # the clock correction never exceeds 0.2%
    SETTLE_S = 30.0               # a clock error is taken out over about this many seconds
    RESYNC = 1536                 # samples: a larger error is not a clock drift, the stream is moved at once

    def __init__(self, send, samples: int = 24, lead: int = 6, rate: int = 8000, clock=time.perf_counter) -> None:
        self._send, self.samples, self.lead, self.rate, self._clock = send, samples, lead, rate, clock
        self.sent = 0                # packets sent
        self.received = 0            # samples the radio has delivered
        self.adjust = 0.0            # fraction by which the local clock runs fast (+) or slow (-) against the radio's
        self._error = 0.0            # smoothed samples by which we are ahead of the radio, beyond the lead
        self._virtual = 0.0          # samples of time elapsed, as counted with the adjusted clock
        self._last = None
        self._waiting = False

    def start(self, wait: bool = False) -> None:
        """The first packets, so that the radio has some in hand; the clock runs from here. With wait, nothing goes until the radio delivers its first batch: the
        radio starts handing over audio some time after the link is up, and what is sent before is more than its few buffers hold."""
        if wait:
            self._waiting, self._last = True, None
            return
        self._waiting = False
        self._last = self._clock()
        self.sent = self.received = 0
        self._virtual = 0.0
        self._error, self.adjust = 0.0, 0.0
        for _ in range(self.lead):
            self._emit()

    def _emit(self) -> None:
        self._send()
        self.sent += 1

    def tick(self) -> int:
        """Sends the packets that have come due; returns how many."""
        if self._last is None:
            return 0
        now = self._clock()
        self._virtual += (now - self._last) * self.rate * (1.0 + self.adjust)
        self._last = now
        due = self.lead + int(self._virtual // self.samples)
        n = 0
        while self.sent < due:
            self._emit()
            n += 1
        return n

    def on_received(self, samples: int) -> None:
        """A batch of `samples` came from the radio: how far ahead of it we are decides the correction."""
        if self._waiting:
            self.start()                                 # this first batch only says that the radio is running: the count starts after it
            return
        self.received += samples
        ahead = (self.sent - self.lead) * self.samples - self.received
        self._error = 0.9 * self._error + 0.1 * ahead
        if abs(self._error) > self.RESYNC:
            if self._error > 0:
                self._virtual -= self._error                                  # too far ahead: pause until the radio has caught up
            else:
                self._virtual += min(-self._error, self.lead * self.samples)  # too far behind: bring the stream forward, but only as far as the radio holds
            self._error = 0.0
        self.adjust = max(-self.MAX_ADJUST, min(self.MAX_ADJUST, -self._error / (self.rate * self.SETTLE_S)))
