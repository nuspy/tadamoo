"""Joining a Tailscale network from the harness: this PC asks to join with the person's own identity, in the person's browser, and the administrator of the network
approves it afterwards in Tailscale's admin console.

`tailscale up` makes the PC ask. It prints an address to open in a browser: the person signs in there with their own account, and that sign-in is the request. When the
network asks for approval of new devices, the PC then waits (Tailscale's state NeedsMachineAuth) until the administrator approves it under Machines in the admin console; it
connects by itself afterwards. Nothing here signs in for the person, holds a password or approves a device.

`join()` starts the request and says what the person has to do next, `phase()` reads where the request stands: "login" (open the address), "approval" (the administrator has
to approve), "connected", "stopped", "missing" (Tailscale is not installed) or "unknown"."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

AUTH_URL = re.compile(r"https://login\.tailscale\.com/\S+")
ADMIN_URL = "https://login.tailscale.com/admin/machines"
HOSTNAME = re.compile(r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_UP: Dict[str, Any] = {"proc": None}


def exe() -> Optional[str]:
    found = shutil.which("tailscale")
    if found:
        return found
    import os
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
        p = Path(base) / "Tailscale" / "tailscale.exe"
        if p.is_file():
            return str(p)
    return None


def _run(args: List[str], timeout: float = 8.0) -> tuple:
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), encoding="utf-8", errors="replace")
        return done.returncode, (done.stdout or "") + (done.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


def phase_of(state: str, auth_url: str = "") -> Dict[str, str]:
    """Where the request stands, from Tailscale's own state (and the sign-in address it offers while it waits for one)."""
    return {
        "Running": {"phase": "connected", "url": "", "message": "This PC is on the Tailscale network."},
        "NeedsLogin": {"phase": "login", "url": auth_url,
                       "message": "Open the address in a browser and sign in with your own account: that is the request to join. Then the administrator of the network has to approve this PC."},
        "NeedsMachineAuth": {"phase": "approval", "url": ADMIN_URL,
                             "message": "The request was sent. The administrator of the network has to approve this PC (Machines in the Tailscale admin console); it connects by itself afterwards."},
        "Stopped": {"phase": "stopped", "url": "", "message": "Tailscale is stopped on this PC."},
    }.get(state, {"phase": "unknown", "url": "", "message": f"Tailscale says: {state or 'nothing'}."})


def phase() -> Dict[str, str]:
    program = exe()
    if not program:
        return {"phase": "missing", "url": "", "message": "Tailscale is not installed on this PC."}
    _, text = _run([program, "status", "--json"])
    try:
        data = json.loads(text[text.index("{"):])
    except ValueError:
        return {"phase": "unknown", "url": "", "message": "Tailscale did not answer: " + text.strip()[:200]}
    return phase_of(str(data.get("BackendState") or ""), str(data.get("AuthURL") or ""))


def join(hostname: str = "", wait_s: float = 15.0) -> Dict[str, str]:
    """Makes this PC ask to join: `tailscale up`, with the name the person gives it on the network; waits for the address to sign in at (or for the state it reaches)."""
    program = exe()
    if not program:
        return {"phase": "missing", "url": "", "message": "Tailscale is not installed on this PC."}
    if hostname and not HOSTNAME.fullmatch(hostname):
        return {"phase": "failed", "url": "", "message": "The name of this PC on the network is made of letters, digits and dashes (up to 63), and does not start or end with a dash."}
    current = phase()
    if current["phase"] in ("connected", "approval"):
        return current
    old = _UP.get("proc")
    if old is not None and old.poll() is None:
        old.kill()
    proc = subprocess.Popen([program, "up"] + ([f"--hostname={hostname}"] if hostname else []), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    _UP["proc"] = proc
    buf: List[str] = []

    def pump() -> None:
        for line in proc.stdout:                          # type: ignore[union-attr]
            buf.append(line)

    threading.Thread(target=pump, daemon=True).start()
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        found = AUTH_URL.search("".join(buf))
        if found and "/admin" not in found.group(0):
            return phase_of("NeedsLogin", found.group(0))
        now = phase()
        if now["phase"] in ("connected", "approval"):
            return now
        if proc.poll() not in (None, 0):
            return {"phase": "failed", "url": "", "message": "".join(buf).strip()[-300:] or "tailscale up did not start."}
        time.sleep(0.4)
    return {**phase(), "message": ("".join(buf).strip()[-300:]) or phase()["message"]}
