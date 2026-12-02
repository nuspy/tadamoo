"""The Python side of the mod host: starts the Node process that runs the mods of a conversation, and talks to it.

The host (`hostjs/host.mjs`) keeps the hooks of every mod in one chain. An event of the conversation goes in with `emit`; the chain runs in JavaScript; its last link
comes back here as a request (`core`) that this side answers with the real work (the permissions and the tools are Python's). Both sides may ask while the other waits,
so a request that comes from the host is answered on its own thread. The host is started with Node's permission model on: it reads only the folders of the mods and
its own, and starts no process. That is not a wall (the network is not closed, and a module of a mod runs inside it) but it leaves a mod with no file or process of its own.
"""
from __future__ import annotations

import inspect
import json
import os
import shutil
import subprocess
import tempfile
import threading
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from tadamoo.mods import transpile

HOST = Path(__file__).resolve().parent / "hostjs" / "host.mjs"
ROOT = Path(__file__).resolve().parents[2]
REPLY_S = 180.0


class ModHostError(RuntimeError):
    """The host did not answer, or answered with an error."""


def node_path() -> Optional[str]:
    """The Node that ships with the program (`addons/node`), else one on the path."""
    for name in ("node.exe", "node"):
        bundled = ROOT / "addons" / "node" / name
        if bundled.is_file():
            return str(bundled)
    return shutil.which("node")


def pattern_selects(pattern: Any, name: str) -> bool:
    """Whether an event pattern (a name, `ns.*`, `*`, `!ns.*`, or a list of them) selects the event `name`."""
    if isinstance(pattern, (list, tuple)):
        return any(pattern_selects(p, name) for p in pattern)
    if not isinstance(pattern, str):
        return False
    if pattern.startswith("!"):
        return not pattern_selects(pattern[1:], name)
    if pattern == "*":
        return True
    if pattern.endswith(".*"):
        return name.startswith(pattern[:-1])
    return pattern == name


