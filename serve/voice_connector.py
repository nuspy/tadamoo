"""The Android connector: the USB Bluetooth dongle the phone line uses, and the driver it needs.

The call's audio crosses the dongle's isochronous USB endpoints, which only a libusb driver (libusbK) carries continuously: Windows' own Bluetooth driver cannot be shared with the
program, and WinUSB loses the audio. `devices()` lists the Bluetooth-looking USB devices with the driver each has now; `install()` opens Zadig (the program that installs the driver, GPL, shipped
unmodified next to the app) with the administrator's confirmation, and says the three clicks it asks for. Nothing here changes a driver by itself: the person does, in Zadig, for the one dongle
they chose; the PC's own Bluetooth (on Windows' driver) is refused unless the person confirmed that it will stop working for Windows.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

_LIST_SCRIPT = ("Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like 'USB\\VID_*' -and ($_.Class -in 'Bluetooth','USBDevice','libusbK USB Devices','libusbk devices' "
                "-or $_.FriendlyName -match 'Bluetooth|libusb') } | Select-Object InstanceId,FriendlyName,Class,Service | ConvertTo-Json -Compress")
_ID_RE = re.compile(r"VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})")
_HEX4 = re.compile(r"^[0-9a-f]{4}$")
ZADIG_NAMES = ("zadig.exe", "zadig-2.9.exe")


def _run(script: str, timeout: float = 30.0) -> str:
    done = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, encoding="utf-8", timeout=timeout)
    return done.stdout


def _driver(service: str) -> str:
    service = (service or "").lower()
    if service == "libusbk":
        return "libusbK"
    if service == "winusb":
        return "WinUSB"
    return "windows"


def devices(run=_run) -> list[dict]:
    """The Bluetooth-looking USB devices: {vid, pid, name, driver, ready, windows_bluetooth}; `ready`: libusbK is on it; `windows_bluetooth`: Windows' own Bluetooth driver has it."""
    try:
        raw = run(_LIST_SCRIPT).strip()
        rows = json.loads(raw) if raw else []
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    rows = [rows] if isinstance(rows, dict) else rows
    out, seen = [], set()
    for row in rows:
        found = _ID_RE.search(str(row.get("InstanceId") or ""))
        if not found:
            continue
        key = (found.group(1).lower(), found.group(2).lower())
        service = str(row.get("Service") or "")
        if key in seen or (str(row.get("Class") or "") == "USBDevice" and service.lower() != "winusb"):
            continue
        name = str(row.get("FriendlyName") or "")
        if str(row.get("Class") or "") == "USBDevice" and not re.search("bluetooth", name, re.I):
            continue                                                       # a WinUSB device that is not a Bluetooth one (a lighting controller, say)
        seen.add(key)
        out.append({"vid": key[0], "pid": key[1], "name": name, "driver": _driver(service), "ready": _driver(service) == "libusbK", "windows_bluetooth": service.upper() == "BTHUSB"})
    return out


def find_zadig(extra: list[str] | None = None) -> str:
    """Where Zadig is: the folder the app ships it in, the radio's folder in the data folder, or the path in TADAMOO_ZADIG; "" when it is not found."""
    roots = [os.environ.get("TADAMOO_ZADIG", "")]
    here = Path(__file__).resolve().parent.parent
    roots += [str(here / "tools" / "zadig" / n) for n in ZADIG_NAMES]
    try:
        from serve import userdata
        roots += [str(Path(userdata.path("bluetooth")) / n) for n in ZADIG_NAMES]
    except Exception:  # noqa: BLE001
        pass
    roots += list(extra or [])
    return next((p for p in roots if p and os.path.isfile(p)), "")


def _elevated(path: str) -> None:
    subprocess.Popen(["powershell.exe", "-NoProfile", "-Command", f"Start-Process -FilePath '{path}' -Verb RunAs"])


def info(run=_run, zadig=find_zadig) -> dict:
    return {"devices": devices(run), "zadig": bool(zadig()), "download": "https://zadig.akeo.ie"}


def install(req, run=_run, zadig=find_zadig, launch=_elevated) -> tuple[int, dict]:
    """Opens Zadig for the dongle `req` names ({vid, pid, confirm_windows_radio?}). (HTTP status, body)."""
    if not isinstance(req, dict) or set(req) - {"vid", "pid", "confirm_windows_radio"}:
        return 400, {"error": {"message": "Send vid and pid of the dongle."}}
    vid, pid = str(req.get("vid") or "").lower(), str(req.get("pid") or "").lower()
    if not (_HEX4.match(vid) and _HEX4.match(pid)):
        return 400, {"error": {"message": "vid and pid are four hexadecimal digits each."}}
    chosen = next((d for d in devices(run) if (d["vid"], d["pid"]) == (vid, pid)), None)
    if chosen is None:
        return 404, {"error": {"message": "That dongle is not plugged in or is not a Bluetooth adapter."}}
    if chosen["ready"]:
        return 200, {"status": "ready", "device": chosen, "message": "The dongle already has the driver."}
    if chosen["windows_bluetooth"] and req.get("confirm_windows_radio") is not True:
        return 409, {"error": {"code": "windows_radio", "message": "This is the Bluetooth Windows uses (mouse, keyboard, headsets): after the change Windows loses it. Use a spare dongle, or confirm."}}
    path = zadig()
    if not path:
        return 404, {"error": {"code": "no_zadig", "message": "Zadig is not installed with the app: download it from https://zadig.akeo.ie and put zadig.exe in the app's tools/zadig folder."}}
    launch(path)
    name = chosen["name"] or f"{vid.upper()} {pid.upper()}"
    return 200, {"status": "started", "device": chosen,
                 "steps": [f"In Zadig: Options > List All Devices, then choose {name} (USB ID {vid.upper()} {pid.upper()}).", "Choose libusbK as the driver (the box on the right of the arrow).",
                           "Click Install Driver and wait for it to say it is done. Then plug the dongle out and in again."]}
