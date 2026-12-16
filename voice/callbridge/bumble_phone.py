"""The phone line over a dedicated Bluetooth radio driven by Bumble: the call's audio and its control, both through the phone's Hands-Free profile.

A phone routes a call's audio to an audio-class hands-free, not to the Windows Bluetooth stack's "Computer" (see docs/voice/bluetooth-radio.md).
Bumble drives a USB radio of its own (a dongle, never the PC's Bluetooth) and presents it as a hands-free; the phone then sends the call audio
to it and takes the call commands from it (dial, answer, hang up, call state). The controller runs the CVSD codec, so the audio crosses the radio
as 16-bit linear PCM at 8 kHz.

BumblePhone has the shape CallBridge asks of a phone (call, answer, hangup, status) and `audio_io()` gives the voice session the shape of
audio_hfp.HfpAudioIO (read, write, pause, resume, pending_s).

The USB side of the audio is in usb_sco.py: the radio takes SCO packets of exactly 48 bytes, written as back-to-back isochronous transfers
and paced by the local clock.

Run it standalone to bring the radio up and watch the call state:

    python -m callbridge.bumble_phone [--transport usb:VID:PID] [--firmware DIR] [--keys FILE] [--seconds N]
"""
from __future__ import annotations

import asyncio
import collections
import concurrent.futures
import json
import logging
import os
import threading
import time

import numpy as np

from .phone_client import PhoneError

log = logging.getLogger("callbridge.bumble_phone")

COD_AUDIO_HANDSFREE = 0x200408            # service: Audio | major: Audio/Video | minor: Hands-free
SCO_RATE = 8000                           # CVSD narrowband
SCO_PACKET_SAMPLES = 24                   # the radio takes SCO packets of exactly 48 bytes
PHONE_LISTEN_S = 10.0                     # between two calls to the phone, the radio only listens
PHONE_FIRST_S = 2.0                       # and before the first, the phone's own connection gets this long
PHONE_OPENS_S = 1.5                       # after the link is made, the time the phone has to open the hands-free channel itself
PHONE_CALL_S = 15.0                       # the time the radio gives its own call to the phone to connect
PHONE_LINK_PATIENCE_S = 30.0              # how long a link the phone made may take to reach the hands-free channel
AUDIO_RETRY_S = 1.5                       # after the phone closes the audio of a call that goes on, the time before it is asked to bring it back
AUDIO_ASKS_MAX = 3                        # how many times a call asks the phone for its audio
AUDIO_GRACE_S = 4.0                       # how long a call that this radio placed or answered may go without its audio here before the phone is asked for it
SCO_LEAD = 10                             # packets kept ahead of the radio: enough to ride out a busy process, under the 12 buffers of its controller
SCO_ALTERNATE = 2                         # USB alternate setting of the radio's SCO interface for 16-bit audio
# The classic accept with the HFP S4 settings: latency 12 ms, retransmissions on, EV3 and 2-EV3 packets. Left to the peer (latency
# 0xFFFF, effort 0xFF, every type) the link comes up without retransmissions and a third of the packets arrive damaged.
SCO_ACCEPT = dict(transmit_bandwidth=8000, receive_bandwidth=8000, max_latency=0x000C, voice_setting=0x0060,
                  retransmission_effort=0x02, packet_type=0x0388)
BT_CLASS = (0xE0, 0x01, 0x01)             # USB class, subclass, protocol of a Bluetooth controller
INTEL_VENDOR = 0x8087
CSR_VENDOR = 0x0A12


# ---- choosing the dedicated radio ------------------------------------------------------------------------------------------------------

def radio_kind(vendor: int) -> str:
    """Which firmware loader a radio needs: Intel's, none (CSR runs standard HCI) or Realtek's (what the common dongles carry)."""
    if vendor == INTEL_VENDOR:
        return "intel"
    if vendor == CSR_VENDOR:
        return "generic"
    return "realtek"


def choose_radio(candidates: list[tuple[int, int]], wanted: str = "") -> tuple[int, int] | None:
    """candidates: (vendor, product) of the Bluetooth radios the program can open. wanted: "VID:PID" in hex, or "" for the only one.
    With several radios and none named, nothing is chosen: the PC's own radio must never be taken by guess."""
    if wanted:
        vid, _, pid = wanted.replace("usb:", "").partition(":")
        key = (int(vid, 16), int(pid.split("+")[0], 16))
        return key if key in candidates else None
    return candidates[0] if len(candidates) == 1 else None


