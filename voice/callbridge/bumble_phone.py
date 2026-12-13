"""The phone line's HFP Hands-Free over a dedicated Bluetooth radio driven by Bumble.

Windows' own Bluetooth stack presents the PC as a "Computer", and a phone will not route a call's audio to a Computer-class device,
so the call stays silent even when the PC is paired as a headset (see docs/voice/bluetooth-radio.md and the task diary). Here Bumble
drives the radio directly (bt_intel loads its firmware; the radio is on WinUSB) and presents an AUDIO-class Hands-Free, which the phone
does route call audio to. It pairs once (the bond is saved to a keystore), and when a call is active it asks the phone for the audio
(AT+BCC) and bridges the SCO link to the voice session as float32 mono PCM, the same read()/write() shape as audio_hfp.HfpAudioIO.

Narrowband CVSD (8 kHz) only: the controller runs the codec, so the SCO carries linear PCM over HCI and no software mSBC is needed.

Run it standalone to bring the radio up and, with a paired phone, watch the HFP and SCO state (no voice session attached):

    python -m voice.callbridge.bumble_phone [--transport usb:8087:0026] [--keys <file>] [--seconds N]

It is not yet wired into the call orchestrator; `BumblePhone` is the backend the orchestrator will open in place of the Windows
Kernel-Streaming HFP (audio_hfp.find_hfp_devices / HfpAudioIO) once the live SCO audio is validated on the hardware.
"""
from __future__ import annotations

import asyncio
import collections
import logging
import threading

import numpy as np

log = logging.getLogger("callbridge.bumble_phone")

DEFAULT_TRANSPORT = "usb:8087:0026"       # the dedicated Intel radio on WinUSB
COD_AUDIO_HANDSFREE = 0x200408            # service: Audio | major: Audio/Video | minor: Hands-free
SCO_RATE = 8000                           # CVSD narrowband


def _hf_configuration():
    from bumble import hfp
    return hfp.HfConfiguration(
        supported_hf_features=[hfp.HfFeature.CODEC_NEGOTIATION, hfp.HfFeature.ESCO_S4_SETTINGS_SUPPORTED,
                               hfp.HfFeature.CLI_PRESENTATION_CAPABILITY],
        supported_hf_indicators=[hfp.HfIndicator.BATTERY_LEVEL],
        supported_audio_codecs=[hfp.AudioCodec.CVSD],      # narrowband only: the controller does the codec, SCO carries PCM
    )


class _ScoBridge:
    """The SCO audio as a thread-safe float32 mono stream at SCO_RATE, read()/write() like HfpAudioIO. The Bumble loop pushes received
    PCM in and, paced by the SCO clock (one reply per received packet), pops PCM to send; the voice thread reads and writes."""

    def __init__(self, block_frames: int):
        self._block = block_frames
        self._lock = threading.Lock()
        self._rx = collections.deque()     # int16 PCM received from the phone (the other party's voice)
        self._tx = collections.deque()     # int16 PCM to send to the phone (the avatar's voice)
        self._rx_n = 0
        self._tx_n = 0
        self.active = False

    # -- the voice session side (another thread) --------------------------------------------------
    def read(self) -> np.ndarray:
        """block_frames of float32 mono; zero-filled when the phone has sent nothing yet (the call's silence)."""
        with self._lock:
            take = min(self._rx_n, self._block)
            out = np.zeros(self._block, dtype=np.float32)
            got = 0
            while got < take and self._rx:
                chunk = self._rx[0]
                n = min(len(chunk), take - got)
                out[got:got + n] = chunk[:n].astype(np.float32) / 32768.0
                if n == len(chunk):
                    self._rx.popleft()
                else:
                    self._rx[0] = chunk[n:]
                got += n
            self._rx_n -= got
        return out

    def write(self, samples: np.ndarray) -> None:
        pcm = np.clip(samples, -1.0, 1.0)
        pcm = (pcm * 32767.0).astype("<i2")
        with self._lock:
            self._tx.append(pcm)
            self._tx_n += len(pcm)

    def pending_s(self) -> float:
        with self._lock:
            return self._tx_n / SCO_RATE

    # -- the Bumble loop side ---------------------------------------------------------------------
    def on_rx(self, pcm: np.ndarray) -> None:
        with self._lock:
            self._rx.append(pcm.copy())
            self._rx_n += len(pcm)

    def take_tx(self, n_samples: int) -> np.ndarray:
        """n_samples int16 to send now; silence when nothing is queued (keeps the SCO link fed)."""
        out = np.zeros(n_samples, dtype="<i2")
        with self._lock:
            got = 0
            while got < n_samples and self._tx:
                chunk = self._tx[0]
                take = min(len(chunk), n_samples - got)
                out[got:got + take] = chunk[:take]
                if take == len(chunk):
                    self._tx.popleft()
                else:
                    self._tx[0] = chunk[take:]
                got += take
            self._tx_n = max(0, self._tx_n - got)
        return out


