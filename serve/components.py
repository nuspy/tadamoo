"""The optional parts of TaDaMoo and how each is installed: one list for every page that may find one missing (its `Install` button) and one job at a time.

    GET  /api/components           {components: [{id, name, what, installed, installable, steps, size_mb, link}], job}
    POST /api/components/install   {id}    installs that part in the background; only from the PC the server runs on, only on the person's click

What runs comes from the table below, never from a request. A download is checked against a SHA-256 or an integrity kept here, or against the one the publisher gives
(nodejs.org's SHASUMS256.txt); only Openweight Canary, the owner's own repository, is taken as it is. A Python package goes in the person's own folder (tadamoo/addon_path.py)."""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from serve import rea_api, rea_install, userdata
from tadamoo import addon_path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_KEEP = 1500
NODE_VERSION = "24.22.1"
NPM_ADDONS = (                                                              # as in compile_and_package.ps1: name, version, integrity of the package
    ("billion-context", "0.1.208", "sha512-UxsXmDoXRFZJ5D/hyhq33QGd0dOWqA5uo/ssJLd79NH54yU7wFlb1Bf9h+b9+nzKcrfCxEo9iIibKMUzeedwDA=="),
    ("rea-agents", "6.8.0", "sha512-9QDeRnGqEDzABZyr04eLnBXBv/c6I9/TWu/6M0MD4pEfkySI/BIgwTODIbAReX3C1x6hjw9+Jlx4A2yUSPZ9ww=="),
)
CANARY_ZIP = "https://github.com/nuspy/Openweight-Canary/archive/refs/heads/main.zip"
OPENCV = "opencv-python-headless>=4.10,<5"                                   # as in voice/requirements.txt; a wheel for every Python 3
DARKWEB_FILE = "darkweb-0.0.1.zip"                                          # made by tools/pack_darkweb.py; carried by the setups in addons/python
DARKWEB_SHA256 = "c5550622068d21ad6dc67f59446da7335bcf56faab8a05f5014ac0fde4e246c9"
DARKWEB_URL = "https://github.com/nuspy/Darkweb-agent/releases/download/v0.0.1/" + DARKWEB_FILE


class ComponentError(ValueError):
    def __init__(self, message: str, code: str = "bad_request", status: int = 400) -> None:
        super().__init__(message)
        self.code, self.status = code, status


def _host() -> Any:
    return rea_api.HOST


def _module(name: str) -> bool:
    addon_path.add()
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _pinned(package: str) -> str:
    """The requirement of `package` as requirements.txt pins it."""
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if re.match(re.escape(package) + r"(\[|=|<|>|$)", line, re.I):
            return line
    return package


def _pip(package: str) -> Callable[[], Tuple[int, str]]:
    def go() -> Tuple[int, str]:
        dest = addon_path.folder()
        dest.mkdir(parents=True, exist_ok=True)
        code, out = _host().run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--only-binary", ":all:", "--upgrade", "--target", str(dest),
                                 _pinned(package)], rea_install.INSTALL_TIMEOUT)
        addon_path.add()
        return code, out
    return go


# -- the photos and videos of the avatars: OpenCV, for the Python of the voice service ----------------------------------

def _voice_addons() -> Path:
    """The person's package folder for the Python version of the voice service (its environment may have another one than the server's)."""
    base = addon_path.folder()
    try:
        cfg = (ROOT / "voice" / "venv" / "pyvenv.cfg").read_text(encoding="utf-8")
    except OSError:
        return base
    m = re.search(r"^version(?:_info)?\s*=\s*(\d+)\.(\d+)", cfg, re.M)
    return base.parent / f"py{m[1]}{m[2]}" if m else base


def _opencv_have() -> bool:
    venv = ROOT / "voice" / "venv"
    places = [_voice_addons(), venv / "Lib" / "site-packages", *venv.glob("lib/python*/site-packages")]
    return any((p / "cv2" / "__init__.py").is_file() for p in places) or (not venv.is_dir() and _module("cv2"))