def usb_bluetooth_radios() -> list[tuple[int, int]]:
    """The Bluetooth controllers on USB that this program can open: the ones whose driver is the one libusb works with. A radio on the
    Microsoft Bluetooth driver is not among them, which is what keeps the PC's own radio out."""
    import usb1
    found = []
    with usb1.USBContext() as ctx:
        for dev in ctx.getDeviceList():
            if (dev.getDeviceClass(), dev.getDeviceSubClass(), dev.getDeviceProtocol()) != BT_CLASS:
                continue
            try:
                dev.open().close()
            except usb1.USBError:
                continue
            found.append((dev.getVendorID(), dev.getProductID()))
    return found


# ---- the audio the voice session reads and writes -----------------------------------------------------------------------------------------

class ScoStream:
    """The SCO audio as a thread-safe stream: what the phone sends is read in blocks of float32; what the voice writes waits to be taken, in
    packets, by the radio's clock (silence when nothing is queued)."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._rx: collections.deque = collections.deque()
        self._rx_n = 0
        self._tx: collections.deque = collections.deque()
        self._tx_n = 0
        self.active = False
        self.paused = False

    # the radio's side (the Bumble loop)
    def on_rx(self, pcm: np.ndarray) -> None:
        with self._cond:
            self._rx.append(pcm.copy())
            self._rx_n += len(pcm)
            self._cond.notify_all()

    def take_tx(self, n_samples: int) -> np.ndarray:
        """n_samples int16 to send now; silence when nothing is queued or the voice is paused."""
        out = np.zeros(n_samples, dtype="<i2")
        with self._cond:
            if self.paused:
                return out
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

    def reset(self) -> None:
        with self._cond:
            self._rx.clear()
            self._tx.clear()
            self._rx_n = self._tx_n = 0
            self._cond.notify_all()

    # the voice session's side
    def read(self, block_frames: int, timeout: float = 1.0) -> np.ndarray:
        """block_frames of float32 mono. Waits for them; after `timeout` returns what there is, filled with silence."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._rx_n < block_frames:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self._cond.wait(left)
            out = np.zeros(block_frames, dtype=np.float32)
            got, take = 0, min(self._rx_n, block_frames)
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
        pcm = (np.clip(np.asarray(samples, dtype=np.float32).ravel(), -1.0, 1.0) * 32767.0).astype("<i2")
        with self._cond:
            self._tx.append(pcm)
            self._tx_n += len(pcm)

    def clear_out(self) -> None:
        with self._cond:
            self._tx.clear()
            self._tx_n = 0

    def pending_s(self) -> float:
        with self._cond:
            return self._tx_n / SCO_RATE


class BumbleAudioIO:
    """What the voice session opens in place of HfpAudioIO: the phone's call audio as read()/write() of float32 mono at 8 kHz. The call is a
    digital line, so there is no echo to cancel and no microphone level."""

    def __init__(self, stream: ScoStream, sample_rate: int, block_ms: int, gain=None) -> None:
        if sample_rate != SCO_RATE:
            raise ValueError(f"the phone line carries {SCO_RATE} Hz audio, not {sample_rate}")
        self._stream, self._gain = stream, gain
        self.sample_rate = sample_rate
        self.block_frames = int(sample_rate * block_ms / 1000)
        self._aec = None
        self.mic_rms = 0.0
        self.out_level = 0.0

    def __enter__(self) -> "BumbleAudioIO":
        self._stream.reset()
        self._stream.paused = False
        return self

    def __exit__(self, *exc) -> None:
        self._stream.clear_out()
        self._stream.paused = False

    @property
    def paused(self) -> bool:
        return self._stream.paused

    def read(self) -> np.ndarray:
        x = self._stream.read(self.block_frames)
        self.mic_rms = float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0
        return x

    def write(self, samples: np.ndarray) -> None:
        x = np.asarray(samples, dtype=np.float32).ravel()
        if self._gain is not None:
            x = self._gain.applica(x, self.sample_rate)
        self.out_level = float(np.max(np.abs(x))) if len(x) else 0.0
        self._stream.write(x)

    def pause(self) -> None:
        self._stream.paused = True

    def resume(self) -> None:
        self._stream.paused = False

    def clear_out(self) -> None:
        self._stream.clear_out()

    def pending_s(self) -> float:
        return self._stream.pending_s()


# ---- the phone's call state, from the Hands-Free indicators ---------------------------------------------------------------------------

def phone_state(call: int, callsetup: int) -> str:
    """CallBridge's states from the AG indicators: call (0/1) and callsetup (0 none, 1 incoming, 2 dialing, 3 ringing at the other end)."""
    if call:
        return "OFFHOOK"
    if callsetup == 1:
        return "RINGING"
    if callsetup in (2, 3):
        return "DIALING"
    return "IDLE"


