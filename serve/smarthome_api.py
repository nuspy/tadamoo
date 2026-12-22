"""Settings > Smart Home on the server: the settings document, the state of the watch program, a picture from a camera, the search for cameras on the network,
and starting and stopping the watch (`python -m tadamoo.camera_watch`, which keeps running when this server restarts)."""
from __future__ import annotations

import base64
import concurrent.futures as cf
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

from serve import ROOT
from tadamoo.camera_watch import ffmpeg, settings

FRESH_S = 10.0
RTSP_PORTS = (554, 8554)


class SmartHomeError(ValueError):
    pass


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
        return bool(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def status(directory: Path | str) -> Dict[str, Any]:
    """What the watch last wrote, with `running`: whether it wrote it a moment ago."""
    try:
        s = json.loads((Path(directory) / settings.STATUS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"running": False}
    s["running"] = _alive(int(s.get("pid") or 0)) and time.time() - float(s.get("updated") or 0) < FRESH_S
    return s


def overview(directory: Path | str) -> Dict[str, Any]:
    return {"settings": settings.public(settings.load(directory)), "status": status(directory)}


def save(directory: Path | str, req: Any) -> Dict[str, Any]:
    if not isinstance(req, dict):
        raise SmartHomeError("send the settings as a JSON object")
    doc = settings.save(directory, req)
    if doc["watch"]["on"]:
        start(directory)
    return overview(directory)


def switch(directory: Path | str, req: Any) -> Dict[str, Any]:
    """Turns the watch (`watch_on`) and the alarm (`armed`) on or off and changes nothing else; the watch program is started when it is turned on."""
    if not isinstance(req, dict) or not any(isinstance(req.get(k), bool) for k in ("watch_on", "armed")):
        raise SmartHomeError("send watch_on and/or armed as true or false")
    doc = settings.load(directory)
    if isinstance(req.get("watch_on"), bool):
        doc["watch"]["on"] = req["watch_on"]
    if isinstance(req.get("armed"), bool):
        doc["alarm"]["armed"] = req["armed"]
        if req["armed"]:
            doc["watch"]["on"] = True                       # an armed alarm needs the watch
    settings.save(directory, doc)
    if doc["watch"]["on"]:
        start(directory)
    return overview(directory)


def start(directory: Path | str) -> bool:
    """Starts the watch program when none runs; True when one was started."""
    if status(directory).get("running"):
        return False
    log = open(Path(directory) / "camera_watch.log", "ab")
    flags = (getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)) if sys.platform == "win32" else 0
    subprocess.Popen([sys.executable, "-m", "tadamoo.camera_watch", "--data", str(directory)], cwd=str(ROOT), stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                     creationflags=flags, start_new_session=sys.platform != "win32", close_fds=True)
    return True


def stop(directory: Path | str) -> bool:
    """Turns the watch off in the settings and ends the program."""
    doc = settings.load(directory)
    doc["watch"]["on"] = False
    doc["alarm"]["armed"] = False
    settings.save(directory, doc)
    pid = int(status(directory).get("pid") or 0)
    if not _alive(pid):
        return False
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        os.kill(pid, 15)
    return True


def camera_test(directory: Path | str, req: Any) -> Dict[str, Any]:
    """One picture from the camera in `req` (its fields, or `id` of a saved one; a password that is not sent is the saved one)."""
    if not isinstance(req, dict):
        raise SmartHomeError("send the camera")
    saved = {c["id"]: c for c in settings.load(directory)["cameras"]}
    cam = settings.clean({"cameras": [req]}, {"cameras": list(saved.values())})["cameras"]
    if not cam:
        raise SmartHomeError("the address must start with rtsp://")
    cam = cam[0]
    if "password" not in req and req.get("id") in saved:
        cam["password"] = saved[req["id"]]["password"]
    t = time.time()
    try:
        jpeg = ffmpeg.jpeg(settings.stream_url(cam), 20)
    except FileNotFoundError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    out: Dict[str, Any] = {"ok": True, "jpeg_b64": base64.b64encode(jpeg).decode("ascii"), "seconds": round(time.time() - t, 1)}
    try:
        out["width"], out["height"] = ffmpeg.probe_size(settings.stream_url(cam), 20)
    except Exception:
        pass
    return out


def _local_prefix() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))                        # no packet is sent: this only picks the interface the system would use
        return s.getsockname()[0].rsplit(".", 1)[0]
    finally:
        s.close()


def _open(args: tuple) -> tuple | None:
    ip, port = args
    try:
        with socket.create_connection((ip, port), 0.6):
            return ip, port
    except OSError:
        return None


def discover(directory: Path | str) -> Dict[str, Any]:
    """The addresses of this network's /24 that accept connections on an RTSP port, minus the cameras already saved."""
    prefix = _local_prefix()
    known = {c["url"].split("//", 1)[1].split("/", 1)[0].split("@")[-1].split(":")[0] for c in settings.load(directory)["cameras"]}
    jobs = [(f"{prefix}.{i}", p) for i in range(1, 255) for p in RTSP_PORTS]
    found: List[Dict[str, Any]] = []
    with cf.ThreadPoolExecutor(128) as ex:
        for r in ex.map(_open, jobs):
            if r and r[0] not in known:
                found.append({"ip": r[0], "port": r[1], "url": f"rtsp://{r[0]}:{r[1]}/"})
    return {"network": prefix + ".0/24", "found": found}