class ModHost:
    def __init__(self, core: Callable[[str, Any], Any], on_log: Optional[Callable[[Dict[str, Any]], None]] = None, node: Optional[str] = None, build_dir: Optional[str] = None) -> None:
        """`core(event, input)` is the last link of the chain: it does what the event or the call on `$` asks and returns its result; an exception becomes the mod's
        error. `on_log` is told each line a mod or the host has for the person ("hook skipped: ...")."""
        self.core, self.on_log, self.node = core, on_log, node or node_path()
        self._core_knows_plugin = "plugin" in inspect.signature(core).parameters
        self.proc: Optional[subprocess.Popen] = None
        self.on_notify: Optional[Callable[[str, Dict[str, Any]], None]] = None      # what the host tells that is not a log line: the trees it drew
        self.registrations: List[Dict[str, Any]] = []
        self._pending: Dict[int, Future] = {}
        self._next = 1
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="mod-core")
        self._dirs: List[str] = []
        self.build_dir = Path(build_dir) if build_dir else Path(tempfile.gettempdir()) / f"tadamoo-mods-build-{os.getpid()}-{id(self) & 0xffff:x}"

    # -- the process ----------------------------------------------------------------------------------------------------------------

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, folders: List[str]) -> None:
        """Starts the host; it may read `folders` (the mods' own) and nothing else but itself."""
        if self.node is None:
            raise ModHostError("Node is not installed: the mods need it")
        self.stop()
        self._dirs = [str(Path(f).resolve()) for f in folders]
        self.build_dir.mkdir(parents=True, exist_ok=True)          # a folder Node may read must be there when it starts, or Node does not grant it
        flags = ["--no-warnings", "--experimental-vm-modules", "--permission", f"--allow-fs-read={HOST.parent}", f"--allow-fs-read={self.build_dir}",
                 *[f"--allow-fs-read={d}" for d in self._dirs]]
        self.proc = subprocess.Popen([self.node, *flags, str(HOST)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, encoding="utf-8", bufsize=1, cwd=str(HOST.parent),
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self._read, args=(self.proc,), name="mod-host-read", daemon=True).start()
        threading.Thread(target=self._read_errors, args=(self.proc,), name="mod-host-err", daemon=True).start()

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
        finally:
            self._fail_all("the host stopped")

    close = stop

    def _fail_all(self, why: str) -> None:
        with self._lock:
            pending, self._pending = self._pending, {}
        for future in pending.values():
            if not future.done():
                future.set_exception(ModHostError(why))

    # -- the lines ------------------------------------------------------------------------------------------------------------------

    def _send(self, message: Dict[str, Any]) -> None:
        proc = self.proc
        if proc is None or proc.poll() is not None:
            raise ModHostError("the mod host is not running")
        with self._write_lock:
            try:
                proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
                proc.stdin.flush()
            except OSError as exc:
                raise ModHostError(f"the mod host closed: {exc}") from None

    def _read(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if "method" in message:
                self._pool.submit(self._handle, message)
                continue
            with self._lock:
                future = self._pending.pop(message.get("id"), None)
            if future is None:
                continue
            if message.get("error"):
                future.set_exception(ModHostError(str((message["error"] or {}).get("message") or "failed")))
            else:
                future.set_result(message.get("result"))
        if self.proc is proc:
            self._fail_all("the mod host ended")

    def _read_errors(self, proc: subprocess.Popen) -> None:
        for line in proc.stderr:
            if line.strip() and self.on_log is not None:
                self.on_log({"plugin": "", "event": "host", "line": line.strip()[:400]})

    def _handle(self, message: Dict[str, Any]) -> None:
        method, params, ident = message.get("method"), message.get("params") or {}, message.get("id")
        try:
            if method == "log":
                if self.on_log is not None:
                    self.on_log(params)
                return
            if method == "tree":
                if self.on_notify is not None:
                    self.on_notify(method, params)
                return
            if method != "core":
                raise ModHostError(f"no method {method}")
            result = (self.core(str(params.get("event") or ""), params.get("input"), plugin=str(params.get("plugin") or "")) if self._core_knows_plugin
                      else self.core(str(params.get("event") or ""), params.get("input")))
            reply: Dict[str, Any] = {"id": ident, "result": result}
        except Exception as exc:                                  # the mod sees it as an error of the call
            reply = {"id": ident, "error": {"message": f"{type(exc).__name__}: {exc}"[:400]}}
        if ident is not None:
            try:
                self._send(reply)
            except ModHostError:
                pass

    def _request(self, method: str, params: Dict[str, Any], timeout: float = REPLY_S) -> Any:
        future: Future = Future()
        with self._lock:
            ident, self._next = self._next, self._next + 1
            self._pending[ident] = future
        try:
            self._send({"id": ident, "method": method, "params": params})
            return future.result(timeout=timeout)
        except FutureTimeout:
            raise ModHostError(f"the mod host did not answer {method} in {timeout:.0f} s") from None
        finally:
            with self._lock:
                self._pending.pop(ident, None)

    # -- what the conversation does ------------------------------------------------------------------------------------------------

    def load(self, mods: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Loads these mods, each `{id, name, version, dir, entry, options}`, in this order (the first is the outermost); a mod that does not load is reported, the
        others go on. The old ones are dropped: this is also how a mod is reloaded. Starts the host if it is not running."""
        folders = [m["dir"] for m in mods]
        if not self.alive() or any(str(Path(f).resolve()) not in self._dirs for f in folders):
            self.start(sorted({*self._dirs, *folders}))
        built, failed = [], {}
        for mod in mods:                                      # TypeScript and JSX become one JavaScript file here: the host starts no process
            try:
                bundle = transpile.build(mod["entry"], self.build_dir / str(mod["id"]), mod["dir"])
                built.append({**mod, "entry": bundle} if bundle else mod)
            except (transpile.TranspileError, OSError, subprocess.SubprocessError) as exc:
                failed[mod["id"]] = f"the transpiler refused it: {exc}"
        report = self._request("load", {"mods": [m for m in built if m["id"] not in failed]})
        by_id = {r.get("id"): r for r in report}
        by_id.update({i: {"id": i, "name": i, "loaded": False, "error": why} for i, why in failed.items()})
        report = [by_id[m["id"]] for m in mods if m["id"] in by_id]                      # in the order the mods were given
        self.registrations = [{"plugin": r.get("name"), **h} for r in report if r.get("loaded") for h in r.get("hooks") or []]
        return report

    def press(self, key: str, value: Any = None) -> bool:
        """The person pressed or changed a drawn element: its handler runs in the mod."""
        return bool(self._request("press", {"key": key, "value": value}))

    def draw(self) -> None:
        """Draws every slot again and tells what changed."""
        self._request("draw", {})

    def wants(self, event: str) -> bool:
        """Whether any hook of any loaded mod stands on this event (so an event nobody hooks need not cross to the host)."""
        return any(pattern_selects(r["pattern"], event) for r in self.registrations)

    def emit(self, event: str, payload: Any = None) -> Any:
        """Runs the event through the chain and returns what it settled to. With no mod hooked on it, asks the core directly."""
        if not self.wants(event):
            return self.core(event, payload)
        return self._request("emit", {"event": event, "input": payload if payload is not None else {}})
