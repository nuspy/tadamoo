"""Telecomando del telefono via adb, senza app sul telefono.

Stessa interfaccia di `PhoneControlClient` (stato, componi, rispondi,
riaggancia, nome Bluetooth): l'audio della chiamata resta sul Bluetooth HFP del
PC, verso STT e TTS dell'agente; adb comanda solo la chiamata.

Collegamento, in quest'ordine:
  - cavo USB, se c'e';
  - rete (Wi-Fi o Tailscale) all'indirizzo `phone_adb_address`, o a quello
    imparato dal cavo: con il telefono sul cavo e senza collegamento di rete,
    adb passa in ascolto TCP sulla 5555 (`adb tcpip`) e l'indirizzo Tailscale
    del telefono viene salvato, cosi' staccato il cavo il telefono resta
    raggiungibile fino al suo prossimo riavvio;
  - debug wireless del telefono, trovato in rete locale con `adb mdns services`
    (la porta cambia a ogni riaccensione del debug wireless): collegato il
    telefono, si salvano il suo indirizzo Tailscale e la porta, che servono
    fuori casa finche' il debug wireless resta acceso.

Stato dalla `dumpsys telephony.registry`: lo stato preciso (in composizione,
attiva, in arrivo) quando il telefono lo da', altrimenti quello semplice.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from .config import Config
from .phone_client import PhoneError, PhoneUnreachable
from .wholefile import write_whole

log = logging.getLogger("callbridge.adb")

STATE_FILE = Path(__file__).resolve().parent.parent / ".phone_adb.json"
TCP_PORT = 5555
TELECOM = "com.android.server.telecom"
NUMBER_RE = re.compile(r"^\+?[0-9*#]{1,40}$")
_BACKOFF_MIN_S = 30.0
_BACKOFF_MAX_S = 600.0
_TCPIP_EVERY_S = 600.0
# PreciseCallState: 1 attiva, 2 in attesa, 3 in composizione, 4 squilla dall'altra parte, 5 in arrivo, 6 in arrivo durante un'altra.
_ACTIVE, _HOLDING, _DIALING, _ALERTING, _INCOMING, _WAITING = 1, 2, 3, 4, 5, 6


def find_adb(configured: str = "") -> str | None:
    if configured and Path(configured).exists():
        return configured
    found = shutil.which("adb")
    if found:
        return found
    roots = [os.environ.get("ANDROID_HOME", ""), os.environ.get("ANDROID_SDK_ROOT", ""),
             str(Path.home() / "AppData/Local/Android/Sdk"), "C:/Program Files (x86)/Android/android-sdk"]
    for root in filter(None, roots):
        for name in ("adb.exe", "adb"):
            p = Path(root) / "platform-tools" / name
            if p.exists():
                return str(p)
    return None


def _with_port(address: str) -> str:
    address = address.strip()
    if not address:
        return ""
    if address.startswith("["):
        return address if "]:" in address else f"{address}:{TCP_PORT}"
    return address if address.count(":") == 1 else f"{address}:{TCP_PORT}"


def parse_devices(text: str) -> list[tuple[str, str]]:
    """(seriale, stato) di ogni riga di `adb devices`."""
    out = []
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            out.append((parts[0], parts[1]))
    return out


def parse_mdns(text: str) -> list[tuple[str, str]]:
    """(istanza, ip:porta) dei telefoni col debug wireless annunciati in `adb mdns services`."""
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1].startswith("_adb-tls-connect."):
            out.append((parts[0], parts[2]))
    return out


def _is_network(serial: str) -> bool:
    return ":" in serial or "._adb-tls-connect." in serial


def _num(block: str, *patterns: str) -> int | None:
    for p in patterns:
        m = re.search(p, block)
        if m:
            return int(m.group(1))
    return None


def parse_registry(text: str) -> dict:
    """{'state': IDLE|RINGING|DIALING|OFFHOOK, 'number': ...} dalla `dumpsys telephony.registry` (un blocco per SIM)."""
    blocks = re.split(r"\n\s*Phone Id=", text) if "Phone Id=" in text else [text]
    best, number = "IDLE", ""
    rank = {"IDLE": 0, "OFFHOOK": 1, "DIALING": 2, "RINGING": 3}
    for block in blocks:
        simple = _num(block, r"mCallState=(\d+)")
        ringing = _num(block, r"mRingingCallState=(\d+)", r"Ringing call state: (\d+)")
        fore = _num(block, r"mForegroundCallState=(\d+)", r"Foreground call state: (\d+)")
        back = _num(block, r"mBackgroundCallState=(\d+)", r"Background call state: (\d+)")
        if ringing == _INCOMING or (ringing == _WAITING and fore not in (_ACTIVE, _DIALING, _ALERTING)) or (ringing is None and simple == 1):
            state = "RINGING"
        elif fore in (_DIALING, _ALERTING):
            state = "DIALING"
        elif fore in (_ACTIVE, _HOLDING) or back == _HOLDING or (fore is None and simple == 2):
            state = "OFFHOOK"
        else:
            state = "IDLE"
        if rank[state] > rank[best]:
            best = state
            m = re.search(r"mCallIncomingNumber=(\S*)", block)
            number = m.group(1) if m else ""
    return {"state": best, "number": number if best == "RINGING" else ""}


def tailscale_ip(ip_output: str) -> str:
    """L'indirizzo 100.64.0.0/10 dall'uscita di `ip -4 -o addr` del telefono."""
    for m in re.finditer(r"inet (\d+)\.(\d+)\.(\d+)\.(\d+)/", ip_output):
        a, b = int(m.group(1)), int(m.group(2))
        if a == 100 and 64 <= b <= 127:
            return ".".join(m.groups())
    return ""


def _run(cmd: list[str], timeout: float) -> tuple[int, str]:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except OSError as e:
        return 127, str(e)
    return out.returncode, (out.stdout + out.stderr).strip()


class AdbPhoneControl:
    """Telecomando del telefono gateway via adb: componi / rispondi / riaggancia / stato."""

    def __init__(self, config: Config, runner=None, clock=time.monotonic, state_file: Path | None = None) -> None:
        self._cfg = config
        self._run = runner or _run
        self._clock = clock
        self._state_file = state_file or STATE_FILE
        self._lock = threading.Lock()
        self._serial = ""
        self._bt = ""
        self._next_connect = 0.0
        self._failed = 0
        self._tcpip_at: dict[str, float] = {}
        self._mdns_learned = ""
        self._outgoing = False
        self._last = {"state": "IDLE", "number": "", "direction": "", "since": time.time()}

    # --- identita' del telefono -------------------------------------------

    @property
    def endpoint(self):
        return None

    @property
    def serial(self) -> str:
        return self._serial

    @property
    def bt_name(self) -> str:
        forced = getattr(self._cfg, "phone_bt_name", "")
        if forced:
            return forced
        if not self._bt:
            try:
                self._bt = self.identify().get("btname", "")
            except PhoneError:
                pass
        return self._bt

    def _exe(self) -> str:
        exe = find_adb(getattr(self._cfg, "adb_exe", ""))
        if not exe:
            raise PhoneUnreachable("adb non trovato: installa Android platform-tools o indica adb_exe")
        return exe

    def _adb(self, *args: str, timeout: float = 10.0) -> tuple[int, str]:
        return self._run([self._exe(), *args], timeout)

    def _shell(self, *args: str, timeout: float = 10.0) -> str:
        serial = self.locate()
        code, out = self._adb("-s", serial, "shell", *args, timeout=timeout)
        if code != 0:
            self._serial = ""
            raise PhoneUnreachable(f"adb shell {args[0]}: {out[:200]}")
        return out

    # --- indirizzo di rete ---------------------------------------------------

    def _saved(self) -> dict:
        try:
            data = json.loads(self._state_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _saved_address(self) -> str:
        return str(self._saved().get("address", ""))

    def _save(self, **values: str) -> None:
        try:
            write_whole(self._state_file, json.dumps({**self._saved(), **values}))
        except OSError as e:
            log.debug("indirizzo adb non salvato: %s", e)

    def _save_address(self, address: str) -> None:
        self._save(address=address)

    def address(self) -> str:
        return _with_port(getattr(self._cfg, "phone_adb_address", "") or self._saved_address())

    def _prepare_network(self, usb: str, devices: list[tuple[str, str]]) -> None:
        """Telefono sul cavo e nessun collegamento di rete: adb in ascolto TCP e indirizzo Tailscale imparato."""
        if any(_is_network(s) and st == "device" for s, st in devices):
            return
        now = self._clock()
        if now < self._tcpip_at.get(usb, -_TCPIP_EVERY_S) + _TCPIP_EVERY_S or self._last["state"] != "IDLE":
            return
        self._tcpip_at[usb] = now
        configured = getattr(self._cfg, "phone_adb_address", "").strip()
        if configured and _with_port(configured).rsplit(":", 1)[1] != str(TCP_PORT):
            return
        if not configured:
            code, out = self._adb("-s", usb, "shell", "ip", "-4", "-o", "addr")
            ip = tailscale_ip(out) if code == 0 else ""
            if not ip:
                return
            self._save_address(ip)
            log.info("indirizzo Tailscale del telefono imparato dal cavo: %s", ip)
        code, out = self._adb("-s", usb, "tcpip", str(TCP_PORT))
        log.info("adb tcpip %d: %s", TCP_PORT, out[:120] if code == 0 else f"errore {out[:120]}")

    def _wireless(self, states: dict[str, str]) -> str:
        """Il telefono col debug wireless annunciato in rete locale, collegato se serve; '' se non c'e'."""
        code, out = self._adb("mdns", "services", timeout=5.0)
        found = parse_mdns(out) if code == 0 else []
        if not found:
            return ""
        known = str(self._saved().get("mdns", ""))
        instance, target = next(((i, t) for i, t in found if i == known), found[0])
        if states.get(target) != "device":
            self._adb("connect", target, timeout=8.0)
            code, listing = self._adb("devices", timeout=5.0)
            if dict(parse_devices(listing) if code == 0 else []).get(target) != "device":
                return ""
            log.info("telefono collegato col debug wireless: %s", target)
        if self._mdns_learned != target:
            self._mdns_learned = target
            values = {"mdns": instance}
            code, ips = self._adb("-s", target, "shell", "ip", "-4", "-o", "addr")
            ip = tailscale_ip(ips) if code == 0 else ""
            if ip:
                values["address"] = f"{ip}:{target.rsplit(':', 1)[1]}"
                log.info("indirizzo Tailscale del debug wireless imparato: %s", values["address"])
            self._save(**values)
        return target

    # --- scelta del telefono ---------------------------------------------------

    def locate(self, force: bool = False, passive: bool = False) -> str:
        """Il seriale adb da usare: il cavo prima, poi la rete (collegandosi se serve)."""
        with self._lock:
            code, out = self._adb("devices", timeout=5.0)
            devices = parse_devices(out) if code == 0 else []
            usb = [s for s, st in devices if st == "device" and not _is_network(s)]
            if usb:
                self._serial = usb[0]
                self._prepare_network(usb[0], devices)
                self._failed, self._next_connect = 0, 0.0
                return self._serial
            address = self.address()
            states = dict(devices)
            if address and states.get(address) == "device":
                self._serial = address
                return address
            others = [s for s, st in devices if st == "device"]
            if others and not address:
                self._serial = others[0]
                return others[0]
            wireless = self._wireless(states)
            if wireless:
                self._serial = wireless
                self._failed, self._next_connect = 0, 0.0
                return wireless
            address = self.address()
            if address and states.get(address) == "device":
                self._serial = address
                return address
            if address and (force or not passive or self._clock() >= self._next_connect):
                code, out = self._adb("connect", address, timeout=8.0)
                code, listing = self._adb("devices", timeout=5.0)
                if dict(parse_devices(listing) if code == 0 else []).get(address) == "device":
                    log.info("telefono collegato via rete: %s", address)
                    self._serial = address
                    self._failed, self._next_connect = 0, 0.0
                    return address
                self._failed += 1
                self._next_connect = self._clock() + min(_BACKOFF_MAX_S, _BACKOFF_MIN_S * 2 ** (self._failed - 1))
            unauthorized = [s for s, st in devices if st == "unauthorized"]
            self._serial = ""
            if unauthorized:
                raise PhoneUnreachable("telefono collegato ma non autorizzato: accetta il debug USB sul telefono")
            raise PhoneUnreachable("nessun telefono via adb: collega il cavo" + (f" o rendi raggiungibile {address}" if address else ""))

    # --- API pubblica ---------------------------------------------------------

    def health(self) -> bool:
        try:
            self.locate(passive=True)
            return True
        except PhoneError:
            return False

    def identify(self) -> dict:
        model = self._shell("getprop", "ro.product.model")
        bt = self._shell("settings", "get", "secure", "bluetooth_name")
        if not bt or bt == "null":
            m = re.search(r"^\s*name:\s*(.+)$", self._shell("dumpsys", "bluetooth_manager", timeout=15.0), re.M)
            bt = m.group(1).strip() if m else ""
        self._bt = bt
        return {"model": model, "btname": bt, "id": self._serial, "via": "rete" if _is_network(self._serial) else "usb"}

    def status(self) -> dict:
        serial = self.locate(passive=True)
        code, out = self._adb("-s", serial, "shell", "dumpsys", "telephony.registry", timeout=8.0)
        if code != 0:
            self._serial = ""
            raise PhoneUnreachable(f"dumpsys telephony.registry: {out[:200]}")
        st = parse_registry(out)
        if st["state"] == "RINGING":
            direction = "INCOMING"
        elif st["state"] == "IDLE":
            direction, self._outgoing = "", False
        else:
            direction = "OUTGOING" if self._outgoing else "INCOMING"
        if st["state"] != self._last["state"]:
            self._last["since"] = time.time()
        self._last.update(state=st["state"], number=st["number"] or (self._last["number"] if st["state"] != "IDLE" else ""), direction=direction)
        return dict(self._last)

    def call(self, number: str) -> dict:
        number = re.sub(r"[\s\-().]", "", number or "")
        if not NUMBER_RE.match(number):
            raise PhoneError(f"numero non valido: {number!r}")
        log.info("call (adb) -> %s", number)
        # Android's own call service, not a chooser among the apps that also take tel: (Viber, Zoom, softphones).
        out = self._shell("am", "start", "-a", "android.intent.action.CALL", "-p", TELECOM, "-d", f"'tel:{number.replace('#', '%23')}'")
        if "Error" in out or "Exception" in out:
            raise PhoneError(f"il telefono non ha avviato la chiamata: {out[:200]}")
        self._outgoing = True
        return {"ok": True}

    def answer(self) -> dict:
        log.info("answer (adb)")
        self._shell("input", "keyevent", "KEYCODE_CALL")
        return {"ok": True}

    def hangup(self) -> dict:
        log.info("hangup (adb)")
        self._shell("input", "keyevent", "KEYCODE_ENDCALL")
        return {"ok": True}


class AutoPhone:
    """`phone_control: auto`: adb quando vede un telefono, altrimenti l'app di controllo. Resta su quello scelto finche' risponde."""

    def __init__(self, config: Config, adb=None, app=None) -> None:
        from .phone_client import PhoneControlClient
        self.adb = adb or AdbPhoneControl(config)
        self.app = app or PhoneControlClient(config)
        self._cur = None

    def _pick(self):
        if self._cur is None:
            self._cur = self.adb if self.adb.health() else self.app
        return self._cur

    def _do(self, name: str, *args):
        cur = self._pick()
        try:
            return getattr(cur, name)(*args)
        except PhoneUnreachable:
            self._cur = None
            raise

    @property
    def endpoint(self):
        return getattr(self._cur, "endpoint", None)

    @property
    def bt_name(self) -> str:
        return self._pick().bt_name

    def locate(self, force: bool = False):
        self._cur = None
        return self._pick().locate(force=force)

    def health(self) -> bool:
        if self.adb.health():
            self._cur = self.adb
            return True
        ok = self.app.health()
        self._cur = self.app if ok else None
        return ok

    def identify(self) -> dict:
        return self._do("identify")

    def status(self) -> dict:
        return self._do("status")

    def call(self, number: str) -> dict:
        return self._do("call", number)

    def answer(self) -> dict:
        return self._do("answer")

    def hangup(self) -> dict:
        return self._do("hangup")


CONTROL_MODES = ("auto", "adb", "app")


def make_phone(config: Config):
    """Il telecomando del telefono scelto in `phone_control`."""
    mode = getattr(config, "phone_control", "auto")
    if mode == "adb":
        return AdbPhoneControl(config)
    if mode == "app":
        from .phone_client import PhoneControlClient
        return PhoneControlClient(config)
    return AutoPhone(config)