def _opencv() -> Tuple[int, str]:
    dest = _voice_addons()
    dest.mkdir(parents=True, exist_ok=True)
    return _host().run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--only-binary", ":all:", "--no-deps", "--upgrade", "--target", str(dest),
                        OPENCV], rea_install.INSTALL_TIMEOUT)


# -- the dark web package ------------------------------------------------------------------------------------------

def _darkweb_carried() -> Optional[Path]:
    from serve import addons
    base = addons.addons_dir()
    p = base / "python" / DARKWEB_FILE if base else None
    return p if p and p.is_file() else None


def _darkweb() -> Tuple[int, str]:
    tmp = Path(tempfile.mkdtemp(prefix="tadamoo-dw-"))
    try:
        got = tmp / DARKWEB_FILE
        carried = _darkweb_carried()
        if carried:
            shutil.copyfile(carried, got)
            digest, source = hashlib.sha256(got.read_bytes()).hexdigest(), str(carried)
        else:
            digest, source = _host().fetch(DARKWEB_URL, got), DARKWEB_URL
        if digest != DARKWEB_SHA256:
            return 65, f"{source}: this is not the package this version of TaDaMoo expects (SHA-256 {digest})"
        dest = addon_path.folder() / "darkweb"
        rea_install._extract(got, tmp / "out")
        if not (tmp / "out" / "__init__.py").is_file():
            return 65, "the archive does not hold the darkweb package"
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            shutil.rmtree(dest)
        shutil.move(str(tmp / "out"), str(dest))
        addon_path.add()
        return 0, f"{source}\nSHA-256 checked, put in {dest}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# -- the add-ons folder (for a copy that came without it: from the sources, on Linux) -----------------------------------

def _node_archive() -> str:
    import platform
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine().lower(), "x64")
    return f"node-v{NODE_VERSION}-win-{arch}.zip" if _host().platform == "win32" else f"node-v{NODE_VERSION}-{'darwin' if _host().platform == 'darwin' else 'linux'}-{arch}.tar.gz"


def _addons() -> Tuple[int, str]:
    """Node.js, Billion Context, REA and Openweight Canary in `addons` of the user data folder; what is half made is never found (the list is written last)."""
    host, dest = _host(), Path(userdata.path("addons"))
    tmp = Path(tempfile.mkdtemp(prefix="tadamoo-addons-"))
    said: List[str] = []
    try:
        name = _node_archive()
        base = f"https://nodejs.org/dist/v{NODE_VERSION}/"
        host.fetch(base + "SHASUMS256.txt", tmp / "sums.txt")
        want = next((ln.split()[0] for ln in (tmp / "sums.txt").read_text(encoding="utf-8").splitlines() if ln.split()[-1:] == [name]), "")
        if not want or host.fetch(base + name, tmp / name) != want:
            return 65, f"{name}: the SHA-256 is not the one nodejs.org gives"
        rea_install._extract(tmp / name, tmp / "node")
        win = host.platform == "win32"
        node = tmp / "node" / ("node.exe" if win else "bin/node")
        npm = tmp / "node" / ("node_modules" if win else "lib/node_modules") / "npm" / "bin" / "npm-cli.js"
        shutil.rmtree(dest, ignore_errors=True)
        (dest / "node").mkdir(parents=True)
        shutil.copy2(node, dest / "node" / node.name)
        said.append(f"Node.js {NODE_VERSION}")
        info: Dict[str, Any] = {"node": {"version": NODE_VERSION, "sha256": want, "source": "https://nodejs.org"}}
        for pkg, version, integrity in NPM_ADDONS:
            tgz = tmp / f"{pkg}-{version}.tgz"
            host.fetch(f"https://registry.npmjs.org/{pkg}/-/{pkg}-{version}.tgz", tgz)
            if "sha512-" + base64.b64encode(hashlib.sha512(tgz.read_bytes()).digest()).decode() != integrity:
                return 65, f"{pkg} {version}: the file is not the pinned one"
            work = dest / pkg
            work.mkdir()
            (work / "package.json").write_text('{"private":true}', encoding="utf-8")
            code, out = host.run([str(node), str(npm), "install", "--prefix", str(work), "--ignore-scripts", "--no-audit", "--no-fund", "--loglevel", "error", str(tgz)],
                                 rea_install.INSTALL_TIMEOUT)
            if code:
                return code, out
            info[pkg] = {"version": version, "integrity": integrity, "entry": f"node_modules/{pkg}"}
            said.append(f"{pkg} {version}")
        digest = host.fetch(CANARY_ZIP, tmp / "canary.zip")
        rea_install._extract(tmp / "canary.zip", dest / "openweight-canary")
        if not (dest / "openweight-canary" / "canary" / "__init__.py").is_file():
            return 65, "Openweight Canary: the archive does not hold the program"
        info["openweight-canary"] = {"commit": "main", "sha256": digest, "source": "https://github.com/nuspy/Openweight-Canary"}
        said.append("Openweight Canary")
        (dest / "addons.json").write_text(json.dumps({"addons": info}, indent=1), encoding="utf-8")
        return 0, ", ".join(said) + f"\nin {dest}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _have_addons() -> bool:
    from serve import addons
    return addons.addons_dir() is not None


