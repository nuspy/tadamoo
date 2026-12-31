"""A separate PostgreSQL of our own, for the knowledge archives' database (Knowledge > Database): detect what is already here, install a copy TaDaMoo starts and
stops by itself, and keep it running only while a project's database actually uses it.

    GET  /api/rag/postgres                 what is on this PC (detect + the choices) and our own copy's state
    POST /api/rag/postgres/install         install a separate PostgreSQL of our own (bundled with this package if there is one, else downloaded and checked), start it
    POST /api/rag/postgres/start|stop      our own copy

A project still points its own database at ours the same way as any other PostgreSQL (Knowledge > Database, "use an existing one"), with the connection this GET
gives and the superuser password from `api/rag/postgres/password` (server-side only: a project's "Connect and prepare" asks for it there, it is never shown by
this page). Nothing is downloaded or started except by a POST the person made, until a project's database is actually opened through it."""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from tadamoo import local_services, postgres_setup
from serve.idle_services import IdleServices
from tadamoo.rag import RagError, RagStore
from serve.userdata import write_whole

OWN = "own.json"
SUPERUSER_ENTRY = "rag-postgres-super"
IDLE_S = 600.0             # our own PostgreSQL stops after this long with no project actually using it
SWEEP_S = 30.0

_IDLE = IdleServices("postgres-idle", IDLE_S, SWEEP_S)
_SHARED = _IDLE.shared
_LAST_USED = _IDLE.last_used
stop_all = _IDLE.stop_all
sweep = _IDLE.sweep


def _put_secret(vault_dir: Any, entry: str, secret: str) -> None:
    from tadamoo.vault import Vault
    Vault(vault_dir).put(entry, kind="secret", label="Superuser password of TaDaMoo's own PostgreSQL", fields={"value": secret})