# ---- the radio ----------------------------------------------------------------------------------------------------------------------------

class BumblePhone:
    """Opens the radio, presents the hands-free, keeps the link to the phone, and carries the call: control with call/answer/hangup/status, audio
    with audio_io(). It lives on an asyncio loop of its own in a thread."""

    def __init__(self, transport: str, kind: str = "realtek", firmware_dir: str = "", keystore_path: str | None = None,
                 name: str = "TaDaMoo", peer_address: str = "") -> None:
        self.transport = transport if "+sco=" in transport else f"{transport}+sco={SCO_ALTERNATE}"
        self.kind = kind
        self.firmware_dir = firmware_dir
        self.keystore_path = keystore_path
        self.name = name
        self._peer = peer_address
        self.peer_source = None                 # where the chosen phone is read from while running (the settings), when it is not fixed
        self.phone: dict = {}                   # the phone on the hands-free link now: {"address", "name"}
        self._seen: dict = {}                   # the phones that connected to the radio in this run, paired or not: {address: name}
        self._last = ""                         # the phone that was on the line last, tried first by an automatic radio
        self._try = 0                           # which of the paired phones the radio calls next, when none has connected
        self.stream = ScoStream()
        self.bt_name = name
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._error = ""
        self._device = None
        self._protocol = None
        self._slc_up = False
        self._ind = {"call": 0, "callsetup": 0, "callheld": 0}
        self._direction = ""
        self._number = ""
        self._rings = 0                        # the rings of the incoming call, as the phone reports them
        self._driving = False                  # the call in progress was placed or answered by this radio
        self._audio_asks = 0                   # how many times the phone was asked, in this call, to bring the audio back
        self._sco_handle: int | None = None
        self._iso = None
        self._pacer = None
        self.rx_packets = 0

    # -- lifecycle -----------------------------------------------------------------------------------------------------------------------
    def start(self, timeout: float = 60.0) -> None:
        self._thread = threading.Thread(target=self._run, name="bumble-phone", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout) or self._error:
            raise RuntimeError(self._error or "the Bluetooth radio did not come up in time")

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)

    @property
    def ready(self) -> bool:
        return self._ready.is_set() and not self._error

    @property
    def peer_address(self) -> str:
        """The phone chosen for the line: when set, the radio also connects to it (it does not always connect to us); empty is automatic."""
        return (self.peer_source() if self.peer_source is not None else self._peer) or ""

    @peer_address.setter
    def peer_address(self, value: str) -> None:
        self._peer, self.peer_source = value, None

    # -- what CallBridge asks of a phone -------------------------------------------------------------------------------------------------------
    def health(self) -> bool:
        return self.ready and self._slc_up

    def identify(self) -> dict:
        return {"bt_name": self.bt_name, "control": "bluetooth"}

    # -- the phones this radio knows ------------------------------------------------------------------------------------------------------
    def bonded(self) -> list[str]:
        """The addresses of the phones paired with this radio (its keys file), upper case."""
        try:
            with open(self.keystore_path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, TypeError, ValueError):
            return []
        keys = data.get("tadamoo") if isinstance(data, dict) else None
        return [str(a).split("/")[0].upper() for a in keys] if isinstance(keys, dict) else []

    def _names_path(self) -> str:
        return os.path.join(os.path.dirname(self.keystore_path), "phones.json") if self.keystore_path else ""

    def _names(self) -> dict:
        try:
            with open(self._names_path(), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, TypeError, ValueError):
            return {}
        return {str(k).upper(): str(v) for k, v in data.items() if isinstance(v, str)} if isinstance(data, dict) else {}

    def _remember_name(self, address: str, name: str) -> None:
        """The name a phone gave, kept so that the list shows it when the phone is away."""
        path = self._names_path()
        if not path:
            return
        names = self._names()
        if names.get(address) == name:
            return
        names[address] = name
        try:
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(names, f, ensure_ascii=False)
            os.replace(path + ".tmp", path)
        except OSError as e:
            log.debug("the phone's name was not kept: %s", e)

    def phones(self) -> list[dict]:
        """The phones the person can choose from: the one on the line, then the ones paired with this radio. `name` is "" until a phone has told it."""
        bonded, names = self.bonded(), self._names()
        here = self.phone.get("address", "")
        out = []
        for address in ([here] if here else []) + bonded + list(self._seen):
            if address and all(p["address"] != address for p in out):
                out.append({"address": address, "name": names.get(address, "") or (self.phone.get("name", "") if address == here else ""),
                            "connected": address == here and self._slc_up, "paired": address in bonded, "chosen": address == self.peer_address.upper()})
        return out

    def phone_info(self) -> dict:
        return {"radio": self.bt_name, "connected": self._slc_up, "address": self.phone.get("address", ""), "name": self.phone.get("name", ""),
                "chosen": self.peer_address.upper(), "phones": self.phones()}

    def _targets(self) -> list[str]:
        """The phones the radio calls when none has connected: the chosen one; with none chosen, the paired ones, the last on the line first."""
        if self.peer_address:
            return [self.peer_address.upper()]
        bonded = self.bonded()
        return ([self._last] if self._last in bonded else []) + [a for a in bonded if a != self._last]

    def status(self) -> dict:
        state = phone_state(self._ind["call"], self._ind["callsetup"])
        out = {"state": state, "direction": self._direction if state != "IDLE" else "", "number": self._number if state != "IDLE" else ""}
        if state == "RINGING":
            out["rings"] = self._rings
        return out

    def call(self, number: str) -> dict:
        number = number.strip()
        if not number or not all(c in "+0123456789*#" for c in number):
            raise PhoneError(f"not a number to dial: {number!r}")
        self._direction, self._number, self._driving = "OUTGOING", number, True
        self._command(f"ATD{number};", timeout=15)
        return {"status": "ok"}

    def answer(self) -> dict:
        self._driving = True
        self._command("ATA", timeout=10)
        return {"status": "ok"}

    def hangup(self) -> dict:
        if phone_state(self._ind["call"], self._ind["callsetup"]) != "IDLE":
            self._command("AT+CHUP", timeout=10)
        return {"status": "ok"}

    def request_audio(self) -> dict:
        """Asks the phone to move the call's audio to this radio (a phone that routed it elsewhere)."""
        self._command("AT+BCC", timeout=10)
        return {"status": "ok"}

    def audio_io(self, sample_rate: int, block_ms: int, gain=None) -> BumbleAudioIO:
        return BumbleAudioIO(self.stream, sample_rate, block_ms, gain)

    def _command(self, text: str, timeout: float) -> None:
        if not self._slc_up or self._protocol is None or self._loop is None:
            raise PhoneError("the phone is not connected to the Bluetooth radio")

        async def go():
            await self._protocol.execute_command(text, timeout=timeout)
        try:
            asyncio.run_coroutine_threadsafe(go(), self._loop).result(timeout + 2)
        except (concurrent.futures.TimeoutError, TimeoutError) as e:
            raise PhoneError(f"{text.split(';')[0][:6]}: the phone did not answer") from e
        except Exception as e:  # noqa: BLE001 - the AG's ERROR, a closed link
            raise PhoneError(f"{text.split(';')[0][:6]}: {e}") from e

    # -- the Bumble loop -----------------------------------------------------------------------------------------------------------------
    def _run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._main())
        except Exception as e:  # noqa: BLE001
            self._error = self._error or f"{type(e).__name__}: {e}"
            log.error("the Bluetooth radio stopped: %s", self._error)
        finally:
            pending = [t for t in asyncio.all_tasks(self._loop) if not t.done()]
            for task in pending:
                task.cancel()
            if pending:
                self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            self._loop.close()
            self._ready.set()

    def _driver_factory(self, source):
        from . import bt_intel, bt_realtek
        if self.kind == "intel":
            return bt_intel.driver_factory(source)
        if self.kind == "realtek":
            return bt_realtek.driver_factory(self.firmware_dir or None)

        async def none(_host):
            return None
        return none

    async def _open_host(self):
        """The radio's first reset after a stop can go unanswered: the transport is opened again and the reset repeated."""
        from bumble.host import Host
        from bumble.transport import open_transport
        last = None
        for attempt in range(3):
            transport = await open_transport(self.transport)
            source, sink = await transport.__aenter__()
            host = Host(source, sink)
            try:
                await host.reset(driver_factory=self._driver_factory(source))
                return transport, host
            except Exception as e:  # noqa: BLE001
                last = e
                log.warning("the radio did not reset (try %d): %s: %s", attempt + 1, type(e).__name__, e)
                await transport.__aexit__(None, None, None)
                await asyncio.sleep(3)
        raise RuntimeError(f"the radio does not come up: {last}")

    async def _main(self) -> None:
        from bumble import hfp, rfcomm
        from bumble.device import Device, DeviceConfiguration
        from bumble.keys import JsonKeyStore
        from bumble.pairing import PairingConfig, PairingDelegate
        _fine_timers()
        _audio_thread_priority()
        transport, host = await self._open_host()
        try:
            device = Device(config=DeviceConfiguration(
                name=self.name, class_of_device=COD_AUDIO_HANDSFREE, classic_enabled=True, connectable=True, discoverable=True), host=host)
            self._device = device
            if self.keystore_path:
                device.keystore = JsonKeyStore(namespace="tadamoo", filename=self.keystore_path)
            device.pairing_config_factory = lambda conn: PairingConfig(
                sc=True, mitm=False, bonding=True, delegate=PairingDelegate(PairingDelegate.NO_OUTPUT_NO_INPUT))
            device.on("connection", self._on_connection)
            device.host.on("sco_packet", self._on_sco_packet)
            device.host.on("disconnection", self._on_disconnection)
            device.on("sco_connection", self._on_sco_connection)
            device.on("sco_request", lambda connection, link_type: self._accept_sco(connection))
            await device.power_on()
            server = rfcomm.Server(device)
            channel = server.listen(lambda dlc: self._on_hfp(hfp, dlc))
            device.sdp_service_records = {1: hfp.make_hf_sdp_records(1, channel, _hf_configuration())}
            await device.set_connectable(True)
            await device.set_discoverable(True)
            log.info("Bluetooth radio up: %s '%s', hands-free channel %s", device.public_address, self.name, channel)
            self._ready.set()
            if self._targets():
                asyncio.create_task(self._keep_phone(device, hfp, rfcomm))
            while not self._stop.is_set():
                await asyncio.sleep(0.5)
        finally:
            self._end_audio()
            await transport.__aexit__(None, None, None)

    # -- the link to the phone -----------------------------------------------------------------------------------------------------------
    def _phone_link(self, device):
        """The link the phone has to this radio, when it has one: a phone that sees its hands-free connects by itself within a second or two."""
        want = set(self._targets())
        return next((c for c in device.connections.values() if str(c.peer_address).split("/")[0].upper() in want), None)

    async def _keep_phone(self, device, hfp, rfcomm) -> None:
        """Brings the phone's hands-free link up and keeps it up. The phone usually connects to the radio by itself, and a connection the radio
        asks for at that moment is cancelled with the phone's own: so the radio waits for the phone, leaves alone a link the phone is making,
        and only after a quiet spell calls the phone itself, with a time limit on every step."""
        from bumble.core import BT_HANDSFREE_AUDIO_GATEWAY_SERVICE, PhysicalTransport
        quiet = seen = time.monotonic() - (PHONE_LISTEN_S - PHONE_FIRST_S)
        while not self._stop.is_set():
            now = time.monotonic()
            link = self._phone_link(device)
            here = self.phone.get("address", "")
            if self._slc_up and here and not self._wanted(here) and phone_state(self._ind["call"], self._ind["callsetup"]) == "IDLE":
                other = next((c for c in device.connections.values() if str(c.peer_address).split("/")[0].upper() == here), None)
                log.info("the phone %s is not the chosen one: its link is closed so that the chosen phone can take the line", here)
                if other is not None:
                    try:
                        await asyncio.wait_for(other.disconnect(), timeout=5)
                    except Exception:  # noqa: BLE001
                        pass
                quiet = seen = time.monotonic() - (PHONE_LISTEN_S - PHONE_FIRST_S)
            elif self._slc_up:
                quiet = seen = now
            elif link is not None:
                if now - seen > PHONE_LINK_PATIENCE_S:                      # a link that never gets to the hands-free channel is let go
                    log.info("the phone's link did not reach the hands-free channel: closing it")
                    try:
                        await asyncio.wait_for(link.disconnect(), timeout=5)
                    except Exception:  # noqa: BLE001
                        pass
                    quiet = seen = time.monotonic()
            else:
                seen = now
                if now - quiet >= PHONE_LISTEN_S:
                    quiet = now
                    targets = self._targets()
                    if targets:
                        await self._call_phone(device, hfp, rfcomm, BT_HANDSFREE_AUDIO_GATEWAY_SERVICE, PhysicalTransport.BR_EDR, targets[self._try % len(targets)])
                        if not self._slc_up and self._protocol is None:
                            self._try += 1                                  # no hands-free link: the next paired phone is tried at the next quiet spell
                    quiet = time.monotonic()
            await asyncio.sleep(1)

    async def _call_phone(self, device, hfp, rfcomm, service, transport, target: str) -> None:
        conn = None
        try:
            conn = await asyncio.wait_for(device.connect(target, transport=transport), timeout=PHONE_CALL_S)
            await asyncio.wait_for(conn.authenticate(), timeout=20)
            await asyncio.wait_for(conn.encrypt(), timeout=10)                # the phone does not answer a service search on a link that is not encrypted
            for _ in range(int(PHONE_OPENS_S * 4)):                           # a phone that sees its hands-free opens the channel itself, and two openings at once collide
                if self._slc_up or self._protocol is not None:
                    return
                await asyncio.sleep(0.25)
            channel = await asyncio.wait_for(rfcomm.find_rfcomm_channel_with_uuid(conn, service), timeout=15)
            if not channel:
                raise RuntimeError("the phone offers no hands-free audio gateway")
            mux = await asyncio.wait_for(rfcomm.Client(conn).start(), timeout=15)
            dlc = await asyncio.wait_for(mux.open_dlc(channel), timeout=15)
            log.info("connected to the phone %s, hands-free channel %s", target, channel)
            self._on_hfp(hfp, dlc)
        except Exception as e:  # noqa: BLE001
            log.warning("connecting to the phone: %s: %s", type(e).__name__, e)
            if conn is not None:
                try:
                    await asyncio.wait_for(conn.disconnect(), timeout=5)
                except Exception:  # noqa: BLE001
                    pass

    def _on_hfp(self, hfp, dlc) -> None:
        conn = self._link_of(dlc)
        address = str(conn.peer_address).split("/")[0].upper() if conn is not None else ""
        if self._protocol is not None or (address and not self._wanted(address)):
            log.info("the phone %s is let go: %s", address or "?", "another phone is on the line" if self._protocol is not None else "it is not the chosen one")
            if conn is not None and self._loop is not None:
                asyncio.run_coroutine_threadsafe(conn.disconnect(), self._loop)
            return
        protocol = hfp.HfProtocol(dlc, _hf_configuration())
        self._protocol = protocol
        protocol.on(protocol.EVENT_AG_INDICATOR, self._on_indicator)
        protocol.on(protocol.EVENT_CLI_NOTIFICATION, lambda cli: self._on_caller(cli))
        protocol.on(protocol.EVENT_RING, self._on_ring)

        async def go():
            try:
                await protocol.initiate_slc()
                for indicator in protocol.ag_indicators:                  # the state of a call already in progress
                    self._on_indicator(indicator)
                self._slc_up = True
                log.info("hands-free link to the phone is up")
                asyncio.create_task(self._learn_phone(dlc))
                await protocol.run()                                      # then the protocol's loop: +BCS, +CIEV, RING, +CLIP
            except Exception as e:  # noqa: BLE001
                log.warning("hands-free link ended: %s: %s", type(e).__name__, e)
            finally:
                self._on_link_down(protocol)
        asyncio.create_task(go())

    def _on_connection(self, connection) -> None:
        """Any device that connects to the radio, so that a phone that is not paired yet, or whose pairing fails, is seen and named instead of silent."""
        address = str(connection.peer_address).split("/")[0].upper()
        log.info("a device connected to the radio: %s", address)
        connection.on("pairing", lambda keys: log.info("paired with %s", address))
        connection.on("pairing_failure", lambda reason: log.warning("pairing with %s failed: %s", address, reason))

        async def name_it():
            try:
                name = str(await asyncio.wait_for(self._device.request_remote_name(connection), timeout=8) or "")
            except Exception:  # noqa: BLE001 - a device that does not tell its name is listed by its address
                name = ""
            self._seen[address] = name or self._seen.get(address, "")
            if name:
                self._remember_name(address, name)
                log.info("the device %s is called %s", address, name)
        self._seen.setdefault(address, "")
        asyncio.create_task(name_it())

    def _link_of(self, dlc):
        """The connection a hands-free channel runs on: from the channel itself, else the only connection the radio has."""
        conn = getattr(getattr(getattr(dlc, "multiplexer", None), "l2cap_channel", None), "connection", None)
        if conn is None and self._device is not None:
            links = list(self._device.connections.values())
            conn = links[0] if len(links) == 1 else None
        return conn

    def _wanted(self, address: str) -> bool:
        """A phone may take the line when none is chosen (automatic) or when it is the chosen one: the other phones paired with the radio stay paired but do not take the line."""
        chosen = self.peer_address.upper()
        return not chosen or address.upper() == chosen

    async def _learn_phone(self, dlc) -> None:
        """Who the phone on the hands-free link is: its address and, when it tells, its name (kept for the list of phones)."""
        try:
            conn = self._link_of(dlc)
            if conn is None:
                return
            address = str(conn.peer_address).split("/")[0].upper()
            name = self._names().get(address, "")
            try:
                name = str(await asyncio.wait_for(self._device.request_remote_name(conn), timeout=5) or name)
            except Exception:  # noqa: BLE001 - a phone that does not tell its name is listed by its address
                pass
            self.phone, self._last, self._try = {"address": address, "name": name}, address, 0
            if name:
                self._remember_name(address, name)
            log.info("the phone on the line: %s %s", address, name)
        except Exception as e:  # noqa: BLE001
            log.debug("who the phone is: %s: %s", type(e).__name__, e)

    def _on_link_down(self, protocol) -> None:
        if self._protocol is protocol:
            self._protocol, self._slc_up, self.phone = None, False, {}
            self._ind.update(call=0, callsetup=0, callheld=0)
            log.info("hands-free link to the phone is down")

    def _on_indicator(self, state) -> None:
        name = getattr(getattr(state.indicator, "value", None), "lower", lambda: "")() or str(state.indicator)
        if name in self._ind:
            self._ind[name] = int(state.current_status)
        if name == "callsetup":
            if self._ind["callsetup"] == 1:
                self._direction, self._rings = "INCOMING", 0
            elif self._ind["callsetup"] in (2, 3):
                self._direction = "OUTGOING"
        elif name == "call" and not self._ind["call"] and not self._ind["callsetup"]:
            self._direction, self._number, self._driving, self._audio_asks = "", "", False, 0
        if name == "call" and self._ind["call"] and self._driving and self._loop is not None and self._loop.is_running():
            asyncio.ensure_future(self._audio_watch(), loop=self._loop)
        log.info("phone: call=%s callsetup=%s -> %s", self._ind["call"], self._ind["callsetup"], phone_state(self._ind["call"], self._ind["callsetup"]))

    async def _audio_watch(self, grace: float = AUDIO_GRACE_S) -> None:
        """A phone may route the audio of a call to its own earpiece; when this radio is the one that placed or answered the call, ask for it once."""
        await asyncio.sleep(grace)
        if self._protocol is None or not self._driving or self.stream.active or phone_state(self._ind["call"], self._ind["callsetup"]) != "OFFHOOK":
            return
        if self._audio_asks >= AUDIO_ASKS_MAX:
            return
        self._audio_asks += 1
        log.info("the call is up but its audio is not on this radio: asking the phone for it (%d of %d)", self._audio_asks, AUDIO_ASKS_MAX)
        try:
            await self._protocol.execute_command("AT+BCC", timeout=10)
        except Exception as e:  # noqa: BLE001 - the phone may refuse
            log.warning("the phone did not move the call's audio here: %s: %s", type(e).__name__, e)

    def _on_ring(self) -> None:
        self._rings += 1

    def _on_caller(self, cli) -> None:
        number = getattr(cli, "number", "") or ""
        if number:
            self._number = number

    # -- the call's audio ----------------------------------------------------------------------------------------------------------------
    def _accept_sco(self, connection) -> None:
        from bumble import hci
        cmd = hci.HCI_Accept_Synchronous_Connection_Request_Command(bd_addr=connection.peer_address, **SCO_ACCEPT)

        async def go():
            try:
                await self._device.host.send_command(cmd)
            except Exception as e:  # noqa: BLE001
                log.warning("accepting the call audio failed: %s: %s", type(e).__name__, e)
        asyncio.create_task(go())

    def _on_sco_connection(self, sco_link) -> None:
        from .usb_sco import IsoOut, Pacer, sco_packet
        self._end_audio()
        handle = sco_link.handle
        self._sco_handle = handle
        self.stream.reset()
        self._iso = IsoOut.from_sink(self._device.host.hci_sink)
        iso = self._iso
        self._pacer = Pacer(lambda: iso.send(sco_packet(handle, self.stream.take_tx(SCO_PACKET_SAMPLES).tobytes())), samples=SCO_PACKET_SAMPLES, lead=SCO_LEAD)
        self._pacer.start(wait=True)                                       # it starts when the radio delivers its first audio
        self.stream.active = True
        pacer = self._pacer

        async def tick():
            last = since = time.perf_counter()
            worst = 0.0
            while self._pacer is pacer:
                pacer.tick()
                await asyncio.sleep(0.002)
                now = time.perf_counter()
                worst = max(worst, now - last)
                last = now
                if now - since >= 5.0:
                    log.info("call audio: %d packets sent, %d dropped, %d usb errors, %d in flight, %d samples ahead of the radio, clock %+.0f ppm, "
                             "slowest tick %.0f ms", iso.sent, iso.dropped, iso.errors, iso.in_flight,
                             (pacer.sent - pacer.lead) * pacer.samples - pacer.received, pacer.adjust * 1e6, worst * 1000)
                    worst, since = 0.0, now
        asyncio.create_task(tick())
        log.info("call audio up (handle %s)", handle)

    def _on_sco_packet(self, connection_handle: int, packet) -> None:
        data = bytes(getattr(packet, "data", b""))
        if not data or connection_handle != self._sco_handle:
            return
        n = len(data) // 2
        self.stream.on_rx(np.frombuffer(data[:n * 2], dtype="<i2"))
        self.rx_packets += 1
        if self._pacer is not None:
            self._pacer.on_received(n)

    def _on_disconnection(self, handle: int, reason) -> None:
        if handle == self._sco_handle:
            self._end_audio()
            log.info("call audio down (reason %s)", reason)
            if self._driving and self._ind["call"] and self._loop is not None and self._loop.is_running():       # a phone may close the audio of a call that goes on: ask for it again
                asyncio.run_coroutine_threadsafe(self._audio_watch(AUDIO_RETRY_S), self._loop)

    def _end_audio(self) -> None:
        iso, self._iso, self._pacer, self._sco_handle = self._iso, None, None, None
        self.stream.active = False
        if iso is not None:
            iso.close()


