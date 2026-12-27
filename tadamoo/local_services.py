"""Finds the database and image services that are already on this PC, running or not, wherever they were installed and whatever port they use.

`processes()` lists the running programs (psutil when it is there, else the system's own tools), `listening()` the TCP ports each one answers on. `minio_running()` and
`postgres_running()` put the two together: a service is recognised by its process, never by a guess on a port number. `postgres_programs()` adds the installations Windows
has in its registry. It only looks: nothing here starts, stops or signs in to anything. One look is reused for a few seconds, because a page asks several times in a row."""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

KEEP_S = 5.0
_lock = threading.Lock()
_seen: Dict[str, Tuple[float, Any]] = {}


def _run(argv: List[str], timeout: float = 20.0) -> str:
    kw: Dict[str, Any] = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, **kw).stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _cached(name: str, make: Callable[[], Any]) -> Any:
    with _lock:
        at, value = _seen.get(name, (-1e9, None))
        if time.monotonic() - at < KEEP_S:
            return value
        value = make()
        _seen[name] = (time.monotonic(), value)
        return value


def forget() -> None:
    """The next look is a fresh one: called after something was started or stopped."""
    with _lock:
        _seen.clear()


def split_command(line: str) -> List[str]:
    """The arguments of a Windows command line: quotes keep spaces together, a backslash is only a backslash."""
    return [a.replace('"', "") for a in re.findall(r'(?:[^\s"]|"[^"]*")+', line or "")]


def _processes() -> List[Dict[str, Any]]:
    try:
        import psutil
        out = []
        for p in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
            i = p.info
            out.append({"pid": i["pid"], "name": i["name"] or "", "exe": i["exe"] or "", "args": list(i["cmdline"] or [])})
        return out
    except ImportError:
        pass
    if os.name == "nt":
        text = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_Process -Filter \"Name LIKE '%minio%' OR Name LIKE '%silo%' OR Name LIKE 'postgres%'\" | "
                     "Select-Object ProcessId,Name,ExecutablePath,CommandLine | ConvertTo-Json -Compress"])
        try:
            rows = json.loads(text) if text.strip() else []
        except ValueError:
            rows = []
        return [{"pid": int(r["ProcessId"]), "name": r.get("Name") or "", "exe": r.get("ExecutablePath") or "", "args": split_command(r.get("CommandLine") or "")}
                for r in (rows if isinstance(rows, list) else [rows])]
    out = []
    for line in _run(["ps", "-axww", "-o", "pid=,args="]).splitlines():
        pid, _, args = line.strip().partition(" ")
        words = args.split()
        if pid.isdigit() and words:
            out.append({"pid": int(pid), "name": os.path.basename(words[0]).rstrip(":"), "exe": words[0] if os.path.isabs(words[0]) else "", "args": words})
    return out


def processes() -> List[Dict[str, Any]]:
    """`{pid, name, exe, args}` of the running programs; `exe` and `args` are empty for one of another user that this one may not look into."""
    return _cached("processes", _processes)


def parse_netstat(text: str) -> Dict[int, List[Tuple[str, int]]]:
    """`{pid: [(address, port)]}` from `netstat -ano`: the state is read from the remote port 0, since its name changes with the language of Windows."""
    out: Dict[int, List[Tuple[str, int]]] = {}
    for line in text.splitlines():
        w = line.split()
        if len(w) >= 5 and w[0].upper() == "TCP" and w[2].endswith(":0") and w[-1].isdigit():
            host, _, port = w[1].rpartition(":")
            if port.isdigit():
                out.setdefault(int(w[-1]), []).append((host.strip("[]"), int(port)))
    return out


