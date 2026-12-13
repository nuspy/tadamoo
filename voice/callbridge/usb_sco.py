"""SCO audio towards a USB Bluetooth radio, written the way Linux's btusb writes it.

Bumble's USB transport sends each SCO packet as a transfer of its own and waits for it to finish before the next: between two transfers a USB frame goes by empty.
An audio stream of 16-bit samples at 8 kHz fills the isochronous endpoint to the last byte (17 bytes in every millisecond, the packet headers included), so each
empty frame is audio the radio never gets: it sends mostly silence and a few weak bursts. IsoOut submits every packet at once, as a transfer that is queued behind
the ones before it, so the frames follow one another with none left empty; it keeps its transfers in a pool, and drops a packet (and counts it) rather than let the
queue grow without end.

The radio's clock decides when audio is needed: write one packet for each one that arrives from the radio, and a few at the start so that the radio has some in hand.
"""
from __future__ import annotations

import logging
import threading

log = logging.getLogger(__name__)

HEADER = 3                   # an HCI SCO packet: connection handle (2), data length (1), then the data
MAX_DATA = 255
POOL = 64                    # transfers that can be queued at once: about 190 ms of 48-byte packets


class IsoOut:
    def __init__(self, device, endpoint: int, max_packet_size: int, pool: int = POOL) -> None:
        if max_packet_size <= 0:
            raise ValueError("the isochronous endpoint has no bandwidth: select the SCO alternate setting first")
        self.device, self.endpoint, self.max_packet_size = device, endpoint, max_packet_size
        self._lock = threading.Lock()
        frames = -(-(HEADER + MAX_DATA) // max_packet_size)          # the most a packet can take
        self._free = [device.getTransfer(iso_packets=frames) for _ in range(pool)]
        self._busy: set = set()
        self.sent = self.dropped = self.errors = 0
        self.closed = False

    @classmethod
    def from_sink(cls, sink, pool: int = POOL) -> "IsoOut":
        """From Bumble's USB packet sink: the radio's USB handle and its isochronous OUT endpoint."""
        endpoint = sink.isochronous_out
        if endpoint is None:
            raise ValueError("this radio's USB transport has no SCO endpoints: open it with +sco=<alternate setting>")
        return cls(sink.device, endpoint.getAddress(), endpoint.getMaxPacketSize(), pool)

    def send(self, packet: bytes) -> bool:
        """packet: a whole HCI SCO packet without its type byte (the header and the data). Returns False if it was dropped."""
        frames = [packet[i:i + self.max_packet_size] for i in range(0, len(packet), self.max_packet_size)]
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