def _hf_configuration():
    from bumble import hfp
    return hfp.HfConfiguration(
        supported_hf_features=[hfp.HfFeature.CODEC_NEGOTIATION, hfp.HfFeature.ESCO_S4_SETTINGS_SUPPORTED,
                               hfp.HfFeature.CLI_PRESENTATION_CAPABILITY],
        supported_hf_indicators=[hfp.HfIndicator.BATTERY_LEVEL],
        supported_audio_codecs=[hfp.AudioCodec.CVSD],      # narrowband only: the controller does the codec, SCO carries PCM
    )


def _audio_thread_priority() -> None:
    """The thread that paces the call's audio runs above the others of the process: a stall of a hundred milliseconds empties the radio's few buffers."""
    try:
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.SetThreadPriority(kernel.GetCurrentThread(), 2)          # THREAD_PRIORITY_HIGHEST
    except (AttributeError, OSError):
        pass


def _fine_timers() -> None:
    """Windows' timers tick every 15 ms unless asked for 1 ms; the audio is paced every 2 ms."""
    try:
        import ctypes
        ctypes.windll.winmm.timeBeginPeriod(1)
    except (AttributeError, OSError):
        pass


def open_configured(cfg) -> "BumblePhone | None":
    """The phone line the Config asks for: `bt_radio` is "" (off), "auto" (the only openable Bluetooth radio) or "VID:PID". Returns it started, or None
    with the reason logged."""
    wanted = (getattr(cfg, "bt_radio", "") or "").strip()
    if not wanted:
        return None
    try:
        radios = usb_bluetooth_radios()
        key = choose_radio(radios, "" if wanted.lower() == "auto" else wanted)
        if key is None:
            log.warning("Bluetooth radio: none chosen (%s; openable radios: %s)", wanted, [f"{v:04x}:{p:04x}" for v, p in radios])
            return None
        keys = getattr(cfg, "bt_keys_file", "") or None
        if keys:
            os.makedirs(os.path.dirname(keys), exist_ok=True)
        phone = BumblePhone(f"usb:{key[0]:04x}:{key[1]:04x}", radio_kind(key[0]), getattr(cfg, "bt_firmware_dir", ""),
                            keys, getattr(cfg, "bt_radio_name", "TaDaMoo") or "TaDaMoo",
                            getattr(cfg, "bt_phone_address", ""))
        phone.peer_source = lambda: getattr(cfg, "bt_phone_address", "")           # a phone chosen later in the settings is used without restarting
        phone.start()
        return phone
    except Exception as e:  # noqa: BLE001
        log.error("Bluetooth radio not started: %s", e)
        return None


def _main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--transport", default="")
    ap.add_argument("--firmware", default="")
    ap.add_argument("--keys", default=None)
    ap.add_argument("--phone", default="", help="the phone's Bluetooth address: when given, the radio connects to it instead of waiting")
    ap.add_argument("--seconds", type=int, default=600)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if a.transport:
        key = choose_radio(usb_bluetooth_radios(), a.transport)
    else:
        key = choose_radio(usb_bluetooth_radios())
    if key is None:
        log.error("no radio chosen: name one with --transport usb:VID:PID")
        return 1
    phone = BumblePhone(f"usb:{key[0]:04x}:{key[1]:04x}", radio_kind(key[0]), a.firmware, a.keys, peer_address=a.phone)
    phone.start()
    log.info("running for %d s", a.seconds)
    try:
        end = time.monotonic() + a.seconds
        while time.monotonic() < end:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    phone.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