def _stt_web_have() -> bool:
    from serve import voice_stt_web
    return voice_stt_web.installed()


def _stt_web() -> Tuple[int, str]:
    from serve import voice_stt_web
    said: List[str] = []
    voice_stt_web.install(said.append)
    return 0, "\n".join(said)


def _zadig_have() -> bool:
    from serve import voice_connector
    return bool(voice_connector.find_zadig())


def _program(name: str) -> Callable[[], bool]:
    def have() -> bool:
        if name == "gpg":
            from tadamoo.darkweb_runtime import _which
            return bool(_which("gpg"))
        _host().refresh_path()
        return bool(_host().which(name))
    return have


def _winget(package: str) -> Dict[str, Any]:
    return {"how": "winget", "id": package, "only": ["win32"]}


# id: name and use (en, it), megabytes to download (about), is it here, the ways to install it, and where it comes from
TABLE: Dict[str, Dict[str, Any]] = {
    "darkweb": {"name": ("Dark web package", "Pacchetto dark web"), "what": ("Searches and reads .onion sites.", "Cerca e legge i siti .onion."), "mb": 1,
                "have": lambda: _module("darkweb"), "do": _darkweb, "step": (f"Puts {DARKWEB_FILE} in your TaDaMoo folder, after checking its SHA-256.", f"Mette {DARKWEB_FILE} nella tua cartella di TaDaMoo, dopo averne controllato lo SHA-256."), "link": "https://github.com/nuspy/Darkweb-agent"},
    "gnupg": {"name": ("GnuPG", "GnuPG"), "what": ("Checks the signature of Tor before it is installed.", "Controlla la firma di Tor prima di installarlo."), "mb": 6,
              "have": _program("gpg"), "ways": [_winget("GnuPG.GnuPG")], "link": "https://gnupg.org/download/"},
    "psutil": {"name": ("psutil", "psutil"), "what": ("Lets the security page see processes and connections.", "Permette alla pagina sicurezza di vedere processi e connessioni."), "mb": 1,
               "have": lambda: _module("psutil"), "do": _pip("psutil"), "step": ("pip install psutil, in your TaDaMoo folder.", "pip install psutil, nella tua cartella di TaDaMoo."), "link": "https://pypi.org/project/psutil/"},
    "markitdown": {"name": ("Document converter (MarkItDown)", "Convertitore di documenti (MarkItDown)"),
                   "what": ("Reads Word, Excel, PowerPoint and PDF files as text.", "Legge come testo i file Word, Excel, PowerPoint e PDF."), "mb": 90,
                   "have": lambda: _module("markitdown"), "do": _pip("markitdown"), "step": ("pip install markitdown, in your TaDaMoo folder.", "pip install markitdown, nella tua cartella di TaDaMoo."), "link": "https://github.com/microsoft/markitdown"},
    "pandoc": {"name": ("Pandoc", "Pandoc"), "what": ("Saves documents as EPUB and RTF too.", "Salva i documenti anche in EPUB e RTF."), "mb": 40,
               "have": _program("pandoc"), "ways": [_winget("JohnMacFarlane.Pandoc")], "link": "https://pandoc.org/installing.html"},
    "ffmpeg": {"name": ("ffmpeg", "ffmpeg"), "what": ("Video: cameras, clips and avatars.", "Video: telecamere, clip e avatar."), "mb": 200,
               "have": _program("ffmpeg"), "ways": [_winget("Gyan.FFmpeg")], "link": "https://ffmpeg.org/download.html"},
    "stt-web": {"name": ("Speech recognition in the browser", "Riconoscimento vocale nel browser"),
                "what": ("Turns your voice into text inside this browser, with WebGPU.", "Trasforma la voce in testo dentro questo browser, con WebGPU."), "mb": 405,
                "have": _stt_web_have, "do": _stt_web, "step": ("Downloads the model from huggingface.co and its engine from registry.npmjs.org; every file is checked.", "Scarica il modello da huggingface.co e il suo motore da registry.npmjs.org; ogni file viene controllato."),
                "link": "https://huggingface.co"},
    "opencv": {"name": ("Photo and video reader (OpenCV)", "Lettore di foto e video (OpenCV)"),
               "what": ("Needed to make an avatar from a photo.", "Serve per creare un avatar da una foto."), "mb": 50, "have": _opencv_have, "do": _opencv,
               "step": ("Downloads a ready package (pypi.org) in your TaDaMoo folder: nothing is built.", "Scarica un pacchetto già pronto (pypi.org) nella tua cartella di TaDaMoo: non si compila nulla."),
               "link": "https://pypi.org/project/opencv-python-headless/"},
    "zadig": {"name": ("Zadig", "Zadig"), "what": ("Puts the driver on the Bluetooth dongle for phone calls.", "Mette il driver sul dongle Bluetooth per le telefonate."), "mb": 6,
              "have": _zadig_have, "ways": [{"how": "download", "url": "https://github.com/pbatard/libwdi/releases/download/v1.5.1/zadig-2.9.exe",
                                            "sha256": "4ecaa95df3da3621486a043aef8b3050b8bafe7c901402871e816229ef82039b", "to": "{data}/bluetooth/zadig.exe", "only": ["win32"]}],
              "link": "https://zadig.akeo.ie"},
    "addons": {"name": ("Add-ons: Billion Context, REA, Openweight Canary", "Componenti aggiuntivi: Billion Context, REA, Openweight Canary"),
               "what": ("Compression of long conversations, reverse engineering and the exfiltration test.", "Compressione delle conversazioni lunghe, reverse engineering e test di esfiltrazione."),
               "mb": 120, "have": _have_addons, "do": _addons,
               "step": ("Downloads Node.js (nodejs.org), Billion Context and REA (npm), checked, and Openweight Canary (GitHub) in your TaDaMoo folder.",
                        "Scarica Node.js (nodejs.org), Billion Context e REA (npm), controllati, e Openweight Canary (GitHub) nella tua cartella di TaDaMoo."), "link": "https://github.com/nuspy/tadamoo"},
}