def _listening() -> Dict[int, List[Tuple[str, int]]]:
    if os.name == "nt":
        return parse_netstat(_run(["netstat", "-ano"]))
    out: Dict[int, List[Tuple[str, int]]] = {}
    for line in _run(["ss", "-ltnpH"]).splitlines():
        w = line.split()
        if len(w) >= 4:
            host, _, port = w[3].rpartition(":")
            for pid in re.findall(r"pid=(\d+)", line):
                if port.isdigit():
                    out.setdefault(int(pid), []).append((host.strip("[]"), int(port)))
    if not out:                                                              # macOS has no ss
        pid = 0
        for line in _run(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fpn"]).splitlines():
            if line[:1] == "p" and line[1:].isdigit():
                pid = int(line[1:])
            elif line[:1] == "n" and line.rpartition(":")[2].isdigit():
                out.setdefault(pid, []).append((line[1:].rpartition(":")[0].strip("[]"), int(line.rpartition(":")[2])))
    return out


def listening() -> Dict[int, List[Tuple[str, int]]]:
    return _cached("listening", _listening)


def _local(host: str) -> str:
    return "127.0.0.1" if host in ("", "*", "0.0.0.0", "::", "::1", "127.0.0.1", "localhost") else host


def _after(args: List[str], *names: str) -> str:
    """The value of an option, as `--name value` or `--name=value`."""
    for i, a in enumerate(args):
        for n in names:
            if a == n and i + 1 < len(args):
                return args[i + 1]
            if a.startswith(n + "="):
                return a[len(n) + 1:]
    return ""


def minio_answers(endpoint: str, timeout: float = 2.0) -> bool:
    """Whether a MinIO that is ready answers at `endpoint` (its health address needs no key)."""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://{endpoint}/minio/health/live", timeout=timeout) as r:
            return r.status == 200
    except (OSError, ValueError):
        return False


def minio_running(answers: Callable[[str], bool] = minio_answers) -> List[Dict[str, Any]]:
    """The MinIO (or Silo) servers running now: `{pid, program, data, endpoint, ready}`."""
    out = []
    for p in processes():
        if not re.match(r"(minio|silo)(\.exe)?$", p["name"], re.I) or (p["args"] and "server" not in p["args"]):
            continue
        args = p["args"]
        told = _after(args, "--address")
        console = _after(args, "--console-address").rpartition(":")[2]
        places = [f"{_local(told.rpartition(':')[0].strip('[]'))}:{told.rpartition(':')[2]}"] if told else \
            sorted({f"{_local(h)}:{n}" for h, n in listening().get(p["pid"], []) if str(n) != console})
        live = [e for e in places if answers(e)]
        rest = args[args.index("server") + 1:] if "server" in args else []
        data, skip = "", False
        for a in rest:
            if skip:
                skip = False
            elif a.startswith("-"):
                skip = "=" not in a and a not in ("--quiet", "--anonymous", "--json")
            elif not data:
                data = a
        if places:
            out.append({"pid": p["pid"], "program": p["exe"], "data": data, "endpoint": (live or places)[0], "ready": bool(live)})
    return out


def postmaster(data: Any) -> Dict[str, Any]:
    """What PostgreSQL wrote in the `postmaster.pid` of a data folder: `{pid, port}`, or {} when no server uses it."""
    try:
        lines = (Path(data) / "postmaster.pid").read_text(encoding="utf-8", errors="replace").splitlines()
        return {"pid": int(lines[0]), "port": int(lines[3])}
    except (OSError, ValueError, IndexError):
        return {}


def postgres_running() -> List[Dict[str, Any]]:
    """The PostgreSQL servers running now: `{pid, program, data, endpoint}`, one per server (its helper processes listen on nothing)."""
    out, seen = [], set()
    ports = listening()
    for p in processes():
        if not re.match(r"(postgres|postmaster)(\.exe)?$", p["name"], re.I):
            continue
        data = _after(p["args"], "-D")
        for host, port in sorted(ports.get(p["pid"], [])):
            if port not in seen:
                seen.add(port)
                out.append({"pid": p["pid"], "program": p["exe"], "data": data, "endpoint": f"{_local(host)}:{port}"})
    return out


def _registry_postgres() -> List[Path]:
    if os.name != "nt":
        return []
    import winreg
    out = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\PostgreSQL\Installations", 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    with winreg.OpenKey(root, winreg.EnumKey(root, i)) as k:
                        out.append(Path(winreg.QueryValueEx(k, "Base Directory")[0]))
                except OSError:
                    continue
    except OSError:
        pass
    return out


def postgres_programs() -> List[Path]:
    """The server programs of the installations the system knows of and of the servers that are running."""
    exe = "postgres.exe" if os.name == "nt" else "postgres"
    return [d / "bin" / exe for d in _registry_postgres()] + [Path(r["program"]) for r in postgres_running() if r["program"]]


def stop_pid(pid: int) -> None:
    """Ends one process of our own that an earlier run of TaDaMoo left behind."""
    if os.name == "nt":
        _run(["taskkill", "/PID", str(int(pid)), "/T", "/F"])
    else:
        import signal
        try:
            os.kill(int(pid), signal.SIGTERM)
        except OSError:
            pass
    forget()


def same_path(a: Any, b: Any) -> bool:
    return bool(a) and bool(b) and os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def without(found: Dict[str, Any], data: Any) -> Dict[str, Any]:
    """What `detect()` found, less our own copy (the server of the data folder `data`): it is shown as ours, not as one of the person's."""
    ours = [r for r in found.get("running", []) if same_path(r["data"], data)]
    ends, exes = {r["endpoint"] for r in ours}, [r["program"] for r in ours]
    return {**found, "running": [r for r in found.get("running", []) if r not in ours], "listening": [a for a in found["listening"] if a not in ends],
            "programs": [p for p in found["programs"] if not any(same_path(p["path"], e) for e in exes)]}