class BumblePhone:
    """Opens the radio, presents the audio Hands-Free, keeps the bond, and exposes the SCO as read()/write(). Lives on its own asyncio
    loop in a thread; the voice session calls read()/write() from another thread."""

    def __init__(self, transport: str = DEFAULT_TRANSPORT, keystore_path: str | None = None, name: str = "TaDaMoo Phone",
                 peer_address: str | None = None, block_ms: int = 20):
        self.transport = transport
        self.keystore_path = keystore_path
        self.name = name
        self.peer_address = peer_address        # the phone's address: when set, we connect to it (it does not reconnect on its own)
        self.bridge = _ScoBridge(block_frames=int(SCO_RATE * block_ms / 1000))
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._device = None
        self._sco_handle: int | None = None
        self._audio_asked = False
        self._rx_packets = 0
        self._tx_packets = 0

    # -- lifecycle --------------------------------------------------------------------------------
    def start(self, timeout: float = 30.0) -> None:
        self._thread = threading.Thread(target=self._run, name="bumble-phone", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout):
            raise RuntimeError("the Bumble radio did not come up in time")

    def stop(self) -> None:
        self._stop.set()
        if self._loop:
            self._loop.call_soon_threadsafe(lambda: None)
        if self._thread:
            self._thread.join(timeout=5)

    # the audio interface the voice session uses (HfpAudioIO shape)
    def read(self) -> np.ndarray:
        return self.bridge.read()

    def write(self, samples: np.ndarray) -> None:
        self.bridge.write(samples)

    def pending_s(self) -> float:
        return self.bridge.pending_s()

    @property
    def call_audio_active(self) -> bool:
        return self.bridge.active

    # -- the Bumble loop --------------------------------------------------------------------------
    def _run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._main())
        except Exception as e:  # noqa: BLE001
            log.error("bumble phone stopped: %s", e)
        finally:
            self._ready.set()      # unblock start() even on failure

    async def _main(self) -> None:
        from bumble.device import Device, DeviceConfiguration
        from bumble.host import Host
        from bumble.pairing import PairingConfig, PairingDelegate
        from bumble.transport import open_transport
        from bumble import hfp, rfcomm
        from . import bt_intel

        async with await open_transport(self.transport) as (source, sink):
            host = Host(source, sink)
            await host.reset(driver_factory=bt_intel.driver_factory(source))
            device = Device(config=DeviceConfiguration(
                name=self.name, class_of_device=COD_AUDIO_HANDSFREE,
                classic_enabled=True, connectable=True, discoverable=True), host=host)
            self._device = device
            if self.keystore_path:
                from bumble.keys import JsonKeyStore
                device.keystore = JsonKeyStore(namespace="tadamoo", filename=self.keystore_path)
            device.pairing_config_factory = lambda conn: PairingConfig(
                sc=True, mitm=False, bonding=True, delegate=PairingDelegate(PairingDelegate.NO_OUTPUT_NO_INPUT))
            device.host.on("sco_packet", self._on_sco_packet)
            device.on("sco_connection", self._on_sco_connection)
            device.on("sco_request", lambda *a: log.info("SCO requested by the phone"))

            await device.power_on()
            server = rfcomm.Server(device)
            channel = server.listen(lambda dlc: self._on_hfp(hfp, dlc))
            device.sdp_service_records = {1: hfp.make_hf_sdp_records(1, channel, _hf_configuration())}
            await device.set_connectable(True)
            await device.set_discoverable(True)
            log.info("bumble phone up: %s '%s' (audio class), HFP channel %s", device.public_address, self.name, channel)
            if self.peer_address:
                asyncio.create_task(self._connect_to_phone(device, hfp, rfcomm))
            self._ready.set()
            last = (0, 0)
            while not self._stop.is_set():
                await asyncio.sleep(2.0)
                if self.bridge.active and (self._rx_packets, self._tx_packets) != last:
                    log.info("call audio flowing: %d packets in, %d out", self._rx_packets, self._tx_packets)
                    last = (self._rx_packets, self._tx_packets)

    async def _connect_to_phone(self, device, hfp, rfcomm) -> None:
        """A phone does not reconnect to a bonded handsfree on its own; the HF connects to it (4.2 HF-initiated SLC). Connect the link,
        find the phone's Handsfree Audio Gateway RFCOMM channel, open it, and run HFP."""
        from bumble.core import BT_HANDSFREE_AUDIO_GATEWAY_SERVICE, PhysicalTransport
        for attempt in range(1, 8):
            if self._stop.is_set():
                return
            try:
                conn = await asyncio.wait_for(device.connect(self.peer_address, transport=PhysicalTransport.BR_EDR), timeout=15)
                await conn.authenticate()                   # bonded: this encrypts the link from the saved key
                channel = await rfcomm.find_rfcomm_channel_with_uuid(conn, BT_HANDSFREE_AUDIO_GATEWAY_SERVICE)
                if not channel:
                    log.warning("the phone exposes no Handsfree Audio Gateway service")
                    return
                mux = await rfcomm.Client(conn).start()
                dlc = await mux.open_dlc(channel)
                log.info("connected to the phone %s, Handsfree channel %s", self.peer_address, channel)
                self._on_hfp(hfp, dlc)
                return
            except Exception as e:  # noqa: BLE001
                log.warning("connecting to the phone (try %d): %s", attempt, e)
                await asyncio.sleep(3)

    def _on_hfp(self, hfp, dlc) -> None:
        protocol = hfp.HfProtocol(dlc, _hf_configuration())
        self._audio_asked = False

        async def ask_audio():
            if self._audio_asked:
                return
            self._audio_asked = True
            try:
                await protocol.setup_audio_connection()     # AT+BCC: tell the phone to send the call audio to us
            except Exception as e:  # noqa: BLE001
                log.warning("AT+BCC: %s", e)

        def on_indicator(state):
            name = getattr(state.indicator, "name", "")
            log.info("phone indicator %s = %s", name, state.current_status)
            if name in ("CALL", "CALL_SETUP") and state.current_status:
                asyncio.create_task(ask_audio())
            elif name == "CALL" and not state.current_status:
                self._audio_asked = False                   # call ended: ready for the next

        protocol.on(protocol.EVENT_AG_INDICATOR, on_indicator)

        async def poll_calls():
            # Some phones do not report the call indicator to an HF they did not themselves connect; also ask directly (AT+CLCC) and
            # request the audio as soon as a call is there, so the SCO comes to us instead of the earpiece.
            while not self._stop.is_set():
                await asyncio.sleep(2.0)
                try:
                    calls = await protocol.query_current_calls()
                except Exception:  # noqa: BLE001
                    continue
                if calls and not self._audio_asked:
                    log.info("a call is up (%d), requesting the audio", len(calls))
                    await ask_audio()
                elif not calls:
                    self._audio_asked = False

        async def slc():
            try:
                await protocol.initiate_slc()
                log.info("HFP service-level connection up (we are the phone's handsfree)")
                asyncio.create_task(poll_calls())
            except Exception as e:  # noqa: BLE001
                log.warning("SLC: %s", e)
        asyncio.create_task(slc())

    def _on_sco_connection(self, sco_link) -> None:
        self._sco_handle = getattr(sco_link, "handle", None)
        self.bridge.active = True
        log.info("SCO up (call audio flowing), handle %s", self._sco_handle)

    def _on_sco_packet(self, connection_handle: int, packet) -> None:
        # CVSD: the SCO payload is 16-bit LE linear PCM. Push it to the voice session, and reply with the same number of samples from
        # the avatar's queue so the SCO link stays fed (paced by the phone's clock).
        data = bytes(getattr(packet, "data", b""))
        if data:
            n = len(data) // 2
            self.bridge.on_rx(np.frombuffer(data[: n * 2], dtype="<i2"))
            self._rx_packets += 1
            tx = self.bridge.take_tx(n)
            self._tx_packets += 1
            if self._sco_handle is not None and self._device is not None:
                try:
                    self._device.host.send_sco_sdu(self._sco_handle, tx.tobytes())
                except Exception as e:  # noqa: BLE001
                    log.debug("send_sco_sdu: %s", e)


def _main(argv=None) -> int:
    import argparse
    import time

    ap = argparse.ArgumentParser()
    ap.add_argument("--transport", default=DEFAULT_TRANSPORT)
    ap.add_argument("--keys", default=None)
    ap.add_argument("--phone", default=None, help="the phone's Bluetooth address: when given, connect to it instead of waiting")
    ap.add_argument("--seconds", type=int, default=600)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    phone = BumblePhone(transport=a.transport, keystore_path=a.keys, peer_address=a.phone)
    phone.start()
    log.info("running for %d s (pair the phone to '%s', then place a call to see the SCO)", a.seconds, phone.name)
    try:
        time.sleep(a.seconds)
    except KeyboardInterrupt:
        pass
    phone.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