_lock = threading.Lock()
_job: Dict[str, Any] = {"running": False, "id": "", "ok": None, "output": "", "finished": 0.0}
_thread: Optional[threading.Thread] = None


def _ways(spec: Dict[str, Any]) -> List[Dict[str, Any]]:
    data = str(Path(userdata.path("bluetooth")).parent)
    ways = rea_install.applicable(spec.get("ways") or [], _host().platform, _host().which, sys.executable)
    return [{**w, "to": w["to"].replace("{data}", data)} if "to" in w else w for w in ways]


def _told(way: Dict[str, Any]) -> Tuple[str, str]:
    """What a way does, in English and Italian, for the person who is about to press."""
    if way["how"] == "winget":
        line = " ".join(rea_install.command(way, sys.executable)[:4])
        return f"Runs: {line}", f"Esegue: {line}"
    return f"Downloads {way['url']} and checks its SHA-256.", f"Scarica {way['url']} e ne controlla lo SHA-256."


def view(cid: str) -> Dict[str, Any]:
    spec = TABLE[cid]
    ways = _ways(spec)
    try:
        here = bool(spec["have"]())
    except Exception:                                                       # a check that fails is a part that is not usable
        here = False
    return {"id": cid, "name": {"en": spec["name"][0], "it": spec["name"][1]}, "what": {"en": spec["what"][0], "it": spec["what"][1]}, "installed": here,
            "installable": bool(spec.get("do") or ways), "steps": [{"en": en, "it": it} for en, it in ([spec["step"]] if spec.get("do") else map(_told, ways))],
            "size_mb": spec["mb"], "link": spec["link"]}


