"""Where the images of the documents are kept, from the Knowledge settings.

    GET  /api/rag/images                  the store in use, the folder and how many images it holds, and what MinIO there is on this PC with the choices to offer
    POST /api/rag/images/folder           {path}: move the images to another folder (copied, checked, then the setting changes; the old folder is left)
    POST /api/rag/images/use-folder       {}: keep the images as files in a folder again
    POST /api/rag/images/minio/existing   {endpoint, access_key, secret_key, bucket?}: use a MinIO that is already here (its secret key goes to the vault)
    POST /api/rag/images/minio/install    {}: install a separate MinIO of our own (its own folder, data and port), start it and use it
    POST /api/rag/images/minio/start|stop our own copy
    POST /api/rag/images/minio/folder     {path}: move our own copy's data folder there (stopped first, moved, started again if it was running)

Nothing is downloaded except by a POST the person made. Our own copy, once installed, starts itself the first time something actually reads or writes an image
through it and stops itself after IDLE_S (10 minutes) with no such use; `wire()` ties a RagStore to this, `stop_all()` is called when the server ends."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from tadamoo import local_services, minio_setup
from serve.idle_services import IdleServices
from tadamoo.rag import RagError, RagStore
from tadamoo.rag.s3store import S3Error, S3ImageStore
from serve.userdata import write_whole

OWN = "own.json"
SECRET_ENTRY = "images-s3"                 # the key of the store in use, ours or the person's
OWN_ENTRY = "minio-own"                     # the key of our own copy, kept also while another store is in use
IDLE_S = 600.0             # our own MinIO stops after this long with no real use of the image store
SWEEP_S = 30.0


def _put_secret(vault_dir: Any, entry: str, secret: str) -> None:
    from tadamoo.vault import Vault
    Vault(vault_dir).put(entry, kind="secret", label="Secret key of the image store (MinIO)", fields={"value": secret})


_IDLE = IdleServices("minio-idle", IDLE_S, SWEEP_S)
_SHARED = _IDLE.shared
_LAST_USED = _IDLE.last_used
stop_all = _IDLE.stop_all
sweep = _IDLE.sweep


class RagImagesApi:
    def __init__(self, store: RagStore, vault_dir: Any = None, tools_dir: Any = None, detect: Callable[[], Dict[str, Any]] = minio_setup.detect,
                 fetch: Optional[Callable[[str, Path], None]] = None, launcher: Optional[Callable[[List[str], Dict[str, str]], Any]] = None,
                 s3_factory: Callable[..., Any] = S3ImageStore, put_secret: Optional[Callable[[str, str], None]] = None, get_secret: Optional[Callable[[str], str]] = None) -> None:
        self.store, self.vault_dir, self.tools = store, vault_dir, Path(tools_dir) if tools_dir else None
        self._detect, self._fetch, self._launcher, self._s3 = detect, fetch, launcher, s3_factory
        self._put = put_secret or (lambda entry, secret: _put_secret(vault_dir, entry, secret))
        self._get = get_secret or self._vault_secret

    @property
    def _service(self) -> Optional[minio_setup.MinioService]:
        return _SHARED.get(str(self.tools))

    @_service.setter
    def _service(self, value: Optional[minio_setup.MinioService]) -> None:
        if value is None:
            _SHARED.pop(str(self.tools), None)
        else:
            _SHARED[str(self.tools)] = value

    def autostart(self) -> bool:
        """Starts our own MinIO when the images are kept in it and it is not running: called whenever something actually asks for the image store (`wire()`), so a copy the idle
        sweep stopped comes back on its own, with nothing to click. A failure is left for the page to show (the images page says the store does not answer); it never stops the server."""
        cfg, own = self.store.settings.read(), self._own()
        if cfg.get("images_store") != "s3" or not own or cfg.get("images_s3_endpoint") != own.get("endpoint") or (self._service and self._service.running()):
            return False
        try:
            self.start_own()
            return True
        except Exception:
            return False

    def wire(self) -> None:
        """Ties this API to its store: every real use of the image store touches our own MinIO as just used (so the idle sweep leaves it alone) and starts it first if it had
        gone idle. Safe to call again on every request: it only replaces the same callback."""
        key = str(self.tools)

        def used() -> None:
            _IDLE.touch(key)
            _IDLE.ensure_sweeper()
            self.autostart()
        self.store.on_image_store_use = used

    def _vault_secret(self, entry: str) -> str:
        from tadamoo.rag.backends import vault_password
        return vault_password(self.vault_dir)(entry)

    # -- reading -----------------------------------------------------------------------------------

    def _exe(self) -> Optional[Path]:
        """MinIO ready to run: bundled with this copy of TaDaMoo (run from where it is, nothing to install) first, then the one TaDaMoo downloaded, then one found on this PC."""
        bundled = minio_setup.bundled_program()
        if bundled is not None:
            return bundled
        mine = next((Path(self.tools) / n for n in minio_setup.NAMES if self.tools and (Path(self.tools) / n).is_file()), None)
        return mine or next((Path(p["path"]) for p in self._detect()["programs"]), None)       # else one found on this PC: its program only, never its data

    def _left_running(self, data: Path) -> List[Dict[str, Any]]:
        """Copies of ours that an earlier run left going: they serve our own data folder."""
        return [r for r in self._detect().get("running", []) if local_services.same_path(r["data"], data)]

    def _own_file(self) -> Optional[Path]:
        return (self.tools / OWN) if self.tools else None

    def _own(self) -> Dict[str, Any]:
        f = self._own_file()
        try:
            return json.loads(f.read_text(encoding="utf-8")) if f and f.is_file() else {}
        except (OSError, ValueError):
            return {}

    def overview(self) -> Dict[str, Any]:
        cfg = self.store.settings.read()
        folder = Path(cfg.get("images_dir") or (self.store.root / "images"))
        try:
            count = sum(1 for _ in folder.glob("??/??/*.webp")) if folder.is_dir() else 0
        except OSError:
            count = 0
        own = self._own()
        found = local_services.without(self._detect(), own.get("data_dir") or (Path(self.tools) / "data" if self.tools else ""))
        exe = self._exe()
        return {"store": cfg.get("images_store", "folder"), "folder": str(folder), "count": count,
                "s3": {"endpoint": cfg.get("images_s3_endpoint", ""), "bucket": cfg.get("images_s3_bucket", ""), "access_key": cfg.get("images_s3_access_key", ""),
                       "secure": bool(cfg.get("images_s3_secure"))},
                "minio": {**minio_setup.plan(found), "release": {"tag": minio_setup.RELEASE["tag"], "bytes": minio_setup.RELEASE["bytes"], "url": minio_setup.RELEASE["url"]},
                          "own": {"installed": exe is not None, "running": bool(self._service and self._service.running()), "ready": bool(own), "endpoint": own.get("endpoint", ""),
                                  "data_dir": own.get("data_dir", str(Path(self.tools) / "data") if self.tools else "")}}}

    # -- the person's choices ----------------------------------------------------------------------

    def route_get(self, parts: Sequence[str], query: Optional[Dict[str, List[str]]] = None) -> Optional[Dict[str, Any]]:
        return self.overview() if parts == ["images"] else None

    def route_post(self, parts: Sequence[str], req: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if parts[:1] != ["images"]:
            return None
        if parts == ["images", "folder"]:
            return self.move_folder(req.get("path"))
        if parts == ["images", "use-folder"]:
            self.store.settings.write({"images_store": "folder"})
            return self.overview()
        if parts == ["images", "minio", "existing"]:
            return self.use_existing(req)
        if parts == ["images", "minio", "install"]:
            return self.install_separate()
        if parts == ["images", "minio", "start"]:
            return self.start_own()
        if parts == ["images", "minio", "stop"]:
            if self._service:
                self._service.stop()
            return self.overview()
        if parts == ["images", "minio", "folder"]:
            return self.move_minio_folder(req.get("path"))
        raise RagError("not found", "not_found")

    def move_folder(self, path: Any) -> Dict[str, Any]:
        if not isinstance(path, str) or not path.strip() or len(path) > 500 or "\x00" in path:
            raise RagError("path: the folder to move the images to")
        target = Path(path.strip())
        if self.store.settings.read().get("images_store") == "s3":
            raise RagError("the images are in MinIO, not in a folder: choose the folder store first")
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise RagError(f"that folder cannot be made: {e}") from None
        moved = self.store.move_images(target)
        return {**self.overview(), "moved": moved}

    def _check(self, endpoint: str, bucket: str, access: str, secret: str, secure: bool) -> None:
        try:
            self._s3(endpoint, bucket, access, secret, secure).ensure_bucket()
        except S3Error as e:
            raise RagError(f"MinIO did not accept it: {e}") from None
        except ValueError as e:
            raise RagError(str(e)) from None

    def use_existing(self, req: Dict[str, Any]) -> Dict[str, Any]:
        endpoint, access, secret = (str(req.get(k) or "").strip() for k in ("endpoint", "access_key", "secret_key"))
        bucket = str(req.get("bucket") or minio_setup.LOCAL_BUCKET).strip()
        if not endpoint or not access or not secret:
            raise RagError("endpoint, access_key and secret_key are needed")
        secure = bool(req.get("secure"))
        self._check(endpoint, bucket, access, secret, secure)
        minio_setup.provision(self.store, self._put, endpoint, access, secret, bucket, SECRET_ENTRY)
        self.store.settings.write({"images_s3_secure": secure})
        return self.overview()

    def install_separate(self) -> Dict[str, Any]:
        """Our own MinIO, ready and in use: downloaded only when no program is on this PC, started, waited for, checked, then given the images. Safe to call again."""
        self._up(self._download if self._exe() is None else None)
        own = self._own()
        minio_setup.provision(self.store, self._put, own["endpoint"], own["access_key"], self._get(OWN_ENTRY), minio_setup.LOCAL_BUCKET, SECRET_ENTRY)
        self.store.settings.write({"images_s3_secure": False})
        return self.overview()

    def _download(self) -> None:
        minio_setup.install_release(self.tools, fetch=self._fetch)

    def _up(self, download: Optional[Callable[[], None]] = None) -> None:
        if self.tools is None:
            raise RagError("there is no folder for the programs of this app")
        if self._service and self._service.running() and self._own():
            return
        self.tools.mkdir(parents=True, exist_ok=True)
        if download:
            download()
        program = self._exe()
        if program is None:
            raise RagError("MinIO was not installed")
        own = self._own()
        data_dir = Path(own.get("data_dir") or (self.tools / "data"))
        keys = {"access_key": own.get("access_key") or "", "secret_key": ""}
        if keys["access_key"]:
            for entry in (OWN_ENTRY, SECRET_ENTRY):                             # the second is where an older TaDaMoo kept it
                try:
                    keys["secret_key"] = keys["secret_key"] or self._get(entry)
                except RagError:
                    pass
        if not keys["secret_key"]:
            keys = minio_setup.new_keys()                                    # the keys are given at each start, not kept in the data: new ones open the same images
        for left in self._left_running(data_dir):                            # two servers cannot share a data folder, and this one may have other keys
            local_services.stop_pid(left["pid"])
        port = int(own.get("port") or 0)
        if not port or minio_setup._listening("127.0.0.1", port):
            port = minio_setup.free_port()
        self._put(OWN_ENTRY, keys["secret_key"])
        write_whole(self._own_file(), json.dumps({"port": port, "access_key": keys["access_key"], "endpoint": f"127.0.0.1:{port}", "data_dir": str(data_dir)}))
        service = minio_setup.MinioService(program, data_dir, port, keys["access_key"], keys["secret_key"], self._launcher)
        try:
            service.start()
            service.wait_ready()
            self._settled(service, keys)
        except RagError:
            service.stop()
            raise
        except Exception as e:
            service.stop()
            raise RagError(str(e)) from None
        self._service = service
        local_services.forget()
        _IDLE.touch(str(self.tools))
        cfg = self.store.settings.read()
        if cfg.get("images_store") == "s3" and own and cfg.get("images_s3_endpoint") == own.get("endpoint") and \
                (cfg.get("images_s3_endpoint"), cfg.get("images_s3_access_key")) != (service.endpoint, keys["access_key"]):
            minio_setup.provision(self.store, self._put, service.endpoint, keys["access_key"], keys["secret_key"], minio_setup.LOCAL_BUCKET, SECRET_ENTRY)     # another port or key than before

    def _settled(self, service: Any, keys: Dict[str, str], seconds: float = 60.0) -> None:
        """Makes the bucket; a MinIO that has just started answers 503 for some seconds while it opens its data, which is a wait and not a refusal."""
        end = time.monotonic() + seconds
        while True:
            try:
                return self._check(service.endpoint, minio_setup.LOCAL_BUCKET, keys["access_key"], keys["secret_key"], False)
            except RagError as e:
                if "503" not in str(e) or time.monotonic() > end or not service.running():
                    raise
            time.sleep(0.4)

    def start_own(self) -> Dict[str, Any]:
        """Starts our own copy; when its program is here but it was never prepared, prepares it first: there is nothing for the person to install."""
        if not self._own():
            return self.install_separate()
        self._up()
        return self.overview()

    def move_minio_folder(self, path: Any) -> Dict[str, Any]:
        """Moves our own copy's data folder to `path`: stopped first (a running MinIO keeps its files open), moved whole, started again at the new place
        if it had been running. Nothing is left behind at the old folder, unlike move_folder's copy of the plain folder store: this data is only ever ours."""
        if not isinstance(path, str) or not path.strip() or len(path) > 500 or "\x00" in path:
            raise RagError("path: the folder to move MinIO's data to")
        own = self._own()
        if not own:
            raise RagError("there is no MinIO of our own installed: install it first")
        target = Path(path.strip())
        current = Path(own.get("data_dir") or (Path(self.tools) / "data"))
        if target.resolve() == current.resolve():
            raise RagError("the data is already in that folder")
        if target.is_dir() and any(target.iterdir()):
            raise RagError("that folder is not empty")
        was_running = bool(self._service and self._service.running())
        if self._service:
            self._service.stop()
            self._service = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if current.is_dir():
                if target.is_dir():
                    target.rmdir()
                shutil.move(str(current), str(target))
            else:
                target.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise RagError(f"the data could not be moved: {e}") from None
        own["data_dir"] = str(target)
        write_whole(self._own_file(), json.dumps(own))
        if was_running:
            self.start_own()
        return {**self.overview(), "moved": True}