class RagPostgresApi:
    def __init__(self, store: RagStore, vault_dir: Any = None, tools_dir: Any = None, detect: Callable[[], Dict[str, Any]] = postgres_setup.detect,
                 fetch: Optional[Callable[[str, Path], None]] = None, runner: Optional[Callable[..., Any]] = None,
                 put_secret: Optional[Callable[[str, str], None]] = None, get_secret: Optional[Callable[[str], str]] = None) -> None:
        self.store, self.vault_dir, self.tools = store, vault_dir, Path(tools_dir) if tools_dir else None
        self._detect, self._fetch, self._runner = detect, fetch, runner
        self._put = put_secret or (lambda entry, secret: _put_secret(vault_dir, entry, secret))
        self._get = get_secret or self._vault_secret

    @property
    def _service(self) -> Optional[postgres_setup.PostgresService]:
        return _SHARED.get(str(self.tools))

    @_service.setter
    def _service(self, value: Optional[postgres_setup.PostgresService]) -> None:
        if value is None:
            _SHARED.pop(str(self.tools), None)
        else:
            _SHARED[str(self.tools)] = value

    def _vault_secret(self, entry: str) -> str:
        from tadamoo.rag.backends import vault_password
        return vault_password(self.vault_dir)(entry)

    def _own_file(self) -> Optional[Path]:
        return (self.tools / OWN) if self.tools else None

    def _own(self) -> Dict[str, Any]:
        f = self._own_file()
        try:
            return json.loads(f.read_text(encoding="utf-8")) if f and f.is_file() else {}
        except (OSError, ValueError):
            return {}

    def _bin_dir(self) -> Optional[Path]:
        """The programs our own copy runs from: the ones it was made with, those bundled with TaDaMoo, those it downloaded, else a whole installation found on this PC
        (only its programs are used: its data and its server are left alone)."""
        made_with = self._own().get("bin")
        if made_with and postgres_setup.complete(Path(made_with) / postgres_setup.EXE):
            return Path(made_with)
        bundled = postgres_setup.bundled_program()
        if bundled is not None:
            return bundled.parent
        exe = Path(self.tools) / "bin" / postgres_setup.EXE if self.tools else None
        if exe and exe.is_file():
            return exe.parent
        return next((Path(p["path"]).parent for p in self._detect()["programs"] if postgres_setup.complete(p["path"])), None)

    def _running(self) -> bool:
        return bool(self._service and self._service.running())

    # -- reading -----------------------------------------------------------------------------------

    def overview(self) -> Dict[str, Any]:
        own = self._own()
        found = local_services.without(self._detect(), self.tools / "data" if self.tools else "")
        bin_dir = self._bin_dir()
        return {"found": found, **postgres_setup.plan(found), "release": {"version": postgres_setup.RELEASE["version"], "bytes": postgres_setup.RELEASE["bytes"]},
                "own": {"installed": bin_dir is not None, "running": self._running(), "ready": bool(own),
                        "host": "127.0.0.1" if own else "", "port": own.get("port", ""), "user": postgres_setup.LOCAL_USER if own else "",
                        "database": postgres_setup.LOCAL_DATABASE if own else ""}}

    def route_get(self, parts: List[str], query: Optional[Dict[str, List[str]]] = None) -> Optional[Dict[str, Any]]:
        if parts == ["postgres"]:
            return self.overview()
        return None

    def route_post(self, parts: List[str], req: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if parts[:1] != ["postgres"]:
            return None
        if parts == ["postgres", "install"]:
            return self.install_separate()
        if parts == ["postgres", "start"]:
            return self.start_own()
        if parts == ["postgres", "stop"]:
            if self._service:
                self._service.stop()
            return self.overview()
        raise RagError("not found", "not_found")

    # -- the person's choices -----------------------------------------------------------------------

    def install_separate(self) -> Dict[str, Any]:
        """Our own PostgreSQL, ready to use: downloaded only when no program is on this PC, its data folder made the first time, started. Safe to call again."""
        if self.tools is None:
            raise RagError("there is no folder for the programs of this app")
        if self._running():
            return self.overview()
        self.tools.mkdir(parents=True, exist_ok=True)
        if self._bin_dir() is None:
            postgres_setup.install_release(self.tools, fetch=self._fetch)
        bin_dir = self._bin_dir()
        if bin_dir is None:
            raise RagError("PostgreSQL was not installed")
        own, data = self._own(), self.tools / "data"
        try:
            password = self._get(SUPERUSER_ENTRY)
        except RagError:
            password = ""
        if not own and (data / "PG_VERSION").is_file():
            live = local_services.postmaster(data)                           # an earlier start that was cut short: with its password it is taken up again
            port = self._port_of(data)
            if password and port:
                own = {"port": port, "bin": str(bin_dir)}
            else:                                                             # without it nobody can open that data: it is kept aside, never deleted
                if live:
                    self._make(bin_dir, data, live["port"], "").stop()
                shutil.move(str(data), str(data.with_name(f"data-old-{int(time.time())}")))
        if not own or not password:
            if own and (data / "PG_VERSION").is_file():
                raise RagError(f"the password of TaDaMoo's own PostgreSQL is no longer in the vault (entry {SUPERUSER_ENTRY}): its data is untouched in {data}")
            password = postgres_setup.new_password()
        port = int(own.get("port") or 0)
        if not port or (postgres_setup._listening("127.0.0.1", port) and local_services.postmaster(data).get("port") != port):
            port = postgres_setup.free_port()                                 # the first time, or another program took it since
        for project in (self.store.router.projects() if own.get("port") not in (None, port) else []):      # the port changed: the projects that use our copy follow it
            cfg = self.store.router.config("" if project == "none" else project)
            if cfg.get("kind") == "postgres" and cfg.get("host") == "127.0.0.1" and int(cfg.get("port") or 0) == int(own["port"]):
                self.store.router.set_config("" if project == "none" else project, {**cfg, "port": port})
        self._put(SUPERUSER_ENTRY, password)                                  # kept before the first start: a start that fails is taken up again, not lost
        write_whole(self._own_file(), json.dumps({"port": port, "bin": str(bin_dir)}))
        service = self._make(bin_dir, data, port, password)
        try:
            service.start()
        except Exception as e:
            raise RagError(f"TaDaMoo's own PostgreSQL did not start: {e}") from None
        self._service = service
        local_services.forget()
        _IDLE.touch(str(self.tools))
        return self.overview()

    def _make(self, bin_dir: Path, data: Path, port: int, password: str) -> postgres_setup.PostgresService:
        more = {"runner": self._runner} if self._runner else {}
        return postgres_setup.PostgresService(bin_dir, data, port, password, **more)

    @staticmethod
    def _port_of(data: Path) -> int:
        """The port written at the end of the settings of a data folder of ours."""
        try:
            found = re.findall(r"^port\s*=\s*(\d+)", (data / "postgresql.conf").read_text(encoding="utf-8", errors="replace"), re.M)
        except OSError:
            return 0
        return int(found[-1]) if found else 0

    def start_own(self) -> Dict[str, Any]:
        """Starts our own copy; when its programs are here but it was never prepared, prepares it first: there is nothing for the person to install."""
        return self.install_separate()

    def autostart(self) -> bool:
        """Starts our own PostgreSQL when it was prepared and is not running: called whenever a project's database actually uses it (`wire()`), so a copy the idle
        sweep stopped comes back on its own. A failure is left for the page to show; it never stops the server."""
        if not self._own() or self._bin_dir() is None or self._running():
            return False
        try:
            self.start_own()
            return True
        except Exception:
            return False

    def make_default(self) -> None:
        """Our own PostgreSQL becomes the database of the projects that have none yet: its database is made, with pgvector, and named as the default."""
        from tadamoo.rag.backends.postgres_pgvector import connect_postgres
        self.start_own()
        login = {"host": "127.0.0.1", "port": int(self._own()["port"]), "user": postgres_setup.LOCAL_USER}
        name, password = postgres_setup.LOCAL_DATABASE, self._get(SUPERUSER_ENTRY)
        for dbname, asked, make in (("postgres", f"SELECT 1 FROM pg_database WHERE datname = '{name}'", f"CREATE DATABASE {name}"),
                                    (name, "SELECT 1 FROM pg_extension WHERE extname = 'vector'", "CREATE EXTENSION vector")):
            conn = connect_postgres({**login, "dbname": dbname}, password)
            try:
                cur = conn.cursor()
                cur.execute(asked)
                if cur.fetchone() is None:
                    cur.execute(make)
            finally:
                conn.close()
        self.store.router.set_default({"kind": "postgres", **login, "dbname": name, "vault": SUPERUSER_ENTRY})
        self.wire()

    def password(self) -> str:
        """The superuser password of our own copy, for a project's 'Connect and prepare' to use as its superuser(password) for this one run; never kept by the page."""
        if not self._own():
            raise RagError("there is no PostgreSQL of our own installed")
        return self._get(SUPERUSER_ENTRY)

    def wire(self) -> None:
        """Ties this API to its store: every time a project's database is actually opened (Router.on_open) and that project points at our own copy's host and
        port, it is touched as just used and started first if it had gone idle. Safe to call again on every request."""
        key, own = str(self.tools), self._own()
        own_port = int(own["port"]) if own else None

        def used(cfg: Dict[str, Any]) -> bool:
            if own_port is not None and cfg.get("kind") == "postgres" and cfg.get("host") == "127.0.0.1" and int(cfg.get("port") or 0) == own_port:
                _IDLE.touch(key)
                _IDLE.ensure_sweeper()
                return self.autostart()
            return False
        self.store.router.on_open = used