def job() -> Dict[str, Any]:
    with _lock:
        return dict(_job)


def overview() -> Dict[str, Any]:
    now = job()                                                             # read first: a job that ends while the parts are looked at is told on the next request, with its part there
    return {"components": [view(c) for c in TABLE], "job": now}


def _attempt(spec: Dict[str, Any]) -> Tuple[bool, str]:
    runs = [spec["do"]] if spec.get("do") else [lambda w=w: rea_install.run_way(_host(), w, "", sys.executable) for w in _ways(spec)]
    out = ""
    for run in runs:
        for wait in (*rea_install.RETRY_DELAYS, None):
            try:
                code, out = run()
            except OSError as exc:
                code, out = rea_install.NETWORK_CODE, f"network error: {exc}"
            except Exception as exc:                                        # a bad archive, a file that is not the pinned one: told as it is
                code, out = 65, f"{type(exc).__name__}: {exc}"
            if code == 0 and spec["have"]():
                return True, out
            if code == 0:
                out += "\n(the installer finished, but the part is not found yet: restart TaDaMoo)"
                break
            if wait is None or not rea_install.transient(code, out):
                break
            _host().sleep(wait)
    return False, out


def install(cid: Any, wait: bool = False) -> Dict[str, Any]:
    global _thread
    if not isinstance(cid, str) or cid not in TABLE:
        raise ComponentError("That is not a part TaDaMoo can install.", "unknown", 404)
    seen = view(cid)
    if seen["installed"]:
        return overview()
    if not seen["installable"]:
        raise ComponentError(f"TaDaMoo cannot install this by itself on this PC: see {seen['link']}", "manual", 409)
    with _lock:
        if _job["running"]:
            raise ComponentError("Another installation is running: wait for it to end.", "busy", 409)
        _job.update(running=True, id=cid, ok=None, output="", finished=0.0)

    def work() -> None:
        ok, out = False, ""
        try:
            ok, out = _attempt(TABLE[cid])
        except Exception as exc:
            out = f"{type(exc).__name__}: {exc}"
        finally:
            with _lock:
                _job.update(running=False, ok=ok, output=out[-OUTPUT_KEEP:], finished=time.time())
    _thread = threading.Thread(target=work, name="component-install", daemon=True)
    _thread.start()
    if wait:
        _thread.join()
    return overview()


def route(method: str, path: str, req: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    try:
        if method == "GET" and path == "/api/components":
            return 200, overview()
        if method == "POST" and path == "/api/components/install":
            return 200, install(req.get("id"))
    except ComponentError as exc:
        return exc.status, {"error": {"type": "component", "message": str(exc), "code": exc.code}}
    return 404, {"error": {"message": "not found"}}
